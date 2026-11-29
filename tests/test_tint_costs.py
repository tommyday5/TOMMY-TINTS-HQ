import copy
import hashlib
import os
import re
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch, Mock

from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_cost_library import get_item, list_items, apply_change, _public_form
from hq_cost_library_import import HEADERS, digest
from hq_private_recovery import create_snapshot
from hq_tint_costs import (FILM_LABEL,tables,state,material_cost,parse_source,
                           import_recipes,save_settings,source,_actor)


class TintCostsTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]);self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,HQ_DATA_DIR=tmp.name,HQ_SESSION_SECRET='tint-test',
            GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid')
        env.start();self.addCleanup(env.stop)
        ctx=app.app_context();ctx.push();self.addCleanup(ctx.pop)
        self.secret=app.secret_key
        with connect() as db:tables(db)
        self.root=Path(tmp.name)
        self.snapshot=create_snapshot(uuid.uuid4().hex)
        row=['Synthetic tint service',1,'=ROUND(1.1*Settings!$F$21,2)',.75,1.2,1.15,1.2,1.3,'Synthetic note','Time based','Owner approval required','Customer note']
        raw=[[HEADERS,row],[[FILM_LABEL,10]]]
        effective=copy.deepcopy(raw);effective[0][1][2]=11
        self.reads=[raw,effective];self.op=uuid.uuid4().hex

    def proof(self):
        path=self.root/'private_recovery_snapshots'/(self.snapshot+'.sqlite3')
        return dict(plaintext_digest=hashlib.sha256(path.read_bytes()).hexdigest(),encrypted_digest='a'*64)

    def adopt(self,reads=None,approval=None,op=None):
        return import_recipes(reads or self.reads,self.snapshot,op or self.op,'owner',self.secret,approval,**self.proof())

    def saved(self):
        _,stamp=self.adopt();self.adopt(approval=stamp)
        return list_items()[0]

    def setting_form(self,film='12.34',metres='1.10'):
        with connect() as db:current=state(db)
        return {'operation':uuid.uuid4().hex,'film':film,
            'stamp':digest([current,_actor(self.secret,'owner')],self.secret),
            **{'metres_'+r['item_id']:metres for r in current['recipes']}}

    def test_verified_recipe_import_replay_and_calculation_parity(self):
        self.assertEqual(material_cost(1,50),1)
        m,stamp=self.adopt();self.assertEqual(m['film'],1000)
        self.assertEqual(m['created'][0]['metres'],110)
        self.adopt(approval=stamp);self.adopt(approval=stamp)
        self.assertEqual(len(list_items()),1)
        item=get_item(list_items()[0]['id']);self.assertTrue(item['tint_linked'])
        self.assertEqual(item['material_pence'],1100)
        self.assertEqual(item['approval_rule'],'Owner approval required')
        with connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM hq_cost_library_events').fetchone()[0],1)
            self.assertEqual(state(db)['recipes'][0]['source_formula'],'=ROUND(1.1*Settings!$F$21,2)')

    def test_unsupported_formulas_and_missing_or_changed_inputs_fail_closed(self):
        for index,value in [(2,'=SUM(1,2)'),(2,'=ROUND(1.1*Settings!F21,2)'),(1,'=1')]:
            data=copy.deepcopy(self.reads);data[0][0][1][index]=value
            with self.subTest(value=value),self.assertRaises(ValueError):parse_source(data)
        for value in ('=10','',None,True):
            data=copy.deepcopy(self.reads);data[0][1][0][1]=value;data[1][1][0][1]=value
            with self.subTest(value=value),self.assertRaises(ValueError):parse_source(data)
        data=copy.deepcopy(self.reads);data[1][0][1][2]=10.99
        with self.assertRaisesRegex(ValueError,'differs'):parse_source(data)
        data=copy.deepcopy(self.reads);data[1][0][1][8]='Different note'
        with self.assertRaises(ValueError):parse_source(data)
        data=copy.deepcopy(self.reads)
        for read in data:read[0].append(copy.deepcopy(read[0][1]))
        with self.assertRaisesRegex(ValueError,'Duplicate'):parse_source(data)

    def test_changed_preview_and_existing_service_never_overwritten(self):
        _,stamp=self.adopt();changed=copy.deepcopy(self.reads)
        changed[0][1][0][1]=11;changed[1][1][0][1]=11;changed[1][0][1][2]=12.1
        with self.assertRaisesRegex(ValueError,'changed'):self.adopt(changed,approval=stamp)
        self.assertEqual(list_items(),[])
        self.saved()
        with self.assertRaises(ValueError):self.adopt(op=uuid.uuid4().hex)

    def test_native_settings_recalculate_audit_replay_stale_and_no_provider(self):
        item=self.saved();form=self.setting_form()
        with patch('requests.get') as get,patch('requests.post') as post:
            save_settings(form,'owner',self.secret);save_settings(form,'owner',self.secret)
        get.assert_not_called();post.assert_not_called()
        updated=get_item(item['id']);self.assertEqual((updated['material_pence'],updated['revision']),(1357,1))
        with connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM hq_tint_operations').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM hq_cost_library_events').fetchone()[0],2)
        with self.assertRaises(ValueError):save_settings({**form,'film':'13'},'owner',self.secret)
        stale=self.setting_form();new=self.setting_form('14','1.25');save_settings(new,'owner',self.secret)
        with self.assertRaisesRegex(ValueError,'changed'):save_settings(stale,'owner',self.secret)
        self.assertEqual(get_item(item['id'])['material_pence'],1750)

    def test_individual_material_override_blocked_other_edits_and_archived_recalc_supported(self):
        item=self.saved();fields=_public_form(get_item(item['id']));fields['material_cost']='99.00'
        def change(action,fields=fields,revision=0):
            return apply_change(action=action,item_id=item['id'],expected_revision=revision,
                operation_id=uuid.uuid4().hex,fields=fields,owner='owner',secret=self.secret)
        with self.assertRaisesRegex(ValueError,'tint film settings'):change('save')
        fields['material_cost']='11.00';fields['notes']='Owner edited note';change('save')
        change('archive',revision=1)
        form=self.setting_form('20');save_settings(form,'owner',self.secret)
        self.assertEqual(list_items(),[])
        row=get_item(item['id']);self.assertEqual((row['material_pence'],row['notes'],row['is_archived']),(2200,'Owner edited note',1))
        change('restore',revision=row['revision'])
        self.assertEqual(list_items()[0]['material_pence'],2200)

    def test_existing_job_snapshot_and_selling_price_unchanged_new_estimates_use_new_cost(self):
        from hq_core_records import create_test_job,read_work_record
        from hq_work_cost_estimates import apply_estimate,estimate_snapshot
        item=self.saved();wid=create_test_job();work=read_work_record(wid)
        payload={'operation_id':uuid.uuid4().hex,'work_revision':str(work['revision']),
            'expected_revision':'0','source_item_id':item['id'],'source_item_revision':'0',
            'hours':'1','materials':'11','consumables':'.75','note':'Synthetic'}
        payload['consumables']='0.75'
        apply_estimate(wid,'save',payload,'owner',self.secret)
        save_settings(self.setting_form('20'),'owner',self.secret)
        _,saved,choices=estimate_snapshot(wid)
        self.assertEqual(saved['material_pence'],1100)
        self.assertEqual(choices[0]['material_pence'],2200)
        self.assertEqual(read_work_record(wid)['price_pence'],work['price_pence'])

    def test_owner_routes_csrf_privacy_and_source_failure(self):
        client=app.test_client();self.assertEqual(client.get('/hq/cost-library/tint-settings').status_code,302)
        with client.session_transaction() as s,auth_db() as db:
            s.update(hq_sid=issue_session(db,'owner'),google_sub='owner',csrf='test')
        self.assertEqual(client.post('/hq/cost-library/tint-settings',data={'action':'save'}).status_code,403)
        form={'csrf':'test','action':'preview','operation':self.op,'snapshot':self.snapshot,**self.proof(),'offline_confirm':'yes'}
        with patch('hq_tint_costs.source',return_value=self.reads):
            response=client.post('/hq/cost-library/tint-settings',data=form)
            self.assertEqual(response.status_code,200);self.assertIn('no-store',response.headers['Cache-Control'])
            stamp=re.search(rb'name="stamp" value="([a-f0-9]+)"',response.data)[1].decode()
            result=client.post('/hq/cost-library/tint-settings',data={**form,'action':'apply','stamp':stamp,'confirm':'yes'})
            self.assertEqual(result.status_code,200);self.assertIn(b'Tint recipes imported',result.data)
        edit=client.get('/hq/cost-library/'+list_items()[0]['id'])
        self.assertIn(b'readonly aria-describedby="film-help"',edit.data)
        fields=self.setting_form();response=client.post('/hq/cost-library/tint-settings',data={**fields,'action':'save','csrf':'test'})
        self.assertEqual(response.status_code,303)
        response=client.get('/hq/cost-library/tint-settings?saved=1')
        self.assertIn(b'audit trail',response.data)

    def test_api_reads_are_bounded_read_only(self):
        replies=[Mock(),Mock()]
        for r,data in zip(replies,self.reads):r.json.return_value={'valueRanges':[{'values':x} for x in data]}
        with patch.dict(app.extensions,{'hq_sheets_connection':lambda:('synthetic',10**12)}),patch('hq_tint_costs.requests.get',side_effect=replies) as get:
            self.assertEqual(source(),self.reads);self.assertEqual(get.call_count,2)
            self.assertTrue(all(c.kwargs['timeout']==6 for c in get.call_args_list))
            self.assertEqual(dict(get.call_args_list[0].kwargs['params'])['valueRenderOption'],'FORMULA')

    def test_source_error_is_redacted_and_owner_bound_settings_reject_replay(self):
        import requests
        client=app.test_client()
        with client.session_transaction() as s,auth_db() as db:
            s.update(hq_sid=issue_session(db,'owner'),google_sub='owner',csrf='test')
        with patch('hq_tint_costs.source',side_effect=requests.RequestException('synthetic-secret')):
            result=client.post('/hq/cost-library/tint-settings',data={'csrf':'test','action':'preview',
                'snapshot':self.snapshot,'operation':self.op,**self.proof(),'offline_confirm':'yes'})
        self.assertEqual(result.status_code,503);self.assertNotIn(b'synthetic-secret',result.data)
        self.assertEqual(list_items(),[])
        self.saved();form=self.setting_form()
        with self.assertRaisesRegex(ValueError,'changed'):save_settings(form,'another-owner',self.secret)
        save_settings(form,'owner',self.secret)
        with self.assertRaises(ValueError):save_settings(form,'another-owner',self.secret)

    def test_recovery_gate_and_literal_reversal_isolation(self):
        from hq_cost_library_import import reverse_batch
        with self.assertRaisesRegex(ValueError,'SHA-256'):
            import_recipes(self.reads,self.snapshot,self.op,'owner',self.secret)
        with self.assertRaisesRegex(ValueError,'does not match'):
            import_recipes(self.reads,self.snapshot,self.op,'owner',self.secret,plaintext_digest='b'*64,encrypted_digest='a'*64)
        m,stamp=self.adopt()
        self.assertEqual(m['recovery']['sqlite_sha256'],self.proof()['plaintext_digest'])
        with self.assertRaisesRegex(ValueError,'changed'):
            import_recipes(self.reads,self.snapshot,self.op,'owner',self.secret,stamp,plaintext_digest=self.proof()['plaintext_digest'],encrypted_digest='b'*64)
        self.adopt(approval=stamp)
        with self.assertRaisesRegex(ValueError,'separate linked-setting reversal'):
            reverse_batch(self.op,'owner',self.secret)
        self.assertEqual(len(list_items()),1)

    def test_linked_batch_reversal_preserves_setting_and_source_history(self):
        from hq_cost_library_import import reverse_batch
        item=self.saved()
        with connect() as db: before=state(db)
        manifest,stamp=reverse_batch(self.op,'owner',self.secret,tint=True)
        self.assertEqual(manifest['retained_tint_state'],before)
        self.assertEqual(len(manifest['rows']),1)
        with self.assertRaises(ValueError):
            reverse_batch(self.op,'another-owner',self.secret,stamp,tint=True)
        reverse_batch(self.op,'owner',self.secret,stamp,tint=True)
        reverse_batch(self.op,'owner',self.secret,stamp,tint=True)
        with self.assertRaises(ValueError):
            reverse_batch(self.op,'owner',self.secret,stamp)
        self.assertEqual(list_items(),[])
        archived=get_item(item['id'])
        self.assertEqual((archived['is_archived'],archived['revision'],archived['material_pence']),(1,1,1100))
        self.assertTrue(archived['tint_linked'])
        with connect() as db:
            self.assertEqual(state(db)['setting'],before['setting'])
            self.assertEqual(db.execute('SELECT count(*) FROM hq_cost_library_sources').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM hq_cost_library_import_reversals').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM hq_cost_library_events').fetchone()[0],2)

    def test_linked_reversal_blocks_changed_settings_and_used_services(self):
        from hq_cost_library_import import reverse_batch
        from hq_core_records import create_test_job,read_work_record
        from hq_work_cost_estimates import apply_estimate
        item=self.saved();wid=create_test_job();work=read_work_record(wid)
        _,stamp=reverse_batch(self.op,'owner',self.secret,tint=True)
        apply_estimate(wid,'save',{'operation_id':uuid.uuid4().hex,'work_revision':str(work['revision']),
            'expected_revision':'0','source_item_id':item['id'],'source_item_revision':'0',
            'hours':'1','materials':'11','consumables':'0.75','note':'Synthetic'},'owner',self.secret)
        with self.assertRaisesRegex(ValueError,'job planning'):
            reverse_batch(self.op,'owner',self.secret,stamp,tint=True)
        save_settings(self.setting_form('20'),'owner',self.secret)
        with self.assertRaisesRegex(ValueError,'Film settings changed'):
            reverse_batch(self.op,'owner',self.secret,tint=True)
        self.assertEqual(len(list_items()),1)

    def test_linked_reversal_owner_http_preview_confirmation_reload(self):
        self.saved();client=app.test_client();url='/hq/cost-library/import-history'
        self.assertEqual(client.get(url).status_code,302)
        with client.session_transaction() as s,auth_db() as db:
            s.update(hq_sid=issue_session(db,'owner'),google_sub='owner',csrf='test')
        self.assertIn(b'Preview linked tint reversal',client.get(url).data)
        form={'csrf':'test','action':'preview','batch':self.op,'kind':'tint'}
        self.assertEqual(client.post(url,data={**form,'csrf':'wrong'}).status_code,403)
        preview=client.post(url,data=form)
        self.assertEqual(preview.status_code,200)
        stamp=re.search(rb'name="stamp" value="([a-f0-9]+)"',preview.data)[1].decode()
        self.assertIn(b'not deleted',preview.data)
        self.assertEqual(client.post(url,data={**form,'action':'apply','stamp':stamp}).status_code,409)
        self.assertEqual(client.post(url,data={**form,'action':'apply','stamp':stamp,'confirm':'yes'}).status_code,200)
        self.assertIn(b'Reversed',client.get(url).data)
        self.assertEqual(list_items(),[])
