"""Atomic owner import of literal spreadsheet cost assumptions; never live prices."""
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
import uuid
from contextlib import closing
from decimal import Decimal

import requests
from flask import abort, current_app, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_cost_library import cost_library, _tables, _fields, _now, _actor, _id
from hq_private_recovery import _paths, _existing, _restore_check, MAX_SECONDS

WORKBOOK = '1B0XULUDiMlVuW9u0kUOYem8WelBtOH-Xey_wWVYdb2M'
HEADERS = ['Service','Default Hours','Material £','Consumables £','Retail Mult.',
           'Trader Mult.','Maintenance Mult.','Insurance Mult.','Notes','Pricing Method',
           'Customer Approval Rule','Quote Breakdown Note']
FORM_FIELDS = ['service_name','default_hours','material_cost','consumables_cost',
               'retail_multiplier','trade_multiplier','maintenance_multiplier',
               'insurance_multiplier','notes','pricing_method','approval_rule','breakdown_note']

def digest(value, secret):
    return hmac.new(secret.encode(),json.dumps(value,sort_keys=True,separators=(',',':')).encode(),hashlib.sha256).hexdigest()

def tables(db):
    _tables(db)
    db.execute('''CREATE TABLE IF NOT EXISTS hq_cost_library_imports(
        operation_id TEXT PRIMARY KEY, stamp TEXT NOT NULL, actor TEXT NOT NULL,
        snapshot_id TEXT NOT NULL, source_digest TEXT NOT NULL, created_count INTEGER NOT NULL,
        skipped_count INTEGER NOT NULL, occurred_at TEXT NOT NULL, manifest TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS hq_cost_library_sources(
        item_id TEXT PRIMARY KEY REFERENCES hq_cost_library_items(id),
        workbook_id TEXT NOT NULL, sheet_row INTEGER NOT NULL, source_digest TEXT NOT NULL,
        operation_id TEXT NOT NULL REFERENCES hq_cost_library_imports(operation_id))''')

