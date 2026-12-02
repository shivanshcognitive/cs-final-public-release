"""Bounded analyses delegate all predictions to the frozen shared services."""
from copy import deepcopy
from pathlib import Path
import csv,io,json,hashlib
from chainshield.knowledge.generation import finite_copy
from chainshield.services.types import ServiceFault
SCHEDULES={'First Class':1,'Second Class':2,'Standard Class':4,'Same Day':0}
SHIPMENT_CSV='order_id,shipping_mode,scheduled_shipping_days\nDEMO-001,First Class,1\nDEMO-002,Standard Class,4\nDEMO-003,Same Day,0\n'
INCIDENT_CSV='incident_id,dataset,text\nSIGNAL-001,india_nepal,Flood rescue volunteers need drinking water and food.\nSIGNAL-002,crisismmd,Earthquake survivors need temporary shelter and medical help.\nSIGNAL-003,india_nepal,Enjoying music and dinner with friends.\n'

def parse_csv(raw,kind):
    if not isinstance(raw,(str,bytes)):raise ServiceFault('INPUT_CSV','Supply UTF-8 CSV text or bytes')
    if isinstance(raw,str):raw=raw.encode('utf-8')
    if len(raw)>200000:raise ServiceFault('INPUT_CSV_SIZE','CSV must not exceed 200,000 bytes')
    try:
        text=raw.decode('utf-8-sig')
        if '\x00' in text:raise ValueError('NUL')
        reader=csv.DictReader(io.StringIO(text,newline=''),strict=True)
        expected=['order_id','shipping_mode','scheduled_shipping_days'] if kind=='shipment' else ['incident_id','dataset','text'] if kind=='incident' else None
        if expected is None or reader.fieldnames is None or len(reader.fieldnames)!=len(set(reader.fieldnames)) or set(reader.fieldnames)!=set(expected):raise ValueError('headers')
        limit=50 if kind=='shipment' else 20;rows=[];seen=set()
        for row in reader:
            if len(rows)>=limit:raise ServiceFault('INPUT_CSV_ROWS','Maximum '+str(limit)+' rows per batch')
            if set(row)!=set(expected) or any(v is None for v in row.values()):raise ValueError('shape')
            identifier=row[expected[0]].strip()
            if not identifier or len(identifier)>100 or identifier in seen:raise ValueError('identifiers')
            seen.add(identifier);row[expected[0]]=identifier
            if kind=='incident' and (row['dataset'] not in {'india_nepal','crisismmd'} or not row['text'].strip() or len(row['text'])>20000):raise ValueError('incident')
            if kind=='shipment' and (not row['shipping_mode'].strip() or len(row['shipping_mode'])>200 or len(row['scheduled_shipping_days'])>50):raise ValueError('shipment')
            rows.append(row)
        if not rows:raise ValueError('empty')
        return rows
    except ServiceFault:raise
    except (ValueError,UnicodeError,csv.Error):raise ServiceFault('INPUT_CSV','Use the exact template columns, unique bounded references and valid UTF-8 CSV. Incident rows need a supported dataset and nonempty text.') from None

def shipment_batch(runtime,raw,eligible=False):
    if type(eligible) is not bool:raise ServiceFault('INPUT_FLAGS','Eligibility must be boolean')
    inputs=parse_csv(raw,'shipment');rows=[]
    for row in inputs:
        response=runtime.shipment(deepcopy(row),eligible)
        rows.append({'reference':row['order_id'],'inputs':row,'response':response})
    return {'service':'shipment_batch','status':'review_required','error':None,'result':{'rows':rows,'count':len(rows),'eligibility':'user_supplied' if eligible else 'unknown','historical_risk_only':True}}

def incident_batch(runtime,raw,eligible=False,type_eligible=False):
    if type(eligible) is not bool or type(type_eligible) is not bool:raise ServiceFault('INPUT_FLAGS','Eligibility must be boolean')
    inputs=parse_csv(raw,'incident');rows=[]
    for row in inputs:
        response=runtime.incident(dataset=row['dataset'],text=row['text'],domain_eligible=eligible,type_eligible=type_eligible if row['dataset']=='india_nepal' else False)
        rows.append({'reference':row['incident_id'],'inputs':row,'response':response})
    return {'service':'incident_batch','status':'review_required','error':None,'result':{'rows':rows,'count':len(rows),'taxonomies_merged':False,'eligibility':'user_supplied' if eligible else 'unknown'}}

def compare_shipping(runtime,record,eligible=False):
    if not isinstance(record,dict) or type(eligible) is not bool:raise ServiceFault('INPUT_COMPARISON','Invalid comparison input')
    original=finite_copy(record);rows=[]
    for mode,days in SCHEDULES.items():
        value={'order_id':original.get('order_id','SYNTHETIC-COMPARISON'),'shipping_mode':mode,'scheduled_shipping_days':days}
        rows.append({'reference':mode,'inputs':value,'response':runtime.shipment(value,eligible)})
    return {'service':'shipping_comparison','status':'review_required','error':None,'result':{'original_input':original,'rows':rows,'hypothetical':True,'changed_fields':['shipping_mode','scheduled_shipping_days'],'benefit_estimated':False,'recommendation_made':False,'interpretation':'Model estimates at different supported feature combinations, not the effect of switching service or a recommended carrier option'}}

def queue_summary(response):
    rows=[]
    for row in (response.get('result') or {}).get('rows',[]):
        value=row['response'];result=value.get('result') or {};error=value.get('error');tasks=result.get('tasks',{})
        failed=bool(error or result.get('task_errors'))
        review=failed or value.get('status')!='ok' or result.get('status')=='review_required' or result.get('review_needed',False)
        target=result.get('details',{}).get('late_risk_probability')
        suggestions='; '.join(k.split('_',2)[-1]+': '+str(v.get('raw_label')) for k,v in tasks.items())
        rows.append({'Reference':row['reference'],'Dataset':row.get('inputs',{}).get('dataset','dataco'),'Queue':'Failed' if failed else 'Review required' if review else 'Accepted model output','Late-risk estimate':target,'Raw suggestion':suggestions or str(result.get('raw_label','')),'Error':error.get('code') if error else ''})
    return rows

def research_snapshot(runtime):
    base=runtime.overview();raw=(Path(runtime.root)/'artifacts/research-v2/closeout/final-test-summary.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=base['summary_sha256']:raise ServiceFault('RESEARCH_EVIDENCE','Final-test summary changed')
    return {'overview':base,'final_results':json.loads(raw)['results']}
