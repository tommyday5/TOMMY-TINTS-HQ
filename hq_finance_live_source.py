"""Read-only existing Sheets feed bridge. Separate snapshots, never cash-ledger imports."""
import json,time,threading
from collections import Counter
from datetime import datetime,timezone
from decimal import Decimal, InvalidOperation
from concurrent.futures import ThreadPoolExecutor
import requests
from flask import current_app
from customer_request_store import connect
from hq_monzo_sheet_classifications import LegacyOverridesUnavailable, read_feed
from hq_sheets_live import read_finance,SPREADSHEET_ID
from hq_sheet_job_values import source_job_day
from hq_spending_labels import attach_spending_labels, read_spending_rules
_LOCK=threading.Lock()

def tables(db):
 db.execute('''CREATE TABLE IF NOT EXISTS finance_live_source_snapshot(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL,refreshed TEXT NOT NULL)''')

JOB_COVERAGE_VERSION = 2

def source_job_price(raw):
 if type(raw) not in (int,float):
  return None
 try:
  price=Decimal(str(raw))*100
  if price.is_finite() and 0<=price<=1000000000 and price==price.to_integral_value():
   return int(price)
 except InvalidOperation:
  pass
 return None

def jobs(token):
    response = requests.get(
        'https://sheets.googleapis.com/v4/spreadsheets/' + SPREADSHEET_ID + '/values/Jobs!A4:R10000',
        params={'valueRenderOption': 'UNFORMATTED_VALUE', 'dateTimeRenderOption': 'SERIAL_NUMBER'},
        headers={'Authorization': 'Bearer ' + token}, timeout=(3, 12))
    response.raise_for_status()
    rows = response.json().get('values', [])
    if (not rows or rows[0][:6] != ['Job ID', 'Date', 'Customer', 'Customer Type', 'Vehicle/Reg', 'Service 1']
            or rows[0][16:18] != ['Quoted Price', 'Status'] or len(rows) >= 9997):
        raise ValueError('Jobs schema or scan limit needs review')

    # Count before applying the status filter. Even a quoted row with the same
    # reference makes its completed namesake ambiguous.
    refs = [raw[0].strip().casefold() if raw and isinstance(raw[0], str) else '' for raw in rows[1:]]
    counts = Counter(refs)
    result = []
    for sheet_row, (raw, key) in enumerate(zip(rows[1:], refs), start=5):
        if not raw or not raw[0]:
            continue
        row = (raw + [''] * 18)[:18]
        duplicate = bool(key and counts[key] > 1)
        status = row[17]
        if not duplicate and isinstance(status, str) and status.strip().casefold() not in ('paid', 'completed'):
            continue
        day = source_job_day(row[1])
        price = source_job_price(row[16])
        issues = []
        if duplicate:
            issues.append('Duplicate source job reference')
        if not key:
            issues.append('Invalid source job reference')
        if not isinstance(status, str):
            issues.append('Invalid source job status')
        if day is None:
            issues.append('Missing or invalid job date')
        if price is None:
            issues.append('Missing or invalid quoted price')
        if any(not isinstance(label, str) for label in (row[3], row[5])):
            issues.append('Invalid job category')
        result.append(dict(ref=key.upper() or 'Unidentified', sheet_row=sheet_row, day=day,
                           tier=row[3] or 'Unknown', service=row[5] or 'Unspecified', pence=price,
                           duplicate=duplicate, issue='; '.join(issues) if issues else None))
    return result


_SOURCES = {'monzo': 'Monzo transactions', 'finance': 'Finance worksheet',
            'jobs': 'Jobs worksheet', 'labels': 'Spending labels', 'overrides': 'Monzo category overrides'}
_SOURCE_FIELDS = {'monzo': 'entries', 'finance': 'finance', 'jobs': 'jobs',
                  'labels': 'spending_labels_available', 'overrides': 'legacy_labels_available'}
_REFRESH_ERRORS = (ValueError, KeyError, TypeError, IndexError, RuntimeError, requests.RequestException)


