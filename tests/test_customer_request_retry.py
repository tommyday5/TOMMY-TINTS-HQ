import os
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from customer_request_store import create_request, list_requests

class CustomerRequestRetryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, {"HQ_DATA_DIR": directory.name})
        env.start()
        self.addCleanup(env.stop)
        self.payload = dict(kind="quote", name="Synthetic Test", email="test@example.invalid",
                            phone="07000000000", service="Window Tinting", make="Test", model="Test",
                            privacy_acknowledged=True, retry_token=str(uuid.uuid4()))

    def test_quote_retry_is_one_review_record(self):
        first = create_request(self.payload, "network-one")
        self.assertEqual(first, create_request(self.payload, "network-two"))
        self.assertEqual([(first, "quote", "new")], [(x["id"], x["kind"], x["status"]) for x in list_requests()])

    def test_simultaneous_booking_retry_is_one_review_record(self):
        tomorrow = (datetime.now(timezone.utc).date()+timedelta(days=2)).isoformat()
        booking = dict(self.payload, kind="booking", date=tomorrow, time="09:00")
        list_requests()
        with ThreadPoolExecutor(max_workers=5) as pool:
            ids = list(pool.map(lambda _: create_request(booking, "synthetic"), range(5)))
        self.assertEqual(1, len(set(ids)))
        self.assertEqual([(ids[0], "booking", "new")], [(x["id"], x["kind"], x["status"]) for x in list_requests()])

    def test_reused_reference_cannot_change_request(self):
        first = create_request(self.payload, "synthetic")
        with self.assertRaisesRegex(ValueError, "details have changed"):
            create_request(dict(self.payload, email="different@example.invalid"), "synthetic")
        self.assertEqual([first], [x["id"] for x in list_requests()])

    def test_fresh_token_allows_intentional_new_request(self):
        first = create_request(self.payload, "synthetic")
        self.assertNotEqual(first, create_request(dict(self.payload, retry_token=str(uuid.uuid4())), "synthetic"))
        self.assertEqual(2, len(list_requests()))

    def test_bad_token_creates_no_record(self):
        with self.assertRaisesRegex(ValueError, "Invalid request retry reference"):
            create_request(dict(self.payload, retry_token="not-a-uuid"), "synthetic")
        self.assertEqual([], list_requests())

    def test_clients_without_token_remain_compatible(self):
        payload = {k:v for k,v in self.payload.items() if k != "retry_token"}
        self.assertTrue(create_request(payload, "synthetic"))
        self.assertEqual(1, len(list_requests()))
