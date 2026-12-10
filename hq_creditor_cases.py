"""Private, versioned creditor case planning. No provider writes or debt admission.

Amounts and arrangement status are owner observations, not verified liability,
payment, affordability calculation or legal conclusion. Historical Sheets
records stay separate until an explicitly approved mapping and reconciliation.
"""
from contextlib import closing
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
import json
import re
import secrets
import sqlite3
import uuid

from flask import abort, redirect, render_template, request, session, url_for
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_work_progress import _actor_fingerprint

ID = re.compile(r"[0-9a-f]{32}\Z")
GBP = re.compile(r"[0-9]{1,7}(?:\.[0-9]{1,2})?\Z")
SCOPES = ("unknown", "business", "personal", "joint_or_guarantee")
STATUSES = ("unreviewed", "disputed", "arrangement_proposed", "arrangement_reported",
            "hold_requested", "hold_reported", "closed_reported")
INCLUSION = ("unknown", "include", "exclude")
AMOUNTS = ("claimed_balance", "current_monthly", "proposed_monthly", "committed_monthly")
TEXT = {"creditor": 160, "reference": 120, "evidence": 160, "notes": 500}
DEADLINE_FIELDS = ("deadline_date", "deadline_action", "deadline_reference")

SCOPE_LABELS = {
    "business": "Company debts",
    "personal": "Personal debts",
    "joint_or_guarantee": "Joint or guarantee review",
    "unknown": "Liability not confirmed",
}


def _desk_sections(records):
    today = datetime.now(ZoneInfo("Europe/London")).date().isoformat()
    groups = {scope: [] for scope in SCOPE_LABELS}
    reviews = []
    archived = []
    for case in records:
        if case["archived"] or case["status"] == "closed_reported":
            archived.append(case)
            continue
        groups.get(case["scope"], groups["unknown"]).append(case)
        when = case.get("review_date")
        if when:
            reviews.append(dict(case, review_label="Review overdue" if when < today else
                                "Review today" if when == today else "Review upcoming"))
    reviews.sort(key=lambda case: (case["review_date"], case["id"]))
    return groups, reviews, archived



