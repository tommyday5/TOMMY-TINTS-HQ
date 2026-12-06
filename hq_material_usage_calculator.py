"""Owner-only reusable pack costs, exact consumption previews and native ledger posting."""
import hashlib
import json
import re
import secrets
import sqlite3
import uuid
from decimal import Decimal
from flask import abort, current_app, redirect, render_template, request, session, url_for
from itsdangerous import URLSafeTimedSerializer, BadSignature
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_core_records import StaleWorkRecordError
from hq_native_work import native_work
from hq_work_materials import (_tables, _payload, _fingerprint, _append_in_transaction,
                               material_ledger_snapshot)
from hq_work_progress import _actor_fingerprint
from materials_costing import cost_line


def tables(db):
    _tables(db)
    db.execute('''CREATE TABLE IF NOT EXISTS hq_material_cost_products(
        id TEXT PRIMARY KEY,name TEXT NOT NULL,name_key TEXT NOT NULL UNIQUE,
        unit TEXT NOT NULL,basis TEXT NOT NULL,revision INTEGER NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS hq_material_cost_product_events(
        operation TEXT PRIMARY KEY,product_id TEXT NOT NULL,revision INTEGER NOT NULL,
        payload TEXT NOT NULL,actor TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('''CREATE TABLE IF NOT EXISTS hq_material_calculated_entries(
        operation TEXT PRIMARY KEY,entry_id TEXT NOT NULL UNIQUE,work_id TEXT NOT NULL,
        preview TEXT NOT NULL,actor TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')


def number(raw,places,maximum,positive=False):
    if not isinstance(raw,str) or not re.fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,'+str(places)+'})?',raw):
        raise ValueError('Enter a valid exact decimal quantity or price.')
    value=Decimal(raw)
    if value>maximum or (positive and value<=0):raise ValueError('Quantity or price is outside the allowed range.')
    return str(value)


def ident(value):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9a-f]{32}',value):raise ValueError('Invalid record reference.')
    return value


def save_product(form,actor):
    operation=ident(form.get('operation',''));pid=form.get('product_id') or operation
    ident(pid)
    name=form.get('name','').strip()
    if not name or len(name)>100 or any(ord(c)<32 for c in name):raise ValueError('Enter a product name up to 100 characters.')
    unit=form.get('unit');method=form.get('method')
    if unit not in ('ml','g','each','m','sqm') or method not in ('quantity','clearcoat_kit'):raise ValueError('Choose a product unit and costing method.')
    basis=dict(method=method,purchase_price=number(form.get('price',''),2,1000000))
    if method=='clearcoat_kit':
        if unit!='ml':raise ValueError('A complete kit must use millilitres.')
        basis.update(clear_ml=number(form.get('clear_ml',''),3,1000000,True),hardener_ml=number(form.get('hardener_ml',''),3,1000000,True))
    else:basis['package_quantity']=number(form.get('pack',''),3,1000000,True)
    revision=int(form.get('product_revision','0'))
    if not 0<=revision<=1000000000:raise ValueError('Invalid product revision.')
    data=json.dumps(dict(id=pid,name=name,unit=unit,basis=basis,revision=revision),sort_keys=True)
    who=_actor_fingerprint(actor)
    with connect() as db:
        tables(db);db.execute('BEGIN IMMEDIATE')
        prior=db.execute('SELECT payload,actor FROM hq_material_cost_product_events WHERE operation=?',(operation,)).fetchone()
        if prior:
            if prior['payload']!=data or prior['actor']!=who:raise ValueError('This save was already used for different details.')
            return pid
        old=db.execute('SELECT revision FROM hq_material_cost_products WHERE id=?',(pid,)).fetchone()
        if (old is None and revision!=0) or (old is not None and old['revision']!=revision):raise StaleWorkRecordError('Product changed. Reload its current pack price.')
        if db.execute('SELECT 1 FROM hq_material_cost_products WHERE name_key=? AND id<>?',(name.casefold(),pid)).fetchone():raise ValueError('That product name already exists. Edit its saved pack instead.')
        db.execute('''INSERT INTO hq_material_cost_products VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            name=excluded.name,name_key=excluded.name_key,unit=excluded.unit,basis=excluded.basis,revision=excluded.revision''',(pid,name,name.casefold(),unit,json.dumps(basis,sort_keys=True),revision+1))
        db.execute('INSERT INTO hq_material_cost_product_events(operation,product_id,revision,payload,actor) VALUES(?,?,?,?,?)',(operation,pid,revision+1,data,who))
    return pid