def source_statuses(source):
    """Also understand the dated all-or-nothing snapshots written before independent refreshes."""
    statuses = {}
    for name, field in _SOURCE_FIELDS.items():
        stored = source.get('statuses', {}).get(name)
        if stored is not None:
            statuses[name] = dict(stored)
            continue
        stamp = source.get('refreshed')
        if name == 'overrides':
            available = stamp and source.get(field, 'entries' in source)
        elif name == 'labels':
            available = stamp and source.get(field)
        else:
            available = stamp and field in source
        error = source.get('error')
        state = ('stale' if error else 'current') if available else 'unavailable'
        statuses[name] = dict(state=state, refreshed=stamp if available else None, error=error)
    return statuses


def _source_view(data, *, cached, busy=False):
    statuses = source_statuses(data)
    failed = [_SOURCES[name] for name, state in statuses.items() if state['error']]
    error = 'Unable to refresh: ' + ', '.join(failed) + '.' if failed else None
    if busy:
        error = 'Refresh already running. ' + (error or '')
    return dict(data, statuses=statuses, cached=cached, error=error)


def _cached_source(db):
    tables(db)
    row = db.execute('SELECT data FROM finance_live_source_snapshot WHERE id=1').fetchone()
    if row:
        try:
            data = json.loads(row['data'])
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    return {}


def _read_parts(provider):
    if not provider or provider[1] <= time.time():
        return {}, 'Existing Sheets read-only authorisation required.'
    token = provider[0]
    parts = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {name: pool.submit(reader, token) for name, reader in (
            ('monzo', read_feed), ('finance', read_finance), ('jobs', jobs), ('labels', read_spending_rules))}
        for name, future in futures.items():
            try:
                value = future.result()
                if value is not None:
                    parts[name] = value
                    if name == 'monzo':
                        parts['overrides'] = True
            except LegacyOverridesUnavailable as exc:
                parts['monzo'] = exc.feed
            except _REFRESH_ERRORS:
                # Each source has a separate scope, stamp and failure state.
                # Provider error details may contain worksheet values or tokens.
                continue
    return parts, None


def get_source(force=False):
    with connect() as db:
        cached = _cached_source(db)
    attempt = cached.get('last_attempted')
    if not force and attempt and time.time() - datetime.fromisoformat(attempt).timestamp() < 300:
        return _source_view(cached, cached=True)
    if not _LOCK.acquire(blocking=False):
        return _source_view(cached, cached=True, busy=True)
    try:
        stamp = datetime.now(timezone.utc).isoformat()
        try:
            parts, connection_error = _read_parts(current_app.extensions['hq_sheets_connection']())
        except _REFRESH_ERRORS:
            parts, connection_error = {}, 'Existing Sheets read-only connection unavailable.'
        with connect() as db:
            # Re-read under a write lock to avoid replacing a newer refresh or
            # forgetting a source another process successfully read meanwhile.
            db.execute('BEGIN IMMEDIATE')
            cached = _cached_source(db)
            if cached.get('last_attempted', '') > stamp:
                return _source_view(cached, cached=True)
            data = dict(cached)
            statuses = source_statuses(cached)
            if 'monzo' in parts:
                data['legacy_labels_available'] = 'overrides' in parts
                entries = []
                for entry in parts['monzo'].values():
                    saved = {key: entry.get(key) for key in
                             ('ref', 'day', 'kind', 'name', 'category', 'pence', 'legacy_category')}
                    for key in ('evidence', 'legacy_evidence'):
                        if key in entry:
                            saved[key] = entry[key]
                    entries.append(saved)
                data['entries'] = entries
                data['latest'] = max((e['day'] for e in entries), default=None)
            if 'jobs' in parts:
                data['jobs'] = parts['jobs']
                data['job_coverage_version'] = JOB_COVERAGE_VERSION
            if 'finance' in parts:
                data['finance'] = parts['finance']
            # Retain the dated detail on unchanged cached transactions if both
            # reads failed. Fresh bank rows never inherit labels from old rows.
            if 'monzo' in parts or 'labels' in parts:
                entries = data.get('entries', [])
                for entry in entries:
                    entry.pop('bill_detail', None)
                    entry.pop('rule_issue', None)
                data['spending_labels_available'] = False
                if 'labels' in parts:
                    try:
                        attach_spending_labels(entries, parts['labels'])
                        data['spending_labels_available'] = 'entries' in data
                    except _REFRESH_ERRORS:
                        parts.pop('labels')
                        for entry in entries:
                            entry.pop('bill_detail', None)
                            entry.pop('rule_issue', None)
            for name, label in _SOURCES.items():
                if name in parts:
                    statuses[name] = dict(state='current', refreshed=stamp, error=None)
                else:
                    last_success = statuses[name]['refreshed']
                    statuses[name] = dict(state='stale' if last_success else 'unavailable', refreshed=last_success,
                                          error=connection_error or f'{label} could not be refreshed.')
            data.pop('error', None)
            data['statuses'] = statuses
            data['last_attempted'] = stamp
            data['refreshed'] = max((statuses[name]['refreshed'] for name in ('monzo', 'finance', 'jobs')
                                      if statuses[name]['refreshed']), default=None)
            db.execute('INSERT INTO finance_live_source_snapshot VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET '
                       'data=excluded.data,refreshed=excluded.refreshed', (json.dumps(data), data['refreshed'] or stamp))
        return _source_view(data, cached=not bool(parts))
    finally:
        _LOCK.release()

