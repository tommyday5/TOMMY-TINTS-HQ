"""Owner-only neural speech. No audio/text stored; bounded per-owner usage."""
import os
import time
from datetime import date, datetime, timezone
import requests
from hq_auth_store import auth_db

INSTRUCTIONS = (
    'Read the supplied text verbatim in a warm, well-spoken adult male English voice. '
    'Use a natural modern southern English accent, like a discreet English butler speaking one-to-one. '
    'Sound friendly and assured, not grand or theatrical. Keep the tone comfortably low, '
    'with varied emphasis, a relaxed conversational pace and short pauses between ideas. '
    'Say Tommy, technical terms, numbers and prices clearly. Avoid a flat cadence, '
    'announcer delivery, and imitating any actor or fictional character. Do not add words.'
)

# The documented date is not the exact hour at which the provider will stop
# accepting requests. Conserve credits by treating the UTC date as the boundary.
SPEECH_RETIREMENT_DATE = date(2027, 1, 6)
RETIRING_SPEECH_MODELS = frozenset((
    'gpt-4o-mini-tts', 'gpt-4o-mini-tts-2025-03-20', 'gpt-4o-mini-tts-2025-12-15',
    'tts-1', 'tts-1-hd',
))


def _utc_today():
    return datetime.now(timezone.utc).date()


def configured():
    return bool(os.environ.get('OPENAI_API_KEY'))


def speech_block_reason():
    model = os.environ.get('OPENAI_TTS_MODEL', 'gpt-4o-mini-tts')
    if model in RETIRING_SPEECH_MODELS and _utc_today() >= SPEECH_RETIREMENT_DATE:
        return ('The configured neural voice has reached its scheduled retirement date. '
                'Choose a British device voice or read the text instead.')
    if model == 'gpt-realtime-2.1-mini':
        return ('The Realtime voice needs a separate integration and cannot use the existing speech endpoint. '
                'Choose a British device voice or read the text instead.')
    return None


def reserve(owner):
    now=time.time()
    with auth_db() as db:
        db.execute('CREATE TABLE IF NOT EXISTS speech_usage (owner TEXT NOT NULL, created REAL NOT NULL)')
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM speech_usage WHERE created<?',(now-86400,))
        minute=db.execute('SELECT count(*) FROM speech_usage WHERE owner=? AND created>?',(owner,now-60)).fetchone()[0]
        day=db.execute('SELECT count(*) FROM speech_usage WHERE owner=?',(owner,)).fetchone()[0]
        if minute>=5 or day>=60: return False
        db.execute('INSERT INTO speech_usage VALUES (?,?)',(owner,now))
        return True

def generate(text):
    if not isinstance(text,str) or not text.strip() or len(text)>2000: raise ValueError('Speech text must contain 1–2000 characters')
    if not configured(): raise RuntimeError('Neural speech is not configured')
    blocked = speech_block_reason()
    if blocked:
        raise RuntimeError(blocked)
    response=requests.post('https://api.openai.com/v1/audio/speech',headers={'Authorization':'Bearer '+os.environ['OPENAI_API_KEY']},json={'model':os.environ.get('OPENAI_TTS_MODEL','gpt-4o-mini-tts'),'voice':'cedar','input':text,'instructions':INSTRUCTIONS,'response_format':'mp3','speed':1.0},timeout=35,stream=True)
    try:
        response.raise_for_status()
        if response.headers.get('Content-Type','').split(';')[0] not in ('audio/mpeg','audio/mp3','application/octet-stream'): raise RuntimeError('Invalid speech response')
        chunks=[];size=0
        for chunk in response.iter_content(16384):
            size+=len(chunk)
            if size>3_000_000: raise RuntimeError('Speech response exceeds limit')
            chunks.append(chunk)
        if not size: raise RuntimeError('Empty speech response')
        return b''.join(chunks)
    finally: response.close()
