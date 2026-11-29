"""Offline encrypted HQ backup verification. No live database or network access."""
import argparse
import getpass
import hashlib
from pathlib import Path
import sqlite3
import sys
import warnings

from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.exceptions import UnsupportedAlgorithm

from hq_recovery_export import MAX_ENVELOPE, decrypt_for_isolated_verification


def _read_bounded(path, maximum):
    if not path.is_file():
        raise ValueError("Not a regular file")
    with path.open("rb") as handle:
        value = handle.read(maximum + 1)
    if not value or len(value) > maximum:
        raise ValueError("Invalid file size")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="Downloaded encrypted .tthq file")
    parser.add_argument("private_key", type=Path, help="Your encrypted offline RSA PEM file")
    args = parser.parse_args(argv)
    try:
        envelope = _read_bounded(args.backup, MAX_ENVELOPE)
        key_pem = _read_bounded(args.private_key, 16384)
        # Fail rather than fall back to echoed input on an unsupported terminal.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Offline private key passphrase: ").encode("utf-8")
        if not password:
            raise ValueError("Encrypted private key passphrase required")
        key = load_pem_private_key(key_pem, password=password)
        del password, key_pem
        # The helper authenticates the envelope and checks SQLite only in memory.
        # Do not print or write decrypted data, even on success.
        verified_sqlite = decrypt_for_isolated_verification(envelope, key)
        sqlite_sha256 = hashlib.sha256(verified_sqlite).hexdigest()
        del verified_sqlite
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm, sqlite3.Error,
            EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        print("NOT VERIFIED: check the encrypted backup, matching key, passphrase and local Python/SQLite support.",
              file=sys.stderr)
        return 1
    print("VERIFIED: encrypted HQ SQLite snapshot authenticated; integrity and foreign-key checks passed.")
    print("Encrypted file SHA-256: " + hashlib.sha256(envelope).hexdigest())
    print("Verified SQLite SHA-256: " + sqlite_sha256)
    print("No plaintext file or restore was created. Retain the encrypted file and separate private key securely.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
