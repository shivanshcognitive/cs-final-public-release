"""Portable, bounded JSON archives. Integrity is not identity or factual authentication."""
from pathlib import Path
from copy import deepcopy
from datetime import datetime,timezone
from uuid import uuid4
import json,hashlib,math,re
from chainshield.services.types import ServiceFault
from ..v4.catalog import load_catalog,create_board,MODES
MAX_BYTES=8_000_000
FORMAT='chainshield.investigation.v1'
CASE_FIELDS={'stage','linked_signals','association','context_revision','history','notes','planning','planning_revision','comparison','pinned_evidence','last_mission','last_question'}
SNAPSHOTS={'shipment','signals','missions','case','general_guidance','live_guidance'}
FORBIDDEN={'password','password_hash','api_key','authorization','access_token','refresh_token','cookie','secrets','credentials','provider_key','roles','role','_release_identity','_release_provider','_release_key_entry'}

def fault(message,code='IMPORT_INVALID'):raise ServiceFault(code,message)
def canonical(value):
 try:return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')
 except (ValueError,TypeError,RecursionError,UnicodeError):fault('Expected bounded finite UTF-8 JSON')
def sha(value):return hashlib.sha256(canonical(value)).hexdigest()
def timestamp():return datetime.now(timezone.utc).isoformat(timespec='seconds')

def scan(value):
 stack=[(value,0)];count=0
 while stack:
  item,depth=stack.pop();count+=1
  if depth>40 or count>100000:fault('Archive nesting or element limit exceeded')
  if isinstance(item,dict):
   for key,child in item.items():
    if not isinstance(key,str) or key.lower() in FORBIDDEN or key.startswith('_release_'):fault('Archive must not contain credentials, roles or session objects','IMPORT_SECRET')
    stack.append((child,depth+1))
  elif isinstance(item,list):stack.extend((child,depth+1) for child in item)
  elif isinstance(item,str):
   if len(item)>200000 or any(ord(c)<32 and c not in '\t\r\n' for c in item):fault('Archive string is too long or contains unsupported control characters')
   if re.search(r'(?:sk-or-v1-[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{24,})',item):fault('Remove credential-like text before export or import','IMPORT_SECRET')
  elif item is None or type(item) in {bool,int}:pass
  elif type(item) is float and math.isfinite(item):pass
  else:fault('Archive contains an unsupported JSON value')

def _unique(pairs):
 value={}
 for key,item in pairs:
  if key in value:fault('Duplicate JSON fields are not accepted')
  value[key]=item
 return value

def _validate(package,root):
 scan(package)
 if not isinstance(package,dict) or set(package)!={'format','payload','integrity'} or package['format']!=FORMAT:fault('Unsupported investigation package')
 payload=package['payload'];integrity=package['integrity']
 if not isinstance(payload,dict) or set(payload)!={'package_id','created_at','revision','source','snapshots','runtime_evidence','limitations'}:fault('Unexpected package payload fields')
 if not isinstance(integrity,dict) or set(integrity)!={'payload_sha256'} or integrity['payload_sha256']!=sha(payload):fault('Package checksum does not match','IMPORT_INTEGRITY')
 if not isinstance(payload['package_id'],str) or not re.fullmatch('[0-9a-f]{32}',payload['package_id']):fault('Invalid package identifier')
 try:
  created=datetime.fromisoformat(payload['created_at'])
  if created.tzinfo is None:raise ValueError()
 except Exception:fault('Invalid package creation time')
 revision=payload['revision']
 if not isinstance(revision,dict) or set(revision)!={'lineage_id','number','parent_payload_sha256'} or not isinstance(revision['lineage_id'],str) or not re.fullmatch('[0-9a-f]{32}',revision['lineage_id']) or type(revision['number']) is not int or not 1<=revision['number']<=10000:fault('Invalid revision record')
 parent=revision['parent_payload_sha256']
 if (revision['number']==1 and parent is not None) or (revision['number']>1 and (not isinstance(parent,str) or not re.fullmatch('[0-9a-f]{64}',parent))):fault('Invalid revision parent')
 source=payload['source']
 if not isinstance(source,dict) or set(source)!={'mode','manifest_sha256','order_id','order_record','signal_records'} or source.get('mode') not in MODES:fault('Invalid source binding')
 manifest,expected=load_catalog(root,source['mode'])
 if source['manifest_sha256']!=expected:fault('Package requires a different pinned source bundle','IMPORT_SOURCE')
 known={x['order_id']:x for x in manifest['shipments']};signals={x['signal_id']:x for x in manifest['signals']}
 if not isinstance(source['order_id'],str) or source['order_id'] not in known or canonical(source['order_record'])!=canonical(known[source['order_id']]):fault('Order source differs from the pinned record','IMPORT_SOURCE')
 if not isinstance(source['signal_records'],dict) or len(source['signal_records'])>12 or any(key not in signals or canonical(value)!=canonical(signals[key]) for key,value in source['signal_records'].items()):fault('Signal source differs from pinned records','IMPORT_SOURCE')
 snapshots=payload['snapshots']
 if not isinstance(snapshots,dict) or set(snapshots)!=SNAPSHOTS:fault('Unexpected snapshot fields')
 for field in ['shipment','general_guidance','live_guidance']:
  if snapshots[field] is not None and not isinstance(snapshots[field],dict):fault('Invalid saved service response')
 if not isinstance(snapshots['signals'],dict) or set(snapshots['signals'])-set(source['signal_records']) or any(not isinstance(value,dict) for value in snapshots['signals'].values()):fault('Invalid signal snapshots')
 if not isinstance(snapshots['missions'],list) or len(snapshots['missions'])>3 or any(not isinstance(value,dict) for value in snapshots['missions']):fault('At most three historical mission snapshots are supported')
 case=snapshots['case']
 if not isinstance(case,dict) or set(case)-CASE_FIELDS or case.get('stage') not in {'New','Investigating','Awaiting information','Reviewed'}:fault('Invalid saved case')
 links=case.get('linked_signals',[])
 if not isinstance(links,list) or len(links)>2 or any(not isinstance(x,str) or x not in source['signal_records'] for x in links) or len(set(links))!=len(links) or len({signals[x]['dataset'] for x in links})!=len(links):fault('Invalid historical signal links')
 if case.get('association') not in {'unknown','user_supplied','hypothetical'}:fault('Saved association cannot assert verified exposure')
 if not isinstance(case.get('notes',[]),list) or len(case.get('notes',[]))>10 or not isinstance(case.get('history',[]),list) or len(case.get('history',[]))>3:fault('Saved review/history limits exceeded')
 if 'last_question' in case and (not isinstance(case['last_question'],str) or len(case['last_question'])>2000):fault('Invalid prior question')
 if not isinstance(payload['runtime_evidence'],dict) or not isinstance(payload['limitations'],list) or any(not isinstance(x,str) for x in payload['limitations']):fault('Invalid evidence/limitation records')
 return package

