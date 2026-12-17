import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from hq_auth_store import auth_db
from hq_case_review_receipts import issue_checked_receipt, take_checked_receipt


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {'HQ_DATA_DIR': self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.now = 1000
        clock = patch('hq_case_review_receipts.time.time', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        with auth_db() as db:
            db.executemany('INSERT INTO sessions VALUES (?,?,?,?,?)', [
                ('owner-a', 'a@example.invalid', 'synthetic-a', 1000, 4600),
                ('owner-b', 'b@example.invalid', 'synthetic-b', 1000, 4600),
                ('short', 'a@example.invalid', 'synthetic-a', 1000, 1100)])

    def test_single_use(self):
        token = issue_checked_receipt('owner-a', 'digest-a')
        self.assertEqual(take_checked_receipt('owner-a', token), 'digest-a')
        self.assertIsNone(take_checked_receipt('owner-a', token))

    def test_replaced_even_same_digest(self):
        old = issue_checked_receipt('owner-a', 'digest-a')
        new = issue_checked_receipt('owner-a', 'digest-a')
        self.assertNotEqual(old, new)
        self.assertIsNone(take_checked_receipt('owner-a', old))
        self.assertIsNone(take_checked_receipt('owner-a', new))

    def test_other_session_isolated(self):
        token = issue_checked_receipt('owner-a', 'digest-a')
        self.assertIsNone(take_checked_receipt('owner-b', token))
        self.assertEqual(take_checked_receipt('owner-a', token), 'digest-a')

    def test_missing_token_clears(self):
        token = issue_checked_receipt('owner-a', 'digest-a')
        self.assertIsNone(take_checked_receipt('owner-a', None))
        self.assertIsNone(take_checked_receipt('owner-a', token))

    def test_expiry(self):
        token = issue_checked_receipt('owner-a', 'digest-a')
        self.now = 1600
        self.assertIsNone(take_checked_receipt('owner-a', token))

    def test_session_expiry(self):
        token = issue_checked_receipt('short', 'digest-a')
        self.now = 1100
        self.assertIsNone(take_checked_receipt('short', token))
        with self.assertRaises(ValueError):
            issue_checked_receipt('short', 'digest-a')

    def test_revocation(self):
        token = issue_checked_receipt('owner-a', 'digest-a')
        with auth_db() as db:
            db.execute('DELETE FROM sessions WHERE id=?', ('owner-a',))
        self.assertIsNone(take_checked_receipt('owner-a', token))

    def test_concurrent_consumption(self):
        token = issue_checked_receipt('owner-a', 'digest-a')
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: take_checked_receipt('owner-a', token), range(2)))
        self.assertEqual(results.count('digest-a'), 1)
        self.assertEqual(results.count(None), 1)

    def test_invalid_session_never_issues(self):
        with self.assertRaises(ValueError):
            issue_checked_receipt('missing', 'digest-a')

    def test_malformed_token_clears(self):
        token = issue_checked_receipt('owner-a', 'digest-a')
        self.assertIsNone(take_checked_receipt('owner-a', 'é' * 43))
        self.assertIsNone(take_checked_receipt('owner-a', token))


if __name__ == '__main__':
    unittest.main()
