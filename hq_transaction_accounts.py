"""Explicit owner-reported account attribution, not bank authentication."""
from contextlib import closing
from datetime import datetime, timezone
import re
import secrets
import sqlite3

from flask import abort, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_statement_evidence import schema as statement_schema
from hq_work_progress import _actor_fingerprint

HEX = re.compile(r"[0-9a-f]{32}\Z")


def tables(db):
    statement_schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS finance_transaction_accounts (
        transaction_id TEXT NOT NULL, revision INTEGER NOT NULL,
        transaction_revision INTEGER NOT NULL, account_ref TEXT,
        reason TEXT NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY(transaction_id, revision))""")


def current(db, ref):
    row = db.execute("""SELECT * FROM finance_transaction_accounts
        WHERE transaction_id=? ORDER BY revision DESC LIMIT 1""", (ref,)).fetchone()
    return dict(row) if row else None


def accounts(db):
    return [r[0] for r in db.execute("""SELECT DISTINCT s.account_ref
        FROM finance_statement_evidence s
        LEFT JOIN finance_statement_withdrawals w ON w.batch_id=s.id
        WHERE w.batch_id IS NULL ORDER BY s.account_ref""")]


def active_record(db, ref):
    from hq_native_finance import transaction_archived
    row = db.execute("SELECT * FROM finance_transactions WHERE id=?", (ref,)).fetchone()
    if row is None or transaction_archived(db, ref):
        return None
    return dict(row)


def set_account(db, ref, transaction_revision, revision, account, reason, operation, actor):
    if not HEX.fullmatch(ref) or not HEX.fullmatch(operation):
        raise ValueError("Choose an exact transaction and operation.")
    if type(transaction_revision) is not int or type(revision) is not int or revision < 0:
        raise ValueError("Exact revisions required.")
    reason = reason.strip()
    if not 1 <= len(reason) <= 500:
        raise ValueError("Provide a reason.")
    record = active_record(db, ref)
    if not record or record["revision"] != transaction_revision:
        raise ValueError("Transaction changed; reload.")
    old = current(db, ref)
    prior = db.execute("SELECT * FROM finance_transaction_accounts WHERE operation=?", (operation,)).fetchone()
    if prior:
        if (old and old["operation"] == operation and prior["actor"] == actor
                and prior["transaction_id"] == ref and prior["revision"] == revision + 1
                and prior["transaction_revision"] == transaction_revision
                and prior["account_ref"] == account and prior["reason"] == reason):
            return
        raise ValueError("Operation already used or superseded.")
    if (old["revision"] if old else 0) != revision:
        raise ValueError("Account assignment changed; reload.")
    if account is not None and account not in accounts(db):
        raise ValueError("Choose an account from active retained statement evidence.")
    if account is None and (old is None or old["account_ref"] is None):
        raise ValueError("No account to clear.")
    db.execute("""INSERT INTO finance_transaction_accounts
        (transaction_id,revision,transaction_revision,account_ref,reason,operation,actor,created_at)
        VALUES(?,?,?,?,?,?,?,?)""",
        (ref,revision+1,transaction_revision,account,reason,operation,actor,
         datetime.now(timezone.utc).isoformat()))


def scope_allows(record, assignment, account):
    if not assignment or assignment["account_ref"] is None:
        return True
    return (assignment["transaction_revision"] == record["revision"]
            and assignment["account_ref"] == account)


def register(bp):
    @bp.route("/hq/finance/transaction-accounts", methods=["GET","POST"])
    @required
    def transaction_accounts():
        if not storage_ready():
            abort(503)
        from hq_native_finance import schema, ACTIVE_TRANSACTION_SQL
        ref = request.args.get("transaction", "")
        if ref and not HEX.fullmatch(ref):
            abort(404)
        error = None
        status = 200
        try:
            with closing(connect()) as db, db:
                schema(db)
                tables(db)
                db.commit()
                db.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")
                if request.method == "POST":
                    request.max_content_length = 4096
                    csrf, actor = session.get("csrf"), session.get("google_sub")
                    if not csrf or not actor or not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    ref = request.form.get("transaction","")
                    if not HEX.fullmatch(ref):
                        abort(404)
                    try:
                        if request.form.get("confirm") != "yes":
                            raise ValueError("Explicit confirmation required.")
                        action = request.form.get("action")
                        if action not in ("assign","clear"):
                            raise ValueError("Unknown action.")
                        account = request.form.get("account") if action == "assign" else None
                        if action == "assign" and not account:
                            raise ValueError("Choose an account.")
                        set_account(db,ref,int(request.form.get("transaction_revision","")),
                                    int(request.form.get("revision","")),account,
                                    request.form.get("reason",""),request.form.get("operation",""),
                                    _actor_fingerprint(actor))
                        return "",303,{"Location":"/hq/finance/transaction-accounts?transaction="+ref,
                                       "Cache-Control":"no-store"}
                    except (ValueError,TypeError,OverflowError):
                        error = "Assignment not saved. Check the account, reason, confirmation and current revisions."
                        status = 409
                selected = active_record(db,ref) if ref else None
                if ref and selected is None:
                    abort(404)
                rows = [dict(row) for row in db.execute("SELECT t.* FROM finance_transactions t WHERE "
                    + ACTIVE_TRANSACTION_SQL + " ORDER BY day DESC,id LIMIT 200")]
                available = accounts(db)
                assignment = current(db,ref) if selected else None
                history = [dict(row) for row in db.execute("""SELECT * FROM finance_transaction_accounts
                    WHERE transaction_id=? ORDER BY revision DESC LIMIT 100""",(ref,))] if selected else []
        except (sqlite3.Error,OSError):
            return "Persistent finance storage unavailable.",503,{"Cache-Control":"no-store"}
        return render_template("finance_transaction_accounts.html",rows=rows,selected=selected,
            assignment=assignment,history=history,accounts=available,error=error,
            csrf=session.get("csrf",""),operation=secrets.token_hex(16)),status,{"Cache-Control":"no-store"}
