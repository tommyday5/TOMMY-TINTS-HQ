"""Owner-managed native tint film assumptions, preserving verified source recipes.

Only ROUND(metres * Settings!$F$21, 2) is supported. No general formula
evaluation, external writes, selling-price changes or actual usage inference.
"""
import hmac
import json
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP

import requests
from flask import abort, current_app, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_cost_library import cost_library, _fields, _number, _now, _actor, _id
from hq_cost_library_import import (WORKBOOK, HEADERS, FORM_FIELDS, digest, directory,
                                    tables as import_tables, recovery_evidence, BATCH_LIMIT)
from hq_private_recovery import _paths, _existing, _restore_check, MAX_SECONDS

FORMULA = re.compile(r'=ROUND\(((?:0|[1-9][0-9]?)(?:\.[0-9]{1,2})?)\*Settings!\$F\$21,2\)\Z')
FILM_LABEL = 'Film Cost £ / linear metre'


def tables(db):
    import_tables(db)
    db.execute('''CREATE TABLE IF NOT EXISTS hq_tint_film_setting(
        id TEXT PRIMARY KEY CHECK(id='film'), cost_pence INTEGER NOT NULL,
        revision INTEGER NOT NULL, updated_at TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS hq_tint_recipes(
        item_id TEXT PRIMARY KEY REFERENCES hq_cost_library_items(id),
        metres_hundredths INTEGER NOT NULL CHECK(metres_hundredths>0),
        source_row INTEGER NOT NULL, source_formula TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS hq_tint_operations(
        operation_id TEXT PRIMARY KEY, payload_digest TEXT NOT NULL,
        actor TEXT NOT NULL, before_state TEXT NOT NULL, after_state TEXT NOT NULL,
        occurred_at TEXT NOT NULL)''')


