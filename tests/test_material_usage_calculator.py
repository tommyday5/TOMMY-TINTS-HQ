import json
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch
from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import create_test_job, StaleWorkRecordError
from hq_material_usage_calculator import save_product,preview,post_preview,products,serializer
from hq_work_materials import material_ledger_snapshot
from hq_work_timer import transition,snapshot,live_status
from hq_work_cost_overview import cost_overview_snapshot
from hq_grouped_job_pdf import grouped_snapshot

class MaterialUsageCalculatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        env=patch.dict(os.environ,HQ_DATA_DIR=self.tmp.name,HQ_SESSION_SECRET='test-material',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid');env.start();self.addCleanup(env.stop)
        ctx=app.app_context();ctx.push();self.addCleanup(ctx.pop)
        self.job=create_test_job()
        with connect() as db:db.execute("UPDATE hq_work_records SET status='in_progress',price_pence=55000 WHERE id=?",(self.job,))
        self.client=app.test_client()
        with self.client.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),csrf='test',google_sub='owner')
    def product(self,**extra):
        form=dict(operation=uuid.uuid4().hex,name='Synthetic lacquer + hardener',unit='ml',method='clearcoat_kit',clear_ml='5000',hardener_ml='2500',price='100',product_revision='0')
        form.update(extra);return save_product(form,'owner')
    def data(self,pid,used='150'):
        return preview(self.job,dict(product=pid,used=used),'owner')
    def test_kit_uses_total_volume_and_rounds_exact_pence(self):
        p=self.product();d=self.data(p);self.assertEqual(d['cost_pence'],200)
        self.assertEqual(self.data(p,'1')['cost_pence'],1)
        self.assertEqual(self.data(p,'300')['cost_pence'],400)
        post_preview(d,'owner');ledger=material_ledger_snapshot(self.job)
        self.assertEqual(ledger['actual_material_cost_pence'],200)
        self.assertEqual(ledger['entries'][0]['quantity_milli'],150000)
        self.assertEqual(cost_overview_snapshot(self.job)['material_recorded_total_pence'],200)
        self.assertEqual(grouped_snapshot([self.job],True)[0]['actual_materials'],200)
    def test_historical_mixed_kit_basis_reconciliation_is_preview_only(self):
        # Synthetic J0083 arithmetic fixture, not the actual imported job or kit.
        # The historical denominator is represented as a generic 5 L pack;
        # the proposed complete kit is 5 L clear plus 2.5 L hardener.
        p=self.product(method='quantity',pack='5000')
        original=self.data(p,'600')
        self.assertEqual(original['cost_pence'],1200)
        clear_entry=post_preview(original,'owner')
        base=preview(self.job,dict(entry_method='direct',
            direct_name='Synthetic basecoat',used='100',direct_cost='26.51'),'owner')
        post_preview(base,'owner')
        before=material_ledger_snapshot(self.job)
        self.assertEqual(before['known_cost_subtotal_pence'],3851)
        # No filler measurement was supplied: do not manufacture a filler entry
        # or claim the known subtotal is the complete historical materials bill.
        self.assertEqual(before['entry_count'],2)
        self.product(product_id=p,product_revision='1')
        proposed=self.data(p,'600')
        self.assertEqual(proposed['cost_pence'],800)
        self.assertEqual(proposed['cost_pence']+base['cost_pence'],3451)
        self.assertEqual(original['cost_pence']-proposed['cost_pence'],400)
        # Changing the catalogue and previewing a possible correction must
        # leave the saved usage, original basis, price and payment evidence alone.
        after=material_ledger_snapshot(self.job)
        self.assertEqual(after['known_cost_subtotal_pence'],3851)
        self.assertEqual(after['entry_count'],2)
        self.assertEqual(before['entries'],after['entries'])
        self.assertFalse(after['payment_verified'])
        with connect() as db:
            saved=json.loads(db.execute(
                'SELECT preview FROM hq_material_calculated_entries WHERE entry_id=?',
                (clear_entry,)).fetchone()[0])
            self.assertEqual(saved['basis'],original['basis'])
            self.assertEqual(saved['cost_pence'],1200)
            self.assertEqual(db.execute(
                'SELECT price_pence FROM hq_work_records WHERE id=?',
                (self.job,)).fetchone()[0],55000)
    def test_pack_unit_costs_direct_mixing_and_unknowns(self):
        p=self.product(name='Synthetic primer',method='quantity',pack='5000',price='65')
        self.assertEqual(self.data(p,'150')['cost_pence'],195)
        filler=self.product(name='Synthetic filler',method='quantity',pack='1000',price='20',unit='g')
        self.assertEqual(self.data(filler,'30')['cost_pence'],60)
        direct=preview(self.job,dict(entry_method='direct',direct_name='Synthetic basecoat',used='100',direct_cost='8.61'),'owner')
        self.assertEqual(direct['cost_pence'],861)
        self.assertIsNone(material_ledger_snapshot(self.job)['actual_material_cost_pence'])
    def test_durable_audited_idempotent_post_and_immutable_basis(self):
        p=self.product();d=self.data(p);entry=post_preview(d,'owner')
        self.assertEqual(post_preview(d,'owner'),entry)
        self.product(product_id=p,product_revision='1',price='200')
        ledger=material_ledger_snapshot(self.job);self.assertEqual(ledger['entry_count'],1)
        self.assertEqual(ledger['actual_material_cost_pence'],200)
        with connect() as db:
            saved=db.execute('SELECT preview FROM hq_material_calculated_entries WHERE entry_id=?',(entry,)).fetchone()[0]
            self.assertEqual(json.loads(saved)['basis']['purchase_price'],'100')
            self.assertEqual(db.execute('SELECT COUNT(*) FROM hq_material_cost_product_events').fetchone()[0],2)
            self.assertEqual(db.execute('SELECT price_pence FROM hq_work_records WHERE id=?',(self.job,)).fetchone()[0],55000)
    def test_changed_product_or_job_prevents_stale_post_without_partial_entry(self):
        p=self.product();d=self.data(p)
        self.product(product_id=p,product_revision='1',price='120')
        with self.assertRaises(StaleWorkRecordError):post_preview(d,'owner')
        d=self.data(p)
        with connect() as db:db.execute('UPDATE hq_work_records SET revision=revision+1 WHERE id=?',(self.job,))
        with self.assertRaises(StaleWorkRecordError):post_preview(d,'owner')
        self.assertEqual(material_ledger_snapshot(self.job)['entry_count'],0)
    def test_product_replay_and_edit_concurrency(self):
        op=uuid.uuid4().hex;p=self.product(operation=op)
        self.assertEqual(self.product(operation=op),p)
        with self.assertRaises(ValueError):self.product(operation=op,price='200')
        with self.assertRaises(StaleWorkRecordError):self.product(product_id=p,product_revision='0')
    def test_invalid_numbers_no_seeding_and_closed_job_gates(self):
        self.assertEqual(products(),[])
        for bad in ('-1','NaN','Infinity','1e3','0','1.0001'):
            with self.assertRaises(ValueError):self.product(method='quantity',pack=bad)
        p=self.product()
        for bad in ('0','-1','NaN','1.0001'):
            with self.assertRaises(ValueError):self.data(p,bad)
        with connect() as db:db.execute("UPDATE hq_work_records SET status='completed' WHERE id=?",(self.job,))
        with self.assertRaises(ValueError):self.data(p)
    def test_actual_running_timer_survives_preview_product_updates_and_material_save(self):
        with patch('hq_work_timer.now',return_value=100000):transition(self.job,'start',-1,uuid.uuid4().hex,'',allowance='390')
        with patch('hq_work_timer.now',return_value=100120):
            before=snapshot(self.job);p=self.product();d=self.data(p);post_preview(d,'owner');after=snapshot(self.job)
            self.assertEqual(before,after)
            self.assertEqual(after['state'],'running');self.assertEqual(after['display_seconds'],120)
            self.assertEqual(live_status(self.job)['active_seconds'],120)
    def test_owner_csrf_preview_confirmation_tamper_and_no_auto_save(self):
        path='/hq/work/'+self.job+'/materials/calculate';p=self.product()
        stranger=app.test_client();self.assertEqual(stranger.get(path).status_code,302)
        self.assertEqual(self.client.post(path,data={'action':'preview'}).status_code,403)
        page=self.client.get(path);self.assertEqual(page.status_code,200);self.assertIn('no-store',page.headers['Cache-Control'])
        r=self.client.post(path,data={'csrf':'test','action':'preview','entry_method':'product','product':p,'used':'150'})
        self.assertEqual(r.status_code,200);self.assertIn(b'2.00',r.data)
        self.assertEqual(material_ledger_snapshot(self.job)['entry_count'],0)
        token=serializer().dumps(self.data(p))
        self.assertEqual(self.client.post(path,data={'csrf':'test','action':'save','preview':token}).status_code,400)
        self.assertEqual(self.client.post(path,data={'csrf':'test','action':'save','preview':token+'wrong','confirm':'yes'}).status_code,400)
        good=self.client.post(path,data={'csrf':'test','action':'save','preview':token,'confirm':'yes'})
        self.assertEqual(good.status_code,303)
        self.assertEqual(self.client.post(path,data={'csrf':'test','action':'save','preview':token,'confirm':'yes'}).status_code,303)
        self.assertEqual(material_ledger_snapshot(self.job)['entry_count'],1)

    def test_timer_inline_preview_save_and_retry_keep_clock_and_price(self):
        import re
        timer_path = '/hq/work/' + self.job + '/time'
        path = '/hq/work/' + self.job + '/materials/calculate?timer=1'
        with patch('hq_work_timer.now', return_value=100000):
            transition(self.job, 'start', -1, uuid.uuid4().hex, '', allowance='390')
        p = self.product()
        with patch('hq_work_timer.now', return_value=100120):
            before = snapshot(self.job)
            timer_page = self.client.get(timer_path)
            self.assertIn(b'href="#timerMaterials"', timer_page.data)
            self.assertIn(b'id="timerMaterials"', timer_page.data)
            self.assertIn(path.encode(), timer_page.data)
            self.assertEqual(app.test_client().get(path).status_code, 302)
            self.assertEqual(self.client.post(path, data={'action':'preview'}).status_code, 403)
            panel = self.client.get(path)
            self.assertIn(b'data-timer-material-fragment', panel.data)
            self.assertNotIn(b'Reusable pack prices', panel.data)
            self.assertIn('no-store', panel.headers['Cache-Control'])
            bad = self.client.post(path, data=dict(csrf='test', action='preview', product=p, used='0'))
            self.assertEqual(bad.status_code, 400)
            self.assertIn(b'role="alert"', bad.data)
            preview_response = self.client.post(path, data=dict(csrf='test', action='preview', product=p, used='150'))
            self.assertIn(b'2.00', preview_response.data)
            self.assertEqual(material_ledger_snapshot(self.job)['entry_count'], 0)
            token = re.search(rb'name="preview" value="([^"]+)"', preview_response.data)[1].decode()
            data = dict(csrf='test', action='save', confirm='yes', preview=token)
            for _ in range(2):
                saved = self.client.post(path, data=data)
                self.assertEqual(saved.status_code, 200)
                self.assertIn(b'data-saved="yes"', saved.data)
                self.assertIn('Saved materials total: £2.00'.encode(), saved.data)
            self.assertEqual(before, snapshot(self.job))
            self.assertEqual(live_status(self.job)['active_seconds'], 120)
        material = material_ledger_snapshot(self.job)
        self.assertEqual(material['entry_count'], 1)
        self.assertEqual(material['actual_material_cost_pence'], 200)
        self.assertEqual(grouped_snapshot([self.job], True)[0]['actual_materials'], 200)
        with connect() as db:
            self.assertEqual(db.execute('SELECT price_pence FROM hq_work_records WHERE id=?',
                                        (self.job,)).fetchone()[0], 55000)

    def test_create_reusable_pack_from_timer_then_calculate_actual_quantity(self):
        import re
        from hq_material_usage_calculator import products
        path = '/hq/work/' + self.job + '/materials/calculate?timer=1'
        pack_id = uuid.uuid4().hex
        fields = dict(csrf='test', action='product', operation=pack_id,
                      name='Synthetic thinner', method='quantity', unit='ml', pack='5000', price='24.00')
        self.assertIn(b'Add new product', self.client.get(path).data)
        self.assertEqual(self.client.post(path, data=dict(fields, csrf='wrong')).status_code, 403)
        before = material_ledger_snapshot(self.job)
        for _ in range(2):
            response = self.client.post(path, data=fields)
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'Product saved for future jobs', response.data)
            self.assertRegex(response.data, rb'value="' + pack_id.encode() + rb'" selected')
        self.assertEqual([p['id'] for p in products()], [pack_id])
        self.assertEqual(material_ledger_snapshot(self.job), before)
        self.assertIn(b'Synthetic thinner', self.client.get(path).data)
        self.assertEqual(self.client.post(path, data=dict(fields, product_id=pack_id)).status_code, 403)
        duplicate = self.client.post(path, data=dict(fields, operation=uuid.uuid4().hex))
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn(b'That product name already exists', duplicate.data)
        preview_result = self.client.post(path, data=dict(csrf='test', action='preview',
                                           entry_method='product', product=pack_id, used='250'))
        self.assertEqual(preview_result.status_code, 200)
        self.assertIn('£1.20'.encode(), preview_result.data)
        token = re.search(rb'name="preview" value="([^"]+)"', preview_result.data)[1].decode()
        self.client.post(path, data=dict(csrf='test', action='save', confirm='yes', preview=token))
        self.assertEqual(material_ledger_snapshot(self.job)['actual_material_cost_pence'], 120)
        self.assertEqual(grouped_snapshot([self.job], True)[0]['actual_materials'], 120)
