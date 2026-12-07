import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import uuid
from unittest.mock import patch

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import create_test_job
from hq_material_usage_calculator import preview, post_preview
from hq_work_materials import material_ledger_snapshot


class QuoteKitTests(unittest.TestCase):
    path = '/api/hq/quote/clearcoat-kit'

    def setUp(self):
        self.data = TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(self.data.cleanup)
        env = patch.dict(os.environ, HQ_DATA_DIR=self.data.name, HQ_SESSION_SECRET='synthetic',
                         GOOGLE_CLIENT_ID='test', GOOGLE_CLIENT_SECRET='test',
                         HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid')
        env.start()
        self.addCleanup(env.stop)
        ctx = app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.client = app.test_client()
        with self.client.session_transaction() as s, auth_db() as db:
            s.update(hq_sid=issue_session(db, 'owner'), csrf='csrf', google_sub='owner')

    def post(self, **data):
        return self.client.post(self.path, json=data, headers={'X-HQ-CSRF': 'csrf'})

    def save(self, **overrides):
        data = dict(action='save', operation=uuid.uuid4().hex, product_revision='0', product_id='',
                    name='Synthetic clear + hardener', price='100.00', clear_ml='5000', hardener_ml='2500')
        data.update(overrides)
        return self.post(**data)

    def test_setup_quote_and_actual_share_one_pack(self):
        resp = self.save()
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        pid = resp.json['selected']
        self.assertEqual(self.client.get(self.path).json['kits'][0]['id'], pid)
        self.assertIn('no-store', self.client.get(self.path).headers['Cache-Control'])
        job = create_test_job()
        with connect() as db:
            db.execute("UPDATE hq_work_records SET status='in_progress',price_pence=55000 WHERE id=?", (job,))
        self.assertEqual(self.post(action='estimate', product=pid, revision=1, used='300').json, {'cost_pence': 400})
        self.assertEqual(material_ledger_snapshot(job)['entry_count'], 0)
        actual = preview(job, {'product': pid, 'used': '150'}, 'owner')
        post_preview(actual, 'owner')
        self.assertEqual(material_ledger_snapshot(job)['actual_material_cost_pence'], 200)
        self.assertEqual(self.save(product_id=pid, product_revision='1', price='125.00').status_code, 200)
        self.assertEqual(self.post(action='estimate', product=pid, revision=1, used='300').status_code, 409)
        self.assertEqual(self.post(action='estimate', product=pid, revision=2, used='300').json, {'cost_pence': 500})
        self.assertEqual(material_ledger_snapshot(job)['actual_material_cost_pence'], 200)

    def test_private_and_explicitly_configured(self):
        with app.test_client() as visitor:
            self.assertEqual(visitor.get(self.path).status_code, 302)
        self.assertEqual(self.client.get(self.path).json, {'kits': []})
        self.assertEqual(self.client.post(self.path, json={'action': 'save'}).status_code, 403)
        for fields in ({'price': ''}, {'price': 100}, {'clear_ml': '0'}, {'hardener_ml': '-2500'}):
            self.assertEqual(self.save(**fields).status_code, 400)
        good = self.save().json
        pid = good['selected']
        self.assertEqual(self.post(action='estimate', product=pid, revision=1, used='0').status_code, 400)
        self.assertEqual(self.post(action='estimate', product=pid, revision=True, used='300').status_code, 409)

    def test_dashboard_loads_distinct_kit_inputs(self):
        page = self.client.get('/').get_data(as_text=True)
        self.assertIn('/static/hq-quote-kits.js', page)
        self.assertIn('id="qKitOther"', page)
        self.assertIn('Estimated mixed usage (ml)', page)
        self.assertIn('id="quoteMaterials"', page)


    def test_range_uses_one_saved_revision_and_never_posts_usage(self):
        pid = self.save().json['selected']
        job = create_test_job()
        def bounds(low, high, revision=1):
            return self.post(action='estimate_range', product=pid, revision=revision, low=low, high=high)
        self.assertEqual(bounds('300', '600').json, {'low_pence': 400, 'high_pence': 800})
        self.assertEqual(bounds('0', '0').json, {'low_pence': 0, 'high_pence': 0})
        for low, high in (('', '600'), ('700', '600'), ('-1', '600'), ('300', '600.0001'), (300, '600')):
            self.assertEqual(bounds(low, high).status_code, 400)
        self.assertEqual(self.save(product_id=pid, product_revision='1', price='125.00').status_code, 200)
        self.assertEqual(bounds('300', '600').status_code, 409)
        self.assertEqual(bounds('300', '600', 2).json, {'low_pence': 500, 'high_pence': 1000})
        self.assertEqual(material_ledger_snapshot(job)['entry_count'], 0)
        with app.test_client() as visitor:
            self.assertEqual(visitor.post(self.path, json=dict(action='estimate_range')).status_code, 302)


    def test_private_price_range_recomputes_scope_and_kit_from_one_snapshot(self):
        pid = self.save().json['selected']
        job = create_test_job()
        path = '/api/hq/quote/private-bodywork-range'
        workbook = dict(services={'Synthetic repair': {'guidance_inputs': {
            'hours': '10', 'materials': '200', 'consumables': '99',
            'trade_multiplier': '1.1', 'retail_multiplier': '1.2'}}},
            price_settings={'trade_rate': '70', 'retail_rate': '85',
                            'uplift_strength': '1', 'trade_premium': '0.1', 'retail_premium': '0.1'})
        data = dict(service='Synthetic repair', tier='trade', scope='panel',
                    stages=dict(repair=['1','1.5'], lines=['0','0'], match=['0.5','0.5'],
                                paint=['0.5','1'], reserve=['0','0']),
                    product=pid, revision=1, low='300', high='600', other='26.51',
                    materials_reviewed=True, consumables='10', overhead='5')
        def submit(**changes):
            return self.client.post(path, json=dict(data, **changes), headers={'X-HQ-CSRF':'csrf'})
        with patch.dict(app.extensions, hq_sheets_connection=lambda: ('synthetic', float('inf'))), \
             patch('hq_sheets_live.read_workbook_with_access_token', return_value=workbook) as load:
            response = submit(hours_bounds=['0','0'], replacement_material_pence=[0,0])
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            self.assertIn('no-store', response.headers['Cache-Control'])
            self.assertEqual(response.json['minimum_pence'], [19000,26000])
            self.assertEqual(response.json['replacement_material_pence'], [3051,3451])
            self.assertFalse(response.json['offer_comparison_available'])
            self.assertTrue(response.json['snapshot_only'])
            load.assert_called_once_with('synthetic', include_price_guidance=True)
            for changes in (dict(stages={'repair':['2','3']}), dict(scope='check'),
                            dict(scope='blend'), dict(materials_reviewed=False), dict(other=''),
                            dict(consumables=''), dict(revision=True)):
                with self.subTest(changes=changes):
                    self.assertEqual(submit(**changes).status_code, 400)
            self.assertEqual(submit(revision=2).status_code, 409)
            self.assertEqual(submit(tier='retail').json['minimum_pence'], [22000,30500])
            self.assertEqual(self.client.post(path, json=data).status_code, 403)
            self.assertEqual(material_ledger_snapshot(job)['entry_count'], 0)
            with app.test_client() as visitor:
                self.assertEqual(visitor.post(path, json=data).status_code, 302)
            def changed_pack(*args, **kwargs):
                self.assertEqual(self.save(product_id=pid, product_revision='1', price='125.00').status_code, 200)
                return workbook
            load.side_effect = changed_pack
            self.assertEqual(submit().status_code, 409)
        with patch.dict(app.extensions, hq_sheets_connection=lambda: ('synthetic', float('inf'))), \
             patch('hq_sheets_live.read_workbook_with_access_token', return_value=workbook):
            self.assertEqual(submit(revision=2).json['replacement_material_pence'], [3151,3651])
        with patch.dict(app.extensions, hq_sheets_connection=lambda: None):
            self.assertEqual(submit(revision=2).status_code, 401)