def validate_package(package,root):
 try:
  if len(canonical(package))>MAX_BYTES:fault('Package exceeds the 8 MB limit','IMPORT_SIZE')
  return _validate(package,root)
 except ServiceFault:raise
 except Exception:fault('Investigation package could not be validated safely')

def load_package(raw,root):
 if not isinstance(raw,bytes) or not raw or len(raw)>MAX_BYTES:fault('Upload a JSON package of at most 8 MB','IMPORT_SIZE')
 try:
  value=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique,parse_constant=lambda x:fault('Nonfinite JSON is not accepted'))
  validate_package(value,root);return value
 except ServiceFault:raise
 except Exception:fault('Upload a supported JSON investigation package; no executable formats are accepted')

def make_package(root,board,order_id,*,live_guidance=None):
 # Construct only explicitly permitted records; never serialize the session-state container.
 row=next((x for x in board['shipments'] if x['order_id']==order_id),None)
 if row is None:fault('Select an existing order','EXPORT_ORDER')
 case=deepcopy({key:value for key,value in board['cases'][order_id].items() if key in CASE_FIELDS});missions=deepcopy(board.get('mission_records',{}).get(order_id,[]));ids=set(case['linked_signals'])
 for mission in missions:ids.update(((mission.get('result') or {}).get('plan') or {}).get('source_context',{}).get('signal_ids',[]))
 source_signals={x['signal_id']:deepcopy(x) for x in board['signals'] if x['signal_id'] in ids}
 revision=deepcopy(board.get('_continuity',{}).get(order_id) or {'lineage_id':uuid4().hex,'number':1,'parent_payload_sha256':None})
 registry=json.loads((Path(root)/'configs/research-v2/deployment-registry.json').read_text(encoding='utf-8'))
 payload={'package_id':uuid4().hex,'created_at':timestamp(),'revision':revision,'source':{'mode':board['source_mode'],'manifest_sha256':board['manifest_sha256'],'order_id':order_id,'order_record':deepcopy(row),'signal_records':source_signals},'snapshots':{'shipment':deepcopy(board['shipment_results'].get(order_id)),'signals':{key:deepcopy(value) for key,value in board['signal_results'].items() if key in ids},'missions':missions,'case':case,'general_guidance':deepcopy(board.get('general_guidance')),'live_guidance':deepcopy(live_guidance)},'runtime_evidence':{'recorded_freeze_sha256':registry['freeze_sha256'],'snapshot_origin':'current_session_or_carried_user_supplied_history','authentication_or_semantic_verification':'not_established_by_portable_archive'},'limitations':['Checksum detects inconsistent bytes; it is not a digital signature or proof of factual origin.','Uploaded predictions, quotations and reviews remain untrusted history even when the checksum is valid.','Continuing creates fresh inference and approvals; imported review status or scenario approvals are not restored.','Dataset records do not establish shipment exposure or causal intervention benefit.']}
 package={'format':FORMAT,'payload':payload,'integrity':{'payload_sha256':sha(payload)}};return validate_package(package,root)

def dump_package(package,root):validate_package(package,root);return canonical(package)

def continue_revision(root,package):
 validate_package(package,root);payload=package['payload'];source=payload['source'];manifest,digest=load_catalog(root,source['mode']);board=create_board(manifest,digest,source['mode']);identifier=source['order_id'];prior=payload['snapshots']['case'];case=board['cases'][identifier]
 case['linked_signals']=deepcopy(prior.get('linked_signals',[]));case['association']='user_supplied' if case['linked_signals'] else 'unknown';case['last_question']=prior.get('last_question','What carrier checks support road transport planning?')
 # No imported probabilities/results/notes/review status/contacts/approvals become active findings.
 revision=payload['revision'];board['_continuity']={identifier:{'lineage_id':revision['lineage_id'],'number':revision['number']+1,'parent_payload_sha256':package['integrity']['payload_sha256']}}
 if board['_continuity'][identifier]['number']>10000:fault('Revision limit reached')
 return board,identifier
