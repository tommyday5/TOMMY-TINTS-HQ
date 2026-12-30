"""Read-only job-specific negotiation scenario; never changes prices or timer sessions."""
from decimal import Decimal, ROUND_CEILING, InvalidOperation
import json
import secrets
from flask import abort, current_app, render_template, request, session
from customer_request_store import connect
from hq_auth import required
from hq_cash_hourly_floor import load_cash_hours
from hq_native_work import native_work
from hq_native_price_guidance import native_price_guidance
from hq_work_cost_overview import cost_overview_snapshot

FIELDS={'hours':'Expected TOTAL working hours (including work already done)', 'materials':'Expected TOTAL material cost (£)', 'other':'Other direct job costs (£)', 'monthly':'Monthly core commitments (£)', 'growth':'Additional monthly growth / buffer (£)', 'debt':'Additional monthly debt repayments (£)', 'drawings':'Additional owner pay requirement (£)', 'capacity':'Realistic monthly BILLABLE hours', 'rate':'Minimum customer labour return (£/hour)', 'offer':'Proposed customer price (£)'}

def amount(raw):
    if not isinstance(raw,str) or not raw.strip():raise ValueError('Complete every scenario field. Missing amounts are not zero.')
    try:d=Decimal(raw)
    except InvalidOperation:raise ValueError('Use valid decimal numbers.')
    if not d.is_finite() or d<0 or d>10000000:raise ValueError('Use finite, non-negative amounts.')
    return d

def calculate(values):
    d={key:amount(values.get(key,'')) for key in FIELDS}
    if d['hours']<=0 or d['capacity']<=0:raise ValueError('Working hours and billable capacity must be greater than zero.')
    monthly=sum(d[k] for k in ('monthly','growth','debt','drawings'))
    recovery=monthly/d['capacity']
    hourly=max(d['rate'],recovery)
    up=lambda x:x.quantize(Decimal('.01'),rounding=ROUND_CEILING)
    floor=up(hourly*d['hours']+d['materials']+d['other'])
    coverage=up(recovery*d['hours']+d['materials']+d['other'])
    effective=(d['offer']-d['materials']-d['other'])/d['hours']
    return dict(floor=floor,coverage=coverage,recovery=up(recovery),hourly=up(hourly),room=max(Decimal(0),d['offer']-floor),shortfall=max(Decimal(0),floor-d['offer']),effective=effective.quantize(Decimal('.01')),meets=d['offer']>=floor,monthly=monthly)


def calculate_for_work(values, cost):
    """Compare a private planning scenario with known native cost lower bounds."""
    result = calculate(values)
    if amount(values['hours']) * 60 < cost['labour_minutes']:
        raise ValueError('Total hours cannot be below already saved working time.')
    for field, key, label in (
        ('materials', 'material_known_pence', 'materials'),
        ('other', 'expense_known_pence', 'other direct expenses'),
    ):
        known = cost.get(key)
        if known is not None and amount(values[field]) * 100 < known:
            raise ValueError(f'Expected total {label} cannot be below the recorded known cost of £{Decimal(known) / 100:.2f}. Review the cost ledger.')
    # Planned materials/expenses cannot compensate for an underfunded labour allowance.
    labour_known = cost.get('labour_known_pence')
    if labour_known is not None:
        required = (Decimal(labour_known) / 100 + amount(values['materials'])
                    + amount(values['other'])).quantize(Decimal('.01'), rounding=ROUND_CEILING)
        if result['floor'] < required:
            raise ValueError('The planning floor must cover recorded labour plus all expected direct costs. Review labour recovery.')
    known = cost.get('partial_known_three_ledger_pence')
    if known is not None and result['floor'] * 100 < known:
        raise ValueError('The entered planning floor is below the known recorded job costs. Review labour recovery and direct costs.')
    return result


def protected_floor(cost, form):
    """One-job, owner-reviewed break-even, independent of customer price and planning inputs."""
    if cost.get('status') not in ('approved', 'in_progress', 'completed') or cost.get('is_archived'):
        raise ValueError('Choose an approved, in-progress or completed job.')
    if form.get('actual_complete') != 'yes':
        raise ValueError('Review all labour, materials and expenses before setting a hard floor.')
    known = cost.get('partial_known_three_ledger_pence')
    entered = form.get('reviewed_total', '').strip()
    if entered:
        reviewed = amount(entered)*100
        if reviewed != reviewed.to_integral_value() or (known is not None and reviewed < known):
            raise ValueError('Review the all-in total: use exact pennies and do not go below recorded costs.')
        net = int(reviewed)
    else:
        if (cost.get('actual_time_costs') or {}).get('open_timer_state') in ('running','paused','review'):
            raise ValueError('Save the open timer or enter a reviewed all-in total that includes its time.')
        if (cost.get('historical_cost_baseline') is not None or not cost.get('labour_minutes')
                or any(cost.get(k) for k in ('labour_unknown_count','material_unknown_count','expense_unknown_count'))
                or cost.get('labour_recorded_total_pence') is None or known is None):
            raise ValueError('Recorded costs are incomplete. Finish the job ledger or enter an explicitly reviewed all-in total.')
        net = known
    if net <= 0:
        raise ValueError('Use a positive, reviewed all-in cost before locking the slider.')
    vat = amount(form.get('vat_percent',''))
    if vat > 100 or vat != vat.quantize(Decimal('.01')):
        raise ValueError('Enter the applicable VAT rate, up to 100% and two decimal places.')
    gross = int((Decimal(net)*(1+vat/100)).to_integral_value(rounding=ROUND_CEILING))
    recorded = cost.get('price_pence')
    return dict(net=net, gross=gross, vat=str(vat), entered=entered, known=known,
                maximum=max(gross, recorded or 0), has_recorded=recorded is not None, shortfall=(gross-recorded) if recorded is not None and recorded<gross else 0)



def defaults(cost):
    p=cost.get('workshop_plan_comparison') or {}
    minutes=max(cost['labour_minutes'],p.get('planned_minutes') or 0)
    material=cost['material_recorded_total_pence']
    basis='Recorded materials only; check remaining materials before negotiating.'
    if material is None:
        material=p.get('planned_material_pence');basis='Estimated workshop-plan materials, not actual usage.'
    values={k:'' for k in FIELDS}
    saved_rate = p.get("planned_sale_rate_pence")
    values.update(hours=str(Decimal(minutes)/60) if minutes else '',materials=str(Decimal(material)/100) if material is not None else '',rate=str(Decimal(saved_rate)/100) if saved_rate is not None else '',offer=str(Decimal(cost['price_pence'])/100) if cost['price_pence'] is not None else '')
    source='Monthly figures are not verified from Google Sheets. Enter reviewed, non-overlapping amounts. The previously reported £6,100 is not assumed current.'
    with connect() as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='hq_creditor_capacity_scenarios'").fetchone():
            row=db.execute('SELECT revision,state FROM hq_creditor_capacity_scenarios ORDER BY revision DESC LIMIT 1').fetchone()
            if row:
                saved=json.loads(row['state'])
                # Growth includes stock/materials in the source. Do not count it again against job materials.
                values['monthly']=str(Decimal(saved['opex'])/100)
                source=f"Native affordability baseline revision {row['revision']}, as of {saved.get('as_of','unknown')}; owner-entered, not verified banking. Review overlap before use. Source growth/stock is deliberately not added automatically."
    return values,basis,source


def sheet_assumptions():
    import time
    import requests
    provider=current_app.extensions['hq_sheets_connection']()
    if not provider or provider[1]<=time.time():raise ValueError('Reconnect read-only Sheets to load current assumptions.')
    from hq_sheets_live import SPREADSHEET_ID, read_finance
    r=requests.get('https://sheets.googleapis.com/v4/spreadsheets/'+SPREADSHEET_ID+'/values/Settings!A4:B12',params={'valueRenderOption':'UNFORMATTED_VALUE'},headers={'Authorization':'Bearer '+provider[0]},timeout=8)
    r.raise_for_status()
    data={}
    for row in r.json().get('values',[]):
        if len(row)>1:
            if row[0] in data:raise ValueError('Duplicate spreadsheet settings require review.')
            data[row[0]]=row[1]
    result={}
    for target,key in [('monthly','Monthly Overheads'),('capacity','Monthly Productive Hours')]:
        v=data.get(key)
        if type(v) not in (int,float):raise ValueError('Missing numeric spreadsheet assumption.')
        result[target]=str(amount(str(v)))
    if Decimal(result['capacity'])<=0:raise ValueError('Billable capacity must be positive.')
    return result


@native_work.route('/hq/work/<work_id>/price-room',methods=['GET','POST'])
@required
def job_price_room(work_id):
    try:cost=cost_overview_snapshot(work_id)
    except (ValueError,LookupError):abort(404)
    values,basis,source=defaults(cost);result=None;error=None;protected=None;cash_hours=None;cash_error=None
    if request.method=='POST':
        if request.content_length is None or request.content_length>8192:abort(413)
        if not secrets.compare_digest(request.form.get('csrf',''),session.get('csrf','not-set')):abort(403)
        if request.form.get('action') not in ('protected_floor','cash_hours'):
            values={k:request.form.get(k,'') for k in FIELDS}
        try:
            if request.form.get('revision')!=str(cost['revision']):raise ValueError('This job changed. Reload its current figures before reviewing a discount.')
            if request.form.get('action')=='cash_hours':
                try:
                    planned=request.form.get('planning_paid_hours','').strip()
                    if planned:
                        paid=amount(planned)
                        if paid < 1 or paid > 744 or paid != paid.quantize(Decimal('.01')):
                            raise ValueError('Enter estimated paid hours between 1 and 744, up to two decimal places.')
                    cash_hours=load_cash_hours(current_app)
                    if planned:
                        cash_hours['selected']=(paid,(cash_hours['total']/paid).quantize(Decimal('.01'), rounding=ROUND_CEILING))
                except ValueError as exc: cash_error=str(exc)
                except Exception: cash_error='Current Sheets cash figures could not be loaded. The job price is unchanged.'
            elif request.form.get('action')=='protected_floor':
                protected=protected_floor(cost,request.form)
            elif request.form.get('action')=='refresh':
                values.update(sheet_assumptions())
                source='Fresh read-only Sheets Settings!B7 overheads and Settings!B8 productive hours. Planning assumptions, not verified actual capacity. Review additional commitments for overlap.'
            else:
                if request.form.get('confirm')!='yes':raise ValueError('Confirm the monthly amounts exclude each other and job-specific costs.')
                result=calculate_for_work(values,cost)
        except ValueError as exc:error=str(exc)
        except Exception:error='Sheets assumptions unavailable. Existing job and timer are unchanged; review the scenario inputs manually.'
    guide = native_price_guidance(cost, session.get('google_sub'), result['floor'] if result else None)
    response=current_app.make_response(render_template('hq_job_price_room.html',cost=cost,guide=guide,fields=FIELDS,values=values,result=result,error=error,protected=protected,cash_hours=cash_hours,cash_error=cash_error,basis=basis,source=source,csrf=session['csrf']))
    response.headers['Cache-Control']='private, no-store';response.headers['Referrer-Policy']='no-referrer'
    return response
