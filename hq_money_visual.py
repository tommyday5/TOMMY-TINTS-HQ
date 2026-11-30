"""Read-only owner cash visibility. Statement movements and manual classifications never merge."""
from datetime import datetime,date,timedelta
from contextlib import closing
import sqlite3
from zoneinfo import ZoneInfo
import calendar
import secrets
from flask import abort,current_app,render_template,request,session
from customer_request_store import connect
from hq_auth import required
from hq_native_finance import finance,schema,snapshot
from hq_finance_splits import tables,classification_report,validate_lines,categories,latest
from hq_native_finance import ACTIVE_TRANSACTION_SQL
from hq_statement_evidence import schema as statement_schema,_statement_review
from hq_spending_reader import build_spending_report
from hq_expense_calibration import expense_report
import hq_spending_ai
import hq_openai

def period(mode,today,start=None,end=None):
    end=date.fromisoformat(end) if mode=='custom' and end else today
    if mode=='month':start=today.replace(day=1)
    elif mode in ('30','90','180'):start=end-timedelta(days=int(mode)-1)
    elif mode=='custom' and start:start=date.fromisoformat(start)
    else:raise ValueError('Choose a supported date range.')
    if end<start or end>today or (end-start).days>3660:raise ValueError('Invalid or future period.')
    return start.isoformat(),end.isoformat()


def report(start,end):
    import json
    with connect() as db:
        schema(db);tables(db);statement_schema(db);db.commit();db.execute('BEGIN')
        rows=db.execute('SELECT t.* FROM finance_transactions t WHERE '+ACTIVE_TRANSACTION_SQL+' AND day BETWEEN ? AND ? ORDER BY day,id LIMIT 10001',(start,end)).fetchall()
        if len(rows)>10000:raise ValueError('Narrow the date range to at most 10,000 entries.')
        spending={};reviewed_income=drawings=funding=transfers=pending=0;months={}
        for r in rows:
            month=months.setdefault(r['day'][:7],dict(incoming=0,outgoing=0))
            month['incoming']+=max(0,r['amount']);month['outgoing']+=max(0,-r['amount'])
            split=latest(db,r['id']);payload=json.loads(split['payload']) if split else None
            if payload and payload['action']=='save':
                if split['revision']!=r['revision']:raise ValueError('Split revision needs review.')
                lines=validate_lines(payload['lines'],r['amount'])
            else:lines=[dict(category=r['category'],pence=r['amount'])]
            if not r['reviewed'] or any(l['category']=='unclassified' for l in lines):pending+=1;continue
            for l in lines:
                c,a=l['category'],l['pence']
                if c=='customer_income' and a>0:reviewed_income+=a
                if c=='director_drawings' and a<0:drawings-=a
                if c=='director_funding' and a>0:funding+=a
                if c=='internal_transfer':transfers+=abs(a)
                if a<0:spending[c]=spending.get(c,0)-a
        # Validate saved statement evidence and deduplicate overlapping exports by account/transaction identity.
        events={};balances=[];coverage=[]
        batches=db.execute('''SELECT s.id FROM finance_statement_evidence s LEFT JOIN finance_statement_withdrawals w ON w.batch_id=s.id
            WHERE w.batch_id IS NULL AND s.start_day<=? AND s.end_day>=? ORDER BY s.end_day DESC,s.created_at DESC LIMIT 101''',(end,start)).fetchall()
        if len(batches)>100:raise ValueError('Narrow the period; too many statement batches.')
        for b in batches:
            review=_statement_review(db,b['id']);st=review['statement'];coverage.append((st['account_ref'],st['start_day'],st['end_day']))
            if not any(x['account']==st['account_ref'] for x in balances):balances.append(dict(account=st['account_ref'],date=st['end_day'],balance=st['closing']))
            for e in review['events']:
                day=datetime.fromisoformat(e['occurred_at'].replace('Z','+00:00')).astimezone(ZoneInfo('Europe/London')).date().isoformat()
                if not start<=day<=end:continue
                key=e['evidence_id'];value=(e['amount_pence'],day)
                if key in events and events[key]!=value:raise ValueError('Overlapping statements disagree. Review statement evidence.')
                events[key]=value
        bank_in=sum(max(a,0) for a,d in events.values());bank_out=sum(max(-a,0) for a,d in events.values())
    return dict(count=len(rows),months=sorted(months.items()),spending=sorted(spending.items(),key=lambda x:-x[1]),income=reviewed_income,drawings=drawings,funding=funding,transfers=transfers,pending=pending,
        bank_in=bank_in,bank_out=bank_out,bank_count=len(events),balances=balances,coverage=coverage)

def _finance_period():
    today = datetime.now(ZoneInfo('Europe/London')).date()
    mode = request.args.get('period', 'month')
    try:
        start, end = period(mode, today, request.args.get('start'), request.args.get('end'))
    except (ValueError, OverflowError):
        abort(400, 'Choose a valid date range.')
    return dict(mode=mode, today=today.isoformat(), start=start, end=end)


def _check_finance_post():
    request.max_content_length = 2048
    token = session.get('csrf')
    if not token or not secrets.compare_digest(request.form.get('csrf', '').encode(), token.encode()):
        abort(403)


def _private_finance_page(template, **context):
    response = current_app.make_response(render_template(template, **context))
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


