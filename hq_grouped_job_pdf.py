"""Owner-reviewed, same-customer grouped job PDF; no ledger or external writes."""
import base64
import hashlib
import json
import re
import secrets
import sqlite3
from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo
from flask import abort, current_app, redirect, render_template, request, send_file, session, url_for
from cryptography.fernet import Fernet, InvalidToken
from itsdangerous import URLSafeTimedSerializer, BadSignature
from reportlab.lib.units import mm
from reportlab.platypus import Image as PDFImage, KeepTogether, PageBreak, Spacer, Table, TableStyle
from hq_pdf_brand import amounts, build_pdf, metadata, p
from customer_request_store import connect
from hq_auth import required
from hq_core_records import _schema, search_work_records, customer_job_reference
from hq_native_work import native_work
from hq_customer_documents import _tables as document_tables
from hq_work_time import _tables as time_tables
from hq_work_materials import _tables as material_tables
from hq_work_expenses import _tables as expense_tables
from hq_work_cost_overview import cost_overview_in_snapshot
from hq_work_progress import WORK_STAGES
from hq_job_agreements import tables as agreement_tables, payment_review
from hq_job_photos import list_job_photos, read_job_photos, save_job_photos
from hq_job_pdf_evidence import MAX_EVIDENCE_REQUEST, prepare_photos, read_preview, remove_preview, save_preview

ID = re.compile(r'[0-9a-f]{32}\Z')
PICKER_PAGE_SIZE = 20


def money(value):
    return '£{:,.2f}'.format(value / 100) if value is not None else 'Not recorded'


def grouped_snapshot(ids, disclose_materials=False, customer_id=None, disclose_usage=False):
    if not 1 <= len(ids) <= 20 or len(set(ids)) != len(ids) or any(not ID.fullmatch(i) for i in ids):
        raise ValueError('Select between 1 and 20 different HQ jobs.')
    result = []
    with connect() as db:
        _schema(db)
        document_tables(db)
        time_tables(db)
        material_tables(db)
        expense_tables(db)
        agreement_tables(db)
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
            rate = c['customer_cost_explanation']['sale_rate_pence']
            rate_source = c['customer_cost_explanation'].get('sale_rate_source')
            stages = [dict(label=WORK_STAGES.get(r['stage'],'Recorded work'), minutes=r['minutes'])
                      for r in db.execute('''SELECT stage,SUM(minutes) minutes FROM hq_work_time_entries
                      WHERE work_id=? AND voided_at IS NULL GROUP BY stage ORDER BY stage''',(ident,))]
            ref = customer_job_reference(db, ident)
            item = dict(id=ident, revision=c['revision'], reference=ref, customer=c['customer_name'],
                vehicle=' '.join(filter(None, (c['make'], c['model'], c['registration']))), service=c['service'],
                description=row['description'], status=c['status'].replace('_',' '),
                minutes=c['labour_minutes'], has_time=bool(c['labour_entry_count']), stages=stages,
                rate=rate, rate_source=rate_source, labour=(c['labour_minutes'] * rate + 30)//60 if rate is not None and c['labour_entry_count'] else None,
                price=c['price_pence'])
            summaries = db.execute("""SELECT p.original_pence,p.extra_pence,p.extra_scope
                FROM hq_job_agreements a JOIN hq_job_agreement_pricing p ON p.agreement_id=a.id
                WHERE a.work_id=? AND a.archived=0 AND a.status='owner_reported_signoff'
                AND a.evidence_ref<>'' AND a.reported_date<>'' LIMIT 2""", (ident,)).fetchall()
            if len(summaries) == 1:
                item['payment_summary'] = dict(summaries[0])
            elif len(summaries) > 1:
                item['payment_summary_conflict'] = True
            reviewed_payment = payment_review(db, ident)
            if reviewed_payment and reviewed_payment["received_pence"] is not None:
                item['reviewed_payment'] = dict(received=reviewed_payment["received_pence"],
                    effective_date=reviewed_payment["effective_date"], revision=reviewed_payment["revision"])
            if disclose_materials:
                item.update(estimated_materials=plan.get('planned_material_pence'),
                    actual_materials=c['material_recorded_total_pence'],
                    material_entries=c['material_entry_count'], missing_materials=c['material_unknown_count'],
                    labour_materials_total=c['customer_cost_explanation']['calculated_value_pence'])
            if disclose_usage:
                lines = db.execute("""SELECT material_name, unit, SUM(quantity_milli) quantity_milli
                    FROM hq_work_material_entries WHERE work_id=? AND voided_at IS NULL
                    GROUP BY material_name, unit ORDER BY material_name COLLATE NOCASE, unit
                    LIMIT 101""", (ident,)).fetchall()
                if len(lines) > 100:
                    raise ValueError('This job has more than 100 material lines. Untick material usage to continue.')
                # The explicit usage preview shows only name and quantity. Cost,
                # supplier notes and allocation evidence are not part of it.
                item['material_usage'] = [dict(name=line['material_name'],
                    quantity=_quantity(line['quantity_milli']), unit=line['unit']) for line in lines]
            result.append(item)
    return result