def summarise(source, start, end):
    statuses = source_statuses(source)
    fresh_source = 'refreshed' not in source and 'statuses' not in source
    feed_available = 'entries' in source and (fresh_source or statuses['monzo']['state'] != 'unavailable')
    coverage_known = source.get('job_coverage_version') == JOB_COVERAGE_VERSION
    jobs_available = 'jobs' in source and coverage_known and (fresh_source or statuses['jobs']['state'] != 'unavailable')
    rows = [e for e in source.get('entries', []) if start <= e['day'] <= end]
    external = [e for e in rows if e['kind'].casefold() != 'pot transfer']
    incoming = outgoing = owner = owner_count = 0
    spending, monthly = {}, {}
    for entry in external:
        amount = entry['pence']
        month = monthly.setdefault(entry['day'][:7], dict(incoming=0, outgoing=0))
        if amount >= 0:
            incoming += amount
            month['incoming'] += amount
        else:
            outgoing -= amount
            month['outgoing'] -= amount
            category = entry.get('legacy_category') or entry.get('category') or 'Unclassified'
            spending[category] = spending.get(category, 0) - amount
            if ' '.join(entry['name'].casefold().split()) == 'tommy day':
                owner -= amount
                owner_count += 1

    services, tiers, excluded = {}, {}, []
    undated = invalid_period = included = duplicates = 0
    # Old saved sources were filtered before counting normalised references.
    # Duplicate coverage cannot be reconstructed from that subset.
    for job in source.get('jobs', []) if fresh_source or jobs_available else ():
        day = job.get('day')
        if job.get('duplicate'):
            duplicates += 1
        elif day is None:
            undated += 1
        elif not start <= day <= end:
            continue
        elif job.get('issue') or job.get('pence') is None:
            invalid_period += 1
        else:
            included += 1
            services[job['service']] = services.get(job['service'], 0) + job['pence']
            tiers[job['tier']] = tiers.get(job['tier'], 0) + job['pence']
            continue
        if len(excluded) < 25:
            excluded.append(job)

    return dict(
        feed_available=feed_available, jobs_available=jobs_available,
        count=len(rows) if feed_available else None, external=len(external) if feed_available else None,
        pots=len(rows)-len(external) if feed_available else None,
        incoming=incoming if feed_available else None, outgoing=outgoing if feed_available else None,
        owner=owner if feed_available else None, owner_count=owner_count if feed_available else None,
        spending=sorted(spending.items(), key=lambda item: -item[1]), months=sorted(monthly.items()),
        services=sorted(services.items(), key=lambda item: -item[1]), tiers=sorted(tiers.items(), key=lambda item: -item[1]),
        job_coverage_known=coverage_known, job_included=included, job_undated=undated,
        job_invalid_period=invalid_period, job_duplicate_rows=duplicates, job_excluded=excluded)
