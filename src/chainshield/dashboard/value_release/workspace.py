"""Bounded business case state, public inputs and portable history."""
from copy import deepcopy
from datetime import datetime,timezone
from uuid import uuid4
import csv,io,json,math,re,hashlib
from chainshield.services.types import ServiceFault
from chainshield.dashboard.release.continuity import scan,canonical,_unique
MODES={'Standard Class':4.,'First Class':1.,'Second Class':2.,'Same Day':0.}
FORMAT='chainshield.reviewer.investigation.v1'
DEFAULT_OBJECTIVE=("Assess the selected shipments and both datasets' selected incident messages, retrieve applicable logistics guidance, and check the existing declared response constraints. Complete a cited draft for operator review using available tool evidence. Carrier confirmation, current route/status and independently verified incident exposure may be unavailable: keep these unknown, keep message associations hypothetical, and list the missing evidence as next steps rather than stopping for it. Explain constraint failures and feasible alternatives returned by the scenario tool, including whether no action is available, without changing the declared budget or assumptions. Ask for clarification only if the selected inputs or instructions are ambiguous enough to prevent a safe assessment.")
def fresh(parent=None):
 return {'id':uuid4().hex,'revision':1 if parent is None else parent['case']['revision']+1,'parent_sha256':None if parent is None else parent['sha256'],'created_at':datetime.now(timezone.utc).isoformat(),'orders':[],'incidents':[],'associations':{},'shipment_results':{},'incident_results':{},'scenario':None,'scenario_result':None,'missions':[],'notes':[],'stage':'Investigating','objective':''}
def bounded(case):
 scan(case)
 if len(canonical(case))>6_000_000:raise ServiceFault('CASE_CAPACITY','Download the investigation and start a fresh revision; session case limit reached')
 if len(case.get('missions',[]))>8:raise ServiceFault('CASE_CAPACITY','Keep at most eight missions per revision; download and continue a new revision')
 return case
def shipment_input(item):return {'order_id':item['id'],'shipping_mode':item['shipping_mode'],'scheduled_shipping_days':item['scheduled_shipping_days']}
def public_order(row):
 allowed={'order_id','shipping_mode','scheduled_shipping_days','country','region','date','order_total','total_quantity','item_count'}
 if set(row)-allowed:raise ServiceFault('INPUT_COLUMNS','Supported columns: '+', '.join(sorted(allowed)))
 if not all(key in row for key in ('order_id','shipping_mode','scheduled_shipping_days')):raise ServiceFault('INPUT_COLUMNS','Provide order_id, shipping_mode and scheduled_shipping_days')
 identifier=str(row['order_id']).strip();mode=str(row['shipping_mode']).strip()
 if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',identifier) or mode not in MODES:raise ServiceFault('INPUT_ORDER','Use a simple order ID and a supported shipping mode')
 try:days=float(row['scheduled_shipping_days'])
 except (TypeError,ValueError):raise ServiceFault('INPUT_ORDER','Scheduled days must be numeric') from None
 if not math.isfinite(days) or not 0<=days<=365:raise ServiceFault('INPUT_ORDER','Scheduled days must be finite and between zero and 365')
 value={'id':'USER-'+identifier,'dataset':'dataco','partition':'user_supplied','shipping_mode':mode,'scheduled_shipping_days':days,'reference_labels':{},'exposure':'unknown','input_origin':'user_supplied'}
 for key in ('country','region','date'):
  text=str(row.get(key,''))
  if len(text)>100:raise ServiceFault('INPUT_ORDER','Context fields must be at most one hundred characters')
  value[key]=text
 for key in ('order_total','total_quantity','item_count'):
  if row.get(key) not in ('',None):
   try:number=float(row[key])
   except (TypeError,ValueError):raise ServiceFault('INPUT_ORDER','Business quantities must be numeric') from None
   if not math.isfinite(number) or number<0:raise ServiceFault('INPUT_ORDER','Business quantities must be finite and nonnegative')
   value[key]=number
 scan(value);return value