def _uk_read_time(stamp):
    try:
        read_at = datetime.fromisoformat(stamp)
        if read_at.tzinfo is not None:
            return read_at.astimezone(ZoneInfo("Europe/London")).strftime("%d %b %Y at %H:%M %Z")
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def workbook_cash_plan(source):
    finance = source.get("finance") or {}
    status = source["statuses"]["finance"]
    amounts = {m["key"]: m["pence"] for m in finance.get("metrics", [])
               if type(m.get("pence")) is int and m.get("status", "available") == "available"}
    read_at = _uk_read_time(finance.get("refreshed_at") or status.get("refreshed"))
    return dict(amounts=amounts, read_at=read_at, bank_date=finance.get("bank_data_date"),
                available=status["state"] in ("current", "stale"),
                stale=status["state"] != "current" or finance.get("stale") is not False or read_at is None)


def _spending_context(source, selected, expense_page=1):
    entries = source.get('entries', [])
    expenses = None
    if source['statuses']['monzo']['state'] != 'unavailable':
        try:
            with closing(connect()) as db:
                entries, expenses = expense_report(db, entries, selected['start'], selected['end'], expense_page)
        except sqlite3.Error:
            current_app.logger.warning('Local spending report allocations could not be read.')
    allow_reviews = expenses is not None and source['statuses']['overrides']['state'] == 'current'
    reader = build_spending_report(entries, selected['start'], selected['end'], mode=selected['mode'],
                                   allow_reviews=allow_reviews)
    return reader, expenses


def _spending_payee_page(reader, page):
    page_size = 100
    start = (page - 1) * page_size
    offset = 0
    visible = []
    bills_page = None
    for group in reader['categories']:
        payees = group['payees']
        if group['name'].casefold() == 'bills':
            bills_page = offset // page_size + 1
        stop = offset + len(payees)
        if offset < start + page_size and stop > start:
            rows = payees[max(0, start - offset):start + page_size - offset]
            visible.append(dict(group, payees=rows, total_payees=len(payees)))
        offset = stop
    pages = max(1, (offset + page_size - 1) // page_size)
    if page > pages:
        abort(404)
    return dict(display_reader=dict(reader, categories=visible), payee_page=page, payee_pages=pages,
                bills_page=bills_page)


@finance.route('/hq/finance/visual',methods=['GET','POST'])
@required
def money_visual():
    if request.method=='POST':
        _check_finance_post()
    from hq_finance_live_source import get_source, summarise, source_statuses
    selected = _finance_period()
    start, end = selected['start'], selected['end']
    source=get_source(force=request.method=='POST')
    source=dict(source, statuses=source_statuses(source))
    try:
        data=report(start,end);native=snapshot()
    except (ValueError,KeyError):abort(400,'Financial source or period needs review.')
    upcoming_limit = (date.fromisoformat(selected['today']) + timedelta(days=7)).isoformat()
    upcoming=[b for b in native['bills'] if b['status']=='planned' and not b['archived'] and b['due']<=upcoming_limit]
    reader, expenses = _spending_context(source, selected)
    return _private_finance_page('finance_visual.html', upcoming=upcoming, source=source, cash_plan=workbook_cash_plan(source), uk_read_time=_uk_read_time,
        live=summarise(source,start,end), data=data, native=native,
        reader=reader, expenses=expenses, **selected)


@finance.route('/hq/finance/spending-reader', methods=['GET', 'POST'])
@required
def spending_reader():
    from hq_finance_live_source import get_source, source_statuses

    if request.method == 'POST':
        _check_finance_post()
    try:
        page = int(request.args.get('payee_page', '1'))
        expense_page = int(request.args.get('expense_page', '1'))
        bill_page = int(request.args.get('bill_page', '1'))
    except ValueError:
        abort(400, 'Choose a valid page.')
    if page < 1 or expense_page < 1 or bill_page < 1:
        abort(400, 'Choose a valid page.')
    selected = _finance_period()
    source = get_source()
    source = dict(source, statuses=source_statuses(source))
    reader, expenses = _spending_context(source, selected, expense_page)
    pages = _spending_payee_page(reader, page)
    bill_payees = reader["source_bills"]["payees"]
    bill_pages = max(1, (len(bill_payees) + 49) // 50)
    if bill_page > bill_pages:
        abort(404)
    ready = hq_openai.configured()
    result = None
    notice = None
    if request.method == 'POST':
        if source['statuses']['monzo']['state'] != 'current':
            notice = 'Refresh the connected transactions before requesting an AI review.'
        elif expenses is None:
            notice = 'Expense classifications are unavailable. Reload before requesting a spending review.'
        elif source['statuses']['overrides']['state'] != 'current':
            notice = 'Refresh the workbook category overrides before requesting a spending review.'
        elif not ready:
            notice = 'AI review is unavailable. The payee breakdown and spending checks are available below.'
        else:
            result = hq_spending_ai.review_spending(reader)
            if result['status'] == 'unavailable':
                notice = 'The AI review could not be completed. Your spending checks are available below.'
            elif result['status'] == 'no_evidence':
                notice = 'There are no eligible spending patterns to send for this period.'
    return _private_finance_page('spending_reader.html', source=source, reader=reader, expenses=expenses,
        ai_available=ready, ai_result=result, ai_notice=notice, bill_page=bill_page, bill_pages=bill_pages,
        bill_payees=bill_payees[(bill_page-1)*50:bill_page*50], **pages, **selected)
