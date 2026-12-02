"""Build bounded development examples; never rank/select by predictions or alter source data."""
from pathlib import Path
import csv,json,hashlib,re
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'artifacts/research-v2/local_runs/cpu_research_v2_20261114T155629Z/workspace/data/processed/research-v2/paired_v2/control'
OUTPUT=ROOT/'data/demo/dataset-replay.v1.json'

def sha(raw):return hashlib.sha256(raw).hexdigest()
def rank(identifier):return sha(('chainshield-replay-v1|'+identifier).encode())
def clean(text,allow_media=False):
    if not isinstance(text,str) or not 40<=len(text)<=260 or re.search(r'@|www\.|\b\d{7,}\b|[\x00-\x08\x0b\x0c\x0e-\x1f]',text,re.I):return False
    urls=re.findall(r'https?://\S+',text)
    return not urls or allow_media and all(re.fullmatch(r'https?://t\.co/[A-Za-z0-9]+',url) for url in urls)

def rows(dataset):
    path=BASE/dataset/'canonical.csv'
    with path.open(encoding='utf-8-sig',newline='') as f:return [(n,row) for n,row in enumerate(csv.DictReader(f),2)]

def main():
    if OUTPUT.exists():raise RuntimeError('Preserve replay bundle; use a new version')
    manifests={ds:json.loads((ROOT/'data/manifests'/f'{ds}.json').read_text(encoding='utf-8')) for ds in ['dataco','india_nepal','crisismmd']}
    source_files={ds:{'path':(BASE/ds/'canonical.csv').relative_to(ROOT).as_posix(),'sha256':sha((BASE/ds/'canonical.csv').read_bytes()),'source_url':manifests[ds]['source_url'],'revision':manifests[ds]['source_revision'],'published_license':manifests[ds]['published_license']} for ds in manifests}
    def provenance(ds,n,locator):return {'dataset':ds,'partition':'dev','prepared_row':n,'source_record_locator':locator,**source_files[ds]}
    orders=[];dc=[(n,row) for n,row in rows('dataco') if row['eligible']=='1' and row['split']=='dev']
    for n,row in sorted(dc,key=lambda x:rank('dataco|'+x[1]['order_id']))[:24]:
        orders.append({'order_id':row['order_id'],'customer':row['customer_segment'],'origin':'Not supplied in replay fields','destination':row['order_country']+' / '+row['order_region'],'cargo':'Not supplied in replay fields','movement_stage':'Historical dataset record','shipping_mode':row['shipping_mode'],'scheduled_shipping_days':float(row['scheduled_shipping_days']),'context_origin':'dataset_record','original_order_date':row['order_date'],'recorded_outcome':int(row['label']),'reference':{'dataco_risk':row['label']},'original_values':{k:row[k] for k in ['order_id','order_date','shipping_mode','scheduled_shipping_days','label','market','order_country','order_region','customer_segment']},'provenance':provenance('dataco',n,'order_id='+row['order_id'])})
    india=[(n,row) for n,row in rows('india_nepal') if row['eligible']=='1' and row['split']=='dev' and clean(row['text'])];chosen=[];seen=set()
    for task in ['disaster_relevance','disaster_type','humanitarian_information']:
        count=0
        for n,row in sorted((x for x in india if x[1]['task']==task),key=lambda x:rank('india_nepal|'+x[1]['record_id'])):
            key=(row['group_id'],row['text'])
            if key in seen:continue
            seen.add(key);chosen.append((n,row));count+=1
            if count==2:break
        if count!=2:raise RuntimeError('Insufficient privacy-screened development examples')
    signals=[];mapping={'disaster_relevance':'india_nepal_relevance','disaster_type':'india_nepal_type','humanitarian_information':'india_nepal_humanitarian'}
    for n,row in chosen:
        matches=[(m,other) for m,other in india if other['group_id']==row['group_id'] and other['text']==row['text']];labels={};sources=[]
        for task,model in mapping.items():
            values=sorted({other['label'] for _,other in matches if other['task']==task})
            if len(values)==1:labels[model]=values[0]
            elif values:labels[model]=None
        for m,other in matches:sources.append({'prepared_row':m,'record_id':other['record_id'],'source_file':other['source_file'],'source_row':other['source_row'],'task':other['task'],'label':other['label']})
        signals.append({'signal_id':'IN-'+rank(row['record_id'])[:10],'dataset':'india_nepal','region_context':'Not inferred from tweet text','hazard_hint':None,'type_task_scope':any(other['task']=='disaster_type' for _,other in matches),'text':row['text'],'context_origin':'dataset_record','verification_status':'source_annotation_not_event_verification','reference':labels,'annotation_records':sources,'provenance':provenance('india_nepal',n,'record_id='+row['record_id'])})
    crisis=[(n,row) for n,row in rows('crisismmd') if row['shared_split']=='dev' and row['informative_shared_eligible']=='1' and row['humanitarian_shared_eligible']=='1' and clean(row['text_original'],allow_media=True)]
    for n,row in sorted(crisis,key=lambda x:rank('crisismmd|'+x[1]['tweet_id']))[:6]:
        signals.append({'signal_id':'CM-'+rank(row['tweet_id'])[:10],'dataset':'crisismmd','region_context':row['event_name'],'hazard_hint':None,'type_task_scope':False,'text':row['text_original'],'context_origin':'dataset_record','verification_status':'source_annotation_not_event_verification','reference':{'crisismmd_screening':row['informative_label'],'crisismmd_humanitarian':row['humanitarian_label']},'annotation_records':[{'informative_label':row['informative_label'],'humanitarian_label':row['humanitarian_label'],'event_name':row['event_name']}],'provenance':provenance('crisismmd',n,'prepared_row='+str(n)+'; tweet ID omitted')})
    if len(orders)!=24 or len(signals)!=12:raise RuntimeError('Replay coverage mismatch')
    bundle={'schema_version':1,'manifest_id':'dataset-replay-v1','synthetic':False,'mode':'dataset_replay','partition':'dev','selection_policy':'Fixed record-ID hash; eligible development rows only; two distinct text examples per India-Nepal task plus six CrisisMMD rows. Selection uses no model predictions or final-test records.','privacy_policy':'No customer names/IDs/addresses/emails/passwords/coordinates. Account mentions, unrelated URLs and long numeric identifiers excluded by selection. CrisisMMD original t.co media links retained for exact inputs; links/images are not fetched. Tweet IDs omitted. Human publication review pending.','source_files':source_files,'attributions':[{'dataset':ds,'source_url':value['source_url'],'source_revision':value['source_revision'],'published_license':value['published_license'],'purpose':'Noncommercial academic capstone; retain source restrictions/attribution'} for ds,value in manifests.items()],'shipments':orders,'signals':signals,'limitations':['Development examples demonstrate behavior, not independent final-test accuracy.','Labels are source annotations, not verified incident truth.','No shipment-disaster linkage established.','Dates and labels are preserved; not prediction features.','Original text is retained exactly for selected eligible rows; no redaction-based model-input changes.']}
    OUTPUT.parent.mkdir(parents=True,exist_ok=True);OUTPUT.write_bytes((json.dumps(bundle,indent=2,ensure_ascii=True)+'\n').encode('utf-8'))
    out=ROOT/'artifacts/dashboard/ui-v4';out.mkdir(parents=True,exist_ok=True);(out/'replay-build.json').write_text(json.dumps({'bundle':OUTPUT.relative_to(ROOT).as_posix(),'sha256':sha(OUTPUT.read_bytes()),'source_files':source_files,'orders':len(orders),'signals':len(signals),'partition':'dev','selection_uses_predictions':False,'training_performed':False,'human_publication_review_completed':False},indent=2),encoding='utf-8');print('Built 24 actual DataCo records and 12 original dataset texts; no training or inference')
if __name__=='__main__':main()
