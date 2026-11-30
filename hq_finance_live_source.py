"""Read-only existing Sheets feed bridge. Separate snapshots, never cash-ledger imports."""
import json,time,threading,re
from datetime import datetime,timedelta,timezone
from decimal import Decimal, InvalidOperation
from concurrent.futures import ThreadPoolExecutor
import requests
from flask import current_app
from customer_request_store import connect
from hq_monzo_sheet_classifications import read_feed
from hq_sheets_live import read_finance,SPREADSHEET_ID
from hq_spending_labels import attach_spending_labels, read_spending_rules
_LOCK=threading.Lock()

def tables(db):
 db.execute('''CREATE TABLE IF NOT EXISTS finance_live_source_snapshot(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL,refreshed TEXT NOT NULL)''')

JOB_COVERAGE_VERSION = 1

def source_job_day(raw):
 # The original workbook locale is en_GB. Never guess malformed text dates.
 try:
  if type(raw) in (int,float) and 36526 <= raw <= 90000:
   return (datetime(1899,12,30)+timedelta(days=raw)).date().isoformat()
  if isinstance(raw,str):
   if re.fullmatch(r'[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}',raw.strip()):
    return datetime.strptime(raw.strip(),'%d/%m/%Y').date().isoformat()
   if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',raw.strip()):
    return datetime.strptime(raw.strip(),'%Y-%m-%d').date().isoformat()
 except (ValueError,OverflowError):
  pass
 return None

def source_job_price(raw):
 if type(raw) not in (int,float):
  return None
 try:
  price=Decimal(str(raw))*100
  if price.is_finite() and 0<=price<=1000000000 and price==price.to_integral_value():
   return int(price)
 except InvalidOperation:
  pass
 return None

def jobs(token):
 r=requests.get('https://sheets.googleapis.com/v4/spreadsheets/'+SPREADSHEET_ID+'/values/Jobs!A4:R10000',params={'valueRenderOption':'UNFORMATTED_VALUE','dateTimeRenderOption':'SERIAL_NUMBER'},headers={'Authorization':'Bearer '+token},timeout=(3,12));r.raise_for_status();rows=r.json().get('values',[])
 if not rows or rows[0][:6]!=['Job ID','Date','Customer','Customer Type','Vehicle/Reg','Service 1'] or rows[0][16:18]!=['Quoted Price','Status'] or len(rows)>=9997:raise ValueError('Jobs schema or scan limit needs review')
 result=[];seen=set()
 for raw in rows[1:]:
  if not raw or not raw[0]:continue
  row=(raw+['']*18)[:18];ref=row[0]
  if ref in seen:raise ValueError('Duplicate source job reference')
  seen.add(ref)
  if not isinstance(row[17],str):raise ValueError('Invalid source job status')
  if row[17].strip().lower() not in ('paid','completed'):continue
  day=source_job_day(row[1]);price=source_job_price(row[16])
  issues=[]
  if day is None:issues.append('Missing or invalid job date')
  if price is None:issues.append('Missing or invalid quoted price')
  result.append(dict(ref=ref,day=day,tier=row[3] or 'Unknown',service=row[5] or 'Unspecified',pence=price,issue='; '.join(issues) if issues else None))
 return result

def get_source(force=False):
 with connect() as db:
  tables(db);row=db.execute('SELECT * FROM finance_live_source_snapshot WHERE id=1').fetchone()
 cached=json.loads(row['data']) if row else None
 if cached and cached.get('job_coverage_version')==JOB_COVERAGE_VERSION and not force and time.time()-datetime.fromisoformat(row['refreshed']).timestamp()<300:return dict(cached,cached=True,error=None)
 if not _LOCK.acquire(blocking=False):return dict(cached or {},error='Refresh already running.',cached=True)
 try:
  provider=current_app.extensions['hq_sheets_connection']()
  if not provider or provider[1]<=time.time():raise ValueError('Existing Sheets read-only authorisation required.')
  token=provider[0]
  with ThreadPoolExecutor(max_workers=4) as pool:
   a=pool.submit(read_feed,token);b=pool.submit(read_finance,token);c=pool.submit(jobs,token)
   labels=pool.submit(read_spending_rules,token)
   feed=a.result();financial=b.result();jobrows=c.result()
   rules=labels.result()
  # Store only the fields needed by this private dashboard, no OAuth tokens.
  entries=[{k:e.get(k) for k in ('ref','day','kind','name','category','pence','legacy_category')} for e in feed.values()]
  attach_spending_labels(entries,rules)
  stamp=datetime.now(timezone.utc).isoformat()
  data=dict(entries=entries,finance=financial,jobs=jobrows,job_coverage_version=JOB_COVERAGE_VERSION,spending_labels_available=rules is not None,refreshed=stamp,latest=max((e['day'] for e in entries),default=None))
  with connect() as db:
   tables(db);db.execute('INSERT INTO finance_live_source_snapshot VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,refreshed=excluded.refreshed',(json.dumps(data),stamp))
  return dict(data,cached=False,error=None)
 except (ValueError,requests.RequestException,KeyError,RuntimeError) as exc:
  return dict(cached or {},cached=True,error='Unable to refresh existing Sheets source. Check its connection and source schemas; any retained data below is stale.')
 finally:_LOCK.release()

def summarise(source,start,end):
 rows=[e for e in source.get('entries',[]) if start<=e['day']<=end]
 external=[e for e in rows if e['kind'].casefold()!='pot transfer']
 incoming=sum(max(e['pence'],0) for e in external);outgoing=sum(max(-e['pence'],0) for e in external)
 spending={};monthly={};owner=0;owner_count=0
 for e in external:
  m=monthly.setdefault(e['day'][:7],dict(incoming=0,outgoing=0));m['incoming']+=max(e['pence'],0);m['outgoing']+=max(-e['pence'],0)
  if e['pence']<0:
   cat=e.get('legacy_category') or e.get('category') or 'Unclassified';spending[cat]=spending.get(cat,0)-e['pence']
   if ' '.join(e['name'].casefold().split())=='tommy day':owner-=e['pence'];owner_count+=1
 services={};tiers={};undated=0;invalid_period=0;included=0;excluded=[]
 for j in source.get('jobs',[]):
  day=j.get('day')
  if day is None:
   undated+=1;excluded.append(j);continue
  if not start<=day<=end:continue
  if j.get('issue') or j.get('pence') is None:
   invalid_period+=1;excluded.append(j);continue
  included+=1
  services[j['service']]=services.get(j['service'],0)+j['pence'];tiers[j['tier']]=tiers.get(j['tier'],0)+j['pence']
 return dict(count=len(rows),external=len(external),pots=len(rows)-len(external),incoming=incoming,outgoing=outgoing,owner=owner,owner_count=owner_count,spending=sorted(spending.items(),key=lambda x:-x[1]),months=sorted(monthly.items()),services=sorted(services.items(),key=lambda x:-x[1]),tiers=sorted(tiers.items(),key=lambda x:-x[1]),job_coverage_known=source.get('job_coverage_version')==JOB_COVERAGE_VERSION,job_included=included,job_undated=undated,job_invalid_period=invalid_period,job_excluded=excluded[:25])
