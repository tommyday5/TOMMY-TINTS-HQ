import os,tempfile,unittest
from datetime import date
from unittest.mock import patch,Mock
from app import app
from hq_auth import issue_session
from hq_auth_store import auth_db
import hq_speech
class SpeechTests(unittest.TestCase):
 def setUp(self):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
  p=patch.dict(os.environ,HQ_DATA_DIR=t.name,HQ_SESSION_SECRET='test',GOOGLE_CLIENT_ID='test',GOOGLE_CLIENT_SECRET='test',HQ_ALLOWED_GOOGLE_EMAIL='owner@example.invalid',OPENAI_API_KEY='synthetic');p.start();self.addCleanup(p.stop);self.c=app.test_client()
  old=patch('hq_speech._utc_today',return_value=date(2027,1,5));old.start();self.addCleanup(old.stop)
  os.environ.pop('OPENAI_TTS_MODEL',None)
 def login(self):
  with self.c.session_transaction() as s,auth_db() as db:s.update(hq_sid=issue_session(db,'owner'),csrf='token',google_sub='owner')
 def test_security_validation_no_store(self):
  path='/api/hq/assistant/speech'
  self.assertEqual(self.c.post(path,json={'text':'Hello'}).status_code,302);self.login()
  self.assertEqual(self.c.post(path,json={'text':'Hello'}).status_code,403)
  h={'X-HQ-CSRF':'token'}
  self.assertEqual(self.c.post(path,json={'text':'x'*2001},headers=h).status_code,400)
  with patch('hq_speech.generate',return_value=b'ID3synthetic'):
   r=self.c.post(path,json={'text':'Hello'},headers=h);self.assertEqual(r.status_code,200);self.assertEqual(r.mimetype,'audio/mpeg');self.assertEqual(r.headers['Cache-Control'],'no-store')
  with patch('hq_speech.generate',side_effect=RuntimeError('secret')):
   r=self.c.post(path,json={'text':'Hello'},headers=h);self.assertEqual(r.status_code,502);self.assertNotIn(b'secret',r.data)
 def test_durable_limit(self):
  self.assertTrue(all(hq_speech.reserve('owner') for _ in range(5)));self.assertFalse(hq_speech.reserve('owner'))
 def test_provider_contract(self):
  response=Mock();response.headers={'Content-Type':'audio/mpeg'};response.iter_content.return_value=[b'ID3test']
  with patch('hq_speech.requests.post',return_value=response) as post:
   self.assertEqual(hq_speech.generate('Hello'),b'ID3test');payload=post.call_args.kwargs['json'];self.assertEqual(payload['voice'],'cedar');self.assertIn('English butler',payload['instructions']);self.assertIn('adult male English voice',payload['instructions']);self.assertIn('verbatim',payload['instructions']);self.assertEqual(payload['input'],'Hello');self.assertEqual(payload['response_format'],'mp3');response.close.assert_called_once()

 def test_retiring_endpoint_refuses_at_conservative_utc_boundary_without_paid_call(self):
  self.login();path='/api/hq/assistant/speech';headers={'X-HQ-CSRF':'token'}
  retiring=('gpt-4o-mini-tts','gpt-4o-mini-tts-2025-03-20','gpt-4o-mini-tts-2025-12-15','tts-1','tts-1-hd')
  with patch('hq_speech._utc_today',return_value=date(2027,1,6)):
   for model in (None,)+retiring:
    with patch.dict(os.environ):
     if model is None:os.environ.pop('OPENAI_TTS_MODEL',None)
     else:os.environ['OPENAI_TTS_MODEL']=model
     with patch('hq_speech.requests.post',side_effect=AssertionError('No paid request')) as post,patch('hq_speech.reserve') as reserve:
      r=self.c.post(path,json={'text':'Fictional greeting'},headers=headers)
      self.assertEqual(r.status_code,503)
      self.assertIn('British device voice',r.json['error'])
      with self.assertRaisesRegex(RuntimeError,'retirement'):hq_speech.generate('Fictional greeting')
      post.assert_not_called();reserve.assert_not_called()

 def test_realtime_replacement_is_not_a_speech_endpoint_model_swap(self):
  self.login();header={'X-HQ-CSRF':'token'}
  with patch.dict(os.environ,OPENAI_TTS_MODEL='gpt-realtime-2.1-mini'),patch('hq_speech.requests.post') as post,patch('hq_speech.reserve') as reserve:
   r=self.c.post('/api/hq/assistant/speech',json={'text':'Fictional'},headers=header)
   self.assertEqual(r.status_code,503);self.assertIn('Realtime',r.json['error'])
   with self.assertRaisesRegex(RuntimeError,'Realtime'):hq_speech.generate('Fictional')
   post.assert_not_called();reserve.assert_not_called()