def material_cost(cost_pence, metres_hundredths):
    # The source rounds pounds to pennies; half-away-from-zero for positives.
    result = int((Decimal(cost_pence) * Decimal(metres_hundredths) / 100)
                 .quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    if not 0 <= result <= 100000000:
        raise ValueError('Calculated film cost exceeds supported range')
    return result


def state(db):
    setting = db.execute("SELECT * FROM hq_tint_film_setting WHERE id='film'").fetchone()
    recipes = [dict(r) for r in db.execute('''SELECT r.*,i.service_name,
        i.material_pence,i.revision,i.is_archived FROM hq_tint_recipes r
        JOIN hq_cost_library_items i ON i.id=r.item_id ORDER BY r.item_id''')]
    return {'setting': dict(setting) if setting else None, 'recipes': recipes}


def source():
    provider = current_app.extensions['hq_sheets_connection']()
    if not provider or provider[1] <= time.time():
        raise ValueError('Connect read-only Google Sheets access first')
    result = []
    for mode in ('FORMULA','UNFORMATTED_VALUE'):
        reply = requests.get('https://sheets.googleapis.com/v4/spreadsheets/'+WORKBOOK+'/values:batchGet',
            params=[('ranges',"'Cost Library'!A4:L500"),('ranges','Settings!E21:F21'),
                    ('valueRenderOption',mode)],headers={'Authorization':'Bearer '+provider[0]},timeout=6)
        reply.raise_for_status()
        ranges = reply.json().get('valueRanges',[])
        if len(ranges)!=2 or any(not isinstance(r.get('values'),list) for r in ranges):
            raise ValueError('Missing tint source ranges')
        result.append([r['values'] for r in ranges])
    return result


def parse_source(reads):
    raw, effective = reads
    a, settings = raw; b, checked_settings = effective
    if settings != checked_settings or len(settings)!=1 or len(settings[0])!=2 or settings[0][0]!=FILM_LABEL:
        raise ValueError('Film input mapping changed; no import applied')
    price = settings[0][1]
    if type(price) not in (int,float):
        raise ValueError('Film cost must be a literal numeric source input')
    film = _number(format(Decimal(str(price)),'f'),'film cost per metre',2,'10000')
    if not a or not b or a[0]!=HEADERS or b[0]!=HEADERS or len(a)!=len(b):
        raise ValueError('Cost Library schema changed')
    results = []; keys = set()
    for row,(r,s) in enumerate(zip(a[1:],b[1:]),5):
        if not isinstance(r,list) or not isinstance(s,list) or len(r)>12 or len(s)>12:
            raise ValueError('Invalid source row')
        r=r+['']*(12-len(r));s=s+['']*(12-len(s))
        if all(v in ('',None) for v in r+s):continue
        if not isinstance(r[0],str) or not r[0].strip():raise ValueError('Invalid service name')
        key=' '.join(r[0].casefold().split())
        if key in keys:raise ValueError('Duplicate source service')
        keys.add(key)
        formula_cells=[i for i,v in enumerate(r) if isinstance(v,str) and v.startswith('=')]
        if not formula_cells:
            if r!=s:raise ValueError('Source changed between reads')
            continue
        match=FORMULA.fullmatch(r[2]) if isinstance(r[2],str) else None
        if formula_cells!=[2] or not match or r[:2]+r[3:]!=s[:2]+s[3:]:
            raise ValueError('Unsupported or changing formula; no formula is evaluated')
        metres=_number(match[1],'film metres',2,'100')
        if metres<=0:raise ValueError('Film allowance must be positive')
        pence=material_cost(film,metres)
        if type(s[2]) not in (int,float) or Decimal(str(s[2]))*100!=pence:
            raise ValueError('Native film calculation differs from source result')
        values=[]
        for i,v in enumerate(s):
            if 1<=i<=7:
                if type(v) not in (int,float):raise ValueError('Missing literal numeric assumption')
                v=format(Decimal(str(v)),'f')
            elif v is None:v=''
            values.append(v)
        results.append({'row':row,'metres':metres,'formula':r[2],
                        'values':_fields(dict(zip(FORM_FIELDS,values)))})
    if not results:raise ValueError('No supported tint recipes found')
    return film,results


def prepare(db,reads,snapshot,secret,plaintext_digest,encrypted_digest):
    _id(snapshot); film,recipes=parse_source(reads); before=state(db); current=directory(db)
    if before['setting'] or before['recipes']:
        raise ValueError('Tint settings already imported; edit the native settings instead')
    _,folder=_paths()
    if not any(s['id']==snapshot for s in _existing(folder)):raise ValueError('Recovery snapshot missing')
    path=folder/(snapshot+'.sqlite3');_restore_check(path,time.monotonic()+MAX_SECONDS)
    recovery=recovery_evidence(path,plaintext_digest,encrypted_digest)
    if len(recipes)>BATCH_LIMIT:
        raise ValueError('Tint recipe set exceeds the bounded import limit; review mapping before importing')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as saved:
        saved.row_factory=sqlite3.Row
        if directory(saved)!=current:raise ValueError('Recovery snapshot is out of date')
        if saved.execute("SELECT 1 FROM sqlite_master WHERE name='hq_tint_recipes'").fetchone() and state(saved)!=before:
            raise ValueError('Recovery snapshot tint state differs')
    if {r['values']['service_key'] for r in recipes}&{r['service_key'] for r in current}:
        raise ValueError('A tint service already exists in HQ; reconcile it before importing')
    return {'kind':'native_tint_recipes','snapshot':snapshot,'source':digest(reads,secret),
            'before':digest([before,current],secret),'film':film,'created':recipes,'recovery':recovery}


def import_recipes(reads,snapshot,operation,owner,secret,approval=None,*,plaintext_digest=None,encrypted_digest=None):
    if not storage_ready():raise ValueError('Persistent storage required')
    _id(operation);actor=_actor(secret,owner)
    with closing(connect()) as db,db:
        db.execute('PRAGMA foreign_keys=ON');tables(db);db.execute('BEGIN IMMEDIATE')
        prior=db.execute('SELECT * FROM hq_cost_library_imports WHERE operation_id=?',(operation,)).fetchone()
        if prior:
            if (approval and hmac.compare_digest(prior['stamp'],approval) and prior['actor']==actor
                    and prior['snapshot_id']==snapshot and json.loads(prior['manifest']).get('kind')=='native_tint_recipes'):return
            raise ValueError('Import operation already used')
        m=prepare(db,reads,snapshot,secret,plaintext_digest,encrypted_digest);stamp=digest([m,operation,actor],secret)
        if approval is None:return m,stamp
        if not hmac.compare_digest(approval,stamp):raise ValueError('Source or HQ changed; prepare a new preview')
        now=_now()
        db.execute('INSERT INTO hq_cost_library_imports VALUES(?,?,?,?,?,?,?,?,?)',
            (operation,stamp,actor,snapshot,m['source'],len(m['created']),0,now,json.dumps(m,sort_keys=True)))
        db.execute('INSERT INTO hq_tint_film_setting VALUES(?,?,?,?)',('film',m['film'],0,now))
        for recipe in m['created']:
            iid=uuid.uuid4().hex;data={'id':iid,**recipe['values'],'revision':0,'is_archived':0,'created_at':now,'updated_at':now}
            db.execute('INSERT INTO hq_cost_library_items ('+','.join(data)+') VALUES ('+','.join('?' for _ in data)+')',tuple(data.values()))
            db.execute('INSERT INTO hq_cost_library_events VALUES(?,?,?,?,?,?,?,?)',
                (uuid.uuid4().hex,iid,0,'create',actor,'{}',json.dumps(data,sort_keys=True),now))
            db.execute('INSERT INTO hq_cost_library_sources VALUES(?,?,?,?,?)',(iid,WORKBOOK,recipe['row'],m['source'],operation))
            db.execute('INSERT INTO hq_tint_recipes VALUES(?,?,?,?)',(iid,recipe['metres'],recipe['row'],recipe['formula']))


def save_settings(form,owner,secret):
    if not storage_ready():raise ValueError('Persistent storage required')
    operation=_id(form.get('operation',''));actor=_actor(secret,owner)
    stamp=form.get('stamp','');film=_number(form.get('film',''),'film cost per metre',2,'10000')
    with closing(connect()) as db,db:
        tables(db);db.execute('BEGIN IMMEDIATE');before=state(db)
        fields={r['item_id']:_number(form.get('metres_'+r['item_id'],''),'film metres',2,'100') for r in before['recipes']}
        if not before['setting'] or not fields or any(v<=0 for v in fields.values()):raise ValueError('Imported positive film allowances required')
        payload=digest([film,fields,stamp,actor],secret)
        prior=db.execute('SELECT * FROM hq_tint_operations WHERE operation_id=?',(operation,)).fetchone()
        if prior:
            if hmac.compare_digest(prior['payload_digest'],payload):return
            raise ValueError('Settings form already submitted with different details')
        if not hmac.compare_digest(stamp,digest([before,actor],secret)):
            raise ValueError('Tint assumptions changed. Reload before saving')
        now=_now()
        for recipe in before['recipes']:
            iid=recipe['item_id'];cost=material_cost(film,fields[iid])
            previous=dict(db.execute('SELECT * FROM hq_cost_library_items WHERE id=?',(iid,)).fetchone())
            db.execute('UPDATE hq_tint_recipes SET metres_hundredths=? WHERE item_id=?',(fields[iid],iid))
            db.execute('UPDATE hq_cost_library_items SET material_pence=?,revision=revision+1,updated_at=? WHERE id=?',(cost,now,iid))
            after=dict(db.execute('SELECT * FROM hq_cost_library_items WHERE id=?',(iid,)).fetchone())
            db.execute('INSERT INTO hq_cost_library_events VALUES(?,?,?,?,?,?,?,?)',
                (uuid.uuid4().hex,iid,after['revision'],'save',actor,json.dumps(previous,sort_keys=True),json.dumps(after,sort_keys=True),now))
        db.execute("UPDATE hq_tint_film_setting SET cost_pence=?,revision=revision+1,updated_at=? WHERE id='film'",(film,now))
        db.execute('INSERT INTO hq_tint_operations VALUES(?,?,?,?,?,?)',
            (operation,payload,actor,json.dumps(before,sort_keys=True),json.dumps(state(db),sort_keys=True),now))


@cost_library.route('/hq/cost-library/tint-settings',methods=['GET','POST'])
@required
def tint_settings():
    error=manifest=stamp=None;status=200;operation=uuid.uuid4().hex;snapshot='';notice=None;plaintext_digest=encrypted_digest=''
    try:
        with connect() as db:tables(db)
        if request.method=='POST':
            if request.content_length is None or request.content_length>16384:abort(413)
            if not secrets.compare_digest(request.form.get('csrf',''),session.get('csrf','not-set')):abort(403)
            action=request.form.get('action','');operation=request.form.get('operation','')
            if action=='save':
                save_settings(request.form,session.get('google_sub'),current_app.secret_key)
                return redirect('/hq/cost-library/tint-settings?saved=1',303)
            if action not in ('preview','apply'):abort(400)
            snapshot=request.form.get('snapshot','')
            plaintext_digest=request.form.get('plaintext_digest','').strip().lower()
            encrypted_digest=request.form.get('encrypted_digest','').strip().lower()
            if request.form.get('offline_confirm')!='yes':raise ValueError('Confirm independent encrypted backup retention and offline verification first')
            if action=='apply' and request.form.get('confirm')!='yes':raise ValueError('Confirm the exact reviewed film import')
            result=import_recipes(source(),snapshot,operation,session.get('google_sub'),current_app.secret_key,
                request.form.get('stamp','') if action=='apply' else None,
                plaintext_digest=plaintext_digest,encrypted_digest=encrypted_digest)
            if result:manifest,stamp=result
            else:notice='Tint recipes imported into HQ. Future estimates use the native film settings.'
    except ValueError as exc:error=str(exc);status=409
    except (requests.RequestException,sqlite3.Error,OSError,RuntimeError,KeyError):
        error='Tint source or storage unavailable. Inspect the native catalogue before retrying.';status=503
    with connect() as db:tables(db);current=state(db)
    _,folder=_paths()
    return render_template('hq_tint_costs.html',current=current,error=error,notice=notice,
        manifest=manifest,stamp=stamp,operation=operation,snapshot=snapshot,snapshots=_existing(folder),
        plaintext_digest=plaintext_digest,encrypted_digest=encrypted_digest,
        csrf=session.get('csrf',''),settings_stamp=digest([current,_actor(current_app.secret_key,session.get('google_sub'))],current_app.secret_key)),status
