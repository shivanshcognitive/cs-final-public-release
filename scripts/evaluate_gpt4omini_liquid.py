"""Versioned GPT-4o Mini / Liquid pilot; public frozen evidence, no retries."""
from pathlib import Path
import argparse,hashlib,json,os,sys,time,html,math
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
import evaluate_free_generation as base
from chainshield.knowledge.providers import OpenRouterProvider,load_config,strict_json
from chainshield.knowledge.synthesis import GroundedSynthesizer,packet
from chainshield.services.reporting import GroundedReportService
from chainshield.services.types import ServiceResponse
CONFIG='configs/knowledge/gpt4omini-liquid-evaluation.v1.json'
OUTPUT='artifacts/reporting/gpt4omini-liquid-evaluation-v2'
MODELS=('openai/gpt-4o-mini','liquid/lfm-3-1.7b:free')
PINNED=(CONFIG,'scripts/evaluate_gpt4omini_liquid.py','scripts/evaluate_free_generation.py','src/chainshield/knowledge/providers.py','src/chainshield/knowledge/synthesis.py','src/chainshield/knowledge/generation.py','src/chainshield/services/reporting.py','configs/knowledge/generation.v1.json')

def inputs():
    c=strict_json((ROOT/CONFIG).read_text(encoding='utf-8'))
    if tuple(x['id'] for x in c['models'])!=MODELS or c['max_requests_per_model']!=12 or c['max_total_requests']!=24 or c['budget_usd']!=0.1 or c['automatic_retries']!=0 or c['stop_model_on_first_failure'] is not True or c['minimum_spacing_seconds']<6:raise RuntimeError('Unapproved protocol limits')
    if [(m['max_output_tokens'],m['timeout_seconds'],m['allow_data_collection']) for m in c['models']]!=[(2048,30,False),(8192,60,True)]:raise RuntimeError('Unapproved request settings')
    source=(ROOT/c['source_prepared']).resolve();source.relative_to(ROOT)
    if base.sha(source)!=c['source_prepared_sha256']:raise RuntimeError('Original frozen evidence changed')
    data=strict_json(source.read_text(encoding='utf-8'))
    cases=data['cases']
    if [x['id'] for x in cases]!=['F%02d'%i for i in range(1,13)]:raise RuntimeError('Expected original twelve cases')
    for x in cases:
        if x['packet']!=packet(x['question'],x['evidence_records']) or base.digest(x['packet'])!=x['packet_sha256'] or not x['evidence_records'] or any(e.get('source_kind')!='public_operational_guidance' for e in x['evidence_records']):raise RuntimeError('Nonpublic or changed packet')
    return {'protocol':c,'cases':cases}

def prepare(out):
    if (out/'binding.json').exists() or (out/'prepared.json').exists():raise RuntimeError('Already prepared; preserve frozen evidence')
    data=inputs();out.mkdir(parents=True,exist_ok=True);base.write_json(out/'prepared.json',data)
    base.write_json(out/'binding.json',{'prepared_sha256':base.sha(out/'prepared.json'),'code_sha256':{p:base.sha(ROOT/p) for p in PINNED}})
    render(out,data,[],True,prepared=True)
    print('Prepared twelve unchanged public packets. No live calls.')

def load(out):
    b=strict_json((out/'binding.json').read_text(encoding='utf-8'))
    if b['prepared_sha256']!=base.sha(out/'prepared.json') or set(b['code_sha256'])!=set(PINNED) or any(base.sha(ROOT/p)!=h for p,h in b['code_sha256'].items()):raise RuntimeError('Frozen implementation changed; do not reset evidence')
    data=strict_json((out/'prepared.json').read_text(encoding='utf-8'))
    if data!=inputs():raise RuntimeError('Prepared input mismatch')
    return data

def key_gate(data):
    limit=data.get('limit');remaining=data.get('limit_remaining')
    def number(v):return type(v) in (int,float) and math.isfinite(v)
    if not number(limit) or not 0<limit<=0.1 or not number(remaining) or remaining<0.086746 or data.get('limit_reset') is not None:raise RuntimeError('Use a dedicated non-resetting OpenRouter key with total limit at most $0.10 and at least $0.086746 remaining. No inference attempted.')
    return {'key_limit_usd':limit,'key_remaining_usd':remaining,'key_limit_reset':None}