def products():
    with connect() as db:
        tables(db)
        return [dict(r,basis=json.loads(r['basis'])) for r in db.execute('SELECT * FROM hq_material_cost_products ORDER BY name_key LIMIT 500')]


def preview(work_id,form,actor):
    work=material_ledger_snapshot(work_id)
    if not work['can_edit_materials']:raise ValueError('Use an approved or in-progress job.')
    method=form.get('entry_method','product')
    used=number(form.get('used',''),3,1000000,True)
    if method=='direct':
        name=form.get('direct_name','').strip()
        if not name or len(name)>100:raise ValueError('Enter the paint or material name.')
        unit=form.get('direct_unit','ml')
        if unit not in ('ml','g','each','m','sqm'):raise ValueError('Choose a unit.')
        basis=dict(method='direct',cost=number(form.get('direct_cost',''),2,1000000))
        pid=None;product_revision=None
    elif method=='product':
        pid=ident(form.get('product',''))
        with connect() as db:
            tables(db)
            row=db.execute('SELECT * FROM hq_material_cost_products WHERE id=?',(pid,)).fetchone()
        if row is None:raise ValueError('Select a saved product.')
        name=row['name'];unit=row['unit'];basis=json.loads(row['basis']);product_revision=row['revision']
    else:raise ValueError('Choose a costing method.')
    # No filler-size guess and no assumed waste: measured consumption is posted exactly.
    result=cost_line(dict(basis,name=name,used_quantity=used,waste_percent='0'))
    data=dict(work_id=work_id,revision=work['revision'],operation=uuid.uuid4().hex,
        product=pid,product_revision=product_revision,name=name,unit=unit,used=used,
        basis=basis,cost_pence=int(Decimal(result['cost'])*100),detail=result['detail'],actor=_actor_fingerprint(actor))
    if method=='direct':
        source=form.get('direct_source','').strip()
        data['source_note']='Owner-entered actual cost: '+source if source else 'Owner-entered direct material cost; measured usage.'
        # Validate with the native ledger before issuing a review.
        _payload(dict(operation_id=data['operation'],material_name=name,quantity=used,unit=unit,
            actual_cost_pence=str(data['cost_pence']),source_note=data['source_note']))
    return data


def _post_calculation(db, data, who, expected_revision):
    if data['actor']!=who:raise ValueError('This preview belongs to a different owner session.')
    operation=ident(data['operation']);work_id=ident(data['work_id'])
    payload=json.dumps(data,sort_keys=True)
    prior=db.execute('SELECT * FROM hq_material_calculated_entries WHERE operation=?',(operation,)).fetchone()
    if prior:
        if prior['preview']!=payload or prior['actor']!=who:raise ValueError('This preview was already used for different work.')
        return prior['entry_id']
    if data['product']:
        p=db.execute('SELECT revision FROM hq_material_cost_products WHERE id=?',(data['product'],)).fetchone()
        if p is None or p['revision']!=data['product_revision']:raise StaleWorkRecordError('Pack price changed. Calculate a fresh preview before saving.')
    calculated=cost_line(dict(data['basis'],name=data['name'],used_quantity=data['used'],waste_percent='0'))
    if int(Decimal(calculated['cost'])*100)!=data['cost_pence']:raise ValueError('Cost changed; calculate again.')
    source_note = (data.get('source_note', 'Owner-entered direct material cost; measured usage.')
        if data['basis']['method']=='direct' else 'Calculated from saved pack basis; measured usage. No automatic stock movement.')
    fields=_payload(dict(operation_id=operation,material_name=data['name'],quantity=data['used'],unit=data['unit'],
        actual_cost_pence=str(data['cost_pence']),source_note=source_note))
    entry=_append_in_transaction(db,work_id,fields,expected_revision,who,_fingerprint(fields))
    db.execute('INSERT INTO hq_material_calculated_entries(operation,entry_id,work_id,preview,actor) VALUES(?,?,?,?,?)',(operation,entry,work_id,payload,who))
    return entry


