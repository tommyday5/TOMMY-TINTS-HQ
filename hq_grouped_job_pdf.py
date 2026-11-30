"""Owner-reviewed, same-customer grouped job PDF; no ledger or external writes."""
import hashlib
import io
import json
import re
import secrets
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo
from xml.sax.saxutils import escape
from flask import abort, current_app, render_template, request, send_file, session
from itsdangerous import URLSafeTimedSerializer, BadSignature
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, KeepTogether
from customer_request_store import connect
from hq_auth import required
from hq_core_records import _schema, search_work_records
from hq_native_work import native_work
from hq_customer_documents import _tables as document_tables
from hq_work_time import _tables as time_tables
from hq_work_materials import _tables as material_tables
from hq_work_expenses import _tables as expense_tables
from hq_work_cost_overview import cost_overview_in_snapshot
from hq_work_progress import WORK_STAGES

ID = re.compile(r'[0-9a-f]{32}\Z')
PICKER_PAGE_SIZE = 20


def money(value):
    return '£{:,.2f}'.format(value / 100) if value is not None else 'Not recorded'


def grouped_snapshot(ids, disclose_materials=False, customer_id=None):
    if not 1 <= len(ids) <= 20 or len(set(ids)) != len(ids) or any(not ID.fullmatch(i) for i in ids):
        raise ValueError('Select between 1 and 20 different HQ jobs.')
    result = []
    with connect() as db:
        _schema(db)
        document_tables(db)
        time_tables(db)
        material_tables(db)
        expense_tables(db)
        db.execute('BEGIN')
        customer = customer_id
        for ident in ids:
            row = db.execute('''SELECT w.customer_id,w.kind,w.status,
                COALESCE(a.is_archived,0) archived,COALESCE(d.public_description,'') description
                FROM hq_work_records w LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
                LEFT JOIN hq_work_customer_documents d ON d.work_id=w.id WHERE w.id=?''', (ident,)).fetchone()
            if row is None or row['kind'] != 'job' or row['archived'] or row['status'] == 'cancelled':
                raise ValueError('A selected job is missing, archived, cancelled or not a job.')
            if customer is not None and customer != row['customer_id']:
                raise ValueError('Choose jobs for one customer only. Different customer records cannot share a PDF.')
            customer = row['customer_id']
            c = cost_overview_in_snapshot(db, ident)
            plan = c['workshop_plan_comparison'] or {}
            rate = plan.get('planned_sale_rate_pence')
            stages = [dict(label=WORK_STAGES.get(r['stage'],'Recorded work'), minutes=r['minutes'])
                      for r in db.execute('''SELECT stage,SUM(minutes) minutes FROM hq_work_time_entries
                      WHERE work_id=? AND voided_at IS NULL GROUP BY stage ORDER BY stage''',(ident,))]
            ref = 'HQ-' + ident.upper()  # Full native identifier, never an invented J reference.
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='hq_historical_created_work'").fetchone():
                historical = db.execute('SELECT job_ref FROM hq_historical_created_work WHERE work_id=? AND reversed_at IS NULL',(ident,)).fetchone()
                if historical:
                    ref = historical['job_ref']
            item = dict(id=ident, revision=c['revision'], reference=ref, customer=c['customer_name'],
                vehicle=' '.join(filter(None, (c['make'], c['model'], c['registration']))), service=c['service'],
                description=row['description'], status=c['status'].replace('_',' '),
                minutes=c['labour_minutes'], has_time=bool(c['labour_entry_count']), stages=stages,
                rate=rate, labour=(c['labour_minutes'] * rate + 30)//60 if rate is not None and c['labour_entry_count'] else None,
                price=c['price_pence'])
            if disclose_materials:
                item.update(estimated_materials=plan.get('planned_material_pence'),
                    actual_materials=c['material_recorded_total_pence'],
                    material_entries=c['material_entry_count'], missing_materials=c['material_unknown_count'])
            result.append(item)
    return result


def stamp(rows):
    return hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='hq-grouped-job-pdf-v1')


