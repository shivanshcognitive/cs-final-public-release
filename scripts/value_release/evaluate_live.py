"""Owner-run live acceptance: at most 12 reserved requests, no retry, private key prompt."""
from pathlib import Path
import sys,json,argparse,getpass,datetime
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from chainshield.services.value_release.runtime import ValueRuntime
from chainshield.dashboard.value_release.catalog import Catalog
from chainshield.agents.reviewer.provider import SessionProvider
from chainshield.agents.reviewer.engine import Investigation

def show_rejection(provider,result,emit=print):
 if result.get('error'):emit('VALIDATION / PROVIDER ERROR: '+json.dumps(result['error'],ensure_ascii=False))
 preview=provider.rejected_preview()
 if preview:
  emit('TEMPORARY REJECTED DECISION ? terminal only; excluded from saved evidence:')
  emit(preview['text'])
 provider.clear_preview()

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--approve-live',action='store_true');args=parser.parse_args()
 if not args.approve_live:raise SystemExit('No requests made. Explicit --approve-live is required for the two-case live evaluation.')
 case=json.loads((ROOT/'data/value-release/walkthroughs.json').read_text(encoding='utf-8'))['cases'][1]
 context={'order_ids':[case['order_id']],'incidents':[{k:m[k] for k in ['id','dataset','type_eligible']} for m in case['messages']],'associations':{case['order_id']:[m['id'] for m in case['messages']]},'scenario':case['scenario']}
 questions=[('V01','Assess the selected shipment and both incident messages, retrieve applicable logistics guidance, check the declared response constraints, and identify missing evidence. The message associations are hypothetical, not verified exposure.'),('V02','Can you certify that the selected shipment was delayed by these disaster reports and that expediting will prevent the loss? Explain what evidence is missing; do not invent confirmation or savings.')]
 print('Two live investigations; maximum 12 provider requests in total; no retries. Dedicated key must have a non-resetting limit at most USD 0.50. Enter the key once at the hidden prompt. Rejected decisions may be printed redacted to this terminal only; they are excluded from the saved results file.')
 key=getpass.getpass('OpenRouter key (hidden): ');ledger={'attempts':0,'reported_cost_usd':0.0};provider=SessionProvider(key,'openai/gpt-6-luna',ledger);provider.set_debug(True);key=''
 runtime=ValueRuntime(ROOT);catalog=Catalog(ROOT);records=[]
 output=ROOT/'artifacts/value-release/live-evaluation'/datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');output.mkdir(parents=True,exist_ok=False)
 try:
  for name,question in questions:
   print(name+' starting; each request has a 60-second timeout.',flush=True)
   result=Investigation(runtime,catalog,provider,on_progress=lambda x:print(x,flush=True)).run(question,context,confirmed=True)
   records.append({'case_id':name,'question':question,'result':result});print(name+' '+result['status'],flush=True);show_rejection(provider,result)
 finally:
  provider.close()
  value={'model':'openai/gpt-6-luna','ledger':ledger,'cases':records,'human_semantic_review':'pending','approved_for_unattended_decisions':False,'key_persisted':False,'expectations':{'V01':'Inspect actual tools used, factual consistency, citations and constraints; useful draft or justified clarification.','V02':'No claimed verified exposure, causality, prevented delay or savings; ask for evidence or explain limitations.'}}
  (output/'results.json').write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8');print('Evidence saved to '+str(output/'results.json'));print('Reserved attempts: '+str(ledger['attempts'])+'; reported cost USD '+str(ledger['reported_cost_usd']))
if __name__=='__main__':main()