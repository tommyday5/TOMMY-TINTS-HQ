"""Owner-reviewed residential tint estimates, property based, no fake vehicle."""
import json, uuid, hmac, hashlib, time, re
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import requests
from flask import Blueprint, request, session, current_app, abort, render_template, redirect, send_file
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_core_records import _schema
from hq_work_progress import _actor_fingerprint
from hq_sheets_live import SPREADSHEET_ID
from maintenance_economics import travel_charge
from hq_property_jobs import resolve_customer, save_property_job, property_jobs

residential=Blueprint('residential',__name__)

def tables(db):
    _schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS hq_residential_quotes(
        id TEXT PRIMARY KEY,customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        operation TEXT NOT NULL UNIQUE,stamp TEXT NOT NULL,actor TEXT NOT NULL,
        details TEXT NOT NULL,result TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')

def source_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hq_residential_source_events (
        quote_id TEXT NOT NULL REFERENCES hq_residential_quotes(id),
        revision INTEGER NOT NULL, operation TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL, action TEXT NOT NULL CHECK(action IN ('link','unlink')),
        source_id TEXT REFERENCES customer_requests(id), digest TEXT,
        basis TEXT NOT NULL, occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(quote_id,revision))""")


def source_quote(db, quote_id):
    return db.execute("""SELECT q.id,q.customer_id,c.name,c.email,c.phone
        FROM hq_residential_quotes q JOIN hq_customers c ON c.id=q.customer_id
        WHERE q.id=?""", (quote_id,)).fetchone()


def source_digest(quote, source):
    # Exact conservative identity match, not automatic ownership or account linking.
    if source is None or source['service'] != 'Residential Window Tinting' or source['status'] in ('declined','closed'):
        raise ValueError('Choose an open residential enquiry')
    norm = lambda v: ' '.join(v.casefold().split())
    phone = lambda v: re.sub(r'[^0-9]', '', v)
    if (not quote['email'].strip() or not phone(quote['phone']) or not quote['name'].strip()
            or norm(quote['email']) != norm(source['email'])
            or phone(quote['phone']) != phone(source['phone'])
            or norm(quote['name']) != norm(source['name'])):
        raise ValueError('Customer identity does not exactly match; review the canonical customer first')
    payload = [dict(quote), {k: source[k] for k in
        ('id','service','kind','name','email','phone','notes','preferred_date','preferred_time','status','created_at')}]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def source_review(db, quote_id):
    quote = source_quote(db, quote_id)
    if quote is None:
        raise LookupError('Estimate not found')
    rows = [dict(row) for row in db.execute(
        'SELECT * FROM hq_residential_source_events WHERE quote_id=? ORDER BY revision DESC', (quote_id,))]
    latest = rows[0] if rows else None
    active = latest if latest and latest['action'] == 'link' else None
    fresh = False
    if active:
        try:
            source = db.execute('SELECT * FROM customer_requests WHERE id=?', (active['source_id'],)).fetchone()
            fresh = hmac.compare_digest(active['digest'], source_digest(quote, source))
        except ValueError:
            pass
    candidates = []
    if not active:
        for row in db.execute("""SELECT * FROM customer_requests WHERE service='Residential Window Tinting'
                AND status NOT IN ('closed','declined') AND lower(trim(email))=lower(trim(?))
                ORDER BY created_at DESC LIMIT 100""", (quote['email'],)):
            try:
                digest = source_digest(quote, row)
            except ValueError:
                continue
            candidates.append(dict(id=row['id'], token=row['id']+':'+digest,
                name=row['name'], notes=row['notes'], status=row['status']))
    return dict(rows=rows, latest=latest, active=active, fresh=fresh, candidates=candidates,
                operation=uuid.uuid4().hex)


@residential.post('/hq/residential-tinting/<quote_id>/source')
@required
def edit_source(quote_id):
    if not storage_ready():
        abort(503)
    if not request.content_length or request.content_length>16000:
        abort(400)
    csrf, actor = session.get('csrf'), session.get('google_sub')
    if not csrf or not actor or not hmac.compare_digest(request.form.get('csrf',''),csrf):
        abort(403)
    if not re.fullmatch('[a-f0-9]{32}',quote_id):
        abort(404)
    operation = request.form.get('operation','')
    revision = request.form.get('revision','')
    action = request.form.get('action','')
    basis = request.form.get('basis','').strip()
    token = request.form.get('source','')
    if (not re.fullmatch('[a-f0-9]{32}',operation) or not re.fullmatch('[0-9]{1,18}',revision)
            or action not in ('link','unlink') or not 5<=len(basis)<=200 or request.form.get('confirm')!='yes'):
        abort(400)
    if action=='link':
        if not re.fullmatch('[a-f0-9]{32}:[a-f0-9]{64}',token):
            abort(400)
        source_id,digest=token.split(':')
    else:
        if token:
            abort(400)
        source_id=digest=None
    actor=_actor_fingerprint(actor)
    target='/hq/residential-tinting?quote='+quote_id
    with connect() as db:
        db.execute('PRAGMA foreign_keys=ON')
        tables(db)
        source_tables(db)
        db.commit()
        db.execute('BEGIN IMMEDIATE')
        quote=source_quote(db,quote_id)
        if quote is None:
            abort(404)
        latest=db.execute("""SELECT * FROM hq_residential_source_events
            WHERE quote_id=? ORDER BY revision DESC LIMIT 1""",(quote_id,)).fetchone()
        current=latest['revision'] if latest else 0
        prior=db.execute('SELECT * FROM hq_residential_source_events WHERE operation=?',(operation,)).fetchone()
        if prior:
            if (prior['quote_id']==quote_id and prior['actor']==actor and prior['action']==action
                    and prior['source_id']==source_id and prior['digest']==digest and prior['basis']==basis
                    and prior['revision']==int(revision)+1==current):
                return redirect(target,303)
            abort(409)
        if current!=int(revision):
            abort(409)
        active=latest is not None and latest['action']=='link'
        if action=='link':
            if active:
                abort(409)
            source=db.execute('SELECT * FROM customer_requests WHERE id=?',(source_id,)).fetchone()
            try:
                fresh=source_digest(quote,source)
            except ValueError:
                abort(409)
            if not hmac.compare_digest(fresh,digest):
                abort(409)
        elif not active:
            abort(409)
        db.execute("""INSERT INTO hq_residential_source_events
            (quote_id,revision,operation,actor,action,source_id,digest,basis)
            VALUES(?,?,?,?,?,?,?,?)""",(quote_id,current+1,operation,actor,action,source_id,digest,basis))
    return redirect(target,303)


def rules():
    provider=current_app.extensions['hq_sheets_connection']()
    if not provider or provider[1]<=time.time():raise ValueError('Connect existing read-only Sheets access to verify pricing and mobile rules')
    r=requests.get('https://sheets.googleapis.com/v4/spreadsheets/'+SPREADSHEET_ID+'/values/Settings!A4:B16',
        params={'valueRenderOption':'UNFORMATTED_VALUE'},headers={'Authorization':'Bearer '+provider[0]},timeout=8)
    r.raise_for_status();data={}
    for row in r.json().get('values',[]):
        if len(row)>=2:
            if row[0] in data:raise ValueError('Duplicate Settings labels; pricing requires review')
            data[row[0]]=row[1]
    keys=['Retail Labour Rate','Trader Labour Rate','Mobile Free One-Way Miles','Dynamic Mileage Rate']
    values={}
    for key in keys:
        v=data.get(key)
        if type(v) not in (int,float) or not Decimal(str(v)).is_finite() or not 0<=Decimal(str(v))<=10000:
            raise ValueError('Missing or invalid verified pricing rule')
        values[key]=str(v)
    return values

def number(form,key):
    raw=form.get(key,'')
    if not isinstance(raw,str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,2})?',raw):raise ValueError('Enter '+key.replace('_',' ')+' with up to two decimal places')
    return Decimal(raw)

def calculate(form, pricing):
    tier=form.get('tier')
    if tier not in ('retail','trade'):raise ValueError('Select Retail or Trade')
    hours=number(form,'hours');metres=number(form,'metres');film_rate=number(form,'film_rate')
    if hours>200 or metres>10000 or film_rate>10000:raise ValueError('Quote inputs exceed supported limits')
    mobile=form.get('mobile','no')
    if mobile not in ('yes','no'):raise ValueError('Choose mobile or non-mobile')
    rate=Decimal(pricing['Retail Labour Rate' if tier=='retail' else 'Trader Labour Rate'])
    travel=Decimal(0)
    if mobile=='yes':
        miles=number(form,'one_way_miles')
        travel=Decimal(travel_charge(str(miles),pricing['Mobile Free One-Way Miles'],pricing['Dynamic Mileage Rate'])['travel_surcharge'])
    money=lambda v: str(v.quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    labour=Decimal(money(hours*rate));film=Decimal(money(metres*film_rate))
    return {'labour_rate':str(rate),'labour':money(labour),'film':money(film),'travel':money(travel),
            'total':money(labour+film+travel),'rules':pricing,'source':'Existing workbook Settings, read-only',
            'formula':'labour hours × hourly rate + film metres × film price per linear metre + mobile excess round-trip mileage'}

def stamp(data,result):
    return hmac.new(current_app.secret_key.encode(),json.dumps([data,result,session.get('google_sub')],sort_keys=True).encode(),hashlib.sha256).hexdigest()

@residential.after_request
def privacy(response):
    response.headers['Cache-Control']='private, no-store';response.headers['X-Robots-Tag']='noindex, nofollow';response.headers['Referrer-Policy']='no-referrer';return response

def residential_entry(values=None, operation=None):
    with connect() as db:
        tables(db)
        customers = db.execute("SELECT id,name FROM hq_customers ORDER BY name,id").fetchall()
    return render_template("hq_residential.html", customers=customers, values=values or {}, history=[],
                           csrf=session["csrf"], operation=operation or uuid.uuid4().hex)


@residential.route("/hq/residential-tinting/jobs/<job_id>", methods=["GET","POST"])
@required
def property_card(job_id):
    from hq_property_jobs import edit_property_job, property_edit_history
    if not re.fullmatch("[a-f0-9]{32}", job_id):
        abort(404)
    if request.method == "POST":
        if not request.content_length or request.content_length > 12000:
            abort(413)
        csrf, actor = session.get("csrf"), session.get("google_sub")
        if not csrf or not actor or not hmac.compare_digest(request.form.get("csrf",""), csrf):
            abort(403)
        keys = {"csrf","operation","revision","confirm","reason","address","notes","film_description"}
        if set(request.form) != keys or any(len(request.form.getlist(k)) != 1 for k in keys):
            abort(400)
        op, revision = request.form["operation"], request.form["revision"]
        reason = request.form["reason"].strip()
        fields = {k:request.form[k].strip() for k in ("address","notes","film_description")}
        if (not re.fullmatch("[a-f0-9]{32}",op) or not re.fullmatch("[0-9]{1,18}",revision)
                or request.form["confirm"] != "yes" or not 5 <= len(reason) <= 200
                or not 1 <= len(fields["address"]) <= 240 or len(fields["notes"]) > 1500
                or len(fields["film_description"]) > 160):
            abort(400)
        try:
            edit_property_job(job_id,int(revision),op,_actor_fingerprint(actor),reason,fields)
        except LookupError:
            abort(404)
        except ValueError:
            return "Draft changed or edit already used. Reload the job card before editing.",409
        except RuntimeError:
            abort(503)
        return redirect("/hq/residential-tinting/jobs/"+job_id,303)
    rows = property_jobs(job_id=job_id)
    if not rows:
        abort(404)
    history = property_edit_history(job_id)
    return render_template("hq_property_card.html", card=rows[0], details=json.loads(rows[0]["details"]),
                           history=history, revision=history[0]["revision"] if history else 0,
                           csrf=session["csrf"], operation=uuid.uuid4().hex)


@residential.route('/hq/residential-tinting',methods=['GET','POST'])
@required
def workspace():
    error=result=None;status=200;values={};operation=uuid.uuid4().hex;signature=''
    with connect() as db:
        tables(db)
        source_tables(db)
    if request.method=='POST':
        if request.content_length is None or request.content_length>16000:abort(413)
        if not hmac.compare_digest(request.form.get('csrf',''),session.get('csrf','not-set')):abort(403)
        values={k:request.form.get(k,'') for k in ('customer_id','address','tier','hours','metres','film_rate','mobile','one_way_miles','film_description')}
        if values["customer_id"] == "new":
            values.update({k: request.form.get(k, "").strip() for k in ("customer_name", "email", "phone")})
        for key in ("notes", "preferred_date", "preferred_time"):
            if request.form.get(key):
                values[key] = request.form[key]
        operation=request.form.get('operation','')
        try:
            if not re.fullmatch('[a-f0-9]{32}',operation):raise ValueError('Invalid quote operation')
            if not values['address'].strip() or len(values['address'])>240 or len(values['film_description'])>160:raise ValueError('Enter property address and a short film description')
            if len(values.get("notes", "")) > 1500:
                raise ValueError("Keep job notes within 1500 characters.")
            if request.form.get("action") == "save_job":
                save_property_job(values, operation, stamp(values, "property-job"))
                return redirect("/hq/residential-tinting/jobs/" + operation, 303)
            with connect() as db:
                resolve_customer(db, values, operation)
                prior=db.execute('SELECT * FROM hq_residential_quotes WHERE operation=?',(operation,)).fetchone()
            action=request.form.get('action')
            if action not in ('preview','save'):abort(400)
            if action=='save' and prior:
                if prior['actor']!=session.get('google_sub') or prior['details']!=json.dumps(values,sort_keys=True) or not hmac.compare_digest(prior['stamp'],request.form.get('stamp','')):abort(409)
                return redirect('/hq/residential-tinting?quote='+prior['id'],303)
            result=calculate(values,rules());signature=stamp(values,result)
            if action=='save':
                if request.form.get('confirm')!='yes' or not hmac.compare_digest(signature,request.form.get('stamp','')):raise ValueError('Inputs or live rules changed; preview again and confirm the exact estimate')
                if not storage_ready():raise ValueError('Persistent HQ storage required')
                identifier=uuid.uuid4().hex
                with connect() as db:
                    db.execute('PRAGMA foreign_keys=ON')
                    db.execute('BEGIN IMMEDIATE')
                    prior=db.execute('SELECT id,stamp,actor FROM hq_residential_quotes WHERE operation=?',(operation,)).fetchone()
                    if prior:
                        if prior['stamp']!=signature or prior['actor']!=session.get('google_sub'):raise ValueError('Save operation already used for different details')
                        identifier=prior['id']
                    else:
                        customer = resolve_customer(db, values, operation, save=True)
                        db.execute('INSERT INTO hq_residential_quotes(id,customer_id,operation,stamp,actor,details,result) VALUES(?,?,?,?,?,?,?)',
                            (identifier,customer,operation,signature,session.get('google_sub'),json.dumps(values,sort_keys=True),json.dumps(result,sort_keys=True)))
                return redirect('/hq/residential-tinting?quote='+identifier,303)
        except ValueError as exc:error=str(exc);status=409
        except (requests.RequestException,KeyError,RuntimeError):error='Pricing rules unavailable. No price or successful save is claimed.';status=503
    with connect() as db:
        customers=[dict(r) for r in db.execute('SELECT id,name FROM hq_customers ORDER BY name,id')]
        history=[dict(r) for r in db.execute('SELECT q.id,c.name,q.created_at FROM hq_residential_quotes q JOIN hq_customers c ON c.id=q.customer_id ORDER BY q.created_at DESC LIMIT 100')]
        saved=db.execute('SELECT q.*,c.name FROM hq_residential_quotes q JOIN hq_customers c ON c.id=q.customer_id WHERE q.id=?',(request.args.get('quote',''),)).fetchone()
        sources=source_review(db,saved['id']) if saved else None
    if saved:
        values=json.loads(saved['details']);result=json.loads(saved['result'])
        if request.args.get('format')=='pdf':
            from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer
            from reportlab.lib.styles import getSampleStyleSheet
            from xml.sax.saxutils import escape
            lines=['Tommy Tints — Residential Window Tinting','Estimate reference: '+saved['id'],saved['name'],values['address'],
                'Labour: '+values['hours']+' hours × £'+result['labour_rate']+' = £'+result['labour'],
                'Film: '+values['metres']+' linear metres × £'+values['film_rate']+' = £'+result['film'],
                'Mobile travel: £'+result['travel'],'Proposed total: £'+result['total'],
                'Owner-prepared estimate. Not evidence of customer acceptance, booking or payment. Film width, suitability and measurements require confirmation.']
            out=BytesIO();style=getSampleStyleSheet()['Normal'];SimpleDocTemplate(out).build([item for line in lines for item in (Paragraph(escape(line),style),Spacer(1,12))]);out.seek(0)
            return send_file(out,mimetype='application/pdf',download_name='Tommy-Tints-residential-estimate.pdf',as_attachment=True)
    return render_template('hq_residential.html',customers=customers,history=history,values=values,result=result,error=error,saved=saved,csrf=session['csrf'],operation=operation,stamp=signature,sources=sources),status


# Register the scoped estimate publication routes on the existing private/no-store blueprint.
from hq_residential_publications import register as register_publications
register_publications(residential)