def pdf_bytes(rows, materials, date):
    out=io.BytesIO()
    black=colors.HexColor('#17191e');red=colors.HexColor('#c51b32');gold=colors.HexColor('#d6aa28')
    body=ParagraphStyle('Body',fontName='Helvetica',fontSize=10,leading=15,textColor=black)
    head=ParagraphStyle('Head',parent=body,fontName='Helvetica-Bold',fontSize=14,leading=19,textColor=red)
    small=ParagraphStyle('Small',parent=body,fontSize=8,leading=12,textColor=colors.HexColor('#5b5c62'))
    para=lambda text,style=body:Paragraph(escape(str(text)).replace('\n','<br/>'),style)
    story=[]
    story.extend([para('TOMMY TINTS  |  WORK BREAKDOWN',head),para(rows[0]['customer']),para(date,small),Spacer(1,6*mm)])
    logo=Image(str(current_app.root_path)+'/static/company-logo-approved.webp')
    logo._restrictSize(60*mm,38*mm)
    logo.hAlign='LEFT'
    story.insert(0,logo)
    for n,r in enumerate(rows,1):
        block_start=len(story)
        info=[para(f"{n:02d}  {r['vehicle'] or r['service']}",head),para(r['service']),para(r['reference'],small)]
        if r['description']:info.append(para(r['description']))
        story.extend(info);story.append(Spacer(1,3*mm))
        details=[['Saved working time',f"{r['minutes']//60}h {r['minutes']%60}m" if r['has_time'] else 'Not recorded'],
                 ['Customer hourly rate',money(r['rate'])+'/hour' if r['rate'] is not None else 'Not recorded'],
                 ['Labour value at customer rate',money(r['labour'])]]
        if materials:
            details.extend([['Estimated materials (planning figure)',money(r['estimated_materials'])],
                ['Recorded actual materials',money(r['actual_materials']) if not r['missing_materials'] else 'Incomplete — some costs unknown']])
        details.append(['Recorded job price — agreement separate',money(r['price'])])
        table=Table([[para(k),para(v)] for k,v in details],colWidths=[103*mm,67*mm],hAlign='LEFT')
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#f3f3f5')),('LINEBEFORE',(0,0),(0,-1),3,red),('LINEBELOW',(0,-1),(-1,-1),1,gold),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8)]))
        story.extend([table,Spacer(1,3*mm)])
        for stage in r['stages']:story.append(para(f"{stage['label']}: {stage['minutes']//60}h {stage['minutes']%60}m",small))
        story.extend([para('Saved labour only. Breaks, reversed entries and unsaved timer sessions are excluded. Labour value and material figures explain recorded work; they do not replace the recorded job price. Missing information remains unknown.',small),Spacer(1,7*mm)])
        story[block_start:]=[KeepTogether(story[block_start:])]
    total=sum(r['price'] for r in rows) if all(r['price'] is not None for r in rows) else None
    story.extend([para('Combined recorded job prices: '+money(total),head),para('This breakdown is not an invoice, payment request, receipt or proof of customer agreement. It does not establish that all costs or working time have been recorded.',small)])
    def frame(canvas,doc):
        canvas.saveState();canvas.setFillColor(black);canvas.rect(0,285*mm,210*mm,12*mm,fill=1,stroke=0)
        canvas.setFillColor(red);canvas.rect(0,284*mm,210*mm,1*mm,fill=1,stroke=0)
        canvas.setFillColor(colors.white);canvas.setFont('Helvetica-Bold',9);canvas.drawString(20*mm,289*mm,'TOMMY TINTS  /  VEHICLE CUSTOMISATION')
        canvas.setFillColor(gold);canvas.rect(20*mm,15*mm,170*mm,.5*mm,fill=1,stroke=0)
        canvas.setFillColor(black);canvas.setFont('Helvetica',8);canvas.drawString(20*mm,11*mm,'CUSTOMER WORK BREAKDOWN');canvas.drawRightString(190*mm,11*mm,f'Page {doc.page}');canvas.restoreState()
    SimpleDocTemplate(out,leftMargin=20*mm,rightMargin=20*mm,topMargin=22*mm,bottomMargin=23*mm,pagesize=(210*mm,297*mm),title='Tommy Tints - Customer Work Breakdown',author='Tommy Tints Ltd').build(story,onFirstPage=frame,onLaterPages=frame)
    out.seek(0);return out


