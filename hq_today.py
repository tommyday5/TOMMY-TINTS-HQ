"""Private owner checklist. Completion never executes an underlying action."""
import re
import secrets
import uuid
from contextlib import closing
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, render_template, request, session, url_for

from assistant_task_store import connect
from hq_auth import required

today_board = Blueprint("today_board", __name__)
LONDON = ZoneInfo("Europe/London")
NO_STORE = {"Cache-Control": "no-store"}


def _connect():
    db = connect()
    db.execute("""CREATE TABLE IF NOT EXISTS owner_checklist (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, due TEXT, urgent INTEGER NOT NULL,
        state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','waiting','done')),
        revision INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL,
        completed TEXT
    )""")
    return db


def _render(day, notice=None, status=200):
    with closing(_connect()) as db:
        active = db.execute("""SELECT * FROM owner_checklist WHERE state!='done'
            ORDER BY (due IS NULL), due, urgent DESC, created, id""").fetchall()
        done = db.execute("""SELECT * FROM owner_checklist WHERE state='done'
            ORDER BY completed DESC, id DESC LIMIT 20""").fetchall()
    due, waiting, later = [], [], []
    for task in active:
        if task["state"] == "waiting" and (not task["due"] or task["due"] > day):
            waiting.append(task)
        elif task["due"] and task["due"] <= day:
            due.append(task)
        else:
            later.append(task)
    return render_template("hq_today.html", due=due, waiting=waiting, later=later, done=done,
                           day=day, csrf=session["csrf"], notice=notice), status, NO_STORE


def checklist_counts(day):
    """Canonical count-only checklist evidence for preview and future reminders."""
    with closing(_connect()) as db:
        return dict(db.execute("""SELECT
            COUNT(CASE WHEN state='done' AND substr(completed,1,10)=? THEN 1 END) AS completed_today,
            COUNT(CASE WHEN state!='done' AND due=? THEN 1 END) AS due_today,
            COUNT(CASE WHEN state!='done' AND due<? THEN 1 END) AS overdue,
            COUNT(CASE WHEN state='waiting' AND (due IS NULL OR due>?) THEN 1 END) AS waiting,
            COUNT(CASE WHEN state='open' AND due IS NULL THEN 1 END) AS undated_open
            FROM owner_checklist""", (day, day, day, day)).fetchone())


@today_board.get("/hq/today/summary")
@required
def summary():
    """Read-only, count-only preview; never enrol, schedule or send push."""
    day = datetime.now(LONDON).date().isoformat()
    return render_template("hq_today_summary.html", day=day, counts=checklist_counts(day)), 200, NO_STORE


@today_board.route("/hq/today", methods=["GET", "POST"])
@required
def board():
    now = datetime.now(LONDON)
    day = now.date().isoformat()
    if request.method == "GET":
        return _render(day)
    if request.content_length is not None and request.content_length > 4096:
        abort(413)
    token = session.get("csrf")
    if not token or not secrets.compare_digest(request.form.get("csrf", "").encode(), token.encode()):
        abort(403)
    action = request.form.get("action")
    if action == "add":
        title = request.form.get("title", "").strip()
        due_mode = request.form.get("due_mode", "today")
        due_value = request.form.get("due", "").strip()
        due = None
        if due_value:
            try:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", due_value):
                    raise ValueError()
                due = date.fromisoformat(due_value).isoformat()
            except ValueError:
                return _render(day, "Pick a valid due date.", 400)
        elif due_mode == "today":
            due = day
        elif due_mode != "later":
            return _render(day, "Choose Today or No deadline.", 400)
        if not 1 <= len(title) <= 160:
            return _render(day, "Enter a task name of up to 160 characters.", 400)
        key = request.form.get("entry_id", "")
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            return _render(day, "Reload the checklist before adding a task.", 400)
        with closing(_connect()) as db, db:
            db.execute("""INSERT INTO owner_checklist (id,title,due,urgent,created)
                VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
                (key, title, due, int(request.form.get("urgent") == "yes"), now.isoformat()))
    elif action in ("waiting", "reschedule"):
        key, revision = request.form.get("id", ""), request.form.get("revision", "")
        if not re.fullmatch(r"[0-9a-f]{32}", key) or not re.fullmatch(r"[0-9]{1,9}", revision):
            abort(400)
        mode = request.form.get("due_mode")
        due = None
        if mode == "date":
            value = request.form.get("due", "").strip()
            try:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                    raise ValueError()
                due = date.fromisoformat(value).isoformat()
            except ValueError:
                return _render(day, "Pick a valid follow-up date or explicitly clear the date.", 400)
        elif mode != "clear":
            return _render(day, "Choose a follow-up date or explicitly clear the date.", 400)
        with closing(_connect()) as db, db:
            row = db.execute("""UPDATE owner_checklist
                SET state=CASE WHEN ?='waiting' THEN 'waiting' ELSE state END,
                    due=?, revision=revision+1
                WHERE id=? AND revision=? AND state IN ('open','waiting')""",
                (action, due, key, int(revision)))
            changed = row.rowcount == 1
        if not changed:
            return _render(day, "That task changed. Check its latest status before trying again.", 409)
    elif action in ("open", "done"):
        key, revision = request.form.get("id", ""), request.form.get("revision", "")
        if not re.fullmatch(r"[0-9a-f]{32}", key) or not re.fullmatch(r"[0-9]{1,9}", revision):
            abort(400)
        with closing(_connect()) as db, db:
            row = db.execute("""UPDATE owner_checklist SET state=?, completed=?, revision=revision+1
                WHERE id=? AND revision=? AND state!=?""",
                (action, now.isoformat() if action == "done" else None, key, int(revision), action))
            changed = row.rowcount == 1
        if not changed:
            return _render(day, "That task changed. Check its latest status before trying again.", 409)
    else:
        abort(400)
    return (
        "", 303, {**NO_STORE, "Location": url_for("today_board.board")})


@today_board.context_processor
def _new_entry():
    return {"new_checklist_id": lambda: uuid.uuid4().hex}