def stamp(rows):
    return hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='hq-grouped-job-pdf-v1')


def _duration(minutes):
    hours, remainder = divmod(minutes, 60)
    return f"{hours}h {remainder:02d}m"


def _quantity(quantity_milli):
    whole, fraction = divmod(quantity_milli, 1000)
    return (f"{whole}.{fraction:03d}".rstrip("0") if fraction else str(whole))


def _agreed_price_rows(row):
    """Return customer-facing charge lines, never a guessed outstanding balance."""
    if row.get("payment_summary_conflict"):
        return [("Agreed job total", "Needs confirmation: more than one signed price record")]
    summary = row.get("payment_summary")
    if summary:
        lines = [("Original agreed price", money(summary["original_pence"]))]
        if summary["extra_pence"]:
            lines.append(("Approved additional work: " + summary["extra_scope"], money(summary["extra_pence"])))
        lines.append(("Revised job total before payments" if summary["extra_pence"] else "Agreed job total before payments", money(summary["original_pence"]+summary["extra_pence"])))
        return lines
    if row["status"] in ("approved", "in progress", "completed") and row["price"] is not None:
        return [("Recorded job total before payments", money(row["price"]))]
    return [("Recorded job price (agreement not confirmed)", money(row["price"]))]


def payment_rows(row):
    lines = _agreed_price_rows(row)
    confirmed = row.get("reviewed_payment")
    total = combined_total([row])
    if confirmed is not None:
        received = confirmed["received"]
        lines.append(("Payments received as at " + confirmed["effective_date"], money(received)))
        if total is None or not row.get("payment_summary"):
            return lines
        if received > total:
            lines.append(("Payment exceeds job total by", money(received-total)))
        lines.append(("Amount due as at " + confirmed["effective_date"], money(max(0, total-received))))
    return lines


def combined_total(rows):
    totals = []
    for row in rows:
        if row.get("payment_summary_conflict"):
            return None
        summary = row.get("payment_summary")
        if summary:
            totals.append(summary["original_pence"] + summary["extra_pence"])
        elif row["status"] in ("approved", "in progress", "completed") and row["price"] is not None:
            totals.append(row["price"])
        else:
            return None
    return sum(totals)


