"""Read-only owner cash visibility. Statement movements and manual classifications never merge."""
from datetime import datetime,date,timedelta
from zoneinfo import ZoneInfo
import calendar
from flask import abort,current_app,render_template,request
from customer_request_store import connect
from hq_auth import required
from hq_native_finance import finance,schema,snapshot
from hq_finance_splits import tables,classification_report,validate_lines,categories,latest
from hq_native_finance import ACTIVE_TRANSACTION_SQL
from hq_statement_evidence import schema as statement_schema,_statement_review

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

@finance.route('/hq/finance/visual',methods=['GET','POST'])
@required
def money_visual():
    if request.method=='POST':
        request.max_content_length=2048
        import secrets
        from flask import session
        if not session.get('csrf') or not secrets.compare_digest(request.form.get('csrf',''),session['csrf']):abort(403)
    from hq_finance_live_source import get_source,summarise
    source=get_source(force=request.method=='POST')
    today=datetime.now(ZoneInfo('Europe/London')).date();mode=request.args.get('period','month')
    try:
        start,end=period(mode,today,request.args.get('start'),request.args.get('end'));data=report(start,end);native=snapshot()
    except (ValueError,KeyError):abort(400,'Financial source or period needs review.')
    upcoming=[b for b in native['bills'] if b['status']=='planned' and not b['archived'] and b['due']<=(today+timedelta(days=7)).isoformat()]
    response=current_app.make_response(render_template('finance_visual.html',upcoming=upcoming,source=source,live=summarise(source,start,end),data=data,native=native,start=start,end=end,mode=mode,today=today.isoformat()))
    response.headers['Cache-Control']='private, no-store';response.headers['Referrer-Policy']='no-referrer'
    return response
