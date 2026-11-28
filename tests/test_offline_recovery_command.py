"""Synthetic offline verification acceptance; no live records or network."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from hq_recovery_export import MAGIC, _oaep
import verify_hq_recovery as verifier


class OfflineRecoveryCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        cls.pem = cls.key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"synthetic passphrase"))
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE example (value TEXT)")
            db.execute("INSERT INTO example VALUES ('synthetic confidential content')")
            db.commit()
            data = db.serialize()
        secret = AESGCM.generate_key(bit_length=256)
        wrapped = cls.key.public_key().encrypt(secret, _oaep())
        nonce = bytes(range(12))
        header = MAGIC + len(wrapped).to_bytes(2, "big") + wrapped + nonce
        cls.envelope = header + AESGCM(secret).encrypt(nonce, data, header)

    def run_verifier(self, payload, password):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup, key = root / "recovery.tthq", root / "private.pem"
            backup.write_bytes(payload)
            key.write_bytes(self.pem)
            out, err = io.StringIO(), io.StringIO()
            with patch.object(verifier.getpass, "getpass", return_value=password), \
                    redirect_stdout(out), redirect_stderr(err):
                code = verifier.main([str(backup), str(key)])
            self.assertEqual(set(p.name for p in root.iterdir()), {"recovery.tthq", "private.pem"})
            self.assertEqual(backup.read_bytes(), payload)
            self.assertEqual(key.read_bytes(), self.pem)
            self.assertNotIn("synthetic confidential content", out.getvalue() + err.getvalue())
            self.assertNotIn("synthetic passphrase", out.getvalue() + err.getvalue())
            return code, out.getvalue(), err.getvalue()

    def test_valid_export_verifies_without_plaintext_files(self):
        code, out, err = self.run_verifier(self.envelope, "synthetic passphrase")
        self.assertEqual(code, 0)
        self.assertIn("VERIFIED:", out)
        self.assertIn(hashlib.sha256(self.envelope).hexdigest(), out)
        self.assertEqual(err, "")

    def test_tampering_and_wrong_password_fail_closed(self):
        tampered = self.envelope[:-1] + bytes([self.envelope[-1] ^ 1])
        for payload, password in ((tampered, "synthetic passphrase"),
                                  (self.envelope, "wrong"), (self.envelope, "")):
            with self.subTest(password_correct=password == "synthetic passphrase"):
                code, out, err = self.run_verifier(payload, password)
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertIn("NOT VERIFIED:", err)

    def test_bounded_read_rejects_oversize(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "too-large"
            path.write_bytes(b"1234")
            with self.assertRaises(ValueError):
                verifier._read_bounded(path, 3)
