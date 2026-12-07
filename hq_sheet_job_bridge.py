"""Read-only correspondence between reviewed HQ job imports and live Jobs rows."""
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3

from hq_historical_preview import J_REF, _norm
from hq_job_sync import WORKBOOK
from hq_sheet_link_preflight import JOBS_SHEET_ID

_HISTORY_TABLES = {"hq_historical_created_work", "hq_historical_j_candidates",
                   "hq_historical_vehicle_links", "hq_work_records", "hq_vehicles",
                   "hq_customers", "hq_work_archive_state"}


@contextmanager
def _snapshot():
    # A new installation has no historical provenance. Browsing the worksheet
    # must never create its local directory, migrate a table or stage a link.
    path = Path(os.environ.get("HQ_DATA_DIR", "/tmp/tommy-tints-hq")).resolve() / "customer_requests.sqlite3"
    if not path.is_file():
        yield None, set()
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        yield db, tables


def _eligible(db, tables, work_id):
    if not isinstance(work_id, str) or not re.fullmatch(r"[0-9a-f]{32}", work_id):
        raise ValueError("Invalid job ID")
    if not {"hq_work_records", "hq_work_archive_state"}.issubset(tables) or not db.execute(
            """SELECT 1 FROM hq_work_records w WHERE w.id=? AND w.kind='job'
               AND NOT EXISTS(SELECT 1 FROM hq_work_archive_state a
                              WHERE a.work_id=w.id AND a.is_archived=1)""", (work_id,)).fetchone():
        raise LookupError("Active HQ job not found")


def _approved(db, tables, work_id=None, *, limit=None):
    if not _HISTORY_TABLES.issubset(tables):
        return []
    sql = """SELECT h.work_id,h.job_ref,h.sheet_row,h.manifest AS work_manifest,
                    h.stamp AS work_stamp,h.actor AS work_actor,
                    l.manifest AS vehicle_manifest,l.stamp AS vehicle_stamp,l.actor AS vehicle_actor,
                    c.name,v.make,v.model,v.registration,j.source_stamp
             FROM hq_historical_created_work h
             JOIN hq_work_records w ON w.id=h.work_id AND w.kind='job'
             JOIN hq_historical_j_candidates j ON j.id=h.candidate_id AND j.work_id=w.id
               AND j.workbook_id=? AND j.sheet_id=? AND j.sheet_row=h.sheet_row
               AND j.job_ref=h.job_ref AND j.withdrawn_at IS NULL
             JOIN hq_historical_vehicle_links l ON l.id=h.vehicle_link_id
               AND l.job_ref=h.job_ref AND l.sheet_row=h.sheet_row AND l.reversed_at IS NULL
               AND l.customer_id=w.customer_id AND l.vehicle_id=w.vehicle_id
             JOIN hq_customers c ON c.id=w.customer_id
             JOIN hq_vehicles v ON v.id=w.vehicle_id AND v.customer_id=c.id
             WHERE h.reversed_at IS NULL AND NOT EXISTS(SELECT 1 FROM hq_work_archive_state a
                 WHERE a.work_id=w.id AND a.is_archived=1)"""
    args = [WORKBOOK, JOBS_SHEET_ID]
    if work_id is not None:
        sql += " AND h.work_id=?"
        args.append(work_id)
    if limit is not None:
        sql += " ORDER BY h.work_id LIMIT ?"
        args.append(limit)
    return db.execute(sql, args).fetchall()


def sheet_comparison_candidate(work_id):
    """Quick local check before an explicit live read. Raises for invalid/ineligible IDs."""
    with _snapshot() as (db, tables):
        _eligible(db, tables, work_id)
        return bool(_approved(db, tables, work_id, limit=1))


def _same_identity(link, row):
    from hq_historical_customer_links import _stamp
    customer = _norm(row.get("customer_label"))
    if not customer or customer != _norm(link["name"]):
        return False
    # Reviewed imports retained HMACs of the original source descriptions and
    # vehicle, redacting those fields in the local manifests. Reconstitute the
    # original signed fields with live labels. Rates, actuals and workflow
    # status can change independently of this identity comparison.
    try:
        work = json.loads(link["work_manifest"])
        vehicle = json.loads(link["vehicle_manifest"])
        if (work["source_stamp"] != link["source_stamp"] or vehicle["source_stamp"] != link["source_stamp"]
                or work["work_id"] != link["work_id"] or vehicle["workbook_id"] != WORKBOOK
                or vehicle["sheet_id"] != JOBS_SHEET_ID
                or any((m["job_ref"], m["sheet_row"]) != (link["job_ref"], link["sheet_row"]) for m in (work, vehicle))):
            return False
        work["source_services"] = row["services"]
        vehicle.update(source_vehicle=row["vehicle_label"], customer_name=link["name"],
                       native_vehicle=" ".join(link[k] for k in ("make", "model", "registration") if link[k]))
        return (hmac.compare_digest(link["work_stamp"], _stamp(["historical-native-quote-v1", work, link["work_actor"]]))
                and hmac.compare_digest(link["vehicle_stamp"], _stamp(["historical-vehicle-link-v1", vehicle, link["vehicle_actor"]])))
    except (KeyError, ValueError, TypeError):
        return False