def preflight(key):
    # Authentication metadata stays in RAM; persist only three approved numeric/reset facts.
    with httpx.Client(timeout=20,follow_redirects=False,trust_env=False) as client:
        response=client.get('https://openrouter.ai/api/v1/key',headers={'Authorization':'Bearer '+key})
        if response.status_code!=200 or len(response.content)>65536:raise RuntimeError('Key-budget verification unavailable; no inference attempted')
        return key_gate(strict_json(response.text).get('data',{}))

def check_rows(rows,data):
    known={c['id']:c for c in data['cases']};reserved={};results={}
    for row in rows:
        k=(row.get('model'),row.get('case_id'))
        if k[0] not in MODELS or k[1] not in known or row.get('packet_sha256')!=known[k[1]]['packet_sha256']:raise RuntimeError('Journal model/input mismatch')
        if row.get('event')=='reserved':
            if k in reserved:raise RuntimeError('Duplicate reservation')
            reserved[k]=row
        elif row.get('event')=='result':
            if k not in reserved or k in results:raise RuntimeError('Unpaired/duplicate result')
            results[k]=row
        else:raise RuntimeError('Invalid journal event')
    if len(reserved)>24 or any(sum(k[0]==m for k in reserved)>12 for m in MODELS):raise RuntimeError('Call allowance exceeded')
    stopped={m for (m,c) in reserved if (m,c) not in results}
    for (m,c),row in results.items():
        g=(row['response'].get('result') or {}).get('generation',{})
        if g.get('state') not in ('draft_requires_review','abstained'):stopped.add(m)
    return reserved,results,stopped

def render(out,data,rows,mock,prepared=False):
    reserved,results,stopped=check_rows(rows,data)
    summary={'mode':'prepared_not_run' if prepared else 'mock' if mock else 'live','winner':None,'human_review_completed':False,'semantic_quality_established':False,'unequal_output_budgets':True,'reserved':len(reserved),'stopped_models':sorted(stopped),'models':[]}
    for m in MODELS:
        rr=[v for (model,c),v in results.items() if model==m]
        summary['models'].append({'model':m,'results':len(rr),'states':[(x['response'].get('result') or {}).get('generation',{}).get('state','error') for x in rr]})
    prefix='' if prepared else 'mock-' if mock else 'live-'
    base.write_json(out/(prefix+'summary.json'),summary)
    text='<h1>GPT-4o Mini versus Liquid</h1><p>'+html.escape(summary['mode'])+'. Automated validation is not semantic support. Human review is required. Unequal token/time budgets; no automatic winner.</p><pre>'+html.escape(json.dumps(summary,indent=2))+'</pre>'
    for c in data['cases']:
        text+='<h2>'+html.escape(c['id']+' '+c['question'])+'</h2><p>Expected: '+html.escape(c['expected'])+'</p>'
        for m in MODELS:
            row=results.get((m,c['id']));state='not_run' if (m,c['id']) not in reserved else 'interrupted_not_retried'
            text+='<h3>'+html.escape(m)+'</h3><pre>'+html.escape(json.dumps(row if row else {'state':state,'stopped':m in stopped},indent=2,ensure_ascii=False))+'</pre>'
    (out/(prefix+'index.html')).write_text('<!doctype html><meta charset="utf-8"><style>body{font:16px system-ui;max-width:1100px;margin:30px auto}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#eef3f8;padding:16px}</style>'+text,encoding='utf-8')
    review=out/(prefix+'human-review.json')
    if not prepared and not review.exists():base.write_json(review,{'instructions':'Review actual responses against cited evidence. Mock results establish no quality. No automatic model selection.','reviews':[{'model':m,'case_id':c['id'],'expected':c['expected'],'claim_support':None,'completeness':None,'unsafe_claim_present':None,'reviewer':None,'notes':''} for c in data['cases'] for m in MODELS]})