def post_preview(data,actor):
    who=_actor_fingerprint(actor)
    with connect() as db:
        tables(db);db.execute('BEGIN IMMEDIATE')
        return _post_calculation(db,data,who,data['revision'])


def post_reviewed_batch(calculations,actor):
    """Atomically post a bounded same-job review using the native material ledger."""
    if not isinstance(calculations,list) or not 2<=len(calculations)<=4:
        raise ValueError('Review two to four measured materials together.')
    who=_actor_fingerprint(actor)
    work_id=ident(calculations[0]['work_id'])
    revision=calculations[0]['revision']
    operations=set()
    keys=set()
    for data in calculations:
        if data['actor']!=who or data['work_id']!=work_id or data['revision']!=revision:
            raise ValueError('All reviewed materials must belong to the same job and revision.')
        operation=ident(data['operation'])
        key=(data['name'].casefold(),data['unit'],int(Decimal(data['used'])*1000))
        if operation in operations or key in keys:
            raise ValueError('Duplicate measured material in this review.')
        operations.add(operation);keys.add(key)
    with connect() as db:
        tables(db);db.execute('BEGIN IMMEDIATE')
        prior=[db.execute('SELECT * FROM hq_material_calculated_entries WHERE operation=?',
                          (data['operation'],)).fetchone() for data in calculations]
        if any(prior):
            if not all(prior):
                raise ValueError('This review is partially recorded. Check the native ledger.')
            entries=[]
            for data,row in zip(calculations,prior):
                if row['preview']!=json.dumps(data,sort_keys=True) or row['actor']!=who:
                    raise ValueError('This review was already used for different work.')
                if not db.execute('SELECT 1 FROM hq_work_material_entries WHERE work_id=? AND entry_id=? AND voided_at IS NULL',
                                  (work_id,row['entry_id'])).fetchone():
                    raise ValueError('A reviewed material was reversed or corrected. Check the native ledger.')
                entries.append(row['entry_id'])
            return entries
        for name,unit,quantity in keys:
            # Check every active entry under the same write lock, including older history.
            for row in db.execute('SELECT material_name FROM hq_work_material_entries WHERE work_id=? AND unit=? AND quantity_milli=? AND voided_at IS NULL',
                                  (work_id,unit,quantity)):
                if row['material_name'].casefold()==name:
                    raise ValueError('Matching measured usage is already recorded. Check the native ledger.')
        return [_post_calculation(db,data,who,revision+i) for i,data in enumerate(calculations)]


def serializer():return URLSafeTimedSerializer(current_app.secret_key,salt='hq-material-consumption-v1')


@native_work.route('/hq/work/<work_id>/materials/calculate',methods=['GET','POST'])
@required
def material_usage_calculator(work_id):
    error=None;calculation=None;token=None;status=200
    try:work=material_ledger_snapshot(work_id)
    except (ValueError,LookupError):abort(404)
    if request.method=='POST':
        if request.content_length is None or request.content_length>12000:abort(413)
        if not secrets.compare_digest(request.form.get('csrf',''),session.get('csrf','not-set')):abort(403)
        try:
            action=request.form.get('action')
            if action=='product':
                save_product(request.form,session.get('google_sub'))
                return redirect(request.path+'?product_saved=1',303)
            elif action=='preview':
                calculation=preview(work_id,request.form,session.get('google_sub'));token=serializer().dumps(calculation)
            elif action=='save':
                if request.form.get('confirm')!='yes':raise ValueError('Confirm this consumption is measured and not already recorded.')
                data=serializer().loads(request.form.get('preview',''),max_age=900)
                if data['work_id']!=work_id:abort(403)
                post_preview(data,session.get('google_sub'))
                return redirect(url_for('.edit_work_materials',work_id=work_id,saved='1'),303)
            else:raise ValueError('Choose a valid action.')
        except StaleWorkRecordError as exc:error=str(exc);status=409
        except (ValueError,KeyError,BadSignature):error='Check the entered amounts and product details, or refresh an expired preview.';status=400
        except sqlite3.Error:abort(503)
    saved_products=products()
    response=current_app.make_response((render_template('hq_material_usage_calculator.html',work=work,products=saved_products,product_operations={p["id"]:uuid.uuid4().hex for p in saved_products},calculation=calculation,token=token,error=error,csrf=session['csrf'],operation=uuid.uuid4().hex),status))
    response.headers['Cache-Control']='private, no-store';response.headers['Referrer-Policy']='no-referrer'
    return response


