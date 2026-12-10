import os
import re
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

from flask import Flask

from assistant_task_store import create_task, list_tasks
from hq_today import LONDON, today_board


class TodayTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.env = patch.dict(os.environ, {
            "HQ_DATA_DIR": self.directory.name, "HQ_SESSION_SECRET": "synthetic",
            "GOOGLE_CLIENT_ID": "synthetic", "GOOGLE_CLIENT_SECRET": "synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL": "owner@example.test",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        app = Flask(__name__, template_folder="templates")
        app.secret_key = "synthetic"
        app.register_blueprint(today_board)
        self.client = app.test_client()

    def login(self):
        active = patch("hq_auth.active_session", return_value={"owner": True})
        active.start()
        self.addCleanup(active.stop)
        with self.client.session_transaction() as state:
            state["csrf"] = "synthetic-token"

    def post(self, **values):
        return self.client.post("/hq/today", data={"csrf": "synthetic-token", **values})

    def add(self, title, **values):
        html = self.client.get("/hq/today").get_data(as_text=True)
        key = re.search(r'name="entry_id" value="([a-f0-9]+)"', html)[1]
        data = dict(action="add", entry_id=key, title=title, **values)
        self.assertEqual(self.post(**data).status_code, 303)
        return key, data

    def test_private_page_and_mutation(self):
        self.assertEqual(self.client.get("/hq/today").status_code, 302)
        self.assertEqual(self.post(action="add").status_code, 302)
        self.login()
        self.assertEqual(self.post(action="add", csrf="bad").status_code, 403)
        self.assertEqual(self.client.get("/hq/today").headers["Cache-Control"], "no-store")

    def test_persist_replay_complete_reopen(self):
        self.login()
        key, data = self.add("Confirm <test> deposit", urgent="yes")
        self.assertEqual(self.post(**data).status_code, 303)
        html = self.client.get("/hq/today").get_data(as_text=True)
        self.assertIn("1 due or overdue", html)
        self.assertIn("Confirm &lt;test&gt; deposit", html)
        self.assertIn(datetime.now(LONDON).date().isoformat(), html)
        self.assertEqual(self.post(action="done", id=key, revision="0").status_code, 303)
        self.assertIn(b"Recently done (1)", self.client.get("/hq/today").data)
        self.assertEqual(self.post(action="open", id=key, revision="0").status_code, 409)
        self.assertEqual(self.post(action="open", id=key, revision="1").status_code, 303)
        self.assertIn(b"1 due or overdue", self.client.get("/hq/today").data)

    def test_waiting_dates_and_assistant_inbox_unchanged(self):
        self.login()
        create_task({"title": "Review assistant draft"})
        key, _ = self.add("Await deposit", due="2099-01-31")
        self.assertEqual(self.post(action="waiting", id=key, revision="0", due_mode="date", due="2099-01-31").status_code, 303)
        self.add("Past deadline", due="2020-03-01")
        html = self.client.get("/hq/today").data
        self.assertIn(b"Waiting (1)", html)
        self.assertIn(b"Overdue", html)
        self.assertNotIn(b"Review assistant draft", html)
        self.assertEqual(list_tasks()[0]["status"], "draft")
        self.assertEqual(self.post(action="add", title="Wrong date", due="2026-99-99").status_code, 400)

    def test_waiting_and_reschedule_explicit_date_and_clear(self):
        self.login()
        key, _ = self.add("Synthetic follow-up")
        self.assertIn(b"1 due or overdue", self.client.get("/hq/today").data)
        self.assertEqual(self.post(action="waiting", id=key, revision="0").status_code, 400)
        self.assertEqual(self.post(action="waiting", id=key, revision="0", due_mode="date", due="2099-02-30").status_code, 400)
        html = self.client.get("/hq/today").data
        self.assertIn(b"Wait without deadline", html)
        self.assertIn(b"1 due or overdue", html)
        self.assertEqual(self.post(action="waiting", id=key, revision="0", due_mode="clear").status_code, 303)
        html = self.client.get("/hq/today").data
        self.assertIn(b"0 due or overdue", html)
        self.assertIn(b"Waiting (1)", html)
        self.assertIn(b"No deadline", html)
        self.assertEqual(self.post(action="reschedule", id=key, revision="0", due_mode="date", due="2020-03-01").status_code, 409)
        self.assertEqual(self.post(action="reschedule", id=key, revision="1", due_mode="date", due="2099-01-31").status_code, 303)
        self.assertIn(b"Waiting (1)", self.client.get("/hq/today").data)
        self.assertEqual(self.post(action="reschedule", id=key, revision="2", due_mode="date", due="2020-03-01").status_code, 303)
        html = self.client.get("/hq/today").data
        self.assertIn(b"1 due or overdue", html)
        self.assertIn(b"Waiting (0)", html)
        self.assertIn(b"Overdue", html)
        self.assertEqual(self.post(action="reschedule", id=key, revision="3", due_mode="date", due=datetime.now(LONDON).date().isoformat()).status_code, 303)
        self.assertIn(b"1 due or overdue", self.client.get("/hq/today").data)
        self.assertEqual(self.post(action="done", id=key, revision="4").status_code, 303)
        self.assertEqual(self.post(action="reschedule", id=key, revision="5", due_mode="clear").status_code, 409)
        self.assertIn(b"Recently done (1)", self.client.get("/hq/today").data)

    def test_open_task_reschedule_and_wait_until(self):
        self.login()
        key, _ = self.add("Synthetic open task", urgent="yes")
        self.assertEqual(self.post(action="reschedule", id=key, revision="0", due_mode="clear").status_code, 303)
        html = self.client.get("/hq/today").data
        self.assertIn(b"Later (1)", html)
        self.assertIn(b"Important", html)
        self.assertEqual(self.post(action="waiting", id=key, revision="1", due_mode="date", due="2099-01-31").status_code, 303)
        self.assertIn(b"Waiting (1)", self.client.get("/hq/today").data)
        self.assertEqual(self.post(action="open", id=key, revision="2").status_code, 303)
        self.assertIn(b"Later (1)", self.client.get("/hq/today").data)

    def test_daily_summary_private_counts_and_no_mutation(self):
        path = "/hq/today/summary"
        self.assertEqual(self.client.get(path).status_code, 302)
        self.login()
        with patch("hq_today.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 9, 23, 59, tzinfo=LONDON)
            for i in range(21):
                key, _ = self.add("Private synthetic task " + str(i))
                self.assertEqual(self.post(action="done", id=key, revision="0").status_code, 303)
            key, _ = self.add("Synthetic reopened")
            self.assertEqual(self.post(action="done", id=key, revision="0").status_code, 303)
            self.assertEqual(self.post(action="open", id=key, revision="1").status_code, 303)
            key, _ = self.add("Synthetic due waiting")
            self.assertEqual(self.post(action="waiting", id=key, revision="0", due_mode="date", due="2026-12-09").status_code, 303)
            key, _ = self.add("Synthetic overdue waiting")
            self.assertEqual(self.post(action="waiting", id=key, revision="0", due_mode="date", due="2026-12-08").status_code, 303)
            key, _ = self.add("Synthetic later waiting")
            self.assertEqual(self.post(action="waiting", id=key, revision="0", due_mode="date", due="2026-12-10").status_code, 303)
            key, _ = self.add("Synthetic undated waiting")
            self.assertEqual(self.post(action="waiting", id=key, revision="0", due_mode="clear").status_code, 303)
            self.add("Synthetic undated open", due_mode="later")
            board = self.client.get("/hq/today").data
            self.assertIn(b'href="/hq/today/summary"', board)
            result = self.client.get(path)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.headers["Cache-Control"], "no-store")
            self.assertIn(b"Completed today</dt><dd>21", result.data)
            self.assertIn(b"Due today</dt><dd>2", result.data)
            self.assertIn(b"Overdue</dt><dd>1", result.data)
            self.assertIn(b"no deadline</dt><dd>2", result.data)
            self.assertNotIn(b"Synthetic", result.data)
            self.assertNotIn(b"Private synthetic task", result.data)
            self.assertIn(b'href="/hq/today"', result.data)
            self.assertEqual(self.client.get(path).data, result.data)
            self.assertEqual(self.client.post(path).status_code, 405)
            self.assertIn(b"3 due or overdue", self.client.get("/hq/today").data)
            clock.now.return_value = datetime(2026, 12, 10, 0, 0, tzinfo=LONDON)
            result = self.client.get(path).data
            self.assertIn(b"Completed today</dt><dd>0", result)
            self.assertIn(b"Due today</dt><dd>1", result)
            self.assertIn(b"Overdue</dt><dd>3", result)
            self.assertIn(b"no deadline</dt><dd>1", result)

    def test_refresh_fragment_preserves_owner_gate_and_quick_add_boundary(self):
        self.assertEqual(self.client.get("/hq/today").status_code, 302)
        self.login()
        self.add("Synthetic refresh item")
        result = self.client.get("/hq/today")
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        html = result.get_data(as_text=True)
        before, fragment = html.split('id="today-board-content"', 1)
        self.assertIn('name="entry_id"', before)
        self.assertIn('id="task-title"', before)
        self.assertIn('id="today-refresh-button"', before)
        self.assertNotIn('name="entry_id"', fragment)
        self.assertIn("Synthetic refresh item", fragment)
        self.assertIn("data-board-end", fragment)
        self.assertIn("/static/hq-today-refresh.js", html)
        self.assertIn(b"1 due or overdue", self.client.get("/hq/today").data)

    def test_owner_home_reminders_open_the_private_today_board(self):
        from app import app as hq_app
        from hq_auth import issue_session
        from hq_auth_store import auth_db

        client = hq_app.test_client()
        self.assertNotIn(b'dashboard-reminders', client.get("/").data)
        self.assertEqual(client.get("/hq/today").status_code, 302)

        with client.session_transaction() as state, auth_db() as db:
            state.update(hq_sid=issue_session(db, "owner"), csrf="synthetic-token",
                         google_sub="owner")

        home = client.get("/")
        self.assertEqual(home.status_code, 200)
        html = home.get_data(as_text=True)
        intro = html.split('<div class="dashboard-intro">', 1)[1].split('<div class="grid metric-grid">', 1)[0]
        description, actions = intro.split('<div class="dashboard-intro-actions">', 1)
        self.assertIn('href="/hq/integrations">Integration health</a>', description)
        self.assertNotIn('href="/hq/today"', description)
        self.assertEqual(intro.count('href="/hq/today"'), 1)
        self.assertIn('<span aria-hidden="true">✓</span> Reminders</a>', actions)
        self.assertIn('data-go="calculator">＋ New Quote</button>', actions)

        destination = re.search(r'class="dashboard-reminders" href="([^"]+)"', actions)[1]
        board = client.get(destination)
        self.assertEqual(board.status_code, 200)
        self.assertIn(b"<h1>Today</h1>", board.data)
        self.assertIn(b'name="entry_id"', board.data)
        self.assertEqual(board.headers["Cache-Control"], "no-store")
