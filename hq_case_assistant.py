"""Owner-only evidence review for receivables and creditor cases. No mail or model writes."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import base64
import binascii
import json
import re
import secrets
import sqlite3
import subprocess
import sys

import requests
from flask import abort, render_template, request, session

import hq_gmail_enquiries as gmail
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_case_pdf import MAX_BYTES
from hq_creditor_cases import evidence_snapshot, snapshot as creditor_snapshot
from hq_receivable_payments import tables as payment_tables


ID = re.compile(r"[0-9a-f]{32}\Z")
MAIL_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{3,79}\Z")
MAIL_ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
MONEY = re.compile(r"([0-9]{1,8})(?:\.([0-9]{1,2}))?\Z")
GUIDE = {
    "fraud": ("NCSC: Business payment fraud", "https://www.ncsc.gov.uk/section/respond-recover/business-payment-fraud"),
    "court": ("GOV.UK: Respond to a court claim for money",
              "https://www.gov.uk/respond-to-court-claim-for-money"),
    "trade": ("GOV.UK: Late commercial payments",
              "https://www.gov.uk/late-commercial-payments-interest-debt-recovery"),
}


def today():
    return datetime.now(ZoneInfo("Europe/London")).date().isoformat()


def display_money(pence):
    return f"£{pence // 100:,}.{pence % 100:02d}"


def field(form, name, limit):
    value = form.get(name, "").strip()
    if len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("Check the length and characters for " + name.replace("_", " ") + ".")
    return value


def _pence(value):
    match = MONEY.fullmatch(value)
    if not match:
        raise ValueError("Enter pounds without a currency symbol, up to two decimal places.")
    return 100 * int(match[1]) + int((match[2] or "").ljust(2, "0") or 0)


def reconcile(total, items):
    """Itemisation on the same basis as the claim; not proof of legitimacy."""
    parts = [row.strip() for row in items.splitlines() if row.strip()]
    if not 1 <= len(parts) <= 25:
        raise ValueError("Enter 1–25 item amounts, one per line, using a minus sign for credits.")
    rows, values = [], []
    for index, row in enumerate(parts, 1):
        label, sep, amount = row.rpartition("|")
        if not sep:
            label, amount = "", row
        else:
            label, amount = label.strip(), amount.strip()
            if not label or len(label) > 85 or "|" in label or any(ord(c) < 32 or ord(c) == 127 for c in label):
                raise ValueError("Use one short source label before |, followed by the signed amount.")
        value = (-1 if amount.startswith("-") else 1) * _pence(amount.removeprefix("-"))
        values.append(value)
        rows.append({"line": index, "source": label or "Source not specified",
                     "amount": ("−" if value < 0 else "") + display_money(abs(value))})
    claimed, explained = _pence(total), sum(values)
    gap = claimed - explained
    return {"claimed": display_money(claimed), "explained": ("−" if explained < 0 else "") + display_money(abs(explained)),
            "gap": ("−" if gap < 0 else "") + display_money(abs(gap)), "matched": gap == 0,
            "direction": "Demand exceeds entered items" if gap > 0 else
                         "Entered items exceed demand" if gap < 0 else "Totals agree",
            "rows": rows}


def read_invoice(identifier):
    with closing(connect()) as db, db:
        payment_tables(db)
        row = db.execute("""SELECT r.id,r.invoice_ref,r.issue_date,r.due_date,r.status,r.archived,
            r.amount_pence,c.name AS customer_name,COALESCE(SUM(CASE
                WHEN a.status='reported' AND a.received_on<=? THEN a.amount_pence ELSE 0 END),0) AS allocated
            FROM hq_receivables r JOIN hq_customers c ON c.id=r.customer_id
            LEFT JOIN hq_receivable_allocations a ON a.invoice_id=r.id
            WHERE r.id=? GROUP BY r.id""", (today(), identifier)).fetchone()
        if row is None:
            raise LookupError()
        result = dict(row)
        if not 0 <= result["allocated"] <= result["amount_pence"]:
            raise ValueError("Invoice and payment allocations need reconciling first.")
        result["open"] = result["amount_pence"] - result["allocated"]
        return result


def lists():
    creditors, *_ = creditor_snapshot()
    with closing(connect()) as db, db:
        payment_tables(db)
        invoices = [dict(row) for row in db.execute("""SELECT r.id,r.invoice_ref,c.name AS customer_name,r.status
            FROM hq_receivables r JOIN hq_customers c ON c.id=r.customer_id
            WHERE r.status IN ('issued','disputed') AND r.archived=0 ORDER BY r.due_date,r.id LIMIT 100""")]
    return invoices, [row for row in creditors if not row["archived"]][:100]


def case_mail_reference(kind, record, expected):
    """Fail closed on ambiguous/stale references before contacting business Gmail."""
    ref = record["invoice_ref"] if kind == "invoice" else record["reference"]
    if not MAIL_REF.fullmatch(ref) or expected != ref:
        raise ValueError("The case reference is missing or changed. Reload and review the original correspondence.")
    if record.get("archived") or (kind == "creditor" and record.get("scope") not in ("business", "joint_or_guarantee")):
        raise ValueError("Business Gmail lookup requires a current business or guarantee case. Review other correspondence separately.")
    key = ref.casefold()
    with closing(connect()) as db, db:
        db.execute("BEGIN")
        matches = set()
        # Include archived records: their historical messages can still match.
        for row in db.execute("SELECT id,identity FROM hq_creditor_cases"):
            identity = json.loads(row["identity"])
            if identity[1] == key:
                matches.add(("creditor", row["id"]))
        for row in db.execute("SELECT id,invoice_ref FROM hq_receivables"):
            if row["invoice_ref"].strip().casefold() == key:
                matches.add(("invoice", row["id"]))
        if matches != {(kind, record["id"])}:
            raise ValueError("The reference is shared by multiple HQ records or no longer matches. Review the original thread manually; no mailbox search was made.")
    return ref


def mailbox_refs(token, ref):
    """Explicit lookup of exact references in subject lines of the existing business mailbox."""
    if not MAIL_REF.fullmatch(ref):
        raise ValueError("Use a recorded case or invoice reference of at least four ordinary characters.")
    gmail.verify_mailbox(token)
    listing = gmail._get(token, "/messages", q='-in:spam -in:trash subject:"' + ref + '"',
                        maxResults=5, fields="messages(id),nextPageToken")
    if not isinstance(listing, dict) or not isinstance(listing.get("messages", []), list):
        raise RuntimeError("Invalid Gmail results")
    results, seen = [], set()
    exact = re.compile(r"(?<![A-Za-z0-9._/-])" + re.escape(ref) + r"(?![A-Za-z0-9._/-])", re.I)
    for item in listing.get("messages", [])[:5]:
        ident = item.get("id", "") if isinstance(item, dict) else ""
        if not isinstance(ident, str) or not MAIL_ID.fullmatch(ident) or ident in seen:
            continue
        seen.add(ident)
        row = gmail._get(token, "/messages/" + ident, format="metadata",
                        metadataHeaders=["Subject", "From", "Date"],
                        fields="id,threadId,labelIds,snippet,payload(headers)")
        if not isinstance(row, dict) or row.get("id") != ident:
            raise RuntimeError("Mismatched Gmail result")
        labels, thread = row.get("labelIds"), row.get("threadId")
        if not isinstance(labels, list) or not isinstance(thread, str) or not MAIL_ID.fullmatch(thread):
            raise RuntimeError("Invalid Gmail thread metadata")
        if {"SPAM", "TRASH", "DRAFT"} & {x for x in labels if isinstance(x, str)}:
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict) or not isinstance(payload.get("headers"), list):
            raise RuntimeError("Invalid Gmail message metadata")
        headers = payload["headers"]
        subject = {}
        for header in headers:
            if not isinstance(header, dict):
                continue
            name, value = header.get("name"), header.get("value")
            if isinstance(name, str) and isinstance(value, str):
                key = name.casefold()
                if key in subject:
                    raise RuntimeError("Ambiguous Gmail headers")
                subject[key] = value
        label = gmail._decoded_subject(subject.get("subject", ""))
        if not exact.search(label):
            continue
        snippet = row.get("snippet")
        results.append({"id": ident, "subject": label[:240], "from": subject.get("from", "")[:220],
                        "date": subject.get("date", "")[:120], "snippet": snippet[:450] if isinstance(snippet, str) else "",
                        "url": "https://mail.google.com/mail/?authuser=info%40tommytintsltd.co.uk#all/" + thread})
    return results, bool(listing.get("nextPageToken"))


def mail_text(token, ref, ident):
    """Read a single explicitly selected matching message, as text only."""
    if not MAIL_REF.fullmatch(ref) or not MAIL_ID.fullmatch(ident):
        raise ValueError("Choose an exact matching Gmail message.")
    candidates, _ = mailbox_refs(token, ref)
    match = next((row for row in candidates if row["id"] == ident), None)
    if not match:
        raise ValueError("That message is no longer in the exact-reference results.")
    leaf = "mimeType,filename,body(data,size)"
    row = gmail._get(token, "/messages/" + ident, format="full",
                    fields="id,labelIds,payload(" + leaf + ",parts(" + leaf + ",parts(" + leaf + ")))")
    if (not isinstance(row, dict) or row.get("id") != ident
        or not isinstance(row.get("labelIds"), list)
        or any(label in ("SPAM", "TRASH", "DRAFT") for label in row["labelIds"])):
        raise RuntimeError("Gmail message no longer available")
    sections = []
    visited = 0

    def collect(part, depth=0):
        nonlocal visited
        if not isinstance(part, dict) or depth > 2 or visited >= 24 or len(sections) >= 4:
            return
        visited += 1
        if part.get("filename"):
            return
        if part.get("mimeType") == "text/plain":
            blob = part.get("body")
            if not isinstance(blob, dict) or not isinstance(blob.get("data"), str):
                return
            raw = blob["data"]
            if len(raw) > 100_000 or not re.fullmatch(r"[A-Za-z0-9_=-]+", raw):
                return
            try:
                sections.append(base64.b64decode(raw + "=" * (-len(raw) % 4),
                                                 altchars=b"-_", validate=True).decode("utf-8"))
            except (UnicodeError, binascii.Error):
                return
        elif isinstance(part.get("mimeType"), str) and part["mimeType"].startswith("multipart/"):
            parts = part.get("parts")
            if isinstance(parts, list):
                for child in parts[:24]:
                    collect(child, depth + 1)

    collect(row.get("payload"))
    content = "\n\n".join(sections)
    return {**match, "text": content[:6_000], "excerpt": len(content) > 6_000}


def pdf_preview(upload, term):
    if not upload:
        raise ValueError("Select a PDF to inspect.")
    raw = upload.stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or not raw.startswith(b"%PDF-"):
        raise ValueError("Choose a PDF no larger than 2 MB.")
    try:
        result = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("hq_case_pdf.py")), term],
                                input=raw, capture_output=True, check=True, timeout=6)
        data = json.loads(result.stdout)
    except (subprocess.SubprocessError, ValueError, OSError):
        raise ValueError("PDF extraction could not finish safely. Try a smaller text-based extract.") from None
    if "error" in data:
        raise ValueError(data["error"])
    return data


def response_draft(kind, record, source, court, amounts=None):
    if record.get("archived"):
        raise ValueError("Archived records are for review only.")
    if court:
        raise ValueError("A court document needs the official response route. An email draft is not a court response.")
    ref = record["invoice_ref"] if kind == "invoice" else record["reference"]
    if not ref:
        raise ValueError("Add and verify the original case reference before drafting a reply.")
    if any(ord(c)<32 or ord(c)==127 for c in ref):
        raise ValueError("Check the saved case reference.")
    if kind == "invoice":
        if record["status"] not in ("issued", "disputed") or record["issue_date"] > today() or record["open"] <= 0:
            raise ValueError("No current issued or disputed balance to follow up.")
        if record["status"] == "disputed":
            body = ("Could you confirm which line or amount you’re disputing, and why? "
                    "If part of the invoice is agreed, please confirm the amount and when that part can be paid.")
        elif record["due_date"] >= today():
            body = ("Could you confirm you’ve received the invoice and that it’s scheduled for payment by "
                    + record["due_date"] + "? If you’ve already paid, please let me know the date and reference.")
        else:
            body = ("Could you confirm when you expect to pay the remaining balance? If you’ve already paid, "
                    "please send the payment date and reference so I can update my records.")
        return ("Invoice " + ref, "Hi,\n\nI’m following up on invoice " + ref + ". " + body +
                "\n\nThanks,\nTommy Day\nTommy Tints Ltd")
    if record.get("status") == "closed_reported":
        raise ValueError("This case is marked closed. Review its source record first.")
    clause = (" Please explain how the charge follows from " + source +
              " and identify the version of the terms you relied on.") if source else (
              " Please identify the agreement version and the clause you rely on for each disputed or additional charge.")
    arithmetic = ""
    if amounts and not amounts["matched"]:
        arithmetic = (" The demand shows " + amounts["claimed"] + " but the listed amounts I can reconcile total "
                      + amounts["explained"] + ". Please explain the " + amounts["gap"].removeprefix("−") + " difference.")
    return ("Request for documents and breakdown: " + ref,
            "Hello,\n\nI’m reviewing your correspondence under reference " + ref + ". "
            "Please send the agreement and applicable terms, the original invoices, and an itemised statement showing "
            "each charge, credit, payment, and any interest or fees." + clause + arithmetic +
            "\n\nI’m asking for information to reconcile the amount. I’m not agreeing to the balance or making a payment commitment.\n\nKind regards,\nTommy Day")


def register(app, gmail_token):
    @app.route("/hq/case-assistant", methods=["GET", "POST"])
    @required
    def hq_case_assistant():
        headers = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}
        if not storage_ready():
            return "Persistent HQ finance storage unavailable.", 503, headers
        args = request.args
        if request.method == "POST":
            if request.content_length is None or request.content_length > MAX_BYTES + 32_768:
                abort(413)
            csrf = session.get("csrf")
            if not csrf or not secrets.compare_digest(request.form.get("csrf", ""), csrf):
                abort(403)
            args = request.form
        kind, identifier = args.get("kind", ""), args.get("record", "")
        if (kind or identifier) and (kind not in ("invoice", "creditor") or not ID.fullmatch(identifier)):
            abort(400)
        record, events, mails, pdf, amounts, draft, error = None, [], None, None, None, None, None
        invoices, creditors = [], []
        selected_mail = None
        truncated = False
        status = 200
        try:
            invoices, creditors = lists()
            if kind == "invoice":
                record = read_invoice(identifier)
            elif kind == "creditor":
                record, history, _count = evidence_snapshot(identifier)
                events = [event for event in history if not event["corrected"]][:8]
            if request.method == "POST":
                action = args.get("action")
                if action == "pdf":
                    pdf = pdf_preview(request.files.get("document"), field(args, "find", 65))
                elif action == "reconcile":
                    total = field(args, "claimed_total", 14)
                    items = args.get("item_amounts", "")
                    if len(items) > 2600:
                        raise ValueError("Keep the itemisation to at most 25 lines.")
                    amounts = reconcile(total, items)
                elif not record:
                    raise ValueError("Select an existing record first.")
                elif action in ("email", "read_email"):
                    ref = case_mail_reference(kind, record, field(args, "expected_reference", 120))
                    token = gmail_token()
                    if not token:
                        raise ValueError("Connect the Tommy Tints business Gmail to look up matching references.")
                    if action == "email":
                        mails, truncated = mailbox_refs(token, ref)
                    else:
                        selected_mail = mail_text(token, ref, field(args, "message", 64))
                elif action == "draft":
                    if args.get("reviewed") != "yes":
                        raise ValueError("Confirm you’ve reviewed the original evidence and know the recipient.")
                    source = field(args, "clause_page", 85)
                    if kind == "creditor" and args.get("include_amounts") == "yes":
                        items = args.get("item_amounts", "")
                        if len(items) > 2600:
                            raise ValueError("Keep the itemisation to at most 25 lines.")
                        amounts = reconcile(field(args, "claimed_total", 14), items)
                    draft = response_draft(kind, record, source, args.get("court") == "yes", amounts)
                else:
                    abort(400)
        except LookupError:
            abort(404)
        except ValueError as exc:
            error, status = str(exc), 400
        except (requests.RequestException, RuntimeError, sqlite3.Error, OSError):
            error, status = "The selected source is unavailable. No message was sent or case updated.", 503
            invoices, creditors = [], []
        return render_template("hq_case_assistant.html", kind=kind, identifier=identifier,
            record=record, invoices=invoices, creditors=creditors, events=events, mails=mails,
            pdf=pdf, amounts=amounts, draft=draft, error=error, mail_limited=truncated, selected_mail=selected_mail,
            guide=GUIDE, csrf=session.get("csrf", ""), money=display_money), status, headers
