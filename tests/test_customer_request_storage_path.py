import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from customer_request_store import storage_ready


class CustomerRequestStoragePathTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory(dir=Path.cwd()))
        self.root = Path(self.directory)

    def ready(self, path):
        with patch.dict(os.environ, {"HQ_DATA_DIR": str(path)}):
            return storage_ready()

    def test_valid_directory_and_missing_child_are_read_only(self):
        missing = self.root / "new" / "nested"
        self.assertTrue(self.ready(self.root))
        self.assertTrue(self.ready(missing))
        self.assertFalse(missing.exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_ambiguous_paths_and_non_directory_ancestors_fail_closed(self):
        regular = self.root / "file"
        regular.write_text("untouched")
        loop = self.root / "loop"
        loop.symlink_to(loop)
        dangling = self.root / "dangling"
        dangling.symlink_to(self.root / "missing")
        for path in (regular, regular / "child", loop, dangling, dangling / "child",
                     " " + self.directory, self.directory + " ", "/tmp/fictional", "relative", ""):
            with self.subTest(path=path):
                self.assertFalse(self.ready(path))
        self.assertEqual(regular.read_text(), "untouched")

    def test_database_special_files_and_symlinks_are_not_followed(self):
        db = self.root / "customer_requests.sqlite3"
        target = self.root / "other.sqlite3"
        target.write_bytes(b"untouched")
        for link_target in (target, self.root / "missing"):
            db.symlink_to(link_target)
            self.assertFalse(self.ready(self.root))
            self.assertTrue(db.is_symlink())
            db.unlink()
        db.mkdir()
        self.assertFalse(self.ready(self.root))
        db.rmdir()
        os.mkfifo(db)
        self.assertFalse(self.ready(self.root))
        db.unlink()
        self.assertEqual(target.read_bytes(), b"untouched")

    def test_existing_sqlite_file_is_accepted_without_writes(self):
        db = self.root / "customer_requests.sqlite3"
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE example (id INTEGER PRIMARY KEY)")
        before = db.read_bytes()
        self.assertTrue(self.ready(self.root))
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [db])


if __name__ == "__main__":
    unittest.main()
