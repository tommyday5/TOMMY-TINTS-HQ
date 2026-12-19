"""Synthetic grouped PDF/security tests; never write to the production workbook."""
import os
import tempfile
import unittest
import uuid
from unittest.mock import patch
from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import create_test_job
from hq_native_work import _tables
from hq_work_time import append_work_time, void_work_time
from hq_work_materials import append_work_material
from hq_grouped_job_pdf import grouped_snapshot, pdf_bytes, signer

class GroupedJobPDFTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        env=patch.dict(os.environ,HQ_DATA_DIR=self.tmp.name,HQ_SESSION_SECRET='synthetic',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid');env.start();self.addCleanup(env.stop)
        ctx=app.app_context();ctx.push();self.addCleanup(ctx.pop)
        self.client=app.test_client();self.job=create_test_job();self.second=create_test_job()
        with connect() as db:
            _tables(db)
            cid=db.execute('SELECT customer_id FROM hq_work_records WHERE id=?',(self.job,)).fetchone()[0]
            db.execute('UPDATE hq_work_records SET customer_id=? WHERE id=?',(cid,self.second))
            db.execute("UPDATE hq_work_records SET status='in_progress',price_pence=55000,notes='PRIVATE SECRET INTERNAL COST' WHERE id IN (?,?)",(self.job,self.second))
            db.execute('INSERT INTO hq_native_workshop_plans(work_id,planned_sale_rate_pence,planned_material_pence) VALUES(?,?,?)',(self.job,7000,5400))
        with self.client.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),google_sub='owner',csrf='test')
    def preview(self,ids=None,materials=False):
        return self.client.post('/hq/jobs/breakdown',data={'csrf':'test','jobs':ids or [self.job,self.second],'materials':'yes' if materials else ''})
    def token(self,response):
        import re
        return re.search(rb'name="preview" value="([^"]+)"',response.data)[1].decode()
    def inline_link(self, *ids):
        result = self.client.post('/hq/jobs/breakdown', data={
            'csrf': 'test', 'action': 'preview_file', 'jobs': list(ids),
        })
        self.assertEqual(result.status_code, 303)
        return result.headers['Location']

    def test_mobile_preview_redirects_to_private_inline_get_with_matching_range_and_download(self):
        selection = self.inline_link(self.job, self.second)
        self.assertNotIn(self.job, selection)
        self.assertNotIn(self.second, selection)
        viewed = self.client.get(selection)
        self.assertEqual(viewed.status_code, 200)
        self.assertEqual(viewed.mimetype, 'application/pdf')
        self.assertTrue(viewed.data.startswith(b'%PDF-'))
        self.assertTrue(viewed.headers['Content-Disposition'].startswith('inline;'))
        self.assertIn('no-store', viewed.headers['Cache-Control'])
        head = self.client.head(selection)
        self.assertEqual(head.data, b'')
        self.assertEqual(head.content_length, len(viewed.data))
        part = self.client.get(selection, headers={'Range': 'bytes=1031-1110'})
        self.assertEqual(part.status_code, 206)
        self.assertEqual(part.headers['Content-Range'], f'bytes 1031-1110/{len(viewed.data)}')
        self.assertEqual(part.data, viewed.data[1031:1111])
        self.assertIn('no-store', part.headers['Cache-Control'])
        downloaded = self.client.get(selection + '?download=1')
        self.assertTrue(downloaded.headers['Content-Disposition'].startswith('attachment;'))
        self.assertEqual(downloaded.data, viewed.data)

    def test_mobile_preview_requires_selection_actor_fresh_ticket_and_unchanged_jobs(self):
        import time
        empty = self.client.post('/hq/jobs/breakdown', data={'csrf': 'test', 'action': 'preview_file'})
        self.assertIn(b'Select between 1 and 20', empty.data)
        selection = self.inline_link(self.job)
        guest = app.test_client()
        self.assertEqual(guest.get(selection).status_code, 302)
        with guest.session_transaction() as signed, auth_db() as db:
            signed.update(hq_sid=issue_session(db, 'owner'), google_sub='owner', csrf='test')
        self.assertEqual(guest.get(selection).status_code, 403)
        corrupted = selection.replace('/preview/', '/preview/X', 1)
        self.assertEqual(self.client.get(corrupted).status_code, 410)
        with patch('time.time', return_value=int(time.time()) + 901):
            self.assertEqual(self.client.get(selection).status_code, 410)
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (self.job,))
        self.assertEqual(self.client.get(selection).status_code, 409)
        self.client.post('/logout', data={'csrf': 'test'})
        self.assertEqual(self.client.get(selection).status_code, 302)

    def test_review_offers_attachment_without_navigating_to_raw_pdf(self):
        import re
        from hq_core_records import read_work_record
        before = read_work_record(self.job)['revision']
        review = self.preview([self.job])
        links = re.findall(rb'href="([^"]+/preview/[^"]+)"', review.data)
        self.assertEqual(len(links), 3)
        self.assertIn(b'type="button" class="file-button" style="width:auto" data-pdf-print data-pdf-print-in-place', review.data)
        download = next(link.decode() for link in links if link.endswith(b'?download=1'))
        inline = next(link.decode() for link in links if not link.endswith(b'?download=1'))
        self.assertTrue(self.client.get(inline).headers['Content-Disposition'].startswith('inline;'))
        self.assertEqual(set(links), {inline.encode(), download.encode()})
        self.assertTrue(download.endswith('?download=1'))
        self.assertIn(b'data-pdf-print', review.data)
        self.assertIn(b'Download branded PDF', review.data)
        self.assertIn(b'class="doc-masthead"', review.data)
        self.assertIn(b'company-logo-approved.webp', review.data)
        self.assertIn(b'hq-customer-document-brand.css', review.data)
        self.assertIn(b'doc-price-row', review.data)
        self.assertNotIn(b'PRIVATE SECRET INTERNAL COST', review.data)
        self.assertTrue(self.client.get(download).headers['Content-Disposition'].startswith('attachment;'))
        self.assertEqual(read_work_record(self.job)['revision'], before)

    @staticmethod
    def damage_photo():
        from PIL import Image
        from io import BytesIO
        from PIL.Image import Exif
        buf = BytesIO()
        exif = Exif()
        exif[270] = 'PRIVATE_CAMERA_METADATA'
        exif[274] = 6
        Image.new('RGB', (96, 48), '#8f1e33').save(buf, 'JPEG', exif=exif)
        buf.seek(0)
        return buf, 'private-file-name.jpg'

    def photo_preview(self, ids=None, csrf='test', files=None):
        base = self.preview(ids or [self.job], materials=True)
        return self.client.post('/hq/jobs/breakdown?photo_evidence=1', data={
            'csrf': csrf, 'action': 'evidence', 'preview': self.token(base),
            'photos': files if files is not None else [self.damage_photo()],
            'evidence_note': 'Scuff on rear door <inspect>',
        }, content_type='multipart/form-data')

    def test_photo_evidence_private_review_and_matching_pdf(self):
        import re
        from base64 import b64decode
        from io import BytesIO
        from PIL import Image
        from pypdf import PdfReader
        from hq_core_records import read_work_record
        initial = read_work_record(self.job)
        plain = self.preview([self.job], materials=True)
        self.assertNotIn(b'Additional damage noticed', plain.data)
        review = self.photo_preview()
        self.assertEqual(review.status_code, 200)
        self.assertIn('Download PDF with photos', review.text)
        self.assertIn('Share PDF with photos', review.text)
        self.assertIn('Photos only. Not part of the agreed work or price.', review.text)
        self.assertIn('Scuff on rear door &lt;inspect&gt;', review.text)
        self.assertNotIn(b'private-file-name', review.data)
        encoded = re.search(rb'src="data:image/jpeg;base64,([^"]+)"', review.data)[1]
        with Image.open(BytesIO(b64decode(encoded))) as sanitized:
            self.assertEqual(sanitized.size, (48, 96))
            self.assertEqual(len(sanitized.getexif()), 0)
        link = re.search(rb'href="([^"]+/preview/[^"?]+)"', review.data)[1].decode()
        viewed = self.client.get(link)
        self.assertEqual(viewed.status_code, 200)
        self.assertIn('no-store', viewed.headers['Cache-Control'])
        self.assertEqual(viewed.data, self.client.get(link+'?download=1').data)
        download_form = self.client.post('/hq/jobs/breakdown', data={
            'csrf':'test', 'action':'pdf', 'preview':self.token(review),
        })
        self.assertEqual(viewed.data, download_form.data)
        doc = PdfReader(BytesIO(viewed.data))
        contents = ' '.join(page.extract_text() for page in doc.pages)
        self.assertIn('Additional damage noticed', contents)
        self.assertIn('Scuff on rear door <inspect>', contents)
        self.assertIn('Recorded job total before payments', contents)
        self.assertIn('550.00', contents)
        self.assertNotIn('PRIVATE SECRET', contents)
        self.assertTrue(any(img.image.size == (48,96) for page in doc.pages for img in page.images))
        self.assertEqual(read_work_record(self.job)['price_pence'], initial['price_pence'])
        self.assertEqual(read_work_record(self.job)['revision'], initial['revision'])
        self.assertNotIn(b'Additional damage noticed', self.preview([self.job]).data)
        guest = app.test_client()
        self.assertEqual(guest.get(link).status_code, 302)
        with guest.session_transaction() as signed, auth_db() as db:
            signed.update(hq_sid=issue_session(db,'owner'), google_sub='owner', csrf='test')
        self.assertEqual(guest.get(link).status_code, 403)
        with connect() as db:
            db.execute("UPDATE hq_work_records SET revision=revision+1 WHERE id=?", (self.job,))
        self.assertEqual(self.client.get(link).status_code, 409)

    def test_three_photos_stay_together_on_one_labelled_evidence_page(self):
        import re
        from io import BytesIO
        from pypdf import PdfReader
        review = self.photo_preview(files=[self.damage_photo() for _ in range(3)])
        link = re.search(rb'href="([^"]+/preview/[^"?]+)"', review.data)[1].decode()
        doc = PdfReader(BytesIO(self.client.get(link).data))
        self.assertEqual(len(doc.pages), 2)
        self.assertNotIn('Additional damage noticed', doc.pages[0].extract_text())
        self.assertIn('Additional damage noticed', doc.pages[1].extract_text())
        # Three draws of the same source are re-used as one embedded XObject.
        self.assertEqual(doc.pages[1].get_contents().get_data().count(b' Do'), 4)

    def test_photo_evidence_validates_scope_content_and_expiry(self):
        import re
        from io import BytesIO
        self.assertEqual(self.photo_preview(csrf='wrong').status_code, 403)
        self.assertEqual(self.photo_preview([self.job,self.second]).status_code, 400)
        invalid = self.photo_preview(files=[(BytesIO(b'not an image'), 'invalid.jpg')])
        self.assertIn(b'Use JPG, PNG or WebP photos', invalid.data)
        self.assertNotIn(b'src="data:image', invalid.data)
        self.assertIn(b'No photos were added', invalid.data)
        self.assertIn(b'Add photos and preview', invalid.data)
        self.assertNotIn(b'data-pdf-open', invalid.data)
        self.assertNotIn(b'data-pdf-download', invalid.data)
        self.assertNotIn(b'data-pdf-print', invalid.data)
        self.assertNotIn(b'data-pdf-share', invalid.data)
        many = self.photo_preview(files=[self.damage_photo() for _ in range(4)])
        self.assertIn(b'Choose between one and three photos', many.data)
        valid = self.photo_preview()
        link = re.search(rb'href="([^"]+/preview/[^"?]+)"', valid.data)[1].decode()
        removed = self.client.post('/hq/jobs/breakdown', data={
            'csrf':'test','action':'remove_evidence','preview':self.token(valid),
        }, follow_redirects=True)
        self.assertNotIn(b'Additional damage noticed', removed.data)
        self.assertEqual(self.client.get(link).status_code, 410)
        valid = self.photo_preview()
        link = re.search(rb'href="([^"]+/preview/[^"?]+)"', valid.data)[1].decode()
        with connect() as db:
            db.execute("UPDATE hq_job_pdf_evidence_previews SET expires=0")
        self.assertEqual(self.client.get(link).status_code, 410)

    def test_single_labour_preview_supports_draft_and_saved_hours_without_customer_rate(self):
        path = '/hq/work/' + self.second + '/labour-breakdown'
        with connect() as db:
            db.execute("UPDATE hq_work_records SET status='draft' WHERE id=?", (self.second,))
        draft = self.client.get(path + '?format=preview')
        self.assertEqual(draft.status_code, 200)
        self.assertTrue(draft.headers['Content-Disposition'].startswith('inline;'))
        with connect() as db:
            db.execute("UPDATE hq_work_records SET status='approved' WHERE id=?", (self.second,))
        append_work_time(self.second, {'operation_id': uuid.uuid4().hex, 'minutes': '75',
                         'stage': 'repair', 'hourly_cost_pence': '2400', 'note': 'private'}, 0, 'owner')
        html = self.client.get(path)
        self.assertIn(b'1 hour 15 minutes', html.data)
        self.assertIn(b'Not configured on this job', html.data)
        self.assertIn(b'href="#document-preview"', html.data)
        self.assertIn(b'class="doc-masthead"', html.data)
        self.assertIn(b'company-logo-approved.webp', html.data)
        self.assertIn(b'Back to timer', html.data)
        self.assertEqual(html.data.count(b'href="?format=preview" target="_blank"'), 3)
        self.assertIn(b'data-pdf-share', html.data)
        self.assertIn(b'data-pdf-open', html.data)
        viewed = self.client.get(path + '?format=preview')
        downloaded = self.client.get(path + '?format=pdf')
        self.assertTrue(viewed.data.startswith(b'%PDF-'))
        self.assertEqual(downloaded.data, viewed.data)
        self.assertTrue(downloaded.headers['Content-Disposition'].startswith('attachment;'))

    def test_timer_customer_pdf_preselects_job_and_uses_saved_material_quantities(self):
        import io
        import re
        from html import unescape
        from urllib.parse import urlsplit
        from pypdf import PdfReader
        from hq_core_records import read_work_record
        from hq_work_materials import void_work_material

        append_work_time(self.job, {'operation_id': uuid.uuid4().hex, 'minutes': '39',
            'stage': 'repair', 'hourly_cost_pence': '2400', 'note': 'SECRET LABOUR NOTE'}, 0, 'owner')
        append_work_material(self.job, {'operation_id': uuid.uuid4().hex,
            'material_name': 'Clearcoat', 'quantity': '123.5', 'unit': 'ml',
            'actual_cost_pence': '863', 'source_note': 'SECRET SUPPLIER NOTE'}, 1, 'owner')
        voided = append_work_material(self.job, {'operation_id': uuid.uuid4().hex,
            'material_name': 'Wrong primer', 'quantity': '5', 'unit': 'ml',
            'actual_cost_pence': '200'}, 2, 'owner')
        void_work_material(self.job, voided, 3, 'owner')
        before = read_work_record(self.job)
        timer = self.client.get(f'/hq/work/{self.job}/time')
        shortcut = unescape(re.search(r'href="([^"]+)"[^>]*>Customer PDF \(labour \+ materials\)', timer.get_data(as_text=True))[1])
        option = self.client.get(shortcut)
        self.assertEqual(option.status_code, 200)
        self.assertIn(f'name="jobs" value="{self.job}" checked'.encode(), option.data)
        self.assertIn(b'name="usage" value="yes" checked', option.data)
        self.assertIn(b'name="materials" value="yes" checked', option.data)
        form = unescape(re.search(r'id="jobPicker" action="([^"]+)"', option.get_data(as_text=True))[1])
        self.assertIn('customer_id=', urlsplit(form).query)
        preview = self.client.post(form, data={'csrf': 'test', 'jobs': self.job, 'usage': 'yes',
                                             'action': 'preview_file'})
        self.assertEqual(preview.status_code, 303)
        report = self.client.get(preview.location)
        self.assertEqual(report.status_code, 200)
        parsed = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(report.data)).pages)
        for phrase in ('Clearcoat', '123.5 ml', '0h 39m', '45.50', '550.00'):
            self.assertIn(phrase, parsed)
        for private in ('Wrong primer', 'SECRET LABOUR', 'SECRET SUPPLIER', '8.63', '15.60'):
            self.assertNotIn(private, parsed)
        hidden = self.client.get(self.inline_link(self.job))
        text = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(hidden.data)).pages)
        self.assertNotIn('Clearcoat', text)
        self.assertEqual(read_work_record(self.job)['revision'], before['revision'])
        self.assertEqual(read_work_record(self.job)['price_pence'], before['price_pence'])

    @patch('hq_grouped_job_pdf.PICKER_PAGE_SIZE', 1)
    def test_same_job_return_origin_survives_picker_and_review_only_for_exact_selection(self):
        import re
        from html import unescape
        from urllib.parse import parse_qs, urlsplit
        def picker(page):
            return unescape(re.search(r'id="jobPicker" action="([^"]+)"',
                                      page.get_data(as_text=True))[1])
        def entry_link(path):
            page = self.client.get(path).get_data(as_text=True)
            return unescape(re.search(r'href="([^"]+)"[^>]*>Customer PDF \(labour \+ materials\)', page)[1])
        with connect() as db:
            customer = db.execute('SELECT customer_id FROM hq_work_records WHERE id=?', (self.job,)).fetchone()[0]
        other = create_test_job()
        for origin, entry, back in (
            ('timer', entry_link(f'/hq/work/{self.job}/time'), f'/hq/work/{self.job}/time'),
            ('labour', entry_link(f'/hq/work/{self.job}/labour-breakdown'), f'/hq/work/{self.job}/labour-breakdown'),
            ('job_card', f'/hq/jobs/breakdown?job_id={self.job}&review=1', f'/?page=jobs&amp;job_id={self.job}'),
        ):
            with self.subTest(origin=origin):
                start = self.client.get(entry)
                self.assertEqual(start.status_code, 200)
                self.assertIn(f'href="{back}"'.encode(), start.data)
                target = picker(start)
                params = parse_qs(urlsplit(target).query)
                self.assertEqual(params['origin'], [origin])
                self.assertEqual(params['origin_job'], [self.job])
                self.assertEqual(params['customer_id'], [customer])
                form = dict(csrf='test', jobs=self.job, action='search', find='nonexistent')
                for action in ('search', 'next', 'previous', 'preview'):
                    form['action'] = action
                    result = self.client.post(target, data=form)
                    self.assertEqual(result.status_code, 200)
                    self.assertIn(f'href="{back}"'.encode(), result.data)
                    target = picker(result)
                    self.assertEqual(parse_qs(urlsplit(target).query)['origin_job'], [self.job])
                self.assertIn(b'name="preview"', result.data)
                self.assertNotIn(b'name="materials" value="yes" checked', result.data)
                self.assertNotIn(b'PRIVATE SECRET INTERNAL COST', result.data)
                for ids in ([self.second], [self.job, self.second], [other], []):
                    changed = self.client.post(target, data=dict(csrf='test', action='preview', jobs=ids))
                    self.assertNotIn('origin_job=', picker(changed))
                    self.assertNotIn(f'href="{back}"'.encode(), changed.data)
                bad = self.client.post(target.replace('origin='+origin, 'origin=https://example.invalid'),
                                       data=dict(csrf='test', action='preview', jobs=self.job))
                self.assertNotIn('origin_job=', picker(bad))
                self.assertNotIn(b'href="https://example.invalid', bad.data)
        wrong = self.client.post(f'/hq/jobs/breakdown?customer_id={customer}&origin=timer&origin_job={other}',
                                 data=dict(csrf='test', action='search', jobs=other))
        self.assertNotIn(f'href="/hq/work/{other}/time"'.encode(), wrong.data)
        self.assertNotIn('origin_job=', picker(wrong))
        group = self.client.get(f'/hq/jobs/breakdown?customer_id={customer}&origin=timer&origin_job={self.job}')
        self.assertNotIn('origin_job=', picker(group))

    def test_job_card_pdf_review_has_back_print_share_and_no_private_amounts(self):
        import io
        import re
        from pypdf import PdfReader
        from hq_core_records import read_work_record

        append_work_time(self.job, {'operation_id': uuid.uuid4().hex, 'minutes': '39',
            'stage': 'repair', 'hourly_cost_pence': '2400', 'note': 'SECRET LABOUR NOTE'}, 0, 'owner')
        append_work_material(self.job, {'operation_id': uuid.uuid4().hex,
            'material_name': 'Clearcoat', 'quantity': '150', 'unit': 'ml',
            'actual_cost_pence': '863', 'source_note': 'SECRET SUPPLIER NOTE'}, 1, 'owner')
        before = read_work_record(self.job)
        url = f'/hq/jobs/breakdown?job_id={self.job}&include_usage=1&review=1'
        self.assertEqual(app.test_client().get(url).status_code, 302)
        review = self.client.get(url)
        self.assertEqual(review.mimetype, 'text/html')
        for item in ('Back to job card', 'data-pdf-print', 'sharePdf', '150 ml', '0h 39m', '45.50', '550.00'):
            self.assertIn(item, review.get_data(as_text=True))
        self.assertIn(f'href="/?page=jobs&amp;job_id={self.job}"', review.get_data(as_text=True))
        self.assertNotIn('SECRET', review.get_data(as_text=True))
        download = re.search(rb'href="([^"]+/preview/[^"]+\?download=1)"', review.data)[1].decode()
        file = self.client.get(download)
        parsed = PdfReader(io.BytesIO(file.data)).pages[0].extract_text()
        for item in ('150 ml', '0h 39m', '45.50', '550.00'):
            self.assertIn(item, parsed)
        for item in ('SECRET', '8.63', '15.60'):
            self.assertNotIn(item, parsed)
        self.assertEqual(read_work_record(self.job)['revision'], before['revision'])

    def test_preview_customer_rates_material_opt_in_and_no_private_notes(self):
        append_work_time(self.job,{'operation_id':uuid.uuid4().hex,'minutes':'343','stage':'repair','hourly_cost_pence':'1234'},0,'owner')
        r=self.preview(materials=True);self.assertEqual(r.status_code,200)
        self.assertIn(b'5h 43m',r.data);self.assertIn(b'400.17',r.data);self.assertIn(b'54.00',r.data)
        self.assertIn(b'Not recorded',r.data);self.assertNotIn(b'PRIVATE SECRET',r.data);self.assertNotIn(b'1234',r.data)
        self.assertIn('no-store',r.headers['Cache-Control'])
        rows=grouped_snapshot([self.job],False);self.assertEqual(rows[0]['labour'],40017)
        self.assertNotIn('hourly_cost_pence',rows[0]);self.assertNotIn('actual_materials',rows[0])
    def test_download_real_branded_multipage_pdf_and_stale_preview(self):
        r=self.preview();token=self.token(r)
        result=self.client.post('/hq/jobs/breakdown',data={'csrf':'test','action':'pdf','preview':token})
        self.assertEqual(result.status_code,200);self.assertEqual(result.mimetype,'application/pdf');self.assertTrue(result.data.startswith(b'%PDF-'))
        self.assertIn('no-store',result.headers['Cache-Control']);result.close()
        with connect() as db:db.execute('UPDATE hq_work_records SET revision=revision+1 WHERE id=?',(self.job,))
        self.assertEqual(self.client.post('/hq/jobs/breakdown',data={'csrf':'test','action':'pdf','preview':token}).status_code,409)
    def test_mixed_customers_duplicate_limits_missing_cancelled_and_escaping(self):
        other=create_test_job()
        for ids in ([self.job,other],[self.job,self.job],['bad'],['f'*32],[uuid.uuid4().hex for _ in range(21)]):
            with self.assertRaises(ValueError):grouped_snapshot(ids)
        with connect() as db:db.execute("UPDATE hq_work_records SET status='cancelled' WHERE id=?",(self.job,))
        with self.assertRaises(ValueError):grouped_snapshot([self.job])
    def test_owner_only_csrf_tamper_expiry_and_session_binding(self):
        stranger=app.test_client()
        with stranger.session_transaction() as s:s.update(customer_id='customer',google_sub='owner')
        self.assertEqual(stranger.get('/hq/jobs/breakdown').status_code,302)
        self.assertEqual(stranger.post('/hq/jobs/breakdown',data={'jobs':self.job}).status_code,302)
        self.assertEqual(self.client.post('/hq/jobs/breakdown',data={'csrf':'wrong','jobs':self.job}).status_code,403)
        token=self.token(self.preview());payload=signer().loads(token);payload['actor']='other-session'
        self.assertEqual(self.client.post('/hq/jobs/breakdown',data={'csrf':'test','action':'pdf','preview':signer().dumps(payload)}).status_code,403)
        r=self.client.post('/hq/jobs/breakdown',data={'csrf':'test','action':'pdf','preview':token+'tampered'})
        self.assertNotEqual(r.mimetype,'application/pdf');self.assertIn(b'invalid',r.data)
    def test_unknown_actual_costs_and_saved_time_only(self):
        rows=grouped_snapshot([self.job]);self.assertFalse(rows[0]['has_time']);self.assertIsNone(rows[0]['labour']);self.assertNotIn('actual_materials',rows[0])
        append_work_time(self.job,{'operation_id':uuid.uuid4().hex,'minutes':'60','stage':'repair'},0,'owner')
        rows=grouped_snapshot([self.job],True);self.assertEqual(rows[0]['minutes'],60);self.assertEqual(rows[0]['labour'],7000)
        with connect() as db:
            db.execute("UPDATE hq_work_time_entries SET voided_at='test' WHERE work_id=?",(self.job,))
        self.assertEqual(grouped_snapshot([self.job])[0]['minutes'],0)

    def test_labour_materials_total_is_opt_in_and_separate_from_the_job_price(self):
        import io
        from pypdf import PdfReader
        append_work_time(self.job, {'operation_id': uuid.uuid4().hex, 'minutes': '39',
            'stage': 'repair', 'hourly_cost_pence': '2400', 'note': 'PRIVATE LABOUR'}, 0, 'owner')
        payload = dict(operation_id=uuid.uuid4().hex, material_name='Paint', quantity='150',
                       unit='ml', actual_cost_pence='863', source_note='PRIVATE SUPPLIER')
        append_work_material(self.job, payload, 1, 'owner')

        def rendered(opt_in):
            review = self.preview([self.job], materials=opt_in)
            self.assertEqual(review.status_code, 200)
            pdf = self.client.post('/hq/jobs/breakdown', data={
                'csrf': 'test', 'action': 'pdf', 'preview': self.token(review),
            })
            self.assertEqual(pdf.mimetype, 'application/pdf')
            return (review.get_data(as_text=True),
                    ' '.join(page.extract_text() for page in PdfReader(io.BytesIO(pdf.data)).pages))

        for view in rendered(True):
            for out in ('Estimated materials', '54.00', 'Labour + materials total', '54.13', '8.63', '550.00'):
                self.assertIn(out, view)
            for secret in ('PRIVATE SUPPLIER', 'PRIVATE LABOUR', '15.60'):
                self.assertNotIn(secret, view)
        for view in rendered(False):
            for private in ('Estimated materials', '54.00', 'Labour + materials total', '54.13', '8.63'):
                self.assertNotIn(private, view)
        payload.update(operation_id=uuid.uuid4().hex, material_name='Clearcoat', actual_cost_pence='')
        append_work_material(self.job, payload, 2, 'owner')
        for view in rendered(True):
            self.assertIn('Not available', view)
            self.assertNotIn('54.13', view)

    def test_customer_pdf_entry_points_include_materials_and_show_overrun_separately(self):
        import html
        import io
        import re
        from pypdf import PdfReader
        from hq_core_records import read_work_record

        with connect() as db:
            db.execute("UPDATE hq_work_records SET price_pence=5000 WHERE id=?", (self.job,))
        append_work_time(self.job, dict(operation_id=uuid.uuid4().hex, minutes="39",
            stage="repair", hourly_cost_pence="2400", note="PRIVATE LABOUR"), 0, "owner")
        append_work_material(self.job, dict(operation_id=uuid.uuid4().hex,
            material_name="Paint", quantity="150", unit="ml", actual_cost_pence="863",
            source_note="PRIVATE SUPPLIER"), 1, "owner")
        before = read_work_record(self.job)
        urls = [
            f"/hq/jobs/breakdown?job_id={self.job}&include_usage=1&include_materials=1&review=1",
        ]
        for path in ("time", "labour-breakdown"):
            page = self.client.get(f"/hq/work/{self.job}/{path}").get_data(as_text=True)
            link = re.search(r'href="([^"]*include_materials=1[^"]*)"[^>]*>Customer PDF', page)
            self.assertIsNotNone(link)
            urls.append(html.unescape(link[1]))

        for url in urls:
            review = self.client.get(url)
            self.assertEqual(review.status_code, 200)
            download = re.search(rb'href="([^"]+/preview/[^"]+\?download=1)"', review.data)[1].decode()
            pdf = self.client.get(download)
            self.assertEqual(pdf.mimetype, "application/pdf")
            for rendered in (review.get_data(as_text=True),
                    " ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf.data)).pages)):
                for expected in ("45.50", "8.63", "54.13", "50.00",
                                 "Recorded job total before payments", "not an extra charge"):
                    self.assertIn(expected, rendered)
                for private in ("PRIVATE LABOUR", "PRIVATE SUPPLIER", "15.60"):
                    self.assertNotIn(private, rendered)
        after = read_work_record(self.job)
        self.assertEqual(after["price_pence"], before["price_pence"])
        self.assertEqual(after["revision"], before["revision"])

    def test_actual_materials_unknowns_and_no_ledger_writes_on_preview(self):
        from hq_core_records import read_work_record
        payload=dict(operation_id=uuid.uuid4().hex,material_name='Paint',quantity='150',unit='ml',actual_cost_pence='1234',source_note='PRIVATE SUPPLIER')
        append_work_material(self.job,payload,0,'owner')
        self.assertEqual(grouped_snapshot([self.job],True)[0]['actual_materials'],1234)
        before=read_work_record(self.job)['revision']
        self.preview(materials=True)
        self.assertEqual(read_work_record(self.job)['revision'],before)
        payload.update(operation_id=uuid.uuid4().hex,material_name='Clearcoat',actual_cost_pence='')
        append_work_material(self.job,payload,before,'owner')
        row=grouped_snapshot([self.job],True)[0]
        self.assertIsNone(row['actual_materials']);self.assertEqual(row['missing_materials'],1)

    def test_expired_token_and_session_secret_not_exposed(self):
        import time
        r=self.preview();token=self.token(r)
        payload=signer().loads(token)
        with self.client.session_transaction() as s:self.assertNotEqual(payload['actor'],s['hq_sid'])
        with patch('itsdangerous.timed.time.time',return_value=time.time()+1000):
            r=self.client.post('/hq/jobs/breakdown',data={'csrf':'test','action':'pdf','preview':token})
        self.assertNotEqual(r.mimetype,'application/pdf');self.assertIn(b'expired',r.data)

    def test_pdf_escapes_customer_text_and_long_multi_job_document(self):
        from hq_customer_documents import save_public_description
        save_public_description(self.job,'Repair <bonnet> & paint. '+('Preparation and refinish. '*40),0)
        rows=grouped_snapshot([self.job,self.second],True)
        self.assertIn('<bonnet>',rows[0]['description'])
        output=pdf_bytes(rows,True,'Synthetic layout check')
        self.assertTrue(output.getvalue().startswith(b'%PDF-'))

    def test_downloaded_pages_draw_the_shield_and_only_customer_values(self):
        from reportlab.pdfgen.canvas import Canvas

        append_work_time(self.job, {"operation_id": uuid.uuid4().hex, "minutes": "343",
                                     "stage": "repair", "hourly_cost_pence": "1234"}, 0, "owner")
        snapshot = grouped_snapshot([self.job], False)[0]
        rows = [dict(snapshot, reference=f"J{number:04d}") for number in range(1, 9)]
        pages = []
        show_page = Canvas.showPage

        def capture_page(canvas):
            pages.append(canvas.getCurrentPageContent())
            return show_page(canvas)

        with patch.object(Canvas, "showPage", capture_page):
            pdf = pdf_bytes(rows, False, "30 November 2026").read()
        self.assertIn(b"/Subtype /Image", pdf)
        self.assertIn(b"/FontFile2", pdf)
        self.assertGreater(len(pages), 1)
        for number, page in enumerate(pages, 1):
            self.assertIn("(TOMMY TINTS LTD)", page)
            self.assertIn("(Job breakdown)", page)
            self.assertIn(f"(Page {number})", page)
            self.assertRegex(page, r"/FormXob\.[0-9a-f]+ Do")
        document = "\n".join(pages)
        for row in rows:
            self.assertEqual(document.count(row["reference"]), 1)
        self.assertIn("5h 43m", document)
        self.assertIn("400.17", document)
        self.assertIn("550.00", document)
        self.assertNotIn("12.34", document)
        self.assertNotIn("PRIVATE SECRET", document)
        self.assertNotIn("Recorded material cost", document)

    def test_material_unknowns_and_expired_preview_do_not_become_zero(self):
        append_work_material(self.job,{'operation_id':uuid.uuid4().hex,'material_name':'Synthetic clearcoat','quantity':'100','unit':'ml','actual_cost_pence':'2500'},0,'owner')
        self.assertEqual(grouped_snapshot([self.job],True)[0]['actual_materials'],2500)
        append_work_material(self.job,{'operation_id':uuid.uuid4().hex,'material_name':'Synthetic primer','quantity':'100','unit':'ml','actual_cost_pence':''},1,'owner')
        row=grouped_snapshot([self.job],True)[0]
        self.assertIsNone(row['actual_materials']);self.assertEqual(row['missing_materials'],1)
        token=self.token(self.preview())
        from itsdangerous import SignatureExpired
        with patch('hq_grouped_job_pdf.signer') as sign:
            sign.return_value.loads.side_effect=SignatureExpired('expired')
            r=self.client.post('/hq/jobs/breakdown',data={'csrf':'test','action':'pdf','preview':token})
        self.assertNotEqual(r.mimetype,'application/pdf');self.assertIn(b'expired',r.data)

    def test_exact_customer_scope_and_eligibility(self):
        other = create_test_job()  # Same display name, distinct customer record.
        cancelled = create_test_job()
        archived = create_test_job()
        with connect() as db:
            customer = db.execute('SELECT customer_id FROM hq_work_records WHERE id=?', (self.job,)).fetchone()[0]
            db.execute("UPDATE hq_work_records SET customer_id=?,status='cancelled' WHERE id=?", (customer, cancelled))
            db.execute('UPDATE hq_work_records SET customer_id=? WHERE id=?', (customer, archived))
            db.execute('INSERT INTO hq_work_archive_state(work_id,is_archived) VALUES(?,1)', (archived,))
        url = '/hq/jobs/breakdown?customer_id=' + customer
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'2 matching jobs', response.data)
        self.assertIn(b'data-hq-section="jobs" aria-current="page"', response.data)
        self.assertIn(('/hq/jobs?group_by=customer&amp;selected=' + customer).encode(), response.data)
        self.assertEqual(self.client.get('/hq/jobs?group_by=customer&selected=' + customer).status_code, 200)
        for work in (self.job, self.second):
            self.assertIn(('name="jobs" value="' + work + '"').encode(), response.data)
        for work in (cancelled, archived, other):
            self.assertNotIn(work.encode(), response.data)
        self.assertEqual(self.client.get('/hq/jobs/breakdown?customer_id=bad').status_code, 400)
        self.assertEqual(self.client.get('/hq/jobs/breakdown?customer_id=' + 'f' * 32).status_code, 404)
        crafted = self.client.post(url, data={'csrf': 'test', 'jobs': other})
        self.assertNotIn(b'name="preview"', crafted.data)
        self.assertIn(b'one customer', crafted.data)
        preview = self.client.post(url, data={'csrf': 'test', 'jobs': self.job})
        download = {'csrf': 'test', 'action': 'pdf', 'preview': self.token(preview)}
        self.assertEqual(self.client.post('/hq/jobs/breakdown', data=download).status_code, 403)
        result = self.client.post(url, data=download)
        self.assertEqual(result.mimetype, 'application/pdf')
        result.close()

    @patch('hq_grouped_job_pdf.PICKER_PAGE_SIZE', 1)
    def test_selection_follows_paging_and_search_without_browser_storage(self):
        # Force stable page order and two different search terms for one customer.
        with connect() as db:
            customer = db.execute('SELECT customer_id FROM hq_work_records WHERE id=?', (self.job,)).fetchone()[0]
            db.execute("UPDATE hq_work_records SET created_at='2025-01-02',service='Bonnet' WHERE id=?", (self.job,))
            db.execute("UPDATE hq_work_records SET created_at='2025-01-01',service='Roof' WHERE id=?", (self.second,))
        url = '/hq/jobs/breakdown?customer_id=' + customer
        first = self.client.get(url)
        self.assertIn(self.job.encode(), first.data)
        self.assertNotIn(self.second.encode(), first.data)
        form = dict(csrf='test', action='next', q='', offset='0', jobs=self.job, materials='yes')
        second = self.client.post(url, data=form)
        carried = '<input type="hidden" name="jobs" value="' + self.job + '">'
        self.assertIn(carried.encode(), second.data)
        self.assertIn(('type="checkbox" name="jobs" value="' + self.second + '"').encode(), second.data)
        self.assertIn(b'name="offset" value="1"', second.data)
        self.assertIn(b'name="materials" value="yes" checked', second.data)
        self.assertIn(b'1 of 20 jobs selected', second.data)
        self.assertEqual(second.headers['Referrer-Policy'], 'no-referrer')
        form.update(action='search', offset='1', find='Bonnet', jobs=[self.job, self.second])
        search = self.client.post(url, data=form)
        self.assertIn(b'1 matching job', search.data)
        self.assertIn(b'name="offset" value="0"', search.data)
        self.assertIn(b'name="q" value="Bonnet"', search.data)
        self.assertIn(('name="jobs" value="' + self.job + '" checked').encode(), search.data)
        self.assertIn(('<input type="hidden" name="jobs" value="' + self.second + '">').encode(), search.data)
        form.update(action='preview', q='Bonnet', offset='0', jobs=[self.second, self.job])
        preview = self.client.post(url, data=form)
        self.assertEqual(signer().loads(self.token(preview))['ids'], [self.second, self.job])
        # Untick the visible job while the other one remains off the page.
        form['jobs'] = [self.second]
        revised = self.client.post(url, data=form)
        self.assertEqual(signer().loads(self.token(revised))['ids'], [self.second])
        form.update(action='clear')
        cleared = self.client.post(url, data=form)
        self.assertIn(b'0 of 20 jobs selected', cleared.data)
        self.assertNotIn(self.second.encode(), cleared.data)
        self.assertNotIn(b'jobs=', search.data)

    def test_signed_additional_work_revises_pdf_summary_but_not_job_price(self):
        from io import BytesIO
        from pypdf import PdfReader
        agreement = uuid.uuid4().hex
        path = '/hq/work/' + self.job + '/agreements'
        draft = dict(csrf='test', confirm='yes', agreement=agreement, action='save',
                     title='Outside scope approval', terms='private terms',
                     original_price='200.00', extra_price='45.30', extra_scope='Rear trim repair')

        def save(rev, **values):
            return self.client.post(path, data=dict(draft | values, revision=str(rev), operation=uuid.uuid4().hex))

        def pdf_text(url):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200)
            return ' '.join(x.extract_text() for x in PdfReader(BytesIO(r.data)).pages)

        self.assertEqual(save(0, status='draft').status_code, 303)
        stale = self.inline_link(self.job)
        self.assertNotIn('Rear trim repair', pdf_text(stale))
        evidence = dict(status='owner_reported_signoff', evidence_ref='private approval reference', reported_date='2020-01-01')
        self.assertEqual(save(1, **evidence).status_code, 303)
        self.assertEqual(self.client.get(stale).status_code, 409)
        view = self.preview([self.job]).get_data(as_text=True)
        self.assertIn('Rear trim repair', view)
        doc = pdf_text(self.inline_link(self.job))
        for val in ('Original agreed price', '200.00', 'Rear trim repair', '45.30', '245.30'):
            self.assertIn(val, doc)
        for val in ('private terms', 'private approval reference', 'amount due'):
            self.assertNotIn(val, doc)
        self.assertEqual(save(2, extra_price='46', **evidence).status_code, 409)
        self.assertEqual(save(0, agreement=uuid.uuid4().hex, **evidence).status_code, 303)
        conflicted = pdf_text(self.inline_link(self.job))
        self.assertIn('Needs confirmation', conflicted)
        self.assertNotIn('245.30', conflicted)
        with connect() as db:
            self.assertEqual(db.execute('SELECT price_pence FROM hq_work_records WHERE id=?', (self.job,)).fetchone()[0], 55000)

    def test_dated_job_payment_review_controls_due_and_invalidates_exports(self):
        from io import BytesIO
        from pypdf import PdfReader
        path = '/hq/work/' + self.job + '/agreements'
        def read(url):
            file = self.client.get(url)
            self.assertEqual(file.status_code,200)
            return ' '.join(p.extract_text() for p in PdfReader(BytesIO(file.data)).pages)

        def review(rev, received, **overrides):
            data = dict(csrf='test',confirm='yes',action='payment-review',operation=uuid.uuid4().hex,
                        payment_revision=str(rev),received=received,effective_date='2026-01-01',
                        payment_evidence='private bank check')
            return self.client.post(path,data=data | overrides)

        self.assertEqual(review(0, '-1').status_code,409)
        self.assertEqual(review(0, '0', payment_evidence='').status_code,409)
        self.assertEqual(review(0, '25.30').status_code,303)
        fallback = read(self.inline_link(self.job))
        self.assertIn('Payments received', fallback)
        self.assertNotIn('Amount due', fallback)
        signed = self.client.post(path,data=dict(csrf='test',confirm='yes',action='save',operation=uuid.uuid4().hex,
                        agreement=uuid.uuid4().hex, revision='0', title='Job agreement', terms='Agreed',
                        status='owner_reported_signoff',evidence_ref='private proof',reported_date='2020-01-01',
                        original_price='200',extra_price='45.30',extra_scope='Trim'))
        self.assertEqual(signed.status_code,303)
        stale = self.inline_link(self.job)
        shown = read(stale)
        for phrase in ('Payments received as at 2026-01-01', '25.30', 'Amount due as at 2026-01-01', '220.00'):
            self.assertIn(phrase,shown)
        self.assertNotIn('private bank check',shown)
        self.assertEqual(review(0, '20').status_code,409)
        self.assertEqual(review(1, '0').status_code,303)
        self.assertEqual(self.client.get(stale).status_code,409)
        zero = read(self.inline_link(self.job))
        self.assertIn('Amount due',zero)
        self.assertIn('245.30',zero)
        self.assertEqual(review(2, '246').status_code,303)
        overpaid = read(self.inline_link(self.job))
        self.assertIn('Payment exceeds job total by',overpaid)
        self.assertIn('0.70',overpaid)
        self.assertIn('0.00',overpaid)
        self.assertEqual(review(3, '').status_code,303)
        self.assertNotIn('Amount due',read(self.inline_link(self.job)))
