"""Private customer-safe labour valuation; never an invoice or internal-cost PDF."""
from io import BytesIO
from decimal import Decimal, ROUND_HALF_UP
from xml.sax.saxutils import escape
from flask import abort, request, render_template_string, send_file, session, redirect
import secrets
from customer_request_store import connect
from hq_core_records import _audit_work
from hq_cost_library import _number, _id
from hq_native_work import _tables
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from hq_native_work import native_work
from hq_auth import required
from hq_work_cost_overview import cost_overview_snapshot
from hq_work_time import time_ledger_snapshot


def valuation(work_id):
    work = time_ledger_snapshot(work_id)
    costs = cost_overview_snapshot(work_id)
    if work['revision'] != costs['revision']:
        raise ValueError('Job changed; reload before reviewing')
    plan = costs.get('workshop_plan_comparison') or {}
    rate = plan.get('planned_sale_rate_pence')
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
    lines = ['Tommy Tints — recorded labour breakdown',
        'Customer: '+work['customer_name'],
        'Vehicle: '+' '.join(str(work.get(k) or '') for k in ('make','model','registration')),
        'HQ job reference: '+work_id,
        'Saved actual working time: '+('%d hours %d minutes' % divmod(work['minutes_total'],60) if work['entry_count'] else 'Not recorded'),
        'Customer hourly charge: '+('£%.2f/hour'%(rate/100) if rate is not None else 'Not configured on this job'),
        'Labour value at recorded customer rate: '+('£%.2f'%(value/100) if value is not None else 'Unknown until actual time and customer rate are recorded'),
        'Calculated from saved active labour only; excludes unsaved timer time and reversed entries.',
        'Labour valuation only. Materials, other charges and discounts are separate. This is not an agreed quotation, invoice, payment demand or evidence of customer acceptance. Existing job price is unchanged.']
    if request.args.get('format') == 'pdf':
        buffer=BytesIO();styles=getSampleStyleSheet()
        SimpleDocTemplate(buffer).build([item for line in lines for item in (Paragraph(escape(line),styles['Normal']),Spacer(1,12))])
        buffer.seek(0)
        response=send_file(buffer,mimetype='application/pdf',as_attachment=True,download_name='Tommy-Tints-labour-'+work_id[:10]+'.pdf')
    else:
        import uuid
        response=render_template_string('''<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Customer labour breakdown</title><body style="font:18px system-ui;max-width:720px;margin:auto;padding:20px;background:#101014;color:white"><h1>Customer labour breakdown</h1>{% for line in lines %}<p>{{ line }}</p>{% endfor %}<form method="post"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="revision" value="{{ revision }}"><input type="hidden" name="operation" value="{{ operation }}"><label>Customer charge (£/hour)<input name="rate" type="number" min="0" max="10000" step=".01" required value="{{ rate }}"></label><p>Enter the appropriate agreed or proposed Trade/Retail customer rate. This changes the labour valuation only, never the job selling price or internal cost.</p><button>Save customer rate and recalculate</button></form><p><a style="color:#ffd632" href="?format=pdf">Download customer PDF</a></p><p><a style="color:#ffd632" href="/hq/work/{{ wid }}/time">Back to timer</a> · <a style="color:#ffd632" href="/hq/work/{{ wid }}/review">Review rate and price</a></p></body></html>''',lines=lines,wid=work_id,csrf=session['csrf'],revision=work['revision'],operation=uuid.uuid4().hex,rate=('%.2f'%(rate/100) if rate is not None else ''))
    from flask import make_response
    response=make_response(response);response.headers['Cache-Control']='private, no-store'
    return response
