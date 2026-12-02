"""Build an independent, sanitized read-only application catalog; no training."""
from pathlib import Path
import csv,json,sqlite3,hashlib,sys,datetime,collections,gzip,shutil
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from chainshield.dashboard.reviewer.catalog import DATASETS
SOURCE=ROOT/'artifacts/research-v2/local_runs/cpu_research_v2_20261114T155629Z/workspace/data/processed/research-v2/paired_v2/control'
def build(root=ROOT,source=SOURCE):
 root=Path(root);source=Path(source);out=root/'data/reviewer';out.mkdir(parents=True,exist_ok=True)
 destination=out/'catalog.sqlite3';temp=out/'catalog.building.sqlite3'
 if temp.exists():raise RuntimeError('A previous incomplete build exists; inspect it before retrying')
 db=sqlite3.connect(temp);db.execute('CREATE TABLE records(dataset TEXT,id TEXT,partition TEXT,country TEXT,region TEXT,shipping_mode TEXT,event TEXT,date TEXT,text TEXT,payload TEXT,PRIMARY KEY(dataset,id))')
 counts={};inputs={};excluded={};memberships={}
 def insert(ds,value):
  db.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?)',(ds,value['id'],value['partition'],value.get('country',''),value.get('region',''),value.get('shipping_mode',''),value.get('event',''),value.get('date','')[:7],value.get('text',''),json.dumps(value,ensure_ascii=False,allow_nan=False)))
 for ds in DATASETS:
  path=source/ds/'canonical.csv';inputs[ds]=hashlib.sha256(path.read_bytes()).hexdigest();skip=0;merged={}
  with path.open(encoding='utf-8-sig',newline='') as stream:
   for row in csv.DictReader(stream):
    if ds=='dataco':
     if row['eligible']!='1':skip+=1;continue
     value={'id':row['order_id'],'dataset':ds,'partition':row['split'],'date':row['order_date'],'country':row['order_country'],'region':row['order_region'],'shipping_mode':row['shipping_mode'],'scheduled_shipping_days':float(row['scheduled_shipping_days']),'market':row['market'],'segment':row['customer_segment'],'item_count':int(row['item_count']),'total_quantity':float(row['total_quantity']),'order_total':float(row['order_total']),'reference_labels':{'late_delivery_risk':row['label']},'source_rows':1,'exposure':'unknown'}
     insert(ds,value)
    elif ds=='india_nepal':
     if row['eligible']!='1':skip+=1;continue
     key='IN-'+row['text_key'];value=merged.setdefault(key,{'id':key,'dataset':ds,'partition':row['split'],'text':row['text'],'event':row['collection'],'reference_labels':{},'source_rows':0,'exposure':'unknown','task_partitions':{}})
     value['reference_labels'][row['task']]=row['label'];value['task_partitions'][row['task']]=row['split'];value['source_rows']+=1
     if value['partition']!=row['split']:raise RuntimeError('Cross-partition text collision requires review')
    else:
     tasks=[task for task in ('informative','humanitarian') if row[task+'_shared_eligible']=='1']
     if not tasks or not row['text_normalized'].strip():skip+=1;continue
     value={'id':'CM-'+row['tweet_id'],'dataset':ds,'partition':row['shared_split'],'text':row['text_normalized'],'event':row['event_name'],'reference_labels':{task:row[task+'_label'] for task in tasks},'source_rows':1,'exposure':'unknown','task_partitions':{task:row[task+'_split'] for task in tasks}}
     insert(ds,value)
  for value in merged.values():insert(ds,value)
  counts[ds]=db.execute('SELECT count(*) FROM records WHERE dataset=?',(ds,)).fetchone()[0];excluded[ds]=skip
  memberships[ds]=dict(db.execute('SELECT partition,count(*) FROM records WHERE dataset=? GROUP BY partition',(ds,)))
  print(ds+': '+str(counts[ds])+' catalog records',flush=True)
 db.execute('CREATE INDEX catalog_filters ON records(dataset,partition,country,shipping_mode)');db.execute('CREATE INDEX catalog_event ON records(dataset,event)');db.commit();db.close()
 temp.replace(destination)
 manifest={'schema_version':1,'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'database_sha256':hashlib.sha256(destination.read_bytes()).hexdigest(),'source_sha256':inputs,'records':counts,'partitions':memberships,'excluded_source_rows':excluded,'india_nepal_rows_merged_by':'exact text_key; task annotations retained separately','model_features':'Only trusted service allowlists; reference labels never passed to prediction','privacy':'No customer identifiers, contact details, precise coordinates or raw tweet IDs exposed as fields. Public message text can contain handles/URLs; no URLs fetched.','usage':'Historical research catalog, not a live carrier or disaster feed; final-test records are previously evaluated frozen records, not a new evaluation.'}
 compressed=out/'catalog.sqlite3.gz'
 with destination.open('rb') as source_stream,compressed.open('wb') as target_stream:
  with gzip.GzipFile(fileobj=target_stream,mode='wb',mtime=0) as packed:shutil.copyfileobj(source_stream,packed)
 manifest['database_bytes']=destination.stat().st_size;manifest['compressed_bytes']=compressed.stat().st_size
 with compressed.open('rb') as packed:manifest['compressed_sha256']=hashlib.file_digest(packed,'sha256').hexdigest()
 (out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8');return manifest
if __name__=='__main__':build()