def parse_orders(raw):
 if not isinstance(raw,bytes) or len(raw)>1_000_000:raise ServiceFault('INPUT_SIZE','Upload a CSV of at most one MB')
 try:
  rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
 except Exception:raise ServiceFault('INPUT_CSV','Upload a UTF-8 CSV with headers') from None
 if not 1<=len(rows)<=200:raise ServiceFault('INPUT_ROWS','Upload between one and two hundred rows')
 values=[public_order(x) for x in rows]
 if len({x['id'] for x in values})!=len(values):raise ServiceFault('INPUT_DUPLICATE','Order identifiers must be unique')
 return values
class SessionCatalog:
 def __init__(self,catalog,orders=None,incidents=None):self.catalog=catalog;self.orders=orders or {};self.incidents=incidents or {}
 def get(self,dataset,identifier):
  local=self.orders if dataset=='dataco' else self.incidents
  if identifier in local:
   item=deepcopy(local[identifier])
   if item['dataset']!=dataset:raise ServiceFault('INPUT_SOURCE','Selected record belongs to another dataset')
   return item
  return self.catalog.get(dataset,identifier)
 def search(self,*args,**kwargs):return self.catalog.search(*args,**kwargs)

def archive(case,catalog_sha,inputs=None):
 payload={'format':FORMAT,'catalog_sha256':catalog_sha,'case':deepcopy(bounded(case)),'trust':'User-supplied historical record; checksum is not authentication','inputs':validate_inputs(inputs or {'orders':{},'incidents':{}})}
 payload['sha256']=hashlib.sha256(canonical(payload)).hexdigest();scan(payload);return payload

def load_archive(raw,catalog_sha):
 if not isinstance(raw,bytes) or len(raw)>8_000_000:raise ServiceFault('IMPORT_SIZE','Upload at most eight MB')
 try:value=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError()))
 except Exception:raise ServiceFault('IMPORT_INVALID','Malformed history JSON') from None
 scan(value)
 if not isinstance(value,dict) or set(value)!={'format','catalog_sha256','case','trust','sha256','inputs'} or value['format']!=FORMAT:raise ServiceFault('IMPORT_INVALID','Unsupported history package')
 original=value['sha256'];unsigned={k:v for k,v in value.items() if k!='sha256'}
 if original!=hashlib.sha256(canonical(unsigned)).hexdigest():raise ServiceFault('IMPORT_INTEGRITY','History checksum does not match')
 if value['catalog_sha256']!=catalog_sha:raise ServiceFault('IMPORT_SOURCE','History refers to a different catalog build')
 case=value['case'];template=fresh()
 if not isinstance(case,dict) or set(case)!=set(template) or type(case['revision']) is not int or not 1<=case['revision']<=10000:raise ServiceFault('IMPORT_INVALID','Invalid case structure')
 if not isinstance(case['orders'],list) or len(case['orders'])>20 or any(not isinstance(x,str) for x in case['orders']):raise ServiceFault('IMPORT_INVALID','Invalid order selections')
 if not isinstance(case['incidents'],list) or len(case['incidents'])>4:raise ServiceFault('IMPORT_INVALID','Invalid incident selections')
 for item in case['incidents']:
  if not isinstance(item,dict) or set(item)!={'id','dataset','type_eligible'} or not isinstance(item['id'],str) or item['dataset'] not in {'india_nepal','crisismmd'} or type(item['type_eligible']) is not bool:raise ServiceFault('IMPORT_INVALID','Invalid incident source')
 validate_inputs(value['inputs'])
 if not isinstance(case['objective'],str) or len(case['objective'])>2000 or case['stage'] not in {'Investigating','Awaiting information','Reviewed'}:raise ServiceFault('IMPORT_INVALID','Invalid objective or review stage')
 if not isinstance(case['notes'],list) or len(case['notes'])>10 or any(not isinstance(x,str) or len(x)>2000 for x in case['notes']):raise ServiceFault('IMPORT_INVALID','Invalid review notes')
 if not isinstance(case['missions'],list) or len(case['missions'])>8 or any(not isinstance(x,dict) for x in case['missions']):raise ServiceFault('IMPORT_INVALID','Invalid mission history')
 for field in ('shipment_results','incident_results','associations'):
  if not isinstance(case[field],dict):raise ServiceFault('IMPORT_INVALID','Invalid saved findings')
 for field in ('scenario','scenario_result'):
  if case[field] is not None and not isinstance(case[field],dict):raise ServiceFault('IMPORT_INVALID','Invalid historical scenario')
 if not isinstance(case['id'],str) or not re.fullmatch('[0-9a-f]{32}',case['id']):raise ServiceFault('IMPORT_INVALID','Invalid case identifier')
 bounded(case);return value