def pdf_bytes(rows, materials, date, evidence=None):
    overview = [("Customer", rows[0]["customer"]), ("Prepared", date)]
    if len(rows) > 1:
        overview.append(("Combined job totals before payments", money(combined_total(rows))))
    story = [metadata(overview), Spacer(1, 6 * mm)]

    for index, row in enumerate(rows, 1):
        reference = f"Job  {row['reference']}"
        if len(rows) > 1:
            reference = f"{index} of {len(rows)}   /   {reference}"
        block = [p(reference, "label"), p(row["vehicle"] or row["service"], "heading")]
        if row["vehicle"]:
            block.append(p(row["service"], "subheading"))
        if row["description"]:
            block.append(p(row["description"]))
        block.append(Spacer(1, 4 * mm))
        block.extend([p("Payment summary", "label"), amounts(payment_rows(row), highlight_last=True), Spacer(1, 4 * mm)])
        values = [
            ("Saved working time", _duration(row["minutes"]) if row["has_time"] else "Not recorded"),
            ("Standard trade rate (reference)" if row.get("rate_source") == "trade_default"
             else "Customer hourly rate", money(row["rate"]) + " / hour" if row["rate"] is not None else "Not recorded"),
            ("Labour value (for reference, not an extra charge)", money(row["labour"])),
        ]
        if materials:
            recorded = "Incomplete - some costs unknown" if row["missing_materials"] else money(row["actual_materials"])
            values.extend([("Estimated materials", money(row["estimated_materials"])),
                           ("Recorded material cost", recorded),
                           ("Labour + materials total", money(row["labour_materials_total"]) if
                            row["labour_materials_total"] is not None else "Not available - missing labour or material cost")])
        block.append(amounts(values))
        if row["stages"]:
            stages = "    /    ".join(f"{stage['label']}  {_duration(stage['minutes'])}" for stage in row["stages"])
            block.extend([Spacer(1, 3 * mm), p("Saved time by stage", "label"), p(stages, "muted")])
        story.append(KeepTogether(block))
        if "material_usage" in row:
            story.extend([Spacer(1, 3 * mm), p("Recorded materials used", "label")])
            story.extend([p(f"{line['name']}  ·  {line['quantity']} {line['unit']}")
                          for line in row["material_usage"]] or [p("No active material usage recorded.", "muted")])
        story.append(Spacer(1, 6 * mm))

    story.append(p("Time covers saved active work. Breaks, reversed entries and unsaved sessions are excluded. "
                   "Labour and materials explain the work; they are not extra charges. Payments are included only where a dated review is shown. "
                   "This breakdown is not an invoice or receipt.", "muted"))
    if evidence:
        caption, photos = evidence
        # One clearly labelled evidence page keeps the job totals untouched and
        # the heading, note and all three photos together when printed.
        story.extend([PageBreak(), p(f"Job  {rows[0]['reference']}", "label"),
                      p("Additional damage noticed", "heading"),
                      p("Photos only. Not part of the agreed work or price.", "muted"),
                      Spacer(1, 3 * mm)])
        if caption:
            story.extend([p(caption), Spacer(1, 4 * mm)])
        limit_w, limit_h = (162, 165) if len(photos) == 1 else (81, 87)
        pictures = []
        for data, width, height in photos:
            scale = min(limit_w * mm / width, limit_h * mm / height)
            pictures.append(PDFImage(BytesIO(data), width=width * scale, height=height * scale, hAlign="LEFT"))
        if len(pictures) == 1:
            story.append(pictures[0])
        else:
            if len(pictures) == 3:
                pictures.append("")
            grid = Table([pictures[:2]] + ([pictures[2:]] if len(pictures) == 4 else []),
                         colWidths=[88 * mm, 88 * mm], hAlign="LEFT")
            grid.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                      ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                      ("BOTTOMPADDING", (0, 0), (-1, -1), 5 * mm)]))
            story.append(grid)
    return build_pdf("Job breakdown", story)


def _preview_cipher(purpose=b"hq-opaque-work-breakdown-v1\0"):
    # URLs can appear in server logs. Encrypt the signed receipt to keep its
    # underlying customer/job identities and disclosure choice out of the URL.
    secret = current_app.secret_key
    if isinstance(secret, str):
        secret = secret.encode()
    key = hashlib.sha256(purpose + secret).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _file_url(token):
    ticket = _preview_cipher().encrypt(token.encode()).decode()
    return url_for(".grouped_pdf_preview", ticket=ticket)


def _reviewed_pdf(payload, customer_id, *, attachment):
    actor = hashlib.sha256(session["hq_sid"].encode()).hexdigest()
    if payload["actor"] != actor or payload.get("customer_id") != customer_id:
        abort(403)
    try:
        rows = grouped_snapshot(payload["ids"], payload["materials"], customer_id,
                                disclose_usage=payload.get("usage", False))
    except ValueError:
        abort(409, "This selection changed. Reopen grouped jobs and preview it again.")
    if stamp(rows) != payload['stamp']:
        abort(409, 'Jobs changed since preview. Preview again before downloading.')
    evidence = None
    if payload.get("evidence"):
        try:
            evidence = read_preview(_preview_cipher(b"hq-job-pdf-evidence-v1\0"),
                                    payload["evidence"], actor, rows[0]["id"])
        except LookupError as exc:
            abort(410, str(exc))
        except (OSError, sqlite3.Error):
            abort(503)
    response = send_file(pdf_bytes(rows, payload["materials"], payload["date"], evidence),
                         mimetype="application/pdf", as_attachment=attachment,
                         download_name="Tommy-Tints-Work-Breakdown.pdf")
    response.headers.update({"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
                             "X-Content-Type-Options": "nosniff"})
    return response


@native_work.get("/hq/jobs/breakdown/preview/<ticket>.pdf")
@required
def grouped_pdf_preview(ticket):
    if len(ticket) > 4096:
        abort(400)
    try:
        token = _preview_cipher().decrypt(ticket.encode(), ttl=900).decode()
        payload = signer().loads(token, max_age=900)
    except (InvalidToken, BadSignature, UnicodeError):
        abort(410, "This PDF preview has expired or is invalid. Return to Jobs and select the jobs again.")
    return _reviewed_pdf(payload, payload.get("customer_id"), attachment=request.args.get("download") == "1")