def _index(jobs):
    by_ref = defaultdict(list)
    by_row = Counter()
    for row in jobs.values():
        ref = row["job_id"]
        by_ref[ref].append(row)
        by_row[row["sheet_row"]] += 1
    return by_ref, by_row


def _compare(link, index, counts):
    ref, number = link["job_ref"], link["sheet_row"]
    matches = index[0].get(ref, [])
    if not isinstance(counts, dict) or not J_REF.fullmatch(ref):
        return "unverified", None
    count = counts.get(ref, 0)
    if type(count) is not int or count < len(matches):
        return "unverified", None
    if count > 1:
        return "duplicate", None
    if count == 0:
        return "missing", None
    if not matches:
        # Detailed rows are bounded; a unique ref elsewhere is not a match.
        return ("moved" if number <= 600 else "unverified"), None
    row = matches[0]
    if row["sheet_row"] != number:
        return "moved", None
    if index[1][number] != 1:
        return "unverified", None
    if not _same_identity(link, row):
        return "identity_changed", None
    return "verified", row


def _link_counts(links):
    return tuple(Counter(link[key] for link in links)
                 for key in ("work_id", "job_ref", "sheet_row"))


def _unique_link(link, counts):
    return all(count[link[key]] == 1 for count, key in
               zip(counts, ("work_id", "job_ref", "sheet_row")))


def enrich_sheet_jobs(jobs, reference_counts):
    """Return worksheet records with an HQ ID only for an exact verified match."""
    with _snapshot() as (db, tables):
        approved = _approved(db, tables, limit=601)
    complete = len(approved) <= 600
    counts = _link_counts(approved)
    links = {r["job_ref"]: r for r in approved} if complete else {}
    index = _index(jobs)
    result = {}
    for key, row in jobs.items():
        ref = row["job_id"]
        link = links.get(ref)
        if not complete or (link and not _unique_link(link, counts)):
            state, verified = "unverified", None
        elif link:
            state, verified = _compare(link, index, reference_counts)
        else:
            count = reference_counts.get(ref, 0) if isinstance(reference_counts, dict) else 0
            state = "duplicate" if type(count) is int and count > 1 else "unlinked"
            verified = None
        native = {"state": state}
        if verified is not None:
            native["work_id"] = link["work_id"]
        result[key] = dict(row, native_link=native)
    return result


def compare_sheet_job(work_id, jobs, reference_counts):
    """Resolve the focused record only; never return an ambiguous sheet row."""
    with _snapshot() as (db, tables):
        _eligible(db, tables, work_id)
        # A second native job claiming the same reference or worksheet row
        # is ambiguous even when the worksheet itself has a unique reference.
        approved = _approved(db, tables, limit=601)
    if len(approved) > 600:
        return {"state": "unverified", "sheet_job": None}
    links = [link for link in approved if link["work_id"] == work_id]
    if not links:
        return {"state": "unlinked", "sheet_job": None}
    if len(links) != 1 or not _unique_link(links[0], _link_counts(approved)):
        return {"state": "unverified", "sheet_job": None}
    state, row = _compare(links[0], _index(jobs), reference_counts)
    return {"state": state, "sheet_job": dict(row) if row is not None else None}