def _tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_creditor_cases (
        id TEXT PRIMARY KEY, revision INTEGER NOT NULL, identity TEXT NOT NULL,
        state TEXT NOT NULL, archived INTEGER NOT NULL CHECK(archived IN (0,1)),
        updated_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS hq_creditor_case_events (
        operation_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES hq_creditor_cases(id),
        revision INTEGER NOT NULL, actor TEXT NOT NULL, state TEXT NOT NULL,
        created_at TEXT NOT NULL, UNIQUE(case_id,revision))""")


def _amount(raw):
    if raw == "":
        return None
    if not isinstance(raw, str) or not GBP.fullmatch(raw):
        raise ValueError("Use pounds and up to two decimal places, or leave unknown.")
    whole, _, decimal = raw.partition(".")
    return int(whole)*100 + int((decimal+"00")[:2])


def _fields(form):
    state = {}
    for key, limit in TEXT.items():
        value = form.get(key, "")
        if (not isinstance(value, str) or len(value.strip()) > limit
                or any(ord(c) < 32 or ord(c) == 127 for c in value)):
            raise ValueError("Check text length and characters.")
        state[key] = value.strip()
    if not state["creditor"]:
        raise ValueError("Creditor name is required.")
    for key, options in (("scope", SCOPES), ("status", STATUSES), ("inclusion", INCLUSION)):
        value = form.get(key, "")
        if value not in options:
            raise ValueError("Choose a valid case scope, status and affordability treatment.")
        state[key] = value
    for key in AMOUNTS:
        state[key] = _amount(form.get(key, ""))
    for key in ("review_date", "last_confirmed"):
        value = form.get(key, "")
        if value:
            if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                raise ValueError("Use a valid date.")
            date.fromisoformat(value)
        state[key] = value
    deadline = form.get("deadline_date", "")
    action = form.get("deadline_action", "").strip()
    source = form.get("deadline_reference", "").strip()
    if deadline or action or source:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", deadline):
            raise ValueError("Enter the reported deadline date.")
        date.fromisoformat(deadline)
        for value in (action, source):
            if not value or len(value) > 160 or any(ord(c) < 32 or ord(c) == 127 for c in value):
                raise ValueError("Enter the deadline action and its original evidence reference.")
        state.update(deadline_date=deadline, deadline_action=action, deadline_reference=source)
    archived = form.get("archived", "")
    if archived not in ("", "yes"):
        raise ValueError("Invalid archive flag.")
    state["archived"] = archived == "yes"
    return state


def _norm(value):
    return " ".join(value.casefold().split())


def _identity(state):
    return json.dumps([_norm(state["creditor"]), _norm(state["reference"]), state["scope"]])


def _collision(db, identifier, state):
    # Missing references and unknown scopes are ambiguous. Never silently
    # create a second case or merge an archived one on a fuzzy match.
    name, ref, scope = json.loads(_identity(state))
    for row in db.execute("SELECT id,identity FROM hq_creditor_cases WHERE id<>?", (identifier,)):
        other_name, other_ref, other_scope = json.loads(row["identity"])
        # The same creditor/reference must not be counted twice across scopes.
        if name == other_name and (not ref or not other_ref or ref == other_ref):
            raise ValueError("Possible duplicate creditor case (including archives). Review the existing case.")


def save_case(identifier, operation, revision, form, owner, *, sheet_transfer=False):
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    if (not isinstance(identifier, str) or not ID.fullmatch(identifier)
            or not isinstance(operation, str) or not ID.fullmatch(operation)
            or type(revision) is not int or not 0 <= revision < 2**63-1):
        raise ValueError("Invalid case or revision.")
    state = _fields(form)
    serialized = json.dumps(state, sort_keys=True, ensure_ascii=True)
    actor = _actor_fingerprint(owner)
    with closing(connect()) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        _tables(db)
        db.execute("BEGIN IMMEDIATE")
        old_event = db.execute("SELECT * FROM hq_creditor_case_events WHERE operation_id=?", (operation,)).fetchone()
        if old_event:
            if (old_event["case_id"], old_event["revision"], old_event["state"], old_event["actor"]) != (
                    identifier, revision+1, serialized, actor):
                raise ValueError("Operation already used with different details.")
            return
        old = db.execute("SELECT revision,state FROM hq_creditor_cases WHERE id=?", (identifier,)).fetchone()
        if (old["revision"] if old else 0) != revision:
            raise ValueError("Case changed elsewhere. Reload before saving.")
        if old and json.loads(old["state"]).get("deadline_date") and not all(k in form for k in DEADLINE_FIELDS):
            raise ValueError("Reload the case before editing its existing deadline.")
        if old is None and state["archived"]:
            raise ValueError("Save a new case before archiving it.")
        _collision(db, identifier, state)
        if sheet_transfer:
            # Recheck within the existing case transaction, including archives.
            # A newly arrived same-name or reference candidate requires review.
            from hq_creditor_sheet_review import _name, _same_reference
            if revision != 0 or old or not state['reference'] or state['scope'] not in ('business', 'personal'):
                raise ValueError('Transfer must create a reviewed new identity.')
            for candidate in db.execute('SELECT state FROM hq_creditor_cases'):
                other = json.loads(candidate['state'])
                if (_name(other['creditor']) == _name(state['creditor'])
                        or _same_reference(other['reference'], state['reference'])):
                    raise ValueError('New possible overlap. Refresh and review the existing case.')
        now = datetime.now(timezone.utc).isoformat()
        if old:
            db.execute("UPDATE hq_creditor_cases SET revision=?,identity=?,state=?,archived=?,updated_at=? WHERE id=?",
                       (revision+1, _identity(state), serialized, int(state["archived"]), now, identifier))
        else:
            db.execute("INSERT INTO hq_creditor_cases VALUES(?,?,?,?,?,?)",
                       (identifier, revision+1, _identity(state), serialized, 0, now))
        db.execute("INSERT INTO hq_creditor_case_events VALUES(?,?,?,?,?,?)",
                   (operation, identifier, revision+1, actor, serialized, now))


def _record(row):
    return dict(json.loads(row["state"]), id=row["id"], revision=row["revision"], updated_at=row["updated_at"])


def snapshot(identifier=""):
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    if identifier and not ID.fullmatch(identifier):
        raise ValueError("Invalid case reference.")
    with closing(connect()) as db, db:
        _tables(db)
        db.execute("BEGIN")
        records = [_record(r) for r in db.execute(
            "SELECT * FROM hq_creditor_cases ORDER BY archived,updated_at DESC,id LIMIT 250")]
        count = db.execute("SELECT COUNT(*) FROM hq_creditor_cases").fetchone()[0]
        if not identifier:
            return records, count, None, [], 0
        row = db.execute("SELECT * FROM hq_creditor_cases WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise LookupError("Case not found.")
        history = [dict(revision=r["revision"], created_at=r["created_at"], state=json.loads(r["state"]))
                   for r in db.execute("SELECT * FROM hq_creditor_case_events WHERE case_id=? ORDER BY revision DESC LIMIT 100",
                                       (identifier,))]
        return records, count, _record(row), history, row["revision"]



def deadline_queue():
    """Current reported deadlines, including archives, independent of case list cap."""
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    today = datetime.now(ZoneInfo("Europe/London")).date().isoformat()
    with closing(connect()) as db, db:
        _tables(db)
        db.execute("BEGIN")
        rows = []
        for row in db.execute("SELECT * FROM hq_creditor_cases"):
            case = _record(row)
            deadline = case.get("deadline_date")
            if deadline:
                case["deadline_label"] = ("Date passed" if deadline < today else
                                          "Due today" if deadline == today else "Upcoming")
                rows.append(case)
        rows.sort(key=lambda r: (r["deadline_date"], r["id"]))
        return rows[:250], len(rows)


EVIDENCE_KINDS = ("correspondence_received", "correspondence_sent_reported",
                  "document_received", "phone_call_reported", "owner_review",
                  "correction")


def _evidence_tables(db):
    _tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_creditor_evidence_log (
        id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES hq_creditor_cases(id),
        case_revision INTEGER NOT NULL, actor TEXT NOT NULL, kind TEXT NOT NULL,
        occurred_on TEXT NOT NULL, reference TEXT NOT NULL, summary TEXT NOT NULL,
        corrects_id TEXT REFERENCES hq_creditor_evidence_log(id),
        created_at TEXT NOT NULL, UNIQUE(corrects_id))""")
    db.execute("""CREATE INDEX IF NOT EXISTS hq_creditor_evidence_case_date
        ON hq_creditor_evidence_log(case_id,occurred_on,created_at)""")


