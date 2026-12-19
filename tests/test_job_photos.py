"""Synthetic durability, privacy, and PDF disclosure regressions."""
from io import BytesIO
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from pypdf import PdfReader
from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_core_records import create_test_job

class JobPhotoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, HQ_DATA_DIR=self.tmp.name, HQ_SESSION_SECRET='test',
              GOOGLE_CLIENT_ID='test', GOOGLE_CLIENT_SECRET='test',
              HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid')
        env.start()
        self.addCleanup(env.stop)
        ready = patch('hq_job_photos.storage_ready', return_value=True)
        self.ready = ready.start()
        self.addCleanup(ready.stop)
        self.first = create_test_job()
        self.second = create_test_job()
        with connect() as db:
            db.execute("UPDATE hq_work_records SET status='completed',price_pence=12345 WHERE id=?", (self.first,))
        self.gallery = self.path(self.first)
        self.client = self.login()
        self.guest = app.test_client()

    def login(self):
        client = app.test_client()
        with client.session_transaction() as sess, auth_db() as db:
            sess.update(hq_sid=issue_session(db, 'owner'), google_sub='owner', csrf='fixture')
        return client

    def path(self, job):
        return f'/hq/work/{job}/photos'

    def png(self, color='red'):
        buf = BytesIO()
        Image.new('RGB', (70, 45), color).save(buf, 'PNG')
        buf.seek(0)
        return (buf, 'not-a-public-filename.png')

    def upload(self, caption='private note', color='red'):
        return self.client.post(self.gallery, data={'csrf':'fixture', 'action':'upload',
                'evidence_note':caption, 'photos':self.png(color)})

    def photo_id(self, response):
        return re.search(rb'/photos/([a-f0-9]{32})',response.data)[1].decode()

    def token(self, response):
        return re.search(rb'name="preview" value="([^"]+)"',response.data)[1].decode()

    def preview(self, job=None):
        return self.client.get('/hq/jobs/breakdown', query_string={'job_id':job or self.first, 'review':1})

    def breakdown_action(self, response, action, **values):
        with connect() as db:
            customer = db.execute('SELECT customer_id FROM hq_work_records WHERE id=?', (self.first,)).fetchone()[0]
        return self.client.post(f'/hq/jobs/breakdown?customer_id={customer}', data={
            'csrf':'fixture', 'action':action, 'preview':self.token(response), **values})

    def test_private_completion_upload_reopen_metadata_and_retry(self):
        self.assertEqual(self.guest.get(self.gallery).status_code,302)
        self.assertFalse(Path(self.tmp.name,'hq_job_photos.sqlite3').exists())
        self.assertIn(b'No photos have been saved',self.client.get(self.gallery).data)
        self.assertFalse(Path(self.tmp.name,'hq_job_photos.sqlite3').exists())
        self.assertEqual(self.client.post(self.gallery,data={'action':'upload','photos':self.png()}).status_code,403)
        for _ in range(2):
            self.assertEqual(self.upload().status_code,303)
        owner = self.login()
        page = owner.get(self.gallery)
        self.assertIn(b'Saved photos (1)',page.data)
        self.assertIn(b'private note',page.data)
        self.assertNotIn(b'not-a-public-filename',page.data)
        photo_id = self.photo_id(page)
        img = owner.get(f'{self.gallery}/{photo_id}')
        self.assertEqual(img.mimetype,'image/jpeg')
        self.assertIn('no-store',img.headers['Cache-Control'])
        self.assertEqual(img.headers['Cross-Origin-Resource-Policy'],'same-origin')
        self.assertEqual(len(Image.open(BytesIO(img.data)).getexif()),0)
        self.assertEqual(self.guest.get(f'{self.gallery}/{photo_id}').status_code,302)
        self.assertEqual(owner.get(f'{self.path(self.second)}/{photo_id}').status_code,404)
        self.assertNotIn(b'private note',owner.get(self.path(self.second)).data)
        with connect() as db:
            row=db.execute('SELECT status,price_pence,revision FROM hq_work_records WHERE id=?',(self.first,)).fetchone()
            self.assertEqual(tuple(row),('completed',12345,0))

    def test_no_temporary_persistence_or_cross_job_deletion(self):
        self.ready.return_value=False
        self.assertEqual(self.upload().status_code,503)
        self.assertFalse(Path(self.tmp.name,'hq_job_photos.sqlite3').exists())
        self.ready.return_value=True
        bad = self.client.post(self.gallery,data={'action':'upload','csrf':'fixture',
                     'photos':(BytesIO(b'<html>fake</html>'),'test.png')})
        self.assertEqual(bad.status_code,400)
        self.assertEqual(self.upload().status_code,303)
        photo = self.photo_id(self.client.get(self.gallery))
        form={'action':'remove','csrf':'fixture','photo_id':photo}
        self.assertEqual(self.client.post(self.gallery,data=form).status_code,400)
        self.assertEqual(self.client.post(self.path(self.second),data=dict(form,confirm='yes')).status_code,404)
        self.assertEqual(self.client.get(f'{self.gallery}/{photo}').status_code,200)
        self.assertEqual(self.client.post(self.gallery,data=dict(form,confirm='yes')).status_code,303)
        self.assertEqual(self.client.get(f'{self.gallery}/{photo}').status_code,404)

    def test_pdf_is_opt_in_and_private_note_never_carries(self):
        self.upload()
        original = self.preview()
        self.assertIn(b'Choose saved job photos for this PDF',original.data)
        old = self.breakdown_action(original,'pdf')
        self.assertEqual(old.mimetype,'application/pdf')
        self.assertNotIn('private note',' '.join(p.extract_text() for p in PdfReader(BytesIO(old.data)).pages))
        photo = self.photo_id(self.client.get(self.gallery))
        selected = self.breakdown_action(original,'use_job_photos',saved_photos=[photo])
        self.assertIn(b'Download PDF with photos',selected.data)
        self.assertNotIn(b'Keep these photos on the job',selected.data)
        new = self.breakdown_action(selected,'pdf')
        self.assertEqual(new.mimetype,'application/pdf')
        pages = PdfReader(BytesIO(new.data)).pages
        self.assertIn('Additional damage noticed',' '.join(p.extract_text() for p in pages))
        self.assertNotIn('private note',' '.join(p.extract_text() for p in pages))
        self.assertEqual(self.breakdown_action(selected,'save_job_photos').status_code,400)

    def test_keep_existing_uploaded_preview_without_reupload(self):
        start=self.preview()
        with connect() as db:
            customer = db.execute('SELECT customer_id FROM hq_work_records WHERE id=?',(self.first,)).fetchone()[0]
        url=f'/hq/jobs/breakdown?customer_id={customer}'
        preview=self.client.post(url+'&photo_evidence=1',data={
            'csrf':'fixture','action':'evidence','preview':self.token(start),
            'photos':self.png(), 'evidence_note':'rear bumper'})
        self.assertIn(b'Keep these photos on the job',preview.data)
        self.assertIn(b'Saved photos (0)',self.client.get(self.gallery).data)
        saved=self.breakdown_action(preview,'save_job_photos')
        self.assertIn(b'Photos saved to this job.',saved.data)
        self.assertIn(b'Download PDF with photos',saved.data)
        self.assertIn(b'Saved photos (1)',self.login().get(self.gallery).data)

    def test_get_only_for_archived_job_and_no_upload(self):
        self.assertEqual(self.upload().status_code,303)
        with connect() as db:
            db.execute("UPDATE hq_work_records SET status='cancelled' WHERE id=?", (self.first,))
        record=self.client.get(self.gallery)
        self.assertIn(b'Saved photos (1)',record.data)
        self.assertNotIn(b'Save photos to job',record.data)
        self.assertEqual(self.upload(color='blue').status_code,404)
