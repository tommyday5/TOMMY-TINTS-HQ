import os, tempfile, uuid, unittest
from datetime import datetime, timezone
from unittest.mock import patch
from contextlib import closing
import customer_request_store as store

class Clock(datetime):
    current = datetime(2026, 7, 1, 22, 59, tzinfo=timezone.utc)
    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)

class LondonBookingBoundary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {'HQ_DATA_DIR': tmp.name})
        env.start(); self.addCleanup(env.stop)
        clock = patch.object(store, 'datetime', Clock)
        clock.start(); self.addCleanup(clock.stop)
        Clock.current = datetime(2026, 7, 1, 22, 59, tzinfo=timezone.utc)
        with closing(store.connect()): pass
    def test_summer_midnight_exact_retry_and_new_date(self):
        p = dict(kind='booking', name='Synthetic guest', email='test@example.invalid', phone='07700 900123', service='Window Tinting', make='Test', model='Car', privacy_acknowledged=True, retry_token=str(uuid.uuid4()), date='2026-07-01', time='11:00')
        rid = store.create_request(p, 'fake')
        Clock.current = datetime(2026, 7, 1, 23, 1, tzinfo=timezone.utc)
        self.assertEqual(store.create_request(p, 'fake'), rid)
        with self.assertRaisesRegex(ValueError, 'valid future date'):
            store.create_request(dict(p, retry_token=str(uuid.uuid4())), 'fake')
        next_id = store.create_request(dict(p, retry_token=str(uuid.uuid4()), date='2026-07-02'), 'fake')
        self.assertNotEqual(next_id, rid)
        self.assertEqual(len(store.list_requests()), 2)
