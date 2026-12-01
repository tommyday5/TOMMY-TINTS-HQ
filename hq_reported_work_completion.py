"""Private owner-reported completion date evidence, separate from lifecycle and receipts."""
from contextlib import closing
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
import re
import secrets
import sqlite3

from flask import abort, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_core_records import _schema
from hq_work_progress import _actor_fingerprint

HEX = re.compile(r"[0-9a-f]{32}\Z")


def tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_reported_work_completion (
        seq INTEGER PRIMARY KEY, work_id TEXT NOT NULL REFERENCES hq_work_records(id),
        work_revision INTEGER NOT NULL, reported_day TEXT, evidence TEXT NOT NULL,
        operation TEXT NOT NULL UNIQUE, actor TEXT NOT NULL, recorded_at TEXT NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS hq_reported_work_completion_work
        ON hq_reported_work_completion(work_id,seq)""")


def current(db, work_id):
    return db.execute("""SELECT * FROM hq_reported_work_completion
        WHERE work_id=? ORDER BY seq DESC LIMIT 1""", (work_id,)).fetchone()


def work(db, work_id):
    return db.execute("""SELECT w.id,w.kind,w.status,w.revision,w.service,
        COALESCE(a.is_archived,0) archived FROM hq_work_records w
        LEFT JOIN hq_work_archive_state a ON a.work_id=w.id WHERE w.id=?""",
        (work_id,)).fetchone()


def uk_today():
    return datetime.now(ZoneInfo("Europe/London")).date()


def save(db, work_id, revision, head, day, evidence, op, actor, today):
    if not HEX.fullmatch(work_id) or not HEX.fullmatch(op):
        raise ValueError("Exact work and operation identifiers required.")
    if type(revision) is not int or revision < 0 or type(head) is not int or head < 0:
        raise ValueError("Invalid revision.")
    evidence = evidence.strip()
    if not 1 <= len(evidence) <= 500 or any(ord(c)<32 or ord(c)==127 for c in evidence):
        raise ValueError("Enter a source reference or reason for clearing the date.")
    day = day.strip() or None
    if day is not None:
        try:
            parsed = date.fromisoformat(day)
            if parsed.isoformat() != day or parsed > today:
                raise ValueError()
        except ValueError:
            raise ValueError("Enter an actual reported completion date no later than today.") from None
    row = work(db, work_id)
    if not row or row["kind"] != "job" or row["status"] != "completed" or row["archived"]:
        raise ValueError("Select an active completed job; restore an archived job before editing.")
    old = current(db, work_id)
    prior = db.execute("SELECT * FROM hq_reported_work_completion WHERE operation=?", (op,)).fetchone()
    if prior:
        if (old and old["seq"] == prior["seq"] and row["revision"] == revision
                and (prior["work_id"],prior["work_revision"],prior["reported_day"],prior["evidence"],prior["actor"])
                == (work_id,revision,day,evidence,actor)):
            return
        raise ValueError("Operation already used or superseded; reload.")
    if row["revision"] != revision or (old["seq"] if old else 0) != head:
        raise ValueError("Job or reported date changed; reload and review.")
    if day is None and (not old or old["reported_day"] is None):
        raise ValueError("No reported date to clear.")
    db.execute("""INSERT INTO hq_reported_work_completion
        (work_id,work_revision,reported_day,evidence,operation,actor,recorded_at)
        VALUES(?,?,?,?,?,?,?)""",(work_id,revision,day,evidence,op,actor,
        datetime.now(timezone.utc).isoformat()))


def register(bp):
    @bp.route("/hq/work/<work_id>/reported-completion", methods=["GET","POST"])
    @required
    def reported_work_completion(work_id):
        if not HEX.fullmatch(work_id):
            abort(404)
        if not storage_ready():
            abort(503)
        error = None
        status = 200
        if request.method == "POST":
            request.max_content_length = 4096
            f = request.form
            csrf = session.get("csrf")
            if not csrf or not secrets.compare_digest(f.get("csrf",""),csrf):
                abort(403)
            try:
                if f.get("confirm") != "yes":
                    raise ValueError("Explicit confirmation required.")
                action = f.get("action")
                if action not in ("save","clear") or (action=="save" and not f.get("day","").strip()):
                    raise ValueError("Select save with a date, or explicitly clear.")
                with closing(connect()) as db, db:
                    _schema(db)
                    tables(db)
                    db.commit()
                    db.execute("BEGIN IMMEDIATE")
                    save(db,work_id,int(f.get("revision","")),int(f.get("head","")),
                         f.get("day","") if action=="save" else "", f.get("evidence",""),
                         f.get("operation",""),_actor_fingerprint(session.get("google_sub","")),uk_today())
                return redirect("/hq/work/"+work_id+"/reported-completion",303)
            except ValueError as exc:
                error,status = str(exc),400
            except (sqlite3.Error,OSError):
                abort(503)
        try:
            with closing(connect()) as db, db:
                _schema(db)
                tables(db)
                db.commit()
                db.execute("BEGIN")
                row = work(db,work_id)
                if not row or row["kind"]!="job" or row["status"]!="completed":
                    abort(404)
                old = current(db,work_id)
                history = db.execute("""SELECT reported_day,evidence,recorded_at FROM hq_reported_work_completion
                    WHERE work_id=? ORDER BY seq DESC LIMIT 50""",(work_id,)).fetchall()
        except (sqlite3.Error,OSError):
            abort(503)
        return render_template("hq_reported_work_completion.html",work=row,current=old,history=history,
            today=uk_today().isoformat(),operation=secrets.token_hex(16),csrf=session.get("csrf",""),
            error=error),status,{"Cache-Control":"no-store"}
