"""Synthetic transport and local owner-route acceptance, never a paid model eval."""
from datetime import date
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests
import hq_openai
import hq_spending_ai
from app import app
from assistant_memory import history
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_native_work import create_native_work, native_work_record


def complete(text):
    reply = Mock()
    reply.json.return_value = {"status": "completed", "output": [
        {"type": "message", "content": [{"type": "output_text", "text": text}]}
    ]}
    return reply


class TextMigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, HQ_DATA_DIR=tmp.name, HQ_SESSION_SECRET="synthetic-migration",
                         GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test",
                         HQ_ALLOWED_GOOGLE_EMAIL="owner@example.invalid",
                         OPENAI_API_KEY="synthetic-only", OPENAI_MODEL="gpt-6-luna")
        env.start()
        self.addCleanup(env.stop)
        context = app.app_context()
        context.push()
        self.addCleanup(context.pop)
        self.c = app.test_client()
        with self.c.session_transaction() as session, auth_db() as db:
            session.update(hq_sid=issue_session(db, "owner"), csrf="synthetic", google_sub="owner")

    def send(self, message, expected=200):
        r = self.c.post("/api/hq/assistant/chat", json={"message": message}, headers={"X-HQ-CSRF": "synthetic"})
        self.assertEqual(r.status_code, expected, r.get_json())
        return r.get_json()

    def assert_bounded(self, call, model="gpt-6-luna", maximum=1800, timeout=35):
        self.assertEqual(call.args, ("https://api.openai.com/v1/responses",))
        kw = call.kwargs
        self.assertEqual(kw["timeout"], timeout)
        payload = kw["json"]
        self.assertEqual(payload["model"], model)
        self.assertEqual(payload["max_output_tokens"], maximum)
        self.assertIs(payload["store"], False)
        self.assertNotIn("tools", payload)
        self.assertNotIn("background", payload)
        if model == "gpt-6-luna":
            self.assertEqual(payload["reasoning"], {"effort": "none"})
        else:
            self.assertNotIn("reasoning", payload)
        return payload

    def test_luna_request_is_explicit_bounded(self):
        with patch("hq_openai.requests.post", return_value=complete("Fictional reply")) as post:
            result = hq_openai.chat("Draft a tint aftercare reply, not for sending.")
            self.assertEqual(result["actions_executed"], 0)
            self.assert_bounded(post.call_args)
            self.assertEqual(post.call_count, 1)
        with patch.dict(os.environ, OPENAI_MODEL="gpt-4.1-mini"), patch(
                "hq_openai._utc_today", return_value=date(2027, 1, 13)), patch(
                "hq_openai.requests.post", return_value=complete("Old fictional reply")) as post:
            self.assertEqual(hq_openai.chat("Draft a reply.")["actions_executed"], 0)
            self.assert_bounded(post.call_args, model="gpt-4.1-mini")
        with patch.dict(os.environ, OPENAI_MODEL="gpt-4.1-mini-2025-04-14"), patch(
                "hq_openai._utc_today", return_value=date(2027, 1, 13)), patch(
                "hq_openai.requests.post", return_value=complete("Old fixture")) as post:
            hq_openai.chat("Draft a reply.")
            self.assert_bounded(post.call_args, model="gpt-4.1-mini-2025-04-14")

    def test_owner_chat_history_scope_missing_values_and_no_business_writes(self):
        work_id = create_native_work(dict(operation_id="a"*32, kind="job", service="Window Tinting",
            customer_tier="retail", customer_name="FICTIONAL LOCAL CUSTOMER", email="fixture@example.invalid",
            phone="07700900000", make="Synthetic", model="Car", notes="PRIVATE LOCAL JOB NOTE"))
        original = native_work_record(work_id)
        def snapshot():
            with connect() as db:
                return {t: [tuple(x) for x in db.execute("SELECT * FROM "+t+" ORDER BY 1")] for t in (
                    "hq_work_records", "hq_customers", "hq_vehicles", "hq_native_work_operations", "hq_native_work_events")}
        before = snapshot()
        replies = [
            "Draft only: avoid disturbing the new film; contact the workshop if unsure.",
            "Understood, rear windows and a wheel repair are the proposed scope only.",
            "Understood, remove the wheel repair. Keep rear window tinting only. Nothing saved.",
            "Paint cost and labour hours are not known. Please confirm both before pricing.",
        ]
        prompts = [
            "Draft a reply explaining aftercare for newly tinted windows. Don't send it.",
            "Think through a possible customer conversation: rear window tinting plus one wheel repair.",
            "Actually skip the wheel.",
            "Can you help me price a replacement door and explain where to start? Paint cost and hours are unknown.",
        ]
        with patch("hq_openai.requests.post", side_effect=[complete(x) for x in replies]) as post:
            local = self.send("Show job HQ-"+work_id)
            self.assertIn("Saved labour time: not recorded", local["reply"])
            self.assertEqual(local["actions_executed"], 0)
            post.assert_not_called()
            self.assertEqual(history(provider_visible_only=True), [])
            for prompt, reply in zip(prompts,replies):
                result=self.send(prompt)
                self.assertEqual(result["reply"],reply)
                self.assertEqual(result["mode"],"openai_read_only")
                self.assertEqual(result["actions_executed"],0)
                payload=self.assert_bounded(post.call_args)
                self.assertEqual(payload["input"][-1]["content"],prompt)
                self.assertNotIn("PRIVATE LOCAL JOB NOTE",json.dumps(payload))
                self.assertNotIn("FICTIONAL LOCAL CUSTOMER",json.dumps(payload))
                self.assertNotIn(work_id,json.dumps(payload))
            correction=post.call_args_list[2].kwargs["json"]["input"]
            self.assertEqual(correction[-1]["content"],"Actually skip the wheel.")
            self.assertTrue(any("rear window tinting plus one wheel repair" in x["content"] for x in correction[:-1]))
            self.assertEqual(post.call_count,4)
        self.assertEqual(snapshot(),before)
        self.assertEqual(native_work_record(work_id),original)
        # The ordinary private chat transcript is retained by existing design;
        # it is not a saved quote, job, message or provider action.
        self.assertEqual(len(history(provider_visible_only=True)),8)

    def test_incomplete_timeout_retirement_fail_closed_without_retries(self):
        before=history(provider_visible_only=True)
        partial=complete("partial external answer")
        partial.json.return_value={"status":"incomplete","incomplete_details":{"reason":"max_output_tokens"},
            "output":[{"type":"message","content":[{"type":"output_text","text":"partial external answer"}]}]}
        with patch("hq_openai.requests.post",return_value=partial) as post:
            r=self.send("Please compose a customer tint aftercare reply.",502)
            self.assertNotIn("partial external answer",json.dumps(r))
            self.assertEqual(post.call_count,1)
        with patch("hq_openai.requests.post",side_effect=requests.Timeout) as post:
            self.send("Please compose another tint aftercare reply.",502)
            self.assertEqual(post.call_count,1)
        self.assertEqual(history(provider_visible_only=True),before)
        for model in ("gpt-4.1-mini","gpt-4.1-mini-2025-04-14"):
            with patch.dict(os.environ,OPENAI_MODEL=model), patch("hq_openai._utc_today",return_value=date(2027,1,14)), patch(
                    "hq_openai.requests.post",side_effect=AssertionError("Never call retired provider")) as post:
                message=self.send("Please compose a tint aftercare reply.",503)
                self.assertIn("retirement", message["error"])
                local=self.send("Plan quote: retail; scope: door; repair: 1 h")
                self.assertEqual(local["actions_executed"],0)
                post.assert_not_called()
        self.assertEqual(history(provider_visible_only=True),before)

    def test_spending_selection_keeps_strict_short_request_and_private_facts(self):
        data={"review_items":[{"id":"R1","payee":"PRIVATE PAYEE","pence":12345}],
              "ai_facts":[{"id":"R1","kind":"software","pence":12345,"count":2,"months_seen":3,
                          "previous_pence":12000,"name":"PRIVATE PAYEE"}]}
        with patch("hq_openai.requests.post",return_value=complete('{"picks":[{"id":"R1","question":"usage"}]}')) as post:
            result=hq_spending_ai.review_spending(data)
            self.assertEqual(result["status"],"ready")
            payload=self.assert_bounded(post.call_args, maximum=480,timeout=(2,8))
            self.assertTrue(payload["text"]["format"]["strict"])
            self.assertNotIn("PRIVATE PAYEE",json.dumps(payload))
            self.assertNotIn("12345",json.dumps(payload))
            self.assertEqual(post.call_count,1)


if __name__=="__main__":
    unittest.main()
