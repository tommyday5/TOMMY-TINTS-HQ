import os, tempfile, uuid, unittest
from datetime import datetime, timezone
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import customer_request_store as store

class Clock(datetime):
    current=datetime(2026,12,16,23,59,tzinfo=timezone.utc)
    @classmethod
    def now(cls,tz=None):
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)

class TestGuestRequests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(dir=os.getcwd());self.addCleanup(t.cleanup)
        env=patch.dict(os.environ,{'HQ_DATA_DIR':t.name});env.start();self.addCleanup(env.stop)
        clk=patch.object(store,'datetime',Clock);clk.start();self.addCleanup(clk.stop)
        Clock.current=datetime(2026,12,16,23,59,tzinfo=timezone.utc)
        with closing(store.connect()):pass
    def payload(self,kind):
        return dict(kind=kind,name='Synthetic guest',email='test@example.invalid',phone='07700 900123',service='Window Tinting',make='Test',model='Car',privacy_acknowledged=True,retry_token=str(uuid.uuid4()),date='2026-12-16' if kind=='booking' else '',time='11:00' if kind=='booking' else '')
    def test_both_types_replay_and_owner_projection(self):
        ids=[]
        for kind in ('quote','booking'):
            p=self.payload(kind);rid=store.create_request(p,'fake');ids.append(rid)
            self.assertEqual(store.create_request(p,'different-network'),rid)
            self.assertEqual(len(rid),32)
            with self.assertRaisesRegex(ValueError,'details have changed'):
                store.create_request(dict(p,notes='Changed scope'),'fake')
        with closing(store.connect()) as db:
            rows=db.execute('SELECT id, kind, name, service, status, created_at FROM customer_requests ORDER BY created_at DESC LIMIT 10').fetchall()
            self.assertEqual({r['id'] for r in rows},set(ids))
            self.assertEqual({r['kind'] for r in rows},{'quote','booking'})
            self.assertEqual({r['status'] for r in rows},{'new'})
            self.assertEqual(db.execute('SELECT count(*) FROM customer_request_retries').fetchone()[0],2)
            self.assertEqual(db.execute('SELECT count(*) FROM customer_request_drafts').fetchone()[0],0)
    def test_concurrent_retry(self):
        for kind in ('booking','quote'):
            p=self.payload(kind)
            with ThreadPoolExecutor(4) as pool: ids=list(pool.map(lambda _:store.create_request(p,'fake'),range(4)))
            self.assertEqual(len(set(ids)),1)
        self.assertEqual(len(store.list_requests()),2)
    def test_booking_lost_reply_after_midnight(self):
        p=self.payload('booking');rid=store.create_request(p,'fake')
        Clock.current=datetime(2026,12,17,0,1,tzinfo=timezone.utc)
        self.assertEqual(store.create_request(p,'fake'),rid)
        with self.assertRaisesRegex(ValueError,'valid future date'):
            store.create_request(dict(p,retry_token=str(uuid.uuid4())),'fake')
        with self.assertRaisesRegex(ValueError,'details have changed'):
            store.create_request(dict(p,notes='changed'),'fake')
        self.assertEqual(len(store.list_requests()),1)
    def test_quote_retry_after_midnight(self):
        p=self.payload('quote');rid=store.create_request(p,'fake')
        Clock.current=datetime(2026,12,17,0,1,tzinfo=timezone.utc)
        self.assertEqual(store.create_request(p,'fake'),rid)
    def test_new_booking_date_bounds_unchanged(self):
        for day in ('2026-12-15','2027-12-17','not-a-date'):
            with self.subTest(day=day), self.assertRaisesRegex(ValueError,'valid future date'):
                store.create_request(dict(self.payload('booking'),date=day),'fake')
        p=self.payload('booking');p.pop('retry_token');p['date']='2026-12-15'
        with self.assertRaisesRegex(ValueError,'valid future date'):
            store.create_request(p,'fake')
        self.assertEqual(store.list_requests(),[])
    def test_rate_limit_does_not_block_exact_retry(self):
        p=self.payload('quote');rid=store.create_request(p,'fake')
        for _ in range(2):store.create_request(self.payload('quote'),'fake')
        self.assertEqual(store.create_request(p,'fake'),rid)
        with self.assertRaisesRegex(ValueError,'Too many requests'):store.create_request(self.payload('quote'),'fake')

if __name__=='__main__': unittest.main(verbosity=2)