@native_work.route('/hq/jobs/breakdown', methods=['GET', 'POST'])
@required
def grouped_job_breakdown():
    customer_id = request.args.get('customer_id')
    if customer_id is not None and not ID.fullmatch(customer_id):
        abort(400)
    query = request.args.get('q', '')
    offset_value = request.args.get('offset', '0')
    selected = []
    rows = token = error = None
    materials = False
    if request.method == 'POST':
        if request.content_length is None or request.content_length > 16384:
            abort(413)
        if not secrets.compare_digest(request.form.get('csrf', ''), session.get('csrf', 'not-set')):
            abort(403)
        action = request.form.get('action', 'preview')
        if action not in ('pdf', 'preview', 'search', 'next', 'previous', 'clear'):
            abort(400)
        query = request.form.get('q', query)
        offset_value = request.form.get('offset', offset_value)
        selected = request.form.getlist('jobs')
        materials = request.form.get('materials') == 'yes'
        actor = hashlib.sha256(session['hq_sid'].encode()).hexdigest()
        try:
            if action == 'pdf':
                payload = signer().loads(request.form.get('preview', ''), max_age=900)
                if payload['actor'] != actor or payload.get('customer_id') != customer_id:
                    abort(403)
                materials = payload['materials']
                selected = payload['ids']
                rows = grouped_snapshot(selected, materials, customer_id)
                if stamp(rows) != payload['stamp']:
                    abort(409, 'Jobs changed since preview. Preview again before downloading.')
                response = send_file(pdf_bytes(rows, materials, payload['date']),
                                     mimetype='application/pdf', as_attachment=True,
                                     download_name='Tommy-Tints-Work-Breakdown.pdf')
                response.headers['Cache-Control'] = 'private, no-store'
                response.headers['Referrer-Policy'] = 'no-referrer'
                return response
            if action == 'clear':
                selected = []
            if any(not ID.fullmatch(i) for i in selected) or len(set(selected)) != len(selected):
                abort(400)
            if len(selected) > 20:
                raise ValueError('Choose up to 20 jobs. Untick a job before continuing.')
            if action == 'preview':
                rows = grouped_snapshot(selected, materials, customer_id)
                date = datetime.now(ZoneInfo('Europe/London')).strftime('%d %B %Y, %H:%M UK')
                token = signer().dumps(dict(ids=selected, materials=materials, stamp=stamp(rows),
                                            actor=actor, date=date, customer_id=customer_id))
            elif action == 'search':
                query = request.form.get('find', query)
                offset_value = '0'
            elif action in ('next', 'previous'):
                if not re.fullmatch(r'[0-9]{1,6}', offset_value):
                    abort(400)
                direction = 1 if action == 'next' else -1
                offset_value = str(max(0, int(offset_value) + direction * PICKER_PAGE_SIZE))
        except (ValueError, KeyError, BadSignature) as exc:
            error = ('Preview expired or invalid. Select and preview jobs again.'
                     if isinstance(exc, BadSignature) else str(exc))
    if not re.fullmatch(r'[0-9]{1,6}', offset_value):
        abort(400)
    customer_name = None
    try:
        page = search_work_records(query=query, kind='job', customer_id=customer_id,
                                   exclude_cancelled=True, match_all_terms=True,
                                   limit=PICKER_PAGE_SIZE, offset=int(offset_value))
        if customer_id:
            with connect() as db:
                row = db.execute('SELECT name FROM hq_customers WHERE id=?', (customer_id,)).fetchone()
                if row is None:
                    abort(404)
                customer_name = row['name']
    except (ValueError, TypeError):
        abort(400)
    except sqlite3.Error:
        abort(503)
    visible = {job['id'] for job in page['records']}
    response = current_app.make_response(render_template(
        'hq_grouped_job_pdf.html', page=page, rows=rows, token=token, materials=materials,
        error=error, csrf=session['csrf'], query=query, money=money, customer_id=customer_id,
        customer_name=customer_name, selected=selected,
        off_page=[i for i in selected if i not in visible]))
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response
