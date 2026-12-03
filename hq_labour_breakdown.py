"""Private customer-safe labour valuation; never an invoice or internal-cost PDF."""
from decimal import Decimal, ROUND_HALF_UP
from flask import abort, request, session, redirect
import secrets
import uuid
from customer_request_store import connect
from hq_core_records import _audit_work
from hq_cost_library import _number, _id
from hq_native_work import _tables
from hq_single_job_document import job_document
from hq_native_work import native_work
from hq_auth import required
from hq_work_cost_overview import cost_overview_snapshot
from hq_work_time import time_ledger_snapshot


def valuation(work_id):
    work = time_ledger_snapshot(work_id)
    costs = cost_overview_snapshot(work_id)
    if work['revision'] != costs['revision']:
        raise ValueError('Job changed; reload before reviewing')
    resolved = costs['customer_cost_explanation']
    rate = resolved['sale_rate_pence']
    work['sale_rate_source'] = resolved.get('sale_rate_source')
    minutes = work['minutes_total']
    value = int((Decimal(minutes) * rate / 60).quantize(Decimal('1'), rounding=ROUND_HALF_UP)) if rate is not None and work['entry_count'] else None
    return work, rate, value


@native_work.route('/hq/work/<work_id>/labour-breakdown', methods=['GET','POST'])
@required
def labour_breakdown(work_id):
    if request.method=='POST':
        if request.content_length is None or request.content_length>2048:abort(413)
        if not secrets.compare_digest(request.form.get('csrf',''),session.get('csrf','not-set')):abort(403)
        try:
            rate=_number(request.form.get('rate',''),'customer hourly charge',2,'10000')
            operation=_id(request.form.get('operation',''))
            revision=int(request.form.get('revision','-1'))
            with connect() as db:
                _tables(db)
                db.execute('CREATE TABLE IF NOT EXISTS hq_labour_rate_operations (id TEXT PRIMARY KEY, work_id TEXT NOT NULL, rate INTEGER NOT NULL, actor TEXT NOT NULL)')
                db.execute('BEGIN IMMEDIATE')
                prior=db.execute('SELECT * FROM hq_labour_rate_operations WHERE id=?',(operation,)).fetchone()
                if prior:
                    if prior['work_id']!=work_id or prior['rate']!=rate or prior['actor']!=session.get('google_sub'):abort(409)
                else:
                    row=db.execute("SELECT w.revision,w.status,COALESCE(a.is_archived,0) archived FROM hq_work_records w LEFT JOIN hq_work_archive_state a ON a.work_id=w.id WHERE w.id=?",(work_id,)).fetchone()
                    if not row:abort(404)
                    if row['revision']!=revision or row['archived'] or row['status'] not in ('draft','ready_for_review','approved','in_progress'):abort(409)
                    old=db.execute('SELECT planned_sale_rate_pence FROM hq_native_workshop_plans WHERE work_id=?',(work_id,)).fetchone()
                    db.execute('INSERT INTO hq_native_workshop_plans(work_id,planned_sale_rate_pence) VALUES(?,?) ON CONFLICT(work_id) DO UPDATE SET planned_sale_rate_pence=excluded.planned_sale_rate_pence',(work_id,rate))
                    db.execute('UPDATE hq_work_records SET revision=revision+1 WHERE id=?',(work_id,))
                    _audit_work(db,work_id,revision+1,'customer_labour_rate',{'rate':old[0] if old else None},{'rate':rate})
                    db.execute('INSERT INTO hq_labour_rate_operations VALUES(?,?,?,?)',(operation,work_id,rate,session.get('google_sub')))
            return redirect(request.path,303)
        except (ValueError,TypeError):abort(400)
    try:
        work, rate, value = valuation(work_id)
    except LookupError:
        abort(404)
    except ValueError:
        abort(409)
    minutes = work['minutes_total']
    hours, remainder = divmod(minutes, 60)
    time_text = (f"{hours} {'hour' if hours == 1 else 'hours'} "
                 f"{remainder} {'minute' if remainder == 1 else 'minutes'}"
                 if work['entry_count'] else 'Not recorded')
    vehicle = ' '.join(str(work[key]) for key in ('make', 'model', 'registration') if work.get(key))
    return job_document(
        'Labour breakdown', work_id,
        [('Customer', work['customer_name']), ('Vehicle', vehicle or 'Not recorded')],
        [('Saved actual working time', time_text),
         ('Standard trade rate (reference)' if work['sale_rate_source'] == 'trade_default'
          else 'Customer hourly charge', f'£{rate / 100:,.2f}/hour' if rate is not None else 'Not configured on this job'),
         ('Labour value at recorded customer rate', f'£{value / 100:,.2f}' if value is not None
          else 'Unknown until actual time and customer rate are recorded')],
        ['This valuation uses saved active labour. Reversed entries and unsaved timer time are excluded.',
         'Materials, other charges and discounts are separate. The agreed job price stays the same. '
         'This document is a labour valuation only. It is not a quotation, invoice, request for payment '
         'or evidence of customer acceptance.'],
        native=True, rate_form={'csrf': session['csrf'], 'revision': work['revision'], 'operation': uuid.uuid4().hex,
                   'rate': f'{rate / 100:.2f}' if rate is not None else '',
                   'is_job': work['kind'] == 'job' and not work['is_archived'] and work['status'] != 'cancelled',
                   'trade_default': work['sale_rate_source'] == 'trade_default'},
    )