def continue_case(package,catalog):
 case=fresh(package)
 # Sources are resolved again; imported predictions, reviews and scenarios are never restored.
 for identifier in package['case']['orders']:catalog.get('dataco',identifier)
 for item in package['case']['incidents']:catalog.get(item['dataset'],item['id'])
 case['orders']=deepcopy(package['case']['orders']);case['incidents']=deepcopy(package['case']['incidents']);case['objective']=str(package['case']['objective'])[:2000]
 case['associations']={identifier:[] for identifier in case['orders']};return case

def shipment_brief(response):
 value=(response or {}).get('result') or {};risk=value.get('details',{}).get('late_risk_probability')
 if risk is None:return {'headline':'Shipment assessment unavailable','meaning':'No accepted probability was returned.','next':'Check the input and retained service error.'}
 state='Human review required' if value.get('status')!='predicted' else 'Model result available'
 return {'headline':f'{risk:.1%} estimated historical late-delivery risk','meaning':state+'. The estimate uses shipping mode and scheduled shipping days; other order attributes provide business context.','next':'Confirm promised dates and carrier status. Investigate incident exposure separately before choosing a response.'}

def validate_inputs(value):
 if not isinstance(value,dict) or set(value)!={'orders','incidents'}:raise ServiceFault('IMPORT_INPUTS','Invalid user-input snapshots')
 if any(not isinstance(value[key],dict) for key in value) or len(value['orders'])>200 or len(value['incidents'])>20:raise ServiceFault('IMPORT_INPUTS','User-input limits exceeded')
 clean={'orders':{},'incidents':{}}
 for key,row in value['orders'].items():
  if not isinstance(row,dict) or not isinstance(key,str) or not key.startswith('USER-'):raise ServiceFault('IMPORT_INPUTS','Invalid user order')
  expected=public_order({'order_id':key[5:],**{k:row[k] for k in ('shipping_mode','scheduled_shipping_days','country','region','date','order_total','total_quantity','item_count') if k in row}})
  if canonical(row)!=canonical(expected):raise ServiceFault('IMPORT_INPUTS','User order contains unsupported fields or changed identity')
  clean['orders'][key]=expected
 for key,row in value['incidents'].items():
  expected_keys={'id','dataset','text','partition','event','reference_labels','exposure'}
  if not isinstance(row,dict) or set(row)!=expected_keys or row.get('id')!=key or not isinstance(key,str) or not re.fullmatch('USER-MSG-[0-9a-f]{20}',key) or row.get('dataset') not in {'india_nepal','crisismmd'} or row.get('partition')!='user_supplied' or row.get('event')!='operator_supplied' or row.get('reference_labels')!={} or row.get('exposure')!='unknown':raise ServiceFault('IMPORT_INPUTS','Invalid user message identity or scope')
  text=row['text']
  if not isinstance(text,str) or not text.strip() or len(text)>20000 or key!='USER-MSG-'+hashlib.sha256((row['dataset']+text).encode()).hexdigest()[:20]:raise ServiceFault('IMPORT_INPUTS','Invalid user message content')
  clean['incidents'][key]=deepcopy(row)
 scan(clean);return clean
