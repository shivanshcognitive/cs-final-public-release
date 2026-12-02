"""Build 40 explicit hypothetical walkthroughs with real, preserved source records."""
from pathlib import Path
import sys,csv,json,hashlib
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from chainshield.dashboard.value_release.catalog import Catalog
from chainshield.dashboard.controller import DashboardRuntime
from chainshield.dashboard.value_release.workspace import shipment_input

def main():
 target=ROOT/'data/value-release/walkthroughs.json'
 if target.exists():raise FileExistsError(target)
 catalog=Catalog(ROOT);runtime=DashboardRuntime(ROOT)
 with (ROOT/'artifacts/value-release/shipment-comparison-v1/assessment-predictions.csv').open() as f:rows=list(csv.DictReader(f))
 chosen=[]
 for mode in sorted({r['shipping_mode'] for r in rows}):
  group=sorted([r for r in rows if r['shipping_mode']==mode],key=lambda r:(float(r['full_xgb_100_3']),r['order_id']))
  chosen.extend(group[round(i*(len(group)-1)/9)] for i in range(10))
 themes=[('flood','What should a logistics assessment investigate before planning a flood response?'),('earthquake','What should a humanitarian logistics assessment investigate before a response is planned?'),('shelter','What should logistics teams assess when planning relief distributions?'),('food','What needs to be checked before planning humanitarian cargo transport?'),('rescue','What information should be confirmed before choosing an emergency logistics response?')]
 pools={}
 for ds in ['india_nepal','crisismmd']:
  for word,_ in themes:
   found=catalog.search(ds,{'partition':'dev'},word,limit=30)['rows']
   pools[ds,word]=found or catalog.search(ds,{'partition':'dev'},limit=30)['rows']
 cache={};cases=[]
 for index,row in enumerate(chosen):
  word,query=themes[index%len(themes)];messages=[]
  for ds in ['india_nepal','crisismmd']:
   pool=pools[ds,word];item=pool[(index//len(themes))%len(pool)];eligible=ds=='india_nepal' and any(t in item['text'].lower() for t in ['earthquake','flood'])
   key=(ds,item['id'],eligible)
   if key not in cache:cache[key]=runtime.incident(dataset=ds,text=item['text'],domain_eligible=True,type_eligible=eligible)
   messages.append({'id':item['id'],'dataset':ds,'type_eligible':eligible,'search_theme':word,'text':item['text'],'assessment':cache[key]})
  scenario={'hypothetical':True,'budget_inr':'500.00' if index%3==0 else '750.00','requested_actions':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],'available_contacts':[] if index%3==2 else ['carrier'],'approvals':[] if index%3==2 else ['operations'],'original':{'order_id':row['order_id']},'overrides':{},'exposure':{'status':'hypothetical'}}
  order=catalog.get('dataco',row['order_id']);shipment=runtime.shipment(shipment_input(order),domain_eligible=True);response=runtime.scenario(scenario)
  cases.append({'id':f'CASE-{index+1:02d}','title':order['shipping_mode']+' / '+word+' investigation','order_id':order['id'],'shipping_mode':order['shipping_mode'],'country':order['country'],'original_date':order['date'],'frozen_shipping_probability':shipment['result']['details']['late_risk_probability'],'research_candidate_probability':float(row['full_xgb_100_3']),'candidate_context':'Temporal backtest model; not the deployed shipment estimator','messages':messages,'scenario':scenario,'scenario_result':response,'guidance_question':query,'association':'hypothetical walkthrough; messages are not evidence that this order was exposed','expected_steps':['Assess shipment','Classify both selected messages','Review hypothetical associations','Retrieve guidance and inspect sources','Check declared budget and prerequisites','Record review and download reports','Validate archive and continue a fresh revision']})
  print(cases[-1]['id']+' order '+order['id'],flush=True)
 result={'schema_version':1,'cases':cases,'records':len(cases),'unique_orders':len({x['order_id'] for x in cases}),'selection':'Ten probability quantiles per shipping mode from the versioned training-side temporal assessment cohort; demonstration coverage, not a representative performance sample.','catalog_sha256':catalog.manifest['database_sha256'],'verified_exposure':False,'live_agent_evaluated':False,'guidance_semantics_reviewed':False}
 target.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
 print('Saved '+str(len(cases))+' walkthroughs; no fabricated shipment exposure or live-model calls.')
if __name__=='__main__':main()