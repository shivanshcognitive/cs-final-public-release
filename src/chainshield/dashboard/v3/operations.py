"""Fictitious operations context; all AI findings come from existing shared services."""
from pathlib import Path
from copy import deepcopy
from datetime import datetime,timezone,date
from uuid import uuid4
import json,hashlib,math
from chainshield.services.types import ServiceFault
from chainshield.knowledge.generation import finite_copy
STAGES=('New','Investigating','Awaiting information','Reviewed')
TRANSITIONS={'New':{'Investigating'},'Investigating':{'Awaiting information','Reviewed'},'Awaiting information':{'Investigating','Reviewed'},'Reviewed':{'Investigating'}}
def now():return datetime.now(timezone.utc).isoformat(timespec='seconds')
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def load_demo(root):
    root=Path(root).resolve();policy=json.loads((root/'configs/deployment/dashboard.v3.json').read_text(encoding='utf-8'))
    expected={'schema_version':3,'stage':'local_review','public_access_enabled':False,'generation_enabled':False,'manifest':'configs/demo/operations.v1.json','max_shipments':24,'max_signals':8,'max_workflow_history_per_order':3,'max_session_characters':8000000}
    if set(policy)!=set(expected)|{'manifest_sha256'} or any(policy[k]!=v or type(policy[k]) is not type(v) for k,v in expected.items()):raise ServiceFault('OPERATIONS_POLICY','Reviewed local operations policy differs')
    raw=(root/policy['manifest']).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=policy['manifest_sha256']:raise ServiceFault('OPERATIONS_DEMO','Demonstration manifest changed')
    manifest=json.loads(raw)
    if manifest.get('synthetic') is not True or len(manifest['shipments'])!=24 or len(manifest['signals'])!=8:raise ServiceFault('OPERATIONS_DEMO','Expected bounded synthetic portfolio')
    if len({x['order_id'] for x in manifest['shipments']})!=24 or len({x['signal_id'] for x in manifest['signals']})!=8:raise ServiceFault('OPERATIONS_DEMO','Duplicate portfolio references')
    return manifest,policy['manifest_sha256']
def new_board(manifest,manifest_hash):
    value={'manifest_sha256':manifest_hash,'manifest_id':manifest['manifest_id'],'synthetic':True,'analyzed':False,'analyzed_at':None,'declared_suitability':False,'shipments':deepcopy(manifest['shipments']),'signals':deepcopy(manifest['signals']),'shipment_results':{},'signal_results':{},'general_guidance':None,'cases':{},'activity':[],'lab_results':{}}
    for row in value['shipments']:value['cases'][row['order_id']]={'stage':'New','linked_signals':[],'association':'unknown','context_revision':0,'history':[],'notes':[],'planning':None,'planning_revision':0,'comparison':None}
    return value

def bounded(board):
    board['activity']=board['activity'][-100:]
    while len(json.dumps(board,allow_nan=False))>8000000:
        histories=[(case['history'][0]['at'],key) for key,case in board['cases'].items() if len(case['history'])>1]
        if not histories:raise ServiceFault('OPERATIONS_SIZE','Session capacity reached; preserve findings before resetting the demonstration')
        _,key=min(histories);board['cases'][key]['history'].pop(0)
    return board

def event(board,kind,order_id,detail):board['activity'].append({'at':now(),'event':kind,'order':order_id or 'Portfolio','detail':detail,'origin':'local_session_not_authenticated'});board['activity']=board['activity'][-100:]
def order(board,identifier):
    for row in board['shipments']:
        if row['order_id']==identifier:return row
    raise ServiceFault('OPERATIONS_ORDER','Unknown demonstration order')
def signal(board,identifier):
    for row in board['signals']:
        if row['signal_id']==identifier:return row
    raise ServiceFault('OPERATIONS_SIGNAL','Unknown demonstration signal')

def shipment_inputs(row):return {k:row[k] for k in ['order_id','shipping_mode','scheduled_shipping_days']}
def signal_inputs(row,eligible):return {'dataset':row['dataset'],'text':row['text'],'domain_eligible':eligible,'type_eligible':eligible and row['hazard_hint'] is not None if row['dataset']=='india_nepal' else False,'disaster_type_hint':row['hazard_hint'] if row['dataset']=='india_nepal' else None}

def analyze_demo(runtime,board,declared_suitability,progress=None):
    if type(declared_suitability) is not bool:raise ServiceFault('OPERATIONS_FLAGS','Suitability must be explicitly declared')
    value=deepcopy(board);value['declared_suitability']=declared_suitability;done=0;total=len(value['shipments'])+len(value['signals'])+1
    for row in value['shipments']:
        value['shipment_results'][row['order_id']]=runtime.shipment(shipment_inputs(row),declared_suitability);done+=1
        if progress:progress('Shipment risk',done,total)
    for row in value['signals']:
        value['signal_results'][row['signal_id']]=runtime.incident(**signal_inputs(row,declared_suitability));done+=1
        if progress:progress('Incident task routing',done,total)
    value['general_guidance']=runtime.knowledge('What should a humanitarian logistics assessment investigate before a response is planned?','operational_guidance');done+=1
    if progress:progress('General logistics guidance',done,total)
    value['analyzed']=True;value['analyzed_at']=now();event(value,'Demonstration analyzed',None,'Synthetic context; all findings computed by saved services; exposure unverified')
    return bounded(value)

def portfolio_rows(board):
    rows=[]
    for row in board['shipments']:
        response=board['shipment_results'].get(row['order_id']);result=(response or {}).get('result') or {};error=(response or {}).get('error');risk=result.get('details',{}).get('late_risk_probability')
        state='Not analyzed' if response is None else 'Failed' if error else 'Model review' if response['status']!='ok' else 'Model output available'
        rows.append({'Order':row['order_id'],'Customer':row['customer'],'Origin':row['origin'],'Destination':row['destination'],'Cargo':row['cargo'],'Demo movement stage':row['movement_stage'],'Shipping mode':row['shipping_mode'],'Scheduled days':row['scheduled_shipping_days'],'Late-risk estimate':risk,'Model state':state,'Investigation':board['cases'][row['order_id']]['stage'],'Reason':error['code'] if error else ', '.join(result.get('reason_codes',[]))})
    return rows

def signal_rows(board):
    rows=[]
    for row in board['signals']:
        response=board['signal_results'].get(row['signal_id']);result=(response or {}).get('result') or {};tasks=result.get('tasks',{});review=(response or {}).get('status')!='ok'
        humanitarian=next((v for k,v in tasks.items() if 'humanitarian' in k),{});screen=next((v for k,v in tasks.items() if 'screening' in k or 'relevance' in k),{})
        state='Not analyzed' if response is None else 'Failed' if response.get('error') else 'Review required' if review else 'Model output available'
        rows.append({'Signal':row['signal_id'],'Dataset':row['dataset'],'Demo region':row['region_context'],'Screening suggestion':screen.get('raw_label'),'Humanitarian suggestion':humanitarian.get('raw_label'),'Review':state,'Message':row['text'],'Verified event':False})
    return rows

def set_links(board,order_id,ids,association):
    order(board,order_id)
    if not isinstance(ids,list) or any(not isinstance(x,str) for x in ids) or len(ids)>2 or len(ids)!=len(set(ids)) or not isinstance(association,str) or association not in {'unknown','hypothetical','user_supplied'}:raise ServiceFault('OPERATIONS_LINK','Choose at most one signal per dataset and an unverified association type')
    sources=[signal(board,x) for x in ids]
    if len({x['dataset'] for x in sources})!=len(sources):raise ServiceFault('OPERATIONS_LINK','Only one message per dataset can enter a workflow')
    value=deepcopy(board);case=value['cases'][order_id]
    target=association if ids else 'unknown'
    if case['linked_signals']!=ids or case['association']!=target:
        case['linked_signals']=ids[:];case['association']=target;case['context_revision']+=1
        if case['stage']=='New':case['stage']='Investigating'
        event(value,'Investigation context updated',order_id,'Signal association '+case['association']+'; no verified exposure or risk adjustment')
    return bounded(value)