def _replay_saved_timer(db, row, work_id):
    """Replay bounded original events; aggregate counters alone are insufficient."""
    events = db.execute("""SELECT work_id,action,expected_revision,occurred_at
        FROM hq_timer_events WHERE session_id=?
        ORDER BY expected_revision,operation_id LIMIT 201""",
        (row["session_id"],)).fetchall()
    if not 2 <= len(events) <= 200 or row["timer_revision"] != len(events):
        return None
    state = "new"
    active = breaks = 0
    started = previous = None
    for i, event in enumerate(events):
        action, stamp = event["action"], event["occurred_at"]
        if (event["work_id"] != work_id or type(event["expected_revision"]) is not int
                or event["expected_revision"] != i - 1 or type(stamp) is not int or stamp <= 0
                or (previous is not None and stamp < previous)):
            return None
        if state == "new":
            if action != "start":
                return None
            started = stamp
            state = "running"
        elif state in ("running", "paused"):
            if state == "running":
                active += stamp - previous
            else:
                breaks += stamp - previous
            if action == "pause" and state == "running":
                state = "paused"
            elif action == "resume" and state == "paused":
                state = "running"
            elif action == "finish":
                state = "finished"
            elif action not in ("allowance", "clear_allowance"):
                return None
        else:
            # No event after finish: corrected or discarded sessions require review.
            return None
        previous = stamp
    if (state != "finished" or started >= previous or row["changed_at"] != previous
            or active != row["active_seconds"] or breaks != row["break_seconds"]
            or active // 60 != row["minutes"]):
        return None
    return started, previous


def _direct_saved_timer_evidence(db, tables, work_id):
    """Conservative readiness check, not a comparable or final labour total.

    Only intact, directly linked saved sessions qualify here. Manual entries
    and corrected replacements need separate provenance review; a voided
    entry is never counted. No time interval or amount is exposed to quoting.
    """
    if not {"hq_work_time_entries", "hq_timer_sessions", "hq_timer_events"}.issubset(tables):
        return False
    # Only terminal saved/discarded sessions may exist for a completed
    # candidate. Unknown states must not silently disappear from the join.
    if db.execute("""SELECT 1 FROM hq_timer_sessions WHERE work_id=?
        AND (state IS NULL OR state NOT IN ('saved','discarded')) LIMIT 1""",
        (work_id,)).fetchone():
        return False
    # A job's original event stream must refer to a session belonging to
    # that exact job. Otherwise a lost or cross-job session can hide an
    # entire interval from the saved-entry replay.
    if db.execute("""SELECT 1 FROM hq_timer_events v
        WHERE v.work_id=? AND NOT EXISTS (
            SELECT 1 FROM hq_timer_sessions t
            WHERE t.id=v.session_id AND t.work_id=v.work_id
        ) LIMIT 1""", (work_id,)).fetchone():
        return False
    # Check the reverse link as well: an orphaned saved session (or another
    # session claiming the same entry) must not disappear from the forward
    # ledger join. A correctly linked voided entry remains original evidence,
    # but is excluded from the active total below.
    if db.execute("""SELECT 1 FROM hq_timer_sessions t
        WHERE t.work_id=? AND t.state='saved' AND NOT EXISTS (
            SELECT 1 FROM hq_work_time_entries e
            WHERE e.work_id=t.work_id AND e.entry_id=t.entry_id
              AND e.operation_id=t.id) LIMIT 1""", (work_id,)).fetchone():
        return False
    rows = db.execute("""SELECT e.entry_id,e.minutes,t.id AS session_id,
        t.active_seconds,t.break_seconds,t.revision AS timer_revision,t.changed_at
        FROM hq_work_time_entries e LEFT JOIN hq_timer_sessions t
          ON t.id=e.operation_id AND t.entry_id=e.entry_id
          AND t.work_id=e.work_id AND t.state='saved'
        WHERE e.work_id=? AND e.voided_at IS NULL
        LIMIT 101""", (work_id,)).fetchall()
    if not rows or len(rows) > 100:
        return False
    intervals = []
    for row in rows:
        if (not row["session_id"] or any(type(row[k]) is not int for k in
                ("minutes", "active_seconds", "break_seconds", "timer_revision", "changed_at"))
                or row["minutes"] <= 0 or row["active_seconds"] < 0 or row["break_seconds"] < 0):
            return False
        interval = _replay_saved_timer(db, row, work_id)
        if interval is None:
            return False
        intervals.append(interval)
    intervals.sort()
    return all(left[1] <= right[0] for left, right in zip(intervals, intervals[1:]))

def bodywork_link_review(jobs, reference_counts, service, *, include_timer_evidence=False):
    """Bounded evidence discovery, not permission to combine native hours.

    A verified worksheet identity and matching saved cost-library label do
    not establish that the repair scope or original estimate is comparable.
    Require the same active library item identity and label; a renamed or
    archived source item is not evidence of the current service. Return
    aggregate candidate counts only, never customer details or times.
    """
    if not isinstance(reference_counts, dict) or len(jobs) > 600:
        return None
    with _snapshot() as (db, tables):
        if not (_HISTORY_TABLES | {"hq_work_cost_estimates", "hq_cost_library_items"}).issubset(tables):
            return (dict(candidates=0, direct_saved_timer_candidates=0)
                    if include_timer_evidence else 0)
        links = _approved(db, tables, limit=201)
        if len(links) > 200:
            return None
        counts = _link_counts(links)
        index = _index(jobs)
        candidates = direct_saved_timer_candidates = 0
        for link in links:
            if not _unique_link(link, counts):
                continue
            state, row = _compare(link, index, reference_counts)
            if state != "verified" or row.get("services") != [service]:
                continue
            evidence = db.execute("""SELECT 1 FROM hq_work_records w
                JOIN hq_work_cost_estimates e ON e.work_id=w.id
                JOIN hq_cost_library_items l ON l.id=e.source_item_id
                WHERE w.id=? AND w.kind='job' AND w.status='completed'
                AND e.service_snapshot=? AND e.is_archived=0
                AND l.service_name=e.service_snapshot AND l.is_archived=0
                AND e.source_item_revision BETWEEN 0 AND l.revision""",
                (link["work_id"], service)).fetchone()
            if evidence:
                candidates += 1
                if include_timer_evidence and _direct_saved_timer_evidence(db, tables, link["work_id"]):
                    direct_saved_timer_candidates += 1
        if include_timer_evidence:
            return dict(candidates=candidates, direct_saved_timer_candidates=direct_saved_timer_candidates)
        return candidates
