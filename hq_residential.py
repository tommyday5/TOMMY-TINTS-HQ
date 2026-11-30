"""Owner-reviewed residential tint estimates, property based, no fake vehicle."""
import json, uuid, hmac, hashlib, time, re
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import requests
from flask import Blueprint, request, session, current_app, abort, render_template, redirect, send_file
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_core_records import _schema
from hq_sheets_live import SPREADSHEET_ID
from maintenance_economics import travel_charge

residential=Blueprint('residential',__name__)

def tables(db):
    _schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS hq_residential_quotes(
        id TEXT PRIMARY KEY,customer_id TEXT NOT NULL REFERENCES hq_customers(id),
        operation TEXT NOT NULL UNIQUE,stamp TEXT NOT NULL,actor TEXT NOT NULL,
        details TEXT NOT NULL,result TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')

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
    response.headers['Cache-Control']='private, no-store';response.headers['X-Robots-Tag']='noindex, nofollow';return response

@residential.route('/hq/residential-tinting',methods=['GET','POST'])
@required
def workspace():
    error=result=None;status=200;values={};operation=uuid.uuid4().hex;signature=''
    with connect() as db:tables(db)
    if request.method=='POST':
        if request.content_length is None or request.content_length>4096:abort(413)
        if not hmac.compare_digest(request.form.get('csrf',''),session.get('csrf','not-set')):abort(403)
        values={k:request.form.get(k,'') for k in ('customer_id','address','tier','hours','metres','film_rate','mobile','one_way_miles','film_description')}
        operation=request.form.get('operation','')
        try:
            if not re.fullmatch('[a-f0-9]{32}',operation):raise ValueError('Invalid quote operation')
            if not values['address'].strip() or len(values['address'])>240 or len(values['film_description'])>160:raise ValueError('Enter property address and a short film description')
            with connect() as db:
                if not db.execute('SELECT 1 FROM hq_customers WHERE id=?',(values['customer_id'],)).fetchone():raise ValueError('Select an existing HQ customer')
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
                        db.execute('INSERT INTO hq_residential_quotes(id,customer_id,operation,stamp,actor,details,result) VALUES(?,?,?,?,?,?,?)',
                            (identifier,values['customer_id'],operation,signature,session.get('google_sub'),json.dumps(values,sort_keys=True),json.dumps(result,sort_keys=True)))
                return redirect('/hq/residential-tinting?quote='+identifier,303)
        except ValueError as exc:error=str(exc);status=409
        except (requests.RequestException,KeyError,RuntimeError):error='Pricing rules unavailable. No price or successful save is claimed.';status=503
    with connect() as db:
        customers=[dict(r) for r in db.execute('SELECT id,name FROM hq_customers ORDER BY name LIMIT 500')]
        history=[dict(r) for r in db.execute('SELECT q.id,c.name,q.created_at FROM hq_residential_quotes q JOIN hq_customers c ON c.id=q.customer_id ORDER BY q.created_at DESC LIMIT 100')]
        saved=db.execute('SELECT q.*,c.name FROM hq_residential_quotes q JOIN hq_customers c ON c.id=q.customer_id WHERE q.id=?',(request.args.get('quote',''),)).fetchone()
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
    return render_template('hq_residential.html',customers=customers,history=history,values=values,result=result,error=error,saved=saved,csrf=session['csrf'],operation=operation,stamp=signature),status