def workflow_request(board,order_id,question,plan=None):
    if not board['analyzed']:raise ServiceFault('OPERATIONS_UNANALYZED','Analyze the demonstration before running an investigation')
    row=order(board,order_id);case=board['cases'][order_id];value={'question':question if question and question.strip() else None,'shipment':{'record':shipment_inputs(row),'domain_eligible':board['declared_suitability']},'incidents':[],'generate':False}
    for identifier in case['linked_signals']:
        item=signal(board,identifier);data=signal_inputs(item,board['declared_suitability']);data['incident_id']=identifier;value['incidents'].append(data)
    if plan is not None:value['scenario']=finite_copy(plan)
    return value

def planning_input(board,order_id,*,budget,actions,contacts,operations,scenario_date=''):
    row=order(board,order_id);case=board['cases'][order_id]
    if not isinstance(scenario_date,str):raise ServiceFault('INPUT_SCENARIO_DATE','Scenario date must be text')
    if scenario_date:
        try:
            if len(scenario_date)!=10 or date.fromisoformat(scenario_date).isoformat()!=scenario_date:raise ValueError('format')
        except (ValueError,TypeError):raise ServiceFault('INPUT_SCENARIO_DATE','Use an ISO YYYY-MM-DD hypothetical date') from None
    return {'hypothetical':True,'budget_inr':budget,'requested_actions':actions,'available_contacts':contacts,'approvals':['operations'] if operations else [],'original':{'order_id':row['order_id'],**({'prediction':finite_copy(board['shipment_results'][order_id])} if order_id in board['shipment_results'] else {})},'overrides':{'scenario_order_date':scenario_date} if scenario_date else {},'exposure':{'status':case['association'] if case['linked_signals'] else 'unknown','note':'Unverified analyst-selected association; context metadata and model scores do not verify exposure'}}

def save_workflow(board,order_id,request,response,seconds):
    row=order(board,order_id)
    if request.get('shipment',{}).get('record')!=shipment_inputs(row):raise ServiceFault('OPERATIONS_CONTEXT','Selected order and workflow inputs disagree')
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0<=seconds<86400:raise ServiceFault('OPERATIONS_DURATION','Invalid measured duration')
    value=deepcopy(board);case=value['cases'][order_id]
    case['history'].append({'id':uuid4().hex[:12],'at':now(),'request':finite_copy(request,maximum=150000),'response':finite_copy(response,maximum=750000),'seconds':float(seconds)})
    case['history']=case['history'][-3:]
    scenario=(response.get('result') or {}).get('scenario')
    if request.get('scenario') is not None and scenario is not None:
        case['planning']={'at':now(),'request':finite_copy(request['scenario']),'response':finite_copy(scenario)};case['planning_revision']+=1
    if case['stage']=='New':case['stage']='Investigating'
    event(value,'Investigation computed',order_id,str(response.get('status'))+'; original portfolio estimates unchanged')
    return bounded(value)

def save_plan(board,order_id,request,response):
    order(board,order_id);value=deepcopy(board);value['cases'][order_id]['planning']={'at':now(),'request':finite_copy(request),'response':finite_copy(response)};value['cases'][order_id]['planning_revision']+=1;event(value,'Hypothetical plan evaluated',order_id,'No action executed');return bounded(value)

def review_stage(board,order_id,stage,note):
    order(board,order_id);case=board['cases'][order_id]
    if stage not in TRANSITIONS[case['stage']]:raise ServiceFault('OPERATIONS_STAGE','Unsupported review-stage transition')
    if not isinstance(note,str) or not note.strip() or len(note)>2000:raise ServiceFault('OPERATIONS_NOTE','Record a review observation of 1-2,000 characters')
    if len(case['notes'])>=10:raise ServiceFault('OPERATIONS_NOTES','Ten observations maximum per order')
    value=deepcopy(board);case=value['cases'][order_id];case['stage']=stage;case['notes'].append({'at':now(),'text':note.strip(),'stage':stage,'origin':'user_supplied_review_observation','verified_fact':False,'operational_authorization':False});event(value,'Review stage changed',order_id,stage+'; user annotation, not factual certification');return bounded(value)
