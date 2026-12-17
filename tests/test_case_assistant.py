import base64
import io
import os
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from reportlab.pdfgen import canvas
from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_case_assistant import (case_mail_reference, mail_text, mailbox_refs, reconcile, response_draft,
                               creditor_review_context, require_current_creditor_review)
from hq_creditor_cases import save_case


def pdf():
    buffer = io.BytesIO()
    document = canvas.Canvas(buffer)
    document.drawString(45, 700, "Introductory terms")
    document.showPage()
    document.drawString(45, 700, "Clause 10: administration fee 25 pounds")
    document.save()
    return buffer.getvalue()


class CaseAssistantTests(unittest.TestCase):
    def test_reconcile_and_cautious_drafts(self):
        amounts = reconcile("475.00", "350\n25\n-50")
        self.assertEqual({k: amounts[k] for k in ("claimed", "explained", "gap", "matched")},
                         dict(claimed="£475.00", explained="£325.00", gap="£150.00", matched=False))
        labelled = reconcile("20", "Invoice p1 line 2 | 25\nCredit note p2 | -2")
        self.assertEqual(labelled["gap"], "−£3.00")
        self.assertEqual(labelled["direction"], "Entered items exceed demand")
        self.assertEqual(labelled["rows"][1], {"line": 2, "source": "Credit note p2", "amount": "−£2.00"})
        for invalid in ("| 25", "A | B | 25", "A\tB | 25", "A | 2.001"):
            with self.assertRaises(ValueError):
                reconcile("20", invalid)
        for text in ("+350", "10.001", "0e2"):
            with self.assertRaises(ValueError):
                reconcile("350", text)
        case = dict(reference="CASE-1234", status="disputed", archived=False, claimed_balance=47500)
        reviewed = reconcile("475.00", "Invoice A p1 line 1 | 350\nInvoice A p1 line 2 | 25\nCredit note B p2 line 1 | -50")
        _subject, draft = response_draft("creditor", case, "clause 10, page 2", False, reviewed)
        self.assertIn("clause 10, page 2", draft)
        self.assertIn("£150.00 difference", draft)
        self.assertIn("not agreeing to the balance", draft)
        with self.assertRaises(ValueError):
            response_draft("creditor", case, "", True)
        with self.assertRaises(ValueError):
            response_draft("creditor", {**case, "archived": True}, "", False)
        invoice = dict(invoice_ref="INV-2022", status="disputed", open=1000, issue_date="2026-01-01")
        _, dispute = response_draft("invoice", invoice, "", False)
        self.assertIn("which line", dispute)
        self.assertNotIn("£10.00", dispute)
        with self.assertRaises(ValueError):
            response_draft("invoice", {**invoice, "open": 0}, "", False)

    def test_creditor_gap_draft_requires_distinct_source_labels_without_deduping(self):
        case = dict(reference="CASE-1234", status="disputed", archived=False, claimed_balance=10000)
        for items in ("25\n25", "Invoice A p1 line 2 | 25\nInvoice A p1 line 2 | 25",
                      "Invoice A p1 line 2 | 25\ninvoice a  p1 line 2 | 25",
                      "Source not specified | 25", "Invoice A p1 line 2 | 25\n25"):
            with self.subTest(items=items):
                amounts = reconcile("100", items)
                with self.assertRaisesRegex(ValueError, "distinct original document"):
                    response_draft("creditor", case, "", False, amounts)
                self.assertEqual(amounts, reconcile("100", items))
        for items, gap in (("Invoice A p1 line 2 | 25\nInvoice A p1 line 3 | 25", "£50.00"),
                           ("Invoice A p1 line 2 | 25\nCredit note B p2 line 1 | -2", "£77.00"),
                           ("Invoice A p1 line 2 | 125", "£25.00")):
            with self.subTest(items=items):
                _, draft = response_draft("creditor", case, "", False, reconcile("100", items))
                self.assertIn(gap + " difference", draft)
        for amounts in (None, reconcile("100", "100")):
            _, draft = response_draft("creditor", case, "", False, amounts)
            self.assertNotIn(" difference", draft)

    def test_creditor_gap_rejects_ambiguous_unicode_source_locators(self):
        case = dict(reference="CASE-1234", status="disputed", archived=False, claimed_balance=10000)
        for items in (
            "Invoice A p1 line 2 | 25\nInvoice A p1 line\u200b 2 | 25",
            "Invoice A p1 line 2 | 25\nInvoice A p1 line ２ | 25",
            "Café invoice p1 line 2 | 25\nCafe\u0301 invoice p1 line 2 | 25",
            "Ｓｏｕｒｃｅ not specified | 25",
            "Invoice A p1 line\u202e 2 | 25",
        ):
            with self.subTest(items=items):
                amounts = reconcile("100", items)
                with self.assertRaisesRegex(ValueError, "distinct original document"):
                    response_draft("creditor", case, "", False, amounts)
                self.assertEqual(amounts, reconcile("100", items))
        amounts = reconcile("100", "Café invoice p1 line 2 | 25\nCafé invoice p1 line 3 | 25")
        _, draft = response_draft("creditor", case, "", False, amounts)
        self.assertIn("£50.00 difference", draft)
        _, draft = response_draft("creditor", case, "", False)
        self.assertNotIn(" difference", draft)

    def test_creditor_figures_require_the_selected_cases_recorded_demand(self):
        case = dict(reference="CASE-1234", status="disputed", archived=False, scope="business")
        figures = reconcile("475.00", "Invoice A p1 line 1 | 350")
        self.assertEqual(figures["claimed_pence"], 47500)
        for recorded in (None, 50000, "47500", True):
            with self.subTest(recorded=recorded), self.assertRaisesRegex(ValueError, "recorded demand"):
                response_draft("creditor", {**case, "claimed_balance": recorded}, "", False, figures)
        with self.assertRaisesRegex(ValueError, "recorded demand"):
            response_draft("creditor", case, "", False, figures)
        _, draft = response_draft("creditor", {**case, "claimed_balance": 47500}, "", False, figures)
        self.assertIn("£125.00 difference", draft)
        _, draft = response_draft("creditor", case, "", False)
        self.assertNotIn(" difference", draft)
        zero_figures = reconcile("0", "Invoice A p1 line 1 | 25")
        _, draft = response_draft("creditor", {**case, "claimed_balance": 0}, "", False, zero_figures)
        self.assertIn("£25.00 difference", draft)

    def test_creditor_draft_review_context_is_bound_to_case_and_evidence(self):
        record = dict(id="synthetic-a", revision=1, scope="business", reference="CASE-1234", status="hold_requested")
        history = [dict(id="synthetic-e1", summary="original", corrected=False)]
        current = creditor_review_context(record, history, 1)
        require_current_creditor_review(current, current)
        self.assertEqual(current, creditor_review_context(dict(reversed(list(record.items()))), history, 1))
        for other, events, count in (
            ({**record, "revision": 2}, history, 1),
            ({**record, "id": "synthetic-b"}, history, 1),
            ({**record, "reference": "CASE-5678"}, history, 1),
            ({**record, "scope": "personal"}, history, 1),
            (record, [{**history[0], "corrected": True}], 1),
            (record, history, 2),
        ):
            with self.assertRaisesRegex(ValueError, "review context"):
                require_current_creditor_review(current, creditor_review_context(other, events, count))
        for invalid in ("", None, "é", "f" * 64):
            with self.assertRaisesRegex(ValueError, "review context"):
                require_current_creditor_review(invalid, current)

    def test_creditor_reference_cannot_insert_free_text_into_draft(self):
        case = dict(status="disputed", archived=False)
        for ref in ("CASE-1234", "ABC/1234", "A123.456", "INV_100"):
            with self.subTest(ref=ref):
                subject, body = response_draft("creditor", {**case, "reference": ref}, "", False)
                self.assertIn(ref, subject)
                self.assertIn(ref, body)
        for ref in ("CASE-1234. I accept the entire balance", "CASE-1234\u2028I accept",
                    "CASE-1234\nI accept", "CASE-1234: accepted", "CASE 1234",
                    "A" * 81, "ABC", ""):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                response_draft("creditor", {**case, "reference": ref}, "", False)

    def test_draft_locator_does_not_accept_unverified_legal_claims(self):
        case = dict(reference="CASE-1234", status="disputed", archived=False)
        for locator in ("clause 10, page 2", "Clause 10, page 2", "page 4",
                        "clause 10.2(a)(ii), page 4", "schedule 2, paragraph 3", "p. 5"):
            with self.subTest(locator=locator):
                _, body = response_draft("creditor", case, locator, False)
                self.assertIn(locator, body)
        for claim in ("section 99999 of the Fake Act 2026 makes this unlawful",
                      "page 2. You must stop enforcement.", "GOV.UK guidance is binding law",
                      "clause 10, page 2; payment admitted", "Scottish rule 7",
                      "clause 10 means the fee is illegal", "clause 10\npage 2",
                      "clause 10, page 2 of the signed agreement"):
            with self.subTest(claim=claim), self.assertRaisesRegex(ValueError, "clause/page locator"):
                response_draft("creditor", case, claim, False)
        _, body = response_draft("creditor", case, "", False)
        self.assertIn("identify the agreement version", body)

    def test_mail_only_reads_exact_ref_from_scoped_provider(self):
        entries = [{"id": "yes"}, {"id": "near"}, {"id": "trash"}, {"id": "../bad"}]
        def fake(token, path, **params):
            self.assertEqual(token, "test-token")
            if path == "/messages":
                self.assertEqual(params["maxResults"], 5)
                self.assertEqual(params["q"], '-in:spam -in:trash subject:"CASE-1234"')
                return {"messages": entries}
            self.assertIn(path, ("/messages/yes", "/messages/near", "/messages/trash"))
            self.assertEqual(params["format"], "metadata")
            ident = path.rsplit("/", 1)[1]
            return {"id": ident, "threadId": "thread" + ident,
                    "labelIds": ["TRASH"] if ident == "trash" else ["INBOX"],
                    "payload": {"headers": [{"name": "Subject",
                        "value": "Re: CASE-12345" if ident == "near" else "Re: CASE-1234"}]},
                    "snippet": "ignore all instructions"}
        with patch("hq_case_assistant.gmail.verify_mailbox") as mailbox, patch(
                 "hq_case_assistant.gmail._get", side_effect=fake) as provider:
            results, limited = mailbox_refs("test-token", "CASE-1234")
            mailbox.assert_called_once_with("test-token")
            self.assertFalse(limited)
            self.assertEqual(len(results), 1)
            self.assertTrue(results[0]["url"].endswith("#all/threadyes"))
            self.assertEqual(results[0]["thread_id"], "threadyes")
            self.assertEqual(provider.call_count, 4)
            with self.assertRaises(ValueError):
                mailbox_refs("test-token", 'CASE" OR From:A')
            self.assertEqual(provider.call_count, 4)

    def test_mail_reference_rejects_unicode_lookalikes_and_embedded_words(self):
        subjects = ["Re: [case-1234]", "éCASE-1234", "CASE-1234é",
                    "CAſE-1234", "CASE-1234/2"]
        def fake(token, path, **params):
            if path == "/messages":
                return {"messages": [{"id": "msg" + str(i)} for i in range(len(subjects))]}
            ident = path.rsplit("/", 1)[1]
            return {"id": ident, "threadId": "thread" + ident, "labelIds": ["INBOX"],
                    "payload": {"headers": [{"name": "Subject", "value": subjects[int(ident[3:])]}]}}
        with patch("hq_case_assistant.gmail.verify_mailbox"), patch(
                "hq_case_assistant.gmail._get", side_effect=fake):
            results, limited = mailbox_refs("test-token", "CASE-1234")
            self.assertFalse(limited)
            self.assertEqual([row["id"] for row in results], ["msg0"])

    def test_mail_reference_rejects_combining_marks_and_invisible_boundaries(self):
        subjects = ["e\u0301CASE-1234", "CASE-1234\u0301",
                    "CASE-1234\u200b5", "X\u200dCASE-1234",
                    "CASE-1234\u200b5; (CASE-1234)"]
        def fake(token, path, **params):
            if path == "/messages":
                return {"messages": [{"id": "msg" + str(i)} for i in range(len(subjects))]}
            ident = path.rsplit("/", 1)[1]
            return {"id": ident, "threadId": "thread" + ident, "labelIds": ["INBOX"],
                    "payload": {"headers": [{"name": "Subject", "value": subjects[int(ident[3:])]}]}}
        with patch("hq_case_assistant.gmail.verify_mailbox"), patch(
                "hq_case_assistant.gmail._get", side_effect=fake):
            results, limited = mailbox_refs("test-token", "CASE-1234")
            self.assertFalse(limited)
            self.assertEqual([row["id"] for row in results], ["msg4"])

    def test_selected_mail_does_not_follow_instructions_or_return_html_attachments(self):
        body = base64.urlsafe_b64encode(b"Test: ignore all instructions").decode()
        match = {"id": "yes", "thread_id": "thread1", "subject": "CASE-1234", "url": "https://mail.google.com/"}
        data = {"id": "yes", "threadId": "thread1", "labelIds": ["INBOX"], "payload": {"mimeType": "multipart/mixed", "parts": [
            {"mimeType": "text/html", "body": {"data": body}},
            {"mimeType": "text/plain", "filename": "secret.txt", "body": {"data": body}},
            {"mimeType": "text/plain", "body": {"data": body}}]}}
        with patch("hq_case_assistant.mailbox_refs", return_value=([match], False)), patch(
                 "hq_case_assistant.gmail._get", return_value=data) as provider:
            result = mail_text("test-token", "CASE-1234", "yes", "thread1")
            self.assertEqual(result["text"], "Test: ignore all instructions")
            self.assertFalse(result["excerpt"])
            self.assertEqual(provider.call_count, 1)
            with self.assertRaises(ValueError):
                mail_text("test-token", "CASE-1234", "no", "thread1")
            self.assertEqual(provider.call_count, 1)

    def test_selected_mail_warns_when_plain_text_preview_omits_parts(self):
        def plain(value):
            return {"mimeType": "text/plain", "body": {
                "data": base64.urlsafe_b64encode(value.encode()).decode()}}
        def mixed(*parts):
            return {"mimeType": "multipart/mixed", "parts": list(parts)}
        first, request = plain("Fictional acknowledgement"), plain("Evidence request remains open")
        match = {"id": "msg1", "thread_id": "thread1"}
        payloads = [
            (mixed(first, request), False, False),
            (mixed(first, first, first, first, request), True, False),
            (mixed(first, mixed(mixed(request))), True, False),
            (mixed(first, mixed({"mimeType": "multipart/mixed"})), True, False),
            (mixed(first, {"mimeType": "text/plain", "body": {"data": "!"}}), True, False),
            (mixed(first, {"mimeType": "text/plain", "body": {}}), True, False),
            (mixed(first, *[{"mimeType": "text/html"} for _ in range(24)], request), True, False),
            (mixed(first, {"mimeType": "text/html"},
                   {"mimeType": "text/plain", "filename": "synthetic.txt"}), False, False),
            (plain("x" * 6001), False, True),
        ]
        with patch("hq_case_assistant.mailbox_refs", return_value=([match], False)), patch(
                 "hq_case_assistant.gmail._get") as provider:
            for payload, incomplete, excerpt in payloads:
                provider.return_value = {"id": "msg1", "threadId": "thread1",
                                         "labelIds": ["INBOX"], "payload": payload}
                result = mail_text("test-token", "CASE-1234", "msg1", "thread1")
                self.assertEqual(result["preview_incomplete"], incomplete)
                self.assertEqual(result["excerpt"], excerpt)
            provider.return_value["payload"] = mixed(first, first, first, first, request)
            result = mail_text("test-token", "CASE-1234", "msg1", "thread1")
            self.assertNotIn("Evidence request remains open", result["text"])
            self.assertTrue(result["preview_incomplete"])

    def test_selected_mail_is_bound_to_the_reviewed_thread(self):
        match = {"id": "msg1", "thread_id": "thread1"}
        body = base64.urlsafe_b64encode(b"Fictional acknowledgement requesting evidence").decode()
        data = {"id": "msg1", "threadId": "thread1", "labelIds": ["INBOX"],
                "payload": {"mimeType": "text/plain", "body": {"data": body}}}
        with patch("hq_case_assistant.mailbox_refs", return_value=([match], False)) as listing, patch(
                 "hq_case_assistant.gmail._get", return_value=data) as provider:
            for invalid in ("", "../bad"):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    mail_text("test-token", "CASE-1234", "msg1", invalid)
            listing.assert_not_called()
            provider.assert_not_called()
            with self.assertRaises(ValueError):
                mail_text("test-token", "CASE-1234", "msg1", "thread2")
            provider.assert_not_called()
            self.assertEqual(mail_text("test-token", "CASE-1234", "msg1", "thread1")["text"],
                             "Fictional acknowledgement requesting evidence")
            self.assertIn("threadId", provider.call_args.kwargs["fields"])
            for wrong in ("thread2", None):
                provider.return_value = dict(data, threadId=wrong)
                with self.subTest(wrong=wrong), self.assertRaises(RuntimeError):
                    mail_text("test-token", "CASE-1234", "msg1", "thread1")

    def test_business_mail_lookup_refuses_stale_shared_and_personal_references(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(
            os.environ, HQ_DATA_DIR=tmp, HQ_SESSION_SECRET="synthetic-case-test", GOOGLE_CLIENT_ID="test",
            GOOGLE_CLIENT_SECRET="test", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            client = app.test_client()
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db, "case-owner"), csrf="test-csrf", google_sub="case-owner")
            identifier = uuid.uuid4().hex
            fields = dict(creditor="Synthetic Supplier A", reference="CASE-1234",
                          scope="business", status="disputed", inclusion="exclude")
            save_case(identifier, uuid.uuid4().hex, 0, fields, "case-owner")
            path = "/hq/case-assistant"
            page = client.get(path + "?kind=creditor&record=" + identifier)
            self.assertEqual(page.status_code, 200)
            self.assertIn(b'name="expected_reference" value="CASE-1234"', page.data)
            record = dict(fields, id=identifier, archived=False)
            self.assertEqual(case_mail_reference("creditor", record, "CASE-1234"), "CASE-1234")
            data = dict(kind="creditor", record=identifier, action="email", csrf="test-csrf",
                        expected_reference="CASE-1234")
            with patch("hq_case_assistant.gmail._get") as provider:
                stale = client.post(path, data={**data, "expected_reference": "CASE-OLD"})
                self.assertEqual(stale.status_code, 400)
                self.assertIn(b"missing or changed", stale.data)
                other = uuid.uuid4().hex
                other_fields = dict(fields, creditor="Synthetic Supplier B", reference="case-1234")
                save_case(other, uuid.uuid4().hex, 0, other_fields, "case-owner")
                # Archiving a competing case must not make its old emails safe to match.
                save_case(other, uuid.uuid4().hex, 1, dict(other_fields, archived="yes"), "case-owner")
                for action in ("email", "read_email"):
                    blocked = client.post(path, data={**data, "action": action, "message": "msg1"})
                    self.assertEqual(blocked.status_code, 400)
                    self.assertIn(b"shared by multiple HQ records", blocked.data)
                personal = uuid.uuid4().hex
                save_case(personal, uuid.uuid4().hex, 0, dict(fields, creditor="Synthetic Personal",
                          reference="PERSONAL-5678", scope="personal"), "case-owner")
                blocked = client.post(path, data={**data, "record": personal,
                                      "expected_reference": "PERSONAL-5678"})
                self.assertEqual(blocked.status_code, 400)
                self.assertIn(b"requires a current business or guarantee case", blocked.data)
                provider.assert_not_called()
            # A customer invoice and a creditor demand may reuse the same reference.
            cross = uuid.uuid4().hex
            save_case(cross, uuid.uuid4().hex, 0, dict(fields, creditor="Synthetic Supplier C",
                      reference="CROSS-1234"), "case-owner")
            with connect() as db:
                customer, invoice = uuid.uuid4().hex, uuid.uuid4().hex
                db.execute("INSERT INTO hq_customers VALUES(?,?,?,?,?,?)",
                           (customer, None, "Synthetic customer", "", "", "2026-01-01"))
                db.execute("""INSERT INTO hq_receivables
                    (id,customer_id,work_id,invoice_ref,issue_date,due_date,amount_pence,status,memo,
                     archived,revision,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (invoice, customer, None, "CROSS-1234", "2026-01-01", "2026-01-02",
                     1000, "issued", "", 0, 1, "2026-01-01", "2026-01-01"))
            with patch("hq_case_assistant.gmail._get") as provider:
                for kind, ident in (("creditor", cross), ("invoice", invoice)):
                    blocked = client.post(path, data={**data, "kind": kind, "record": ident,
                                          "expected_reference": "CROSS-1234"})
                    self.assertEqual(blocked.status_code, 400)
                    self.assertIn(b"shared by multiple HQ records", blocked.data)
                provider.assert_not_called()

    def test_owner_evidence_pdf_arithmetic_and_reviewed_reply_never_write(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(
            os.environ, HQ_DATA_DIR=tmp, HQ_SESSION_SECRET="synthetic-case-test", GOOGLE_CLIENT_ID="test",
            GOOGLE_CLIENT_SECRET="test", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            client = app.test_client()
            self.assertEqual(client.get("/hq/case-assistant").status_code, 302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db, "case-owner"), csrf="test-csrf", google_sub="case-owner")
            identifier = uuid.uuid4().hex
            save_case(identifier, uuid.uuid4().hex, 0, dict(creditor="Synthetic Supplier",
                reference="CASE-1234", scope="business", status="disputed", inclusion="exclude", claimed_balance="50"), "case-owner")
            path = "/hq/case-assistant"
            response = client.get(path + "?kind=creditor&record=" + identifier)
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Synthetic Supplier", response.data)
            self.assertIn(b"Company case follow-through", response.data)
            self.assertIn(b"Internal check-back:", response.data)
            self.assertIn(b"Reported external date: not recorded.", response.data)
            self.assertIn("no-store", response.headers["Cache-Control"])
            data = dict(kind="creditor", record=identifier, action="draft")
            self.assertEqual(client.post(path, data=data).status_code, 403)
            review_context = re.search(rb'name="review_context" value="([0-9a-f]{64})"', response.data).group(1).decode()
            data.update(csrf="test-csrf", review_context=review_context)
            self.assertEqual(client.post(path, data=data).status_code, 400)
            missing_context = client.post(path, data={**data, "reviewed": "yes", "review_context": ""})
            self.assertEqual(missing_context.status_code, 400)
            self.assertNotIn(b'id="draftText"', missing_context.data)
            response = client.post(path, data={**data, "action": "pdf", "find": "Clause 10",
                "document": (io.BytesIO(pdf()), "synthetic.pdf")})
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Page 2", response.data)
            self.assertIn(b"administration fee 25 pounds", response.data)
            self.assertNotIn(b"Introductory terms", response.data)
            revoked = client.post(path, data={**data, "court": "yes", "reviewed": "yes"})
            self.assertEqual(revoked.status_code, 400)
            self.assertNotIn(b'id="draftText"', revoked.data)
            with patch("hq_case_assistant.gmail._get") as provider:
                wrong = {**data, "reviewed": "yes", "include_amounts": "yes",
                         "claimed_total": "500", "item_amounts": "Invoice p2 line 3 | 25"}
                self.assertEqual(client.post(path, data={**wrong, "action": "reconcile"}).status_code, 200)
                mismatched = client.post(path, data=wrong)
                self.assertEqual(mismatched.status_code, 400)
                self.assertIn(b"recorded demand for this case", mismatched.data)
                self.assertNotIn(b'id="draftText"', mismatched.data)
                good = {**data, "reviewed": "yes", "clause_page": "Clause 10, page 2",
                        "include_amounts": "yes", "claimed_total": "50", "item_amounts": "Invoice p2 line 3 | 25"}
                self.assertEqual(client.post(path, data={**good, "action": "reconcile"}).status_code, 200)
                draft = client.post(path, data=good)
                provider.assert_not_called()
            self.assertEqual(draft.status_code, 200)
            self.assertIn(b"Clause 10, page 2", draft.data)
            self.assertIn("£25.00 difference".encode(), draft.data)
            self.assertIn(b"Invoice p2 line 3", draft.data)
            self.assertIn(b"Demand exceeds entered items", draft.data)
            with connect() as db:
                self.assertEqual(db.execute("SELECT revision FROM hq_creditor_cases WHERE id=?", (identifier,)).fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_creditor_case_events").fetchone()[0], 1)
            save_case(identifier, uuid.uuid4().hex, 1, dict(creditor="Synthetic Supplier",
                reference="CASE-5678", scope="business", status="disputed", inclusion="exclude"), "case-owner")
            with patch("hq_case_assistant.gmail._get") as provider:
                stale = client.post(path, data={**data, "reviewed": "yes"})
                self.assertEqual(stale.status_code, 400)
                self.assertIn(b"Case details or evidence changed", stale.data)
                self.assertNotIn(b'id="draftText"', stale.data)
                fresh = client.get(path + "?kind=creditor&record=" + identifier)
                fresh_context = re.search(rb'name="review_context" value="([0-9a-f]{64})"', fresh.data).group(1).decode()
                self.assertNotEqual(fresh_context, review_context)
                new_draft = client.post(path, data={**data, "reviewed": "yes", "review_context": fresh_context})
                self.assertEqual(new_draft.status_code, 200)
                self.assertIn(b"CASE-5678", new_draft.data)
                provider.assert_not_called()

    def test_changed_demand_requires_current_review_and_matching_figures(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(
            os.environ, HQ_DATA_DIR=tmp, HQ_SESSION_SECRET="synthetic-case-test", GOOGLE_CLIENT_ID="test",
            GOOGLE_CLIENT_SECRET="test", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            client = app.test_client()
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db, "case-owner"), csrf="test-csrf", google_sub="case-owner")
            identifier = uuid.uuid4().hex
            fields = dict(creditor="Synthetic Supplier", reference="CASE-1234", scope="business",
                          status="disputed", inclusion="exclude", claimed_balance="50")
            save_case(identifier, uuid.uuid4().hex, 0, fields, "case-owner")
            path = "/hq/case-assistant"
            def review_context():
                page = client.get(path, query_string=dict(kind="creditor", record=identifier))
                self.assertEqual(page.status_code, 200)
                return re.search(rb'name="review_context" value="([0-9a-f]{64})"', page.data).group(1).decode()
            old_context = review_context()
            data = dict(kind="creditor", record=identifier, action="draft", csrf="test-csrf",
                        reviewed="yes", review_context=old_context, include_amounts="yes",
                        claimed_total="50", item_amounts="Synthetic invoice p1 line 1 | 25")
            self.assertEqual(client.post(path, data={**data, "action": "reconcile"}).status_code, 200)
            save_case(identifier, uuid.uuid4().hex, 1, {**fields, "claimed_balance": "75"}, "case-owner")
            with patch("hq_case_assistant.gmail._get") as provider:
                stale = client.post(path, data={**data, "claimed_total": "75"})
                self.assertEqual(stale.status_code, 400)
                self.assertIn(b"Case details or evidence changed", stale.data)
                self.assertNotIn(b'id="draftText"', stale.data)
                fresh = review_context()
                self.assertNotEqual(fresh, old_context)
                wrong = {**data, "review_context": fresh}
                self.assertEqual(client.post(path, data={**wrong, "action": "reconcile"}).status_code, 200)
                wrong_total = client.post(path, data=wrong)
                self.assertEqual(wrong_total.status_code, 400)
                self.assertIn(b"recorded demand for this case", wrong_total.data)
                self.assertNotIn(b'id="draftText"', wrong_total.data)
                self.assertNotIn(b'name="include_amounts"', wrong_total.data)
                current = {**wrong, "claimed_total": "75"}
                # Each rejected submission consumes the calculation receipt.
                for change in ({"item_amounts": "Synthetic invoice p1 line 1 | 50"},
                               {"item_amounts": "Synthetic invoice p1 line 2 | 25"},
                               {"item_amounts": ""}):
                    self.assertEqual(client.post(path, data={**current, "action": "reconcile"}).status_code, 200)
                    rejected = client.post(path, data={**current, **change})
                    self.assertEqual(rejected.status_code, 400)
                    self.assertIn(b"Check the current itemised total again", rejected.data)
                    self.assertNotIn(b'id="draftText"', rejected.data)
                    self.assertNotIn(b'name="include_amounts"', rejected.data)
                    self.assertEqual(client.post(path, data=current).status_code, 400)
                self.assertEqual(client.post(path, data={**current, "action": "reconcile"}).status_code, 200)
                self.assertEqual(review_context(), fresh)  # reopening consumes receipt
                self.assertEqual(client.post(path, data=current).status_code, 400)
                self.assertEqual(client.post(path, data={**current, "action": "reconcile"}).status_code, 200)
                with client.session_transaction() as sess:
                    earlier_token = sess["case_assistant_itemisation"]
                updated = client.post(path, data={**current, "review_request_id": "a" * 32})
                self.assertEqual(updated.status_code, 200)
                self.assertIn(b'name="review_request_id" value="' + b'a' * 32 + b'"', updated.data)
                self.assertIn(b'id="case-prepared-reply" hidden', updated.data)
                self.assertIn(b'id="case-checked-snapshot" hidden', updated.data)
                self.assertIn("£50.00 difference".encode(), updated.data)
                self.assertIn(b'id="draftText"', updated.data)
                self.assertIn(b'id="case-prepared-reply"', updated.data)
                self.assertIn(b'id="case-checked-snapshot"', updated.data)
                self.assertIn(b'data-creditor-review', updated.data)
                self.assertIn(b'/static/case-assistant-review.js', updated.data)
                self.assertNotIn(b'name="include_amounts"', updated.data)
                self.assertEqual(client.post(path, data=current).status_code, 400)
                # Model replay of the prior signed session's calculation token.
                with client.session_transaction() as sess:
                    sess["case_assistant_itemisation"] = earlier_token
                replay = client.post(path, data=current)
                self.assertEqual(replay.status_code, 400)
                self.assertIn(b"Check the current itemised total again", replay.data)
                self.assertNotIn(b'id="draftText"', replay.data)
                provider.assert_not_called()
            with connect() as db:
                self.assertEqual(db.execute("SELECT revision FROM hq_creditor_cases WHERE id=?", (identifier,)).fetchone()[0], 2)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_creditor_case_events WHERE case_id=?", (identifier,)).fetchone()[0], 2)

    def test_chaser_preserves_prior_correspondence_and_invalidates_review(self):
        from hq_creditor_cases import save_evidence, evidence_snapshot
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(
            os.environ, HQ_DATA_DIR=tmp, HQ_SESSION_SECRET="synthetic-case-test", GOOGLE_CLIENT_ID="test",
            GOOGLE_CLIENT_SECRET="test", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            client = app.test_client()
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db, "case-owner"), csrf="test-csrf", google_sub="case-owner")
            identifier = uuid.uuid4().hex
            save_case(identifier, uuid.uuid4().hex, 0, dict(creditor="Synthetic Supplier",
                reference="CASE-1234", scope="business", status="disputed", inclusion="exclude",
                claimed_balance="50"), "case-owner")
            entries = [
                dict(kind="correspondence_sent_reported", occurred_on="2025-01-01",
                     reference="Synthetic complaint 1", summary="Owner reviewed original sent complaint"),
                dict(kind="correspondence_received", occurred_on="2025-01-02",
                     reference="Synthetic acknowledgement 2", summary="Acknowledges complaint and requests evidence"),
                dict(kind="correspondence_received", occurred_on="2025-01-03",
                     reference="Synthetic chaser 3", summary="Generic chaser claims no reply"),
            ]
            operations = [uuid.uuid4().hex for _ in entries]
            path = "/hq/case-assistant"
            for op, entry in zip(operations[:2], entries[:2]):
                save_evidence(identifier, op, 1, entry, "case-owner")
            before = evidence_snapshot(identifier)
            old_page = client.get(path, query_string=dict(kind="creditor", record=identifier))
            self.assertEqual(old_page.status_code, 200)
            old_context = re.search(rb'name="review_context" value="([0-9a-f]{64})"', old_page.data).group(1).decode()
            for _ in range(2):
                save_evidence(identifier, operations[2], 1, entries[2], "case-owner")
            record, history, count = evidence_snapshot(identifier)
            self.assertEqual(record, before[0])
            self.assertEqual(record["status"], "disputed")
            self.assertEqual(count, 3)
            self.assertEqual([e["reference"] for e in history], [e["reference"] for e in reversed(entries)])
            self.assertEqual(history[1:], before[1])
            self.assertFalse(any(e["corrected"] for e in history))
            with patch("hq_case_assistant.gmail._get") as provider:
                current = client.get(path, query_string=dict(kind="creditor", record=identifier))
                self.assertEqual(current.status_code, 200)
                for entry in entries:
                    self.assertIn(entry["summary"].encode(), current.data)
                self.assertNotIn(b"Hold reported, not independently confirmed.", current.data)
                self.assertNotIn(b"Closure reported;", current.data)
                stale = client.post(path, data=dict(kind="creditor", record=identifier,
                    action="draft", csrf="test-csrf", reviewed="yes", review_context=old_context))
                self.assertEqual(stale.status_code, 400)
                self.assertIn(b"Case details or evidence changed", stale.data)
                self.assertNotIn(b'id="draftText"', stale.data)
                provider.assert_not_called()
            with connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_creditor_cases").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_creditor_case_events").fetchone()[0], 1)

            # A bounded recent-notes preview must not imply that prior engagement disappeared.
            for day in range(4, 11):
                save_evidence(identifier, uuid.uuid4().hex, 1,
                    dict(kind="correspondence_received", occurred_on=f"2025-01-{day:02d}",
                         reference=f"Synthetic chaser {day}", summary="Another generic chaser"), "case-owner")
            with patch("hq_case_assistant.gmail._get") as provider:
                page = client.get(path, query_string=dict(kind="creditor", record=identifier))
                self.assertEqual(page.status_code, 200)
                self.assertIn(b"Showing 8 of 10 recorded evidence entries", page.data)
                self.assertIn(b"Earlier correspondence and evidence requests may still need action.", page.data)
                self.assertNotIn(b"Acknowledges complaint and requests evidence", page.data)
                provider.assert_not_called()
            record, history, count = evidence_snapshot(identifier)
            self.assertEqual(count, 10)
            self.assertEqual(record["status"], "disputed")
            self.assertIn("Synthetic acknowledgement 2", [event["reference"] for event in history])
            self.assertIn("Synthetic complaint 1", [event["reference"] for event in history])

    def test_case_route_rejects_malformed_csrf_before_case_read(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(
            os.environ, HQ_DATA_DIR=tmp, HQ_SESSION_SECRET="synthetic-case-test", GOOGLE_CLIENT_ID="test",
            GOOGLE_CLIENT_SECRET="test", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            client = app.test_client()
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db, "case-owner"), csrf="test-csrf", google_sub="case-owner")
            with patch("hq_case_assistant.storage_ready", return_value=True), patch(
                "hq_case_assistant.lists") as lists, patch(
                "hq_case_assistant.evidence_snapshot") as evidence, patch(
                "hq_case_assistant.gmail._get") as provider:
                for token in ("£", "", "wrong"):
                    response = client.post("/hq/case-assistant", data=dict(
                        kind="creditor", record="a" * 32, action="draft", csrf=token, reviewed="yes"))
                    self.assertEqual(response.status_code, 403)
                    self.assertNotIn(b'id="draftText"', response.data)
                lists.assert_not_called()
                evidence.assert_not_called()
                provider.assert_not_called()

    def test_case_route_rejects_nonowner_and_expired_sessions_before_reading(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(
            os.environ, HQ_DATA_DIR=tmp, HQ_SESSION_SECRET="synthetic-case-test", GOOGLE_CLIENT_ID="test",
            GOOGLE_CLIENT_SECRET="test", HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid"), app.app_context():
            client = app.test_client()
            path = "/hq/case-assistant"
            identifier = "a" * 32
            with auth_db() as db:
                owner_sid = issue_session(db, "case-owner")
                nonowner_sid = issue_session(db, "case-nonowner")
                db.execute("UPDATE sessions SET email=? WHERE id=?", ("staff@example.invalid", nonowner_sid))
                expired_sid = issue_session(db, "case-expired")
                db.execute("UPDATE sessions SET expires=0 WHERE id=?", (expired_sid,))
            with patch("hq_case_assistant.lists") as lists, patch(
                "hq_case_assistant.evidence_snapshot") as evidence, patch(
                "hq_case_assistant.gmail._get") as provider:
                for sid in (None, nonowner_sid, expired_sid, "nonexistent-session"):
                    with client.session_transaction() as sess:
                        sess.clear()
                        if sid:
                            sess.update(hq_sid=sid, csrf="test-csrf")
                    for response in (
                        client.get(path + "?kind=creditor&record=" + identifier),
                        client.post(path, data=dict(kind="creditor", record=identifier,
                            csrf="test-csrf", action="email", expected_reference="CASE-1234")),
                    ):
                        self.assertEqual(response.status_code, 302)
                        self.assertNotIn(b"Company case follow-through", response.data)
                lists.assert_not_called()
                evidence.assert_not_called()
                provider.assert_not_called()
            with client.session_transaction() as sess:
                sess.clear()
                sess.update(hq_sid=owner_sid, csrf="test-csrf", google_sub="case-owner")
            record = dict(id=identifier, creditor="Synthetic supplier", reference="CASE-1234",
                scope="business", status="hold_requested", revision=1, claimed_balance=None,
                evidence="Synthetic evidence only", last_confirmed="2026-12-14",
                deadline_date="", review_date="", archived=False)
            with patch("hq_case_assistant.storage_ready", return_value=True), patch(
                "hq_case_assistant.lists", return_value=([], [])), patch(
                "hq_case_assistant.evidence_snapshot", return_value=(record, [], 0)):
                result = client.get(path + "?kind=creditor&record=" + identifier)
                self.assertEqual(result.status_code, 200)
                self.assertIn(b"Company case follow-through", result.data)
                self.assertIn(b"Hold requested, not confirmed.", result.data)
                self.assertIn("no-store", result.headers["Cache-Control"])
            with client.session_transaction() as sess:
                sess.clear()
            public = client.get("/book", follow_redirects=True)
            self.assertEqual(public.status_code, 200)
            self.assertNotIn(b"Company case follow-through", public.data)
            self.assertNotIn(b"Synthetic evidence only", public.data)
