"""Real SQLite writer with extracted route; not Flask HTTP or browser acceptance."""
import ast
import hashlib
import hmac
import os
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import customer_request_store as store


class CustomerRequestTransactionRecoveryTests(unittest.TestCase):
    def test_retry_mapping_fault_rolls_back_then_exact_retry_saves_once(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path.cwd())))
        self.enterContext(patch.dict(os.environ, {
            "HQ_DATA_DIR": str(root), "HQ_PUBLIC_REQUESTS_ENABLED": "true",
        }))
        self.assertTrue(store.storage_ready())
        payload = dict(kind="quote", service="Window Tinting", name="Synthetic Guest",
                       email="guest@example.invalid", phone="07700900123", make="Fictional",
                       model="Test", privacy_acknowledged=True, retry_token=str(uuid.uuid4()))
        source = Path(__file__).resolve().parents[1] / "app.py"
        nodes = [n for n in ast.parse(source.read_text(encoding="utf-8")).body
                 if isinstance(n, ast.FunctionDef) and n.name == "public_customer_request"]
        self.assertEqual(len(nodes), 1)
        request = SimpleNamespace(is_json=True, content_length=500,
                                  remote_addr="192.0.2.1", get_json=lambda **kw: payload)
        app = SimpleNamespace(secret_key="synthetic-only", post=lambda path: lambda f: f)
        ns = dict(app=app, os=os, storage_ready=store.storage_ready, request=request,
                  jsonify=lambda **kw: kw, hashlib=hashlib, hmac=hmac, sqlite3=sqlite3,
                  save_customer_request=store.create_request)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), ns)
        route = ns["public_customer_request"]
        db = store.connect()
        try:
            db.execute("CREATE TRIGGER synthetic_fault BEFORE INSERT ON customer_request_retries "
                       "BEGIN SELECT RAISE(ABORT, 'synthetic write fault'); END")
            db.commit()
            body, status = route()
            self.assertEqual(status, 503)
            self.assertEqual(set(body), {"error"})
            self.assertNotIn("synthetic write fault", body["error"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM customer_requests").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM customer_request_retries").fetchone()[0], 0)
            db.execute("DROP TRIGGER synthetic_fault")
            db.commit()
            body, status = route()
            self.assertEqual(status, 201)
            ref = body["reference"]
            self.assertEqual(body, {"reference": ref, "status": "received", "confirmed_booking": False})
            self.assertEqual(route(), (body, 201))
            self.assertEqual([tuple(r) for r in db.execute("SELECT id,status FROM customer_requests")], [(ref, "new")])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM customer_request_retries").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM customer_request_drafts").fetchone()[0], 0)
            payload["notes"] = "Changed scope"
            self.assertEqual(route()[1], 400)
            self.assertEqual(db.execute("SELECT notes FROM customer_requests").fetchone()[0], "")
            del payload["notes"]
            store.update_request_status(ref, "closed")
            self.assertEqual(route(), (body, 201))
            self.assertEqual(db.execute("SELECT status FROM customer_requests").fetchone()[0], "closed")
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
