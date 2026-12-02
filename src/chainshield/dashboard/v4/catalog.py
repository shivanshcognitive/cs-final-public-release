"""Source-mode isolation, no label leakage, original-record reference views."""
from pathlib import Path
from copy import deepcopy
import json,hashlib
from chainshield.services.types import ServiceFault
from chainshield.knowledge.generation import finite_copy
from ..v3.operations import new_board,shipment_inputs,portfolio_rows,bounded,event,now,set_links
MODES=('Dataset replay','Hypothetical sandbox')

def load_catalog(root,mode):
    if mode not in MODES:raise ServiceFault('V4_MODE','Unknown source mode')
    root=Path(root).resolve();config=json.loads((root/'configs/deployment/dashboard.v4.json').read_text(encoding='utf-8'))
    if config.get('schema_version')!=4 or config.get('stage')!='local_review' or config.get('generation_enabled') is not False or config.get('public_access_enabled') is not False or config.get('default_mode')!='Dataset replay':raise ServiceFault('V4_CONFIG','Unexpected source-mode policy')
    spec=config['bundles'][mode];path=(root/spec['path']).resolve();path.relative_to(root);raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=spec['sha256']:raise ServiceFault('V4_SOURCE_INTEGRITY','Source bundle changed; no replacement loaded')
    manifest=json.loads(raw)
    if mode=='Dataset replay' and (manifest.get('synthetic') is not False or manifest.get('partition')!='dev'):raise ServiceFault('V4_PARTITION','Replay requires the pinned development bundle')
    if mode=='Hypothetical sandbox' and manifest.get('synthetic') is not True:raise ServiceFault('V4_SOURCE_KIND','Sandbox requires labelled synthetic input')
    return manifest,spec['sha256']

def create_board(manifest,sha,mode):
    value=new_board(manifest,sha);value['source_mode']=mode;value['synthetic']=manifest['synthetic'];value['mission_records']={};value['attributions']=deepcopy(manifest.get('attributions',[]));value['reference_visibility']='after_inference_only'
    return value

def incident_input(row,eligible,mode):
    return {'dataset':row['dataset'],'text':row['text'],'domain_eligible':eligible,'type_eligible':bool(eligible and (row.get('type_task_scope',False) if mode=='Dataset replay' else row.get('hazard_hint') is not None)) if row['dataset']=='india_nepal' else False,'disaster_type_hint':None if mode=='Dataset replay' else row.get('hazard_hint') if row['dataset']=='india_nepal' else None}

def analyze_source(runtime,board,progress=None):
    value=deepcopy(board);total=len(value['shipments'])+len(value['signals'])+1;done=0
    # Replay eligibility is the prepared-source eligibility; sandbox uses declared demo suitability.
    for row in value['shipments']:
        value['shipment_results'][row['order_id']]=runtime.shipment(shipment_inputs(row),True);done+=1
        if progress:progress('Shipment tool',done,total)
    for row in value['signals']:
        value['signal_results'][row['signal_id']]=runtime.incident(**incident_input(row,True,value['source_mode']));done+=1
        if progress:progress('Incident tool',done,total)
    value['general_guidance']=runtime.knowledge('What should a humanitarian logistics assessment investigate before a response is planned?','operational_guidance');done+=1
    if progress:progress('Knowledge tool',done,total)
    value['declared_suitability']=True;value['analyzed']=True;value['analyzed_at']=now();event(value,'Source-mode analysis completed',None,value['source_mode']+'; reference labels withheld from tools')
    return bounded(value)

def provenance_rows(board):
    return [{'Order':x['order_id'],'Original date':x.get('original_order_date','Not supplied'),'Source':x.get('provenance',{}).get('dataset','Synthetic'),'Partition':x.get('provenance',{}).get('partition','Not applicable'),'Source row':x.get('provenance',{}).get('prepared_row'),'Record origin':x['context_origin']} for x in board['shipments']]

def build_request(board,order_id,signal_ids,question,scenario=None):
    row=next(x for x in board['shipments'] if x['order_id']==order_id);signals=[next(x for x in board['signals'] if x['signal_id']==sid) for sid in signal_ids]
    if len(signals)>2 or len({x['dataset'] for x in signals})!=len(signals):raise ServiceFault('V4_SIGNALS','Choose at most one signal from each text dataset')
    request={'question':question if question and question.strip() else None,'shipment':{'record':shipment_inputs(row),'domain_eligible':True},'incidents':[],'generate':False}
    refs={'shipment':deepcopy(row.get('reference',{})),'incidents':{}}
    for item in signals:
        data=incident_input(item,True,board['source_mode']);data['incident_id']=item['signal_id'];request['incidents'].append(data);refs['incidents'][item['signal_id']]={'dataset':item['dataset'],'labels':deepcopy(item.get('reference',{}))}
    if scenario is not None:
        request['scenario']=finite_copy(scenario)
        if row.get('original_order_date'):request['scenario']['original']['order_date']=row['original_order_date']
        request['scenario']['original'].pop('recorded_outcome',None)
    context={'source_mode':board['source_mode'],'source_manifest_sha256':board['manifest_sha256'],'order_id':order_id,'signal_ids':signal_ids[:],'partition':'dev' if board['source_mode']=='Dataset replay' else 'not_applicable','source_origin':'actual_prepared_records' if board['source_mode']=='Dataset replay' else 'synthetic'}
    return request,refs,context

def save_mission(board,order_id,response):
    value=deepcopy(board)
    result=response.get('result') or {};plan=result.get('plan') or {};source=plan.get('source_context')
    if source:
        if source.get('source_mode')!=value['source_mode'] or source.get('source_manifest_sha256')!=value['manifest_sha256'] or source.get('order_id')!=order_id:raise ServiceFault('V4_CONTEXT','Mission context belongs to a different source mode or order')
        value=set_links(value,order_id,source.get('signal_ids',[]),'hypothetical')
        value['cases'][order_id]['last_mission']=plan['mission']
        request=plan.get('execution_request',{})
        if request.get('question'):value['cases'][order_id]['last_question']=request['question']
        scenario=((result.get('execution') or {}).get('result') or {}).get('scenario')
        if request.get('scenario') is not None and scenario is not None:value['cases'][order_id]['planning']={'at':now(),'request':finite_copy(request['scenario']),'response':finite_copy(scenario)}
    value['mission_records'].setdefault(order_id,[]).append(finite_copy(response,maximum=900000));value['mission_records'][order_id]=value['mission_records'][order_id][-3:]
    while len(json.dumps(value,allow_nan=False))>8000000:
        candidates=[(items[0].get('request_id',''),key) for key,items in value['mission_records'].items() if len(items)>1]
        if not candidates:raise ServiceFault('V4_SESSION_SIZE','Session capacity reached; no retained source or sole investigation was silently removed')
        _,key=min(candidates);value['mission_records'][key].pop(0)
    if value['cases'][order_id]['stage']=='New':value['cases'][order_id]['stage']='Investigating'
    event(value,'Agent mission completed',order_id,str(response.get('status'))+'; mode '+value['source_mode']);return bounded(value)


def reference_rows(board):
    rows=[]
    for item in board['shipments']:
        response=board['shipment_results'].get(item['order_id'],{});result=response.get('result') or {};observed=item.get('reference',{}).get('dataco_risk')
        if observed is not None and result.get('raw_label') is not None:rows.append({'Record':item['order_id'],'Dataset':'dataco','Task':'dataco_risk','Recorded label':str(observed),'Raw prediction':str(result['raw_label']),'Reference match':str(observed)==str(result['raw_label']),'Model state':result.get('status'),'Partition':'dev'})
    for item in board['signals']:
        tasks=((board['signal_results'].get(item['signal_id']) or {}).get('result') or {}).get('tasks',{})
        for model,observed in item.get('reference',{}).items():
            prediction=tasks.get(model,{})
            if observed is not None and prediction.get('raw_label') is not None:rows.append({'Record':item['signal_id'],'Dataset':item['dataset'],'Task':model,'Recorded label':str(observed),'Raw prediction':str(prediction['raw_label']),'Reference match':str(observed)==str(prediction['raw_label']),'Model state':prediction.get('status'),'Partition':'dev'})
    return rows