def directory(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='hq_cost_library_items'").fetchone():
        return []
    return [dict(r) for r in db.execute('SELECT * FROM hq_cost_library_items ORDER BY id')]

def parse_source(raw, effective):
    if not isinstance(raw,list) or not raw or not isinstance(effective,list) or len(raw)!=len(effective):
        raise ValueError('Cost Library source is incomplete')
    if raw[0][:12]!=HEADERS or effective[0][:12]!=HEADERS:
        raise ValueError('Cost Library headings changed; review mapping before importing')
    result=[]; deferred=[]; keys=set()
    for row,(a,b) in enumerate(zip(raw[1:],effective[1:]),5):
        if not isinstance(a,list) or not isinstance(b,list) or len(a)>12 or len(b)>12:
            raise ValueError('Malformed source row')
        a=list(a)+['']*(12-len(a)); b=list(b)+['']*(12-len(b))
        if all(x in ('',None) for x in a[:12]+b[:12]):
            continue
        if not isinstance(a[0],str) or not a[0].strip() or a[0].startswith('='):
            raise ValueError('Invalid source service name')
        source_key=' '.join(a[0].casefold().split())
        if source_key in keys:raise ValueError('Duplicate source service names; review required')
        keys.add(source_key)
        if any(isinstance(v,str) and v.startswith('=') for v in a[:12]):
            deferred.append({'row':row,'name':str(a[0]),'reason':'Formula-driven assumptions require native calculation parity; not imported'})
            continue
        if a[:12]!=b[:12]:
            raise ValueError('Row %d changed between independent source reads; no import applied'%row)
        form={}
        for i,name in enumerate(FORM_FIELDS):
            v=a[i]
            if 1<=i<=7:
                if type(v) not in (int,float):
                    raise ValueError('Row %d has missing or non-numeric assumptions'%row)
                form[name]=format(Decimal(str(v)),'f')
            else:
                if v is None:v=''
                if not isinstance(v,str):raise ValueError('Row %d has non-text metadata'%row)
                form[name]=v
        try:
            values=_fields(form)
        except ValueError as exc:
            raise ValueError("Cost Library row %d: %s" % (row,exc)) from None
        result.append({'row':row,'values':values})
    if not result:raise ValueError('No valid services found; no import applied')
    return result,deferred

def read_source():
    provider=current_app.extensions['hq_sheets_connection']()
    if not provider or provider[1]<=time.time():raise ValueError('Connect read-only Google Sheets access first')
    rows=[]
    for mode in ('FORMULA','UNFORMATTED_VALUE'):
        response=requests.get('https://sheets.googleapis.com/v4/spreadsheets/'+WORKBOOK+'/values:batchGet',
            params=[('ranges',"'Cost Library'!A4:L500"),('valueRenderOption',mode)],
            headers={'Authorization':'Bearer '+provider[0]},timeout=6)
        response.raise_for_status()
        ranges=response.json().get('valueRanges',[])
        if len(ranges)!=1 or not isinstance(ranges[0].get('values'),list):raise ValueError('Missing Cost Library source range')
        rows.append(ranges[0]['values'])
    return rows

def prepare(db, raw, effective, snapshot_id, secret):
    _id(snapshot_id); parsed,deferred=parse_source(raw,effective); before=directory(db)
    _,folder=_paths()
    if not any(s['id']==snapshot_id for s in _existing(folder)):raise ValueError('Recovery snapshot missing')
    path=folder/(snapshot_id+'.sqlite3');_restore_check(path,time.monotonic()+MAX_SECONDS)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as saved:
        saved.row_factory=sqlite3.Row
        if directory(saved)!=before:raise ValueError('Snapshot does not match current native cost library')
    existing={r['service_key']:r for r in before}; created=[]; skipped=[]
    for item in parsed:
        prior=existing.get(item['values']['service_key'])
        if prior:
            if any(prior[k]!=v for k,v in item['values'].items()):
                raise ValueError('Existing HQ assumptions differ for '+item['values']['service_name']+'; no overwrite allowed')
            skipped.append(item)
        else:created.append(item)
    manifest={'snapshot':snapshot_id,'source':digest([raw,effective],secret),
              'before':digest(before,secret),'created':created,'skipped':len(skipped),'deferred':deferred}
    return manifest

def import_rows(raw, effective, snapshot_id, operation, owner, secret, approval=None):
    if not storage_ready():raise ValueError('Persistent HQ storage required')
    _id(operation);actor=_actor(secret,owner)
    with closing(connect()) as db,db:
        db.execute('PRAGMA foreign_keys=ON')
        tables(db);db.execute('BEGIN IMMEDIATE')
        prior=db.execute('SELECT * FROM hq_cost_library_imports WHERE operation_id=?',(operation,)).fetchone()
        if prior:
            if (approval and hmac.compare_digest(prior['stamp'],approval) and prior['actor']==actor
                    and prior['snapshot_id']==snapshot_id and json.loads(prior['manifest']).get('kind')!='native_tint_recipes'):
                return None
            raise ValueError('Import operation already used with different approval')
        m=prepare(db,raw,effective,snapshot_id,secret);stamp=digest([m,operation,actor],secret)
        if approval is None:return m,stamp
        if not hmac.compare_digest(stamp,approval):raise ValueError('Source or HQ records changed; prepare a fresh review')
        now=_now()
        db.execute('INSERT INTO hq_cost_library_imports VALUES(?,?,?,?,?,?,?,?,?)',
                   (operation,stamp,actor,snapshot_id,m['source'],len(m['created']),m['skipped'],now,json.dumps(m,sort_keys=True)))
        for item in m['created']:
            iid=uuid.uuid4().hex
            data={'id':iid,**item['values'],'revision':0,'is_archived':0,'created_at':now,'updated_at':now}
            db.execute('INSERT INTO hq_cost_library_items ('+','.join(data)+') VALUES ('+','.join('?' for _ in data)+')',tuple(data.values()))
            db.execute('INSERT INTO hq_cost_library_events VALUES(?,?,?,?,?,?,?,?)',
                       (uuid.uuid4().hex,iid,0,'create',actor,'{}',json.dumps(data,sort_keys=True),now))
            db.execute('INSERT INTO hq_cost_library_sources VALUES(?,?,?,?,?)',(iid,WORKBOOK,item['row'],m['source'],operation))
    return None

@cost_library.route('/hq/cost-library/import',methods=['GET','POST'])
@required
def import_library():
    error=notice=manifest=stamp=None;status=200;operation=uuid.uuid4().hex;snapshot=''
    try:
        if request.method=='POST':
            if request.content_length is None or request.content_length>4096:abort(413)
            if not secrets.compare_digest(request.form.get('csrf',''),session.get('csrf','not-set')):abort(403)
            action=request.form.get('action','')
            if action not in ('preview','apply'):abort(400)
            operation=request.form.get('operation','');snapshot=request.form.get('snapshot','')
            if action=='apply' and request.form.get('confirm')!='yes':raise ValueError('Confirm the exact displayed import')
            result=import_rows(*read_source(),snapshot,operation,session.get('google_sub'),current_app.secret_key,
                               request.form.get('stamp','') if action=='apply' else None)
            if result:manifest,stamp=result
            else:notice='Cost Library import saved. Existing HQ records were not overwritten. Open the native library to edit assumptions.'
        with connect() as db:tables(db)
        _,folder=_paths();snapshots=_existing(folder)
    except (ValueError,LookupError) as exc:error=str(exc);status=409;snapshots=[]
    except (requests.RequestException,sqlite3.Error,OSError,RuntimeError,KeyError):
        error='Source or storage unavailable. No successful import is claimed; inspect saved library before retrying.';status=503;snapshots=[]
    return render_template('hq_cost_library_import.html',csrf=session.get('csrf',''),operation=operation,
        snapshot=snapshot,snapshots=snapshots,manifest=manifest,stamp=stamp,error=error,notice=notice),status