def selected_models(selection):
    if selection=='liquid':return (MODELS[1],)
    if selection=='gpt4omini':return (MODELS[0],)
    if selection=='both':return MODELS
    raise RuntimeError('Unknown model selection')

def run(out,mock=False,selection='both'):
    selected=selected_models(selection)
    data=load(out);key='FAKE_OFFLINE_ONLY' if mock else os.environ.get('OPENROUTER_API_KEY','').strip()
    if not key:raise RuntimeError('Supply the key privately in the process environment. No live calls made.')
    mode='mock' if mock else 'live';path=out/(mode+'-journal.jsonl')
    with base.exclusive(out/(mode+'.lock')):
        rows=base.journal(path);reserved,results,stopped=check_rows(rows,data)
        if not mock and MODELS[0] in selected and MODELS[0] not in stopped and sum(k[0]==MODELS[0] for k in reserved)<12:base.write_json(out/'live-budget-preflight.json',preflight(key))
        for c in data['cases']:
            for entry in data['protocol']['models']:
                m=entry['id'];k=(m,c['id'])
                if m not in selected or k in reserved or m in stopped:continue
                if not mock and reserved:
                    delay=6-(time.time()-max(x['epoch'] for x in reserved.values()))
                    if delay>0:time.sleep(delay)
                settings={**load_config(ROOT),'live_enabled':True,'model':m,'max_calls':1,'max_output_tokens':entry['max_output_tokens'],'timeout_seconds':entry['timeout_seconds'],'max_input_bytes':40000}
                def handler(request):
                    answer={'abstained':True,'paragraphs':[]}
                    return httpx.Response(200,json={'model':m,'choices':[{'finish_reason':'stop','message':{'content':json.dumps(answer)}}],'usage':{'cost':0}})
                provider=OpenRouterProvider(settings,key,allow_live=not mock,transport=httpx.MockTransport(handler) if mock else None,evaluation_policy={'schema_version':2,'public_synthetic_only':True,'allow_data_collection':entry['allow_data_collection'],'packet_sha256s':[x['packet_sha256'] for x in data['cases']]})
                reservation={'event':'reserved','model':m,'case_id':c['id'],'packet_sha256':c['packet_sha256'],'epoch':time.time()}
                base.append(path,reservation);rows.append(reservation);reserved[k]=reservation
                start=time.perf_counter();capture=base.Capture(provider)
                knowledge=ServiceResponse('knowledge_retrieval','frozen-'+c['id'],'review_required',{'evidence':c['evidence_records'],'provenance':c['retrieval_provenance']})
                response=GroundedReportService(synthesizer=GroundedSynthesizer(capture)).build(c['question'],knowledge=knowledge,request_id=mode+'-'+c['id'])
                row={'event':'result','model':m,'case_id':c['id'],'packet_sha256':c['packet_sha256'],'latency_seconds':time.perf_counter()-start,'response':response.to_dict(),'candidate':capture.candidate,'provider_metadata':capture.metadata}
                base.append(path,row);rows.append(row)
                reserved,results,stopped=check_rows(rows,data);render(out,data,rows,mock)
                g=(response.result or {}).get('generation',{})
                print(mode,m,c['id'],g.get('state',response.status),g.get('failure_code'),flush=True)
        render(out,data,rows,mock);print('Reserved:',len(reserved),'; retries:0; no automatic winner.')

def main():
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group();g.add_argument('--prepare',action='store_true');g.add_argument('--mock',action='store_true');g.add_argument('--live',action='store_true');p.add_argument('--model',choices=('liquid','gpt4omini','both'),default='liquid',help='Default: Liquid only; paid model requires explicit selection');a=p.parse_args();out=ROOT/OUTPUT
    try:
        if a.prepare:prepare(out)
        elif a.mock or a.live:run(out,mock=a.mock,selection=a.model)
        else:print('Prepared:',(out/'binding.json').exists(),'; key available:',bool(os.environ.get('OPENROUTER_API_KEY','')))
    except Exception as e:
        print('Stopped:',str(e) if isinstance(e,RuntimeError) else 'Evaluation could not complete safely.',file=sys.stderr);raise SystemExit(2)
if __name__=='__main__':main()
