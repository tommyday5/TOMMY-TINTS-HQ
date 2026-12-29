"""Scoped route regression; not Flask/browser acceptance."""
import ast
import hashlib
import hmac
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class CustomerRequestStorageResponseTests(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).resolve().parents[1] / "app.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name == "public_customer_request"]
        self.assertEqual(len(nodes), 1)
        self.save = Mock()
        self.payload = {"kind": "quote", "retry_token": "synthetic-token"}
        request = SimpleNamespace(is_json=True, content_length=100,
                                  remote_addr="192.0.2.1",
                                  get_json=lambda **kw: self.payload)
        app = SimpleNamespace(secret_key="synthetic-only",
                              post=lambda path: lambda f: f)
        ns = dict(app=app, os=os, storage_ready=lambda: True, request=request,
                  jsonify=lambda **kw: kw, hashlib=hashlib, hmac=hmac,
                  sqlite3=sqlite3, save_customer_request=self.save)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), ns)
        self.route = ns["public_customer_request"]

    @patch.dict(os.environ, {"HQ_PUBLIC_REQUESTS_ENABLED": "true"})
    def test_corrupt_database_no_receipt_and_no_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "customer_requests.sqlite3"
            original = b"fictional not a SQLite database"
            db.write_bytes(original)
            def read_invalid_db(*args):
                with sqlite3.connect(db) as conn:
                    conn.execute("SELECT * FROM customer_requests")
            self.save.side_effect = read_invalid_db
            body, status = self.route()
            self.assertEqual(status, 503)
            self.assertEqual(set(body), {"error"})
            self.assertIn("retry without changing your details", body["error"])
            self.assertEqual(db.read_bytes(), original)

    @patch.dict(os.environ, {"HQ_PUBLIC_REQUESTS_ENABLED": "true"})
    def test_filesystem_error_does_not_leak_path(self):
        self.save.side_effect = OSError("synthetic private path")
        body, status = self.route()
        self.assertEqual(status, 503)
        self.assertEqual(set(body), {"error"})
        self.assertNotIn("private path", body["error"])

    @patch.dict(os.environ, {"HQ_PUBLIC_REQUESTS_ENABLED": "true"})
    def test_validation_and_exact_retry_remain_distinct(self):
        self.save.side_effect = [ValueError("Invalid form field"),
                                 sqlite3.OperationalError("synthetic lock"),
                                 "synthetic-reference"]
        self.assertEqual(self.route(), ({"error": "Invalid form field"}, 400))
        body, status = self.route()
        self.assertEqual(status, 503)
        self.assertEqual(set(body), {"error"})
        self.assertEqual(self.route(), ({"reference": "synthetic-reference",
                                        "status": "received", "confirmed_booking": False}, 201))
        self.assertEqual(self.save.call_args_list[0], self.save.call_args_list[1])
        self.assertEqual(self.save.call_args_list[1], self.save.call_args_list[2])


if __name__ == "__main__":
    unittest.main()