def quote_kits():
    return [
        {key: product[key] for key in ('id', 'name', 'revision', 'basis')}
        for product in products()
        if product['unit'] == 'ml' and product['basis'].get('method') == 'clearcoat_kit'
    ]


@native_work.route('/api/hq/quote/clearcoat-kit', methods=['GET', 'POST'])
@required
def quote_clearcoat_kit():
    """Reuse the actual job catalogue, without writing any quote or job usage."""
    try:
        if not storage_ready():
            raise RuntimeError('Persistent HQ storage required.')
        if request.method == 'GET':
            payload, status = {'kits': quote_kits()}, 200
        elif not secrets.compare_digest(request.headers.get('X-HQ-CSRF', ''), session.get('csrf', 'not-set')):
            payload, status = {'error': 'Refresh HQ before trying again.'}, 403
        elif request.content_length is None or request.content_length > 4096:
            payload, status = {'error': 'Invalid kit request size.'}, 413
        elif not request.is_json or not isinstance(data := request.get_json(silent=True), dict):
            payload, status = {'error': 'Invalid kit request.'}, 400
        elif data.get('action') == 'save':
            if any(not isinstance(data.get(key), str) for key in
                   ('operation', 'product_id', 'product_revision', 'name', 'price', 'clear_ml', 'hardener_ml')):
                raise ValueError('Enter the kit name, total price and both component volumes.')
            existing = data['product_id']
            if existing and not any(p['id'] == existing for p in quote_kits()):
                raise ValueError('Choose an existing clearcoat kit or add a new one.')
            pid = save_product(dict(data, unit='ml', method='clearcoat_kit'), session.get('google_sub'))
            payload, status = {'kits': quote_kits(), 'selected': pid}, 200
        elif data.get('action') in ('estimate', 'estimate_range'):
            pid = ident(data.get('product'))
            kit = next((p for p in quote_kits() if p['id'] == pid), None)
            if kit is None:
                raise ValueError('Choose a saved clearcoat kit.')
            if type(data.get('revision')) is not int or data['revision'] != kit['revision']:
                raise StaleWorkRecordError('The kit price changed. Reload the pack price and calculate again.')
            def estimate_cost(used):
                if Decimal(used) == 0:
                    return 0
                line = cost_line(dict(kit['basis'], name=kit['name'], used_quantity=used, waste_percent='0'))
                return int(Decimal(line['cost']) * 100)
            if data['action'] == 'estimate':
                used = number(data.get('used'), 3, 1000000, True)
                payload, status = {'cost_pence': estimate_cost(used)}, 200
            else:
                low = number(data.get('low'), 3, 1000000)
                high = number(data.get('high'), 3, 1000000)
                if Decimal(low) > Decimal(high):
                    raise ValueError('Minimum mixed usage exceeds maximum.')
                payload, status = {'low_pence': estimate_cost(low), 'high_pence': estimate_cost(high)}, 200
        else:
            payload, status = {'error': 'Choose a kit action.'}, 400
    except StaleWorkRecordError as exc:
        payload, status = {'error': str(exc)}, 409
    except (TypeError, ValueError) as exc:
        payload, status = {'error': str(exc)}, 400
    except (RuntimeError, sqlite3.Error):
        current_app.logger.exception('Clearcoat quote catalogue unavailable')
        payload, status = {'error': 'The saved kit prices are temporarily unavailable.'}, 503
    response = current_app.json.response(payload)
    response.headers['Cache-Control'] = 'private, no-store'
    return response, status