def _review_token(rows, selected, materials, usage, customer_id):
    date = datetime.now(ZoneInfo('Europe/London')).strftime('%d %B %Y, %H:%M UK')
    actor = hashlib.sha256(session['hq_sid'].encode()).hexdigest()
    return signer().dumps(dict(ids=selected, materials=materials, usage=usage, stamp=stamp(rows),
                               actor=actor, date=date, customer_id=customer_id))


def _same_job_origin(customer_id, selected):
    """Retain only an enumerated origin for the exact selected, eligible job."""
    origin = request.args.get('origin')
    origin_job = request.args.get('origin_job')
    if request.method == 'GET':
        initial = request.args.get('job_id')
        if origin is None and request.args.get('review') == '1':
            origin = 'job_card'
        if origin_job is not None and origin_job != initial:
            return None, None
        origin_job = initial
    if (origin not in ('timer', 'labour', 'job_card') or not customer_id
            or not origin_job or not ID.fullmatch(origin_job)
            or selected != [origin_job]):
        return None, None
    with connect() as db:
        row = db.execute("""SELECT w.customer_id FROM hq_work_records w
            LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
            WHERE w.id=? AND w.kind='job' AND w.status!='cancelled'
                AND COALESCE(a.is_archived,0)=0""", (origin_job,)).fetchone()
    if row is None or row['customer_id'] != customer_id:
        return None, None
    return origin, origin_job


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
    photo_upload_failed = photos_saved = photos_from_gallery = False
    materials = False
    usage = False
    evidence = None
    if request.method == 'GET' and 'job_id' in request.args:
        initial_job = request.args.get('job_id', '')
        if not ID.fullmatch(initial_job):
            abort(404)
        try:
            with connect() as db:
                _schema(db)
                original = db.execute("""SELECT w.customer_id FROM hq_work_records w
                    LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
                    WHERE w.id=? AND w.kind='job' AND w.status!='cancelled'
                        AND COALESCE(a.is_archived,0)=0""", (initial_job,)).fetchone()
        except (OSError, sqlite3.Error):
            abort(503)
        if original is None or (customer_id is not None and original['customer_id'] != customer_id):
            abort(404)
        customer_id = original['customer_id']
        selected = [initial_job]
        usage = request.args.get('include_usage') == '1'
        materials = request.args.get('include_materials') == '1'
        if request.args.get('review') == '1':
            try:
                rows = grouped_snapshot(selected, materials, customer_id, disclose_usage=usage)
                token = _review_token(rows, selected, materials, usage, customer_id)
            except ValueError as exc:
                error = str(exc)
    if request.method == 'POST':
        multipart = request.mimetype == 'multipart/form-data'
        photo_upload = multipart and request.args.get('photo_evidence') == '1'
        request.max_content_length = MAX_EVIDENCE_REQUEST if photo_upload else 16384
        if multipart:
            request.max_form_parts = 14
            request.max_form_memory_size = 128 * 1024
        if request.content_length is None or request.content_length > request.max_content_length:
            abort(413)
        if not secrets.compare_digest(request.form.get('csrf', ''), session.get('csrf', 'not-set')):
            abort(403)
        action = request.form.get('action', 'preview')
        if photo_upload != (action == 'evidence'):
            abort(400)
        if action not in ('pdf', 'preview', 'preview_file', 'search', 'next', 'previous', 'clear', 'evidence', 'remove_evidence', 'save_job_photos', 'use_job_photos'):
            abort(400)
        query = request.form.get('q', query)
        offset_value = request.form.get('offset', offset_value)
        selected = request.form.getlist('jobs')
        materials = request.form.get('materials') == 'yes'
        usage = request.form.get('usage') == 'yes'
        try:
            if action == 'pdf':
                payload = signer().loads(request.form.get('preview', ''), max_age=900)
                return _reviewed_pdf(payload, customer_id, attachment=True)
            if action in ('evidence', 'remove_evidence', 'save_job_photos', 'use_job_photos'):
                payload = signer().loads(request.form.get('preview', ''), max_age=900)
                actor = hashlib.sha256(session['hq_sid'].encode()).hexdigest()
                if payload['actor'] != actor or payload['customer_id'] != customer_id:
                    abort(403)
                if len(payload['ids']) != 1 or bool(payload.get('evidence')) != (action in ('remove_evidence', 'save_job_photos')):
                    abort(400)
                selected, materials, usage = payload['ids'], payload['materials'], payload.get('usage', False)
                if action == 'remove_evidence':
                    remove_preview(payload['evidence'], actor, selected[0])
                    return redirect(url_for('.grouped_job_breakdown', job_id=selected[0],
                                            customer_id=customer_id, review=1,
                                            include_materials=int(materials), include_usage=int(usage),
                                            origin=request.args.get('origin'), _anchor='preview'), 303)
                snapshot = grouped_snapshot(selected, materials, customer_id, disclose_usage=usage)
                if stamp(snapshot) != payload['stamp']:
                    abort(409, "Job changed. Reopen the job preview before adding photos.")
                rows = snapshot
                token = _review_token(rows, selected, materials, usage, customer_id)
                cipher = _preview_cipher(b"hq-job-pdf-evidence-v1\0")
                if action == 'save_job_photos':
                    if payload.get('from_gallery'):
                        abort(400)
                    identifier = payload['evidence']
                    evidence = read_preview(cipher, identifier, actor, selected[0])
                    save_job_photos(selected[0], *evidence)
                    photos_saved = True
                elif action == 'use_job_photos':
                    photos_from_gallery = True
                    ids = request.form.getlist('saved_photos')
                    # Saved captions are private notes; no automatic export to a customer.
                    evidence = ('', read_job_photos(selected[0], ids))
                    identifier = save_preview(cipher, actor, selected[0], *evidence)
                else:
                    evidence = prepare_photos(request.files.getlist('photos'), request.form.get('evidence_note', ''))
                    identifier = save_preview(cipher, actor, selected[0], *evidence)
                token = signer().dumps(dict(signer().loads(token), evidence=identifier,
                                         from_gallery=photos_from_gallery))
            if action == 'clear':
                selected = []
            if any(not ID.fullmatch(i) for i in selected) or len(set(selected)) != len(selected):
                abort(400)
            if len(selected) > 20:
                raise ValueError('Choose up to 20 jobs. Untick a job before continuing.')
            if action in ('preview', 'preview_file'):
                rows = grouped_snapshot(selected, materials, customer_id, disclose_usage=usage)
                token = _review_token(rows, selected, materials, usage, customer_id)
                if action == 'preview_file':
                    return redirect(_file_url(token), 303)
            elif action == 'search':
                query = request.form.get('find', query)
                offset_value = '0'
            elif action in ('next', 'previous'):
                if not re.fullmatch(r'[0-9]{1,6}', offset_value):
                    abort(400)
                direction = 1 if action == 'next' else -1
                offset_value = str(max(0, int(offset_value) + direction * PICKER_PAGE_SIZE))
        except (OSError, sqlite3.Error):
            abort(503)
        except (ValueError, LookupError, KeyError, BadSignature) as exc:
            photo_upload_failed = action in ('evidence', 'use_job_photos')
            evidence = None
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
    try:
        origin, origin_job = _same_job_origin(customer_id, selected)
    except (OSError, sqlite3.Error):
        abort(503)
    origin_url = origin_label = None
    if origin == 'timer':
        origin_url = url_for('.edit_work_time', work_id=origin_job)
        origin_label = 'Back to timer'
    elif origin == 'labour':
        origin_url = url_for('.labour_breakdown', work_id=origin_job)
        origin_label = 'Back to labour breakdown'
    elif origin == 'job_card':
        origin_url = '/?page=jobs&job_id=' + origin_job
        origin_label = 'Back to job card'
    saved_photos = []
    if rows and token and len(rows) == 1 and not evidence:
        try:
            saved_photos = list_job_photos(rows[0]['id'])
        except (OSError, sqlite3.Error):
            # A missing photo store must not block existing customer PDFs.
            pass
    visible = {job['id'] for job in page['records']}
    response = current_app.make_response(render_template(
        'hq_grouped_job_pdf.html', page=page, rows=rows, token=token, materials=materials, usage=usage,
        error=error, csrf=session['csrf'], query=query, money=money, payment_rows=payment_rows, customer_id=customer_id,
        evidence=(evidence[0], [base64.b64encode(data).decode('ascii') for data, _, _ in evidence[1]])
        if evidence else None,
        preview_file_url=_file_url(token) if token and not photo_upload_failed else None,
        photo_upload_failed=photo_upload_failed, photos_saved=photos_saved, saved_photos=saved_photos, photos_from_gallery=photos_from_gallery,
        customer_name=customer_name, selected=selected,
        origin=origin, origin_job=origin_job, origin_url=origin_url, origin_label=origin_label,
        off_page=[i for i in selected if i not in visible]))
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response