def _evidence_fields(form):
    kind = form.get("kind", "")
    if kind not in EVIDENCE_KINDS:
        raise ValueError("Choose an evidence type.")
    occurred = form.get("occurred_on", "")
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", occurred):
        raise ValueError("Enter the actual event date.")
    if date.fromisoformat(occurred) > datetime.now(timezone.utc).date():
        raise ValueError("Evidence cannot describe a future event.")
    values = []
    for key, limit in (("reference", 160), ("summary", 1000)):
        value = form.get(key, "").strip()
        if not value or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Enter an evidence reference and a short factual summary.")
        values.append(value)
    corrects = form.get("corrects_id", "")
    if (kind == "correction") != bool(corrects) or (corrects and not ID.fullmatch(corrects)):
        raise ValueError("A correction must identify the earlier entry.")
    return kind, occurred, *values, corrects or None


def save_evidence(case_id, operation, revision, form, owner, *, letter_identity=None):
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    if (not ID.fullmatch(case_id) or not ID.fullmatch(operation)
            or type(revision) is not int or not 1 <= revision < 2**63-1):
        raise ValueError("Invalid case, operation or revision.")
    kind, occurred, reference, summary, corrects = _evidence_fields(form)
    actor = _actor_fingerprint(owner)
    with closing(connect()) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        _evidence_tables(db)
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM hq_creditor_evidence_log WHERE id=?", (operation,)).fetchone()
        expected = (case_id, revision, actor, kind, occurred, reference, summary, corrects)
        if old:
            if tuple(old[k] for k in ("case_id", "case_revision", "actor", "kind",
                    "occurred_on", "reference", "summary", "corrects_id")) != expected:
                raise ValueError("Operation already used with different evidence.")
            return
        case = db.execute("SELECT revision,archived FROM hq_creditor_cases WHERE id=?", (case_id,)).fetchone()
        if not case:
            raise LookupError("Case not found.")
        if case["revision"] != revision or case["archived"]:
            raise ValueError("Case changed or is archived. Reload or reopen before adding evidence.")
        if letter_identity is not None:
            # Recheck the proposal inside the same transaction as the evidence append.
            from hq_creditor_letter_review import match_letter
            records = [_record(r) for r in db.execute(
                "SELECT * FROM hq_creditor_cases ORDER BY archived,updated_at DESC,id LIMIT 250")]
            count = db.execute("SELECT COUNT(*) FROM hq_creditor_cases").fetchone()[0]
            match, _ = match_letter(letter_identity, records, count)
            if not match or match["id"] != case_id or match["revision"] != revision:
                raise ValueError("Letter identity changed. Review again.")
            if db.execute("""SELECT 1 FROM hq_creditor_evidence_log
                    WHERE case_id=? AND occurred_on=? AND reference=? AND kind IN
                    ('document_received','correspondence_received')""",
                    (case_id, occurred, reference)).fetchone():
                raise ValueError("Possible duplicate letter evidence. Review the timeline.")
        if corrects:
            target = db.execute("SELECT case_id FROM hq_creditor_evidence_log WHERE id=?", (corrects,)).fetchone()
            if not target or target["case_id"] != case_id:
                raise ValueError("Correction must refer to evidence on this case.")
            if db.execute("SELECT 1 FROM hq_creditor_evidence_log WHERE corrects_id=?", (corrects,)).fetchone():
                raise ValueError("This entry already has a correction. Review the latest entry.")
        db.execute("""INSERT INTO hq_creditor_evidence_log
            (id,case_id,case_revision,actor,kind,occurred_on,reference,summary,corrects_id,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (operation, *expected, datetime.now(timezone.utc).isoformat()))


def evidence_snapshot(case_id):
    if not storage_ready():
        raise RuntimeError("Persistent storage required.")
    if not ID.fullmatch(case_id):
        raise ValueError("Invalid case reference.")
    with closing(connect()) as db, db:
        _evidence_tables(db)
        db.execute("BEGIN")
        case = db.execute("SELECT * FROM hq_creditor_cases WHERE id=?", (case_id,)).fetchone()
        if not case:
            raise LookupError("Case not found.")
        count = db.execute("SELECT COUNT(*) FROM hq_creditor_evidence_log WHERE case_id=?", (case_id,)).fetchone()[0]
        events = [dict(r) for r in db.execute("""SELECT e.id,e.kind,e.occurred_on,e.reference,e.summary,
            e.corrects_id,e.created_at,e.case_revision,
            EXISTS(SELECT 1 FROM hq_creditor_evidence_log c WHERE c.corrects_id=e.id) AS corrected
            FROM hq_creditor_evidence_log e WHERE e.case_id=?
            ORDER BY e.occurred_on DESC,e.created_at DESC,e.id LIMIT 250""", (case_id,))]
        return _record(case), events, count


def register(bp):
    from hq_creditor_sheet_review import register as register_sheet_review
    register_sheet_review(bp)
    from hq_creditor_letter_review import register as register_letter_review
    register_letter_review(bp)
    from hq_asset_register import register as register_assets
    register_assets(bp)
    from hq_contract_reviews import register as register_contract_reviews
    register_contract_reviews(bp)
    @bp.route("/hq/finance/creditors", methods=["GET", "POST"])
    @required
    def creditor_cases():
        error = None
        code = 200
        identifier = request.args.get("case", "")
        if request.method == "POST":
            if request.content_length is None or request.content_length > 8192:
                abort(413)
            csrf = session.get("csrf")
            if not csrf or not secrets.compare_digest(request.form.get("csrf", ""), csrf):
                abort(403)
            if request.form.get("confirm") != "yes":
                error, code = "Confirm that these are owner-reported details, not a verified payment or legal admission.", 400
            else:
                try:
                    revision = request.form.get("revision", "")
                    if not re.fullmatch(r"[0-9]{1,19}", revision):
                        raise ValueError("Invalid revision.")
                    save_case(request.form.get("id", ""), request.form.get("operation", ""),
                              int(revision), request.form, session.get("google_sub"))
                    response = redirect(url_for(".creditor_cases", case=request.form["id"], saved="1"), 303)
                    response.headers["Cache-Control"] = "no-store"
                    return response
                except ValueError as exc:
                    error, code = str(exc), 409
                except (sqlite3.Error, RuntimeError, OSError):
                    error, code = "Persistent finance storage unavailable; save not confirmed.", 503
        try:
            records, count, selected, history, history_count = snapshot(identifier)
            deadlines, deadline_count = deadline_queue()
        except LookupError:
            abort(404)
        except ValueError:
            abort(400)
        except (sqlite3.Error, RuntimeError, OSError):
            return "Persistent creditor storage unavailable.", 503, {"Cache-Control": "no-store"}
        if selected is None:
            selected = dict(id=uuid.uuid4().hex, revision=0, creditor="", reference="", scope="unknown",
                            status="unreviewed", inclusion="unknown", archived=False, evidence="", notes="",
                            review_date="", last_confirmed="", **{key:None for key in AMOUNTS})
        groups, reviews, archived = _desk_sections(records)
        return render_template("hq_creditor_cases.html", records=records, count=count, selected=selected,
                               groups=groups, reviews=reviews, archived=archived, scope_labels=SCOPE_LABELS,
                               history=history, history_count=history_count, deadlines=deadlines, deadline_count=deadline_count,
                               scopes=SCOPES, statuses=STATUSES,
                               inclusions=INCLUSION, amounts=AMOUNTS, csrf=session.get("csrf", ""),
                               operation=uuid.uuid4().hex, error=error, saved=request.args.get("saved")=="1"), code, {"Cache-Control":"no-store"}


    @bp.route("/hq/finance/creditors/<case_id>/evidence", methods=["GET", "POST"])
    @required
    def creditor_evidence(case_id):
        error, code = None, 200
        if request.method == "POST":
            if request.content_length is None or request.content_length > 8192:
                abort(413)
            csrf = session.get("csrf")
            if not csrf or not secrets.compare_digest(request.form.get("csrf", ""), csrf):
                abort(403)
            if request.form.get("confirm") != "yes":
                error, code = "Confirm this is an owner-reported evidence entry only.", 400
            else:
                try:
                    revision = request.form.get("revision", "")
                    if not re.fullmatch(r"[0-9]{1,19}", revision):
                        raise ValueError("Invalid revision.")
                    save_evidence(case_id, request.form.get("operation", ""), int(revision),
                                  request.form, session.get("google_sub"))
                    response = redirect(url_for(".creditor_evidence", case_id=case_id, saved="1"), 303)
                    response.headers["Cache-Control"] = "no-store"
                    return response
                except ValueError as exc:
                    error, code = str(exc), 409
                except LookupError:
                    abort(404)
                except (sqlite3.Error, RuntimeError, OSError):
                    return "Persistent evidence storage unavailable; save not confirmed.", 503, {"Cache-Control":"no-store"}
        try:
            case, events, count = evidence_snapshot(case_id)
        except LookupError:
            abort(404)
        except ValueError:
            abort(400)
        except (sqlite3.Error, RuntimeError, OSError):
            return "Persistent evidence storage unavailable.", 503, {"Cache-Control":"no-store"}
        return render_template("hq_creditor_evidence.html", case=case, events=events, count=count,
                               kinds=EVIDENCE_KINDS, csrf=session.get("csrf", ""),
                               operation=uuid.uuid4().hex, error=error,
                               saved=request.args.get("saved") == "1"), code, {"Cache-Control":"no-store"}
