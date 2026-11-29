import copy
import hashlib
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_private_recovery import create_snapshot
from hq_cost_library import list_items, apply_change, _public_form
from hq_cost_library_import import HEADERS, tables, parse_source, import_rows, read_source, reverse_batch, BATCH_LIMIT

class CostLibraryImportTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]);self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,HQ_DATA_DIR=tmp.name,HQ_SESSION_SECRET='test-import',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid')
        env.start();self.addCleanup(env.stop)
        ctx=app.app_context();ctx.push();self.addCleanup(ctx.pop)
        self.secret=app.secret_key
        with connect() as db:tables(db)
        self.root=Path(tmp.name)
        self.snapshot=create_snapshot(uuid.uuid4().hex)
        self.raw=[HEADERS,['Synthetic bumper repair',2.8,14,6,1.35,1,1.1,1.55,'Synthetic note','','Owner review','No internal costs in customer document']]
        self.operation=uuid.uuid4().hex
    def proof(self,snapshot=None):
        path=self.root/'private_recovery_snapshots'/((snapshot or self.snapshot)+'.sqlite3')
        return dict(plaintext_digest=hashlib.sha256(path.read_bytes()).hexdigest(),encrypted_digest='a'*64)
    def run_import(self,raw=None,effective=None,approval=None,operation=None,snapshot=None):
        raw=raw if raw is not None else self.raw
        return import_rows(raw,effective if effective is not None else raw,snapshot or self.snapshot,operation or self.operation,'owner',self.secret,approval,**self.proof(snapshot))
    def test_atomic_import_audit_replay_native_edit_and_same_values_skip(self):
        manifest,stamp=self.run_import();self.assertEqual(len(manifest['created']),1)
        self.run_import(approval=stamp);self.run_import(approval=stamp)
        row=list_items()[0]
        self.assertEqual((row['default_hours_hundredths'],row['material_pence']),(280,1400))
        with connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM hq_cost_library_events').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT sheet_row FROM hq_cost_library_sources').fetchone()[0],5)
        snap=create_snapshot(uuid.uuid4().hex)
        m,_=self.run_import(operation=uuid.uuid4().hex,snapshot=snap)
        self.assertEqual((len(m['created']),m['skipped']),(0,1))
        from hq_cost_library import get_item
        fields=_public_form(get_item(row['id']));fields['material_cost']='15.00'
        apply_change(action='save',item_id=row['id'],expected_revision=0,operation_id=uuid.uuid4().hex,fields=fields,owner='owner',secret=self.secret)
        self.assertEqual(list_items()[0]['material_pence'],1500)
        with self.assertRaises(ValueError):self.run_import(approval=stamp+'x')
    def test_source_change_and_native_drift_cannot_apply_old_preview(self):
        _,stamp=self.run_import()
        changed=copy.deepcopy(self.raw);changed[1][2]=15
        with self.assertRaisesRegex(ValueError,'changed'):self.run_import(raw=changed,approval=stamp)
        self.assertEqual(list_items(),[])
        bad=copy.deepcopy(self.raw);bad[1][2]=None
        with self.assertRaises(ValueError):self.run_import(raw=bad)
        self.assertEqual(list_items(),[])
        self.run_import(approval=stamp)
        with self.assertRaisesRegex(ValueError,'Snapshot'):
            self.run_import(operation=uuid.uuid4().hex)
    def test_conflict_blocks_whole_batch_and_preserves_owner_values(self):
        _,stamp=self.run_import();self.run_import(approval=stamp)
        snap=create_snapshot(uuid.uuid4().hex)
        changed=copy.deepcopy(self.raw);changed[1][2]=15
        changed.append(['Another service',1,2,3,1,1,1,1])
        with self.assertRaisesRegex(ValueError,'differ'):
            self.run_import(raw=changed,snapshot=snap,operation=uuid.uuid4().hex)
        self.assertEqual(len(list_items()),1)
        self.assertEqual(list_items()[0]['material_pence'],1400)
    def test_formula_services_are_deferred_not_frozen_and_missing_values_block(self):
        raw=copy.deepcopy(self.raw);raw.append(['Tint calculation',1,'=ROUND(1.1*Settings!F21,2)',1,1,1,1,1])
        effective=copy.deepcopy(raw);effective[2][2]=8.8
        m,stamp=self.run_import(raw,effective)
        self.assertEqual(len(m['deferred']),1)
        self.run_import(raw,effective,approval=stamp)
        self.assertEqual(len(list_items()),1)
        with self.assertRaises(ValueError):parse_source([HEADERS,['Bad',1,2]], [HEADERS,['Bad',1,2]])
        duplicate=copy.deepcopy(self.raw);duplicate.append(copy.deepcopy(duplicate[1]))
        with self.assertRaisesRegex(ValueError,'Duplicate'):parse_source(duplicate,duplicate)
    def test_owner_only_csrf_preview_apply_and_no_store(self):
        c=app.test_client();self.assertEqual(c.get('/hq/cost-library/import').status_code,302)
        with c.session_transaction() as s,auth_db() as db:
            s.update(hq_sid=issue_session(db,'owner'),google_sub='owner',csrf='test')
        self.assertEqual(c.post('/hq/cost-library/import',data={'action':'apply'}).status_code,403)
        form={'csrf':'test','action':'preview','snapshot':self.snapshot,'operation':self.operation,**self.proof(),'offline_confirm':'yes'}
        with patch('hq_cost_library_import.read_source',return_value=(self.raw,self.raw)):
            response=c.post('/hq/cost-library/import',data=form)
            self.assertEqual(response.status_code,200);self.assertEqual(response.headers['Cache-Control'],'no-store')
            self.assertIn(b'1 new services',response.data)
            import re
            stamp=re.search(rb'name="stamp" value="([a-f0-9]+)"',response.data)[1].decode()
            result=c.post('/hq/cost-library/import',data={**form,'action':'apply','stamp':stamp,'confirm':'yes'})
            self.assertEqual(result.status_code,200);self.assertEqual(len(list_items()),1)
    def test_read_only_api_modes_are_bounded(self):
        from unittest.mock import Mock
        reply=Mock();reply.json.return_value={'valueRanges':[{'values':self.raw}]}
        with patch.dict(app.extensions,{'hq_sheets_connection':lambda:('synthetic-token',10**12)}),patch('hq_cost_library_import.requests.get',return_value=reply) as get:
            self.assertEqual(read_source(),[self.raw,self.raw]);self.assertEqual(get.call_count,2)
            self.assertEqual([dict(c.kwargs['params'])['valueRenderOption'] for c in get.call_args_list],['FORMULA','UNFORMATTED_VALUE'])
            self.assertTrue(all(c.kwargs['timeout']==6 for c in get.call_args_list))
    def test_imported_service_plans_native_job_without_provider_or_selling_price_change(self):
        from hq_core_records import create_test_job, read_work_record
        from hq_work_cost_estimates import apply_estimate, estimate_snapshot
        _,stamp=self.run_import();self.run_import(approval=stamp)
        item=list_items()[0];wid=create_test_job()
        before=read_work_record(wid)
        with patch('requests.get') as get,patch('requests.post') as post:
            apply_estimate(wid,'save',{'operation_id':uuid.uuid4().hex,'work_revision':str(before['revision']),
                'expected_revision':'0','source_item_id':item['id'],'source_item_revision':'0',
                'hours':'2.80','materials':'14.00','consumables':'6.00','note':'Synthetic native estimate'},'owner',self.secret)
            saved=estimate_snapshot(wid)
        self.assertIsNotNone(saved);get.assert_not_called();post.assert_not_called()
        self.assertEqual(read_work_record(wid)['price_pence'],before['price_pence'])
        with self.assertRaisesRegex(ValueError,'job planning'):
            reverse_batch(self.operation,'owner',self.secret)


    def test_offline_proof_must_match_exact_snapshot_and_be_bound_to_approval(self):
        with self.assertRaisesRegex(ValueError,'SHA-256'):
            import_rows(self.raw,self.raw,self.snapshot,self.operation,'owner',self.secret)
        with self.assertRaisesRegex(ValueError,'does not match'):
            import_rows(self.raw,self.raw,self.snapshot,self.operation,'owner',self.secret,
                        plaintext_digest='b'*64,encrypted_digest='a'*64)
        m,stamp=self.run_import()
        self.assertEqual(m['recovery']['sqlite_sha256'],self.proof()['plaintext_digest'])
        with self.assertRaisesRegex(ValueError,'changed'):
            import_rows(self.raw,self.raw,self.snapshot,self.operation,'owner',self.secret,stamp,
                        plaintext_digest=self.proof()['plaintext_digest'],encrypted_digest='b'*64)
        self.assertEqual(list_items(),[])

    def test_bounded_batches_require_fresh_snapshot_and_preserve_skips(self):
        raw=[HEADERS]+[[f'Synthetic service {i}',1,2,3,1,1,1,1] for i in range(BATCH_LIMIT+1)]
        m,stamp=self.run_import(raw=raw)
        self.assertEqual((len(m['created']),m['remaining']),(BATCH_LIMIT,1))
        self.run_import(raw=raw,approval=stamp)
        self.assertEqual(len(list_items()),BATCH_LIMIT)
        snapshot=create_snapshot(uuid.uuid4().hex);op=uuid.uuid4().hex
        m,stamp=self.run_import(raw=raw,operation=op,snapshot=snapshot)
        self.assertEqual((len(m['created']),m['remaining'],m['skipped']),(1,0,BATCH_LIMIT))
        self.assertEqual(len(m['skipped_rows']),BATCH_LIMIT)
        self.run_import(raw=raw,operation=op,snapshot=snapshot,approval=stamp)
        self.assertEqual(len(list_items()),BATCH_LIMIT+1)

    def test_reversal_is_atomic_idempotent_and_keeps_source_history(self):
        raw=self.raw+[['Synthetic second',1,2,3,1,1,1,1]]
        _,stamp=self.run_import(raw=raw);self.run_import(raw=raw,approval=stamp)
        manifest,reversal=reverse_batch(self.operation,'owner',self.secret)
        self.assertEqual(len(manifest['rows']),2)
        with self.assertRaisesRegex(ValueError,'changed'):
            reverse_batch(self.operation,'owner',self.secret,'c'*64)
        self.assertEqual(len(list_items()),2)
        reverse_batch(self.operation,'owner',self.secret,reversal)
        reverse_batch(self.operation,'owner',self.secret,reversal)
        self.assertEqual(list_items(),[])
        self.assertEqual(len(list_items(archived=True)),2)
        with connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM hq_cost_library_sources').fetchone()[0],2)
            self.assertEqual(db.execute('SELECT count(*) FROM hq_cost_library_events').fetchone()[0],4)
            self.assertEqual(db.execute('SELECT count(*) FROM hq_cost_library_import_reversals').fetchone()[0],1)

    def test_changed_service_blocks_entire_reversal_after_preview(self):
        raw=self.raw+[['Synthetic second',1,2,3,1,1,1,1]]
        _,stamp=self.run_import(raw=raw);self.run_import(raw=raw,approval=stamp)
        _,reversal=reverse_batch(self.operation,'owner',self.secret)
        from hq_cost_library import get_item
        iid=list_items()[0]['id'];fields=_public_form(get_item(iid));fields['material_cost']='99'
        apply_change(action='save',item_id=iid,expected_revision=0,operation_id=uuid.uuid4().hex,
                     fields=fields,owner='owner',secret=self.secret)
        with self.assertRaisesRegex(ValueError,'changed'):
            reverse_batch(self.operation,'owner',self.secret,reversal)
        self.assertEqual(len(list_items()),2)

    def test_reversal_owner_http_and_explicit_confirmation(self):
        _,stamp=self.run_import();self.run_import(approval=stamp)
        c=app.test_client();url='/hq/cost-library/import-history'
        self.assertEqual(c.get(url).status_code,302)
        with c.session_transaction() as s,auth_db() as db:
            s.update(hq_sid=issue_session(db,'owner'),google_sub='owner',csrf='test')
        self.assertEqual(c.get(url).status_code,200)
        self.assertEqual(c.post(url,data={'action':'preview','batch':self.operation}).status_code,403)
        form={'csrf':'test','action':'preview','batch':self.operation}
        page=c.post(url,data=form)
        self.assertEqual(page.status_code,200);self.assertIn(b'Exact reversal review',page.data)
        import re
        reversal=re.search(rb'name="stamp" value="([a-f0-9]+)"',page.data)[1].decode()
        self.assertEqual(c.post(url,data={**form,'action':'apply','stamp':reversal}).status_code,409)
        self.assertEqual(len(list_items()),1)
        self.assertEqual(c.post(url,data={**form,'action':'apply','stamp':reversal,'confirm':'yes'}).status_code,200)
        self.assertEqual(len(list_items()),0)


    def test_real_synthetic_encrypted_backup_offline_verifier_reports_matching_bytes(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives import serialization
        from hq_recovery_export import export_snapshot
        from verify_hq_recovery import main
        key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
        public=key.public_key().public_bytes(serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo).decode()
        encrypted=export_snapshot(self.snapshot,public)
        backup=self.root/'synthetic.tthq';backup.write_bytes(encrypted)
        pem=self.root/'synthetic-private.pem'
        pem.write_bytes(key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,serialization.BestAvailableEncryption(b'synthetic-only')))
        output=StringIO()
        with patch('getpass.getpass',return_value='synthetic-only'),redirect_stdout(output):
            self.assertEqual(main([str(backup),str(pem)]),0)
        plaintext=self.proof()['plaintext_digest'];ciphertext=hashlib.sha256(encrypted).hexdigest()
        self.assertIn('Verified SQLite SHA-256: '+plaintext,output.getvalue())
        self.assertIn('Encrypted file SHA-256: '+ciphertext,output.getvalue())
        m,_=import_rows(self.raw,self.raw,self.snapshot,self.operation,'owner',self.secret,
                        plaintext_digest=plaintext,encrypted_digest=ciphertext)
        self.assertEqual(m['recovery']['encrypted_sha256'],ciphertext)
