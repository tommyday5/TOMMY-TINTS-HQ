"""Render an owner-reviewed, customer-facing job document from display fields only."""
import sqlite3

from flask import abort, make_response, render_template, request, send_file
from reportlab.lib.units import mm
from reportlab.platypus import Spacer
from werkzeug.utils import secure_filename

from customer_request_store import connect
from hq_core_records import customer_job_reference
from hq_pdf_brand import amounts, build_pdf, metadata, p


def job_document(title, job_key, fields, totals, notes, *, native=False, stages=(), rate_form=None):
    reference = job_key
    if native:
        try:
            with connect() as db:
                reference = customer_job_reference(db, job_key)
        except (OSError, RuntimeError, sqlite3.Error):
            abort(503)
    output = request.args.get("format")
    if output in ("pdf", "preview"):
        story = [metadata(fields), Spacer(1, 4 * mm), p("JOB REFERENCE", "label"),
                 p(reference, "muted"), Spacer(1, 7 * mm)]
        if stages:
            story.append(p("Work completed", "heading"))
            for index, stage in enumerate(stages, start=1):
                story.extend((p(f"{index}.  {stage}"), Spacer(1, 2 * mm)))
            story.append(Spacer(1, 3 * mm))
        story.extend((amounts(totals, highlight_last=True), Spacer(1, 6 * mm)))
        for note in notes:
            story.extend((p(note, "muted"), Spacer(1, 2 * mm)))
        filename = f"Tommy-Tints-{secure_filename(title).lower()}-{secure_filename(reference) or 'job'}.pdf"
        response = send_file(build_pdf(title, story), mimetype="application/pdf",
                             as_attachment=output == "pdf", download_name=filename)
    else:
        response = make_response(render_template(
            "hq_single_job_document.html", title=title, reference=reference, job_key=job_key, fields=fields,
            totals=totals, notes=notes, stages=stages, rate_form=rate_form,
        ))
    response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                             "X-Content-Type-Options": "nosniff"})
    return response
