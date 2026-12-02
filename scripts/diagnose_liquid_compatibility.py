"""Two distinct Liquid compatibility probes; never persists raw reasoning/errors."""
from pathlib import Path
import argparse,json,sys,os,time,html
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
import evaluate_free_generation as base
from chainshield.knowledge.providers import ENDPOINT,SYSTEM,strict_json,response_diagnostics,error_category
from chainshield.knowledge.synthesis import SCHEMA,packet,validate_synthesis
from chainshield.services.types import ServiceFault
CONFIG='configs/knowledge/liquid-compatibility-diagnostic.v1.json'
OUTPUT='artifacts/reporting/liquid-compatibility-diagnostic-v1'
PINNED=(CONFIG,'scripts/diagnose_liquid_compatibility.py','scripts/evaluate_free_generation.py','src/chainshield/knowledge/providers.py','src/chainshield/knowledge/synthesis.py','src/chainshield/knowledge/generation.py')
MODEL='liquid/lfm-3-1.7b:free'

def inputs():
    c=strict_json((ROOT/CONFIG).read_text(encoding='utf-8'))
    expected={'schema_version':1,'model':MODEL,'maximum_requests':2,'automatic_retries':0,'max_output_tokens':8192,'timeout_seconds':60,'minimum_spacing_seconds':6,'source_prepared':'artifacts/reporting/free-comparison-v1/prepared.json','source_sha256':c.get('source_sha256'),'public_synthetic_only':True,'allow_data_collection':True,'response_format':'omitted','paid_fallbacks':False,'probe_ids':['READY','F01_PROMPT_JSON']}
    if c!=expected:raise RuntimeError('Unapproved diagnostic protocol')
    source=ROOT/c['source_prepared']
    if base.sha(source)!=c['source_sha256']:raise RuntimeError('Original evidence changed')
    case=strict_json(source.read_text(encoding='utf-8'))['cases'][0]
    if case['id']!='F01' or case['packet']!=packet(case['question'],case['evidence_records']) or base.digest(case['packet'])!=case['packet_sha256'] or any(e['source_kind']!='public_operational_guidance' for e in case['evidence_records']):raise RuntimeError('Expected unchanged public F01 packet')
    common={'model':MODEL,'max_tokens':8192,'stream':False,'provider':{'require_parameters':True,'allow_fallbacks':False,'data_collection':'allow','max_price':{'prompt':0,'completion':0,'request':0}}}
    probes=[{'id':'READY','request':{**common,'messages':[{'role':'user','content':'Reply with exactly READY and nothing else.'}]}},
        {'id':'F01_PROMPT_JSON','request':{**common,'messages':[{'role':'system','content':SYSTEM+' Return one JSON object, no Markdown fences. Required JSON schema: '+json.dumps(SCHEMA,separators=(',',':'))},{'role':'user','content':json.dumps(case['packet'],ensure_ascii=False)}]}}]
    for p in probes:
        if len(base.canonical(p['request']))>40000:raise RuntimeError('Request byte limit exceeded')
        p['request_sha256']=base.digest(p['request'])
    return {'protocol':c,'case':case,'probes':probes}

def prepare(out):
    if (out/'prepared.json').exists() or (out/'binding.json').exists():raise RuntimeError('Already prepared; do not overwrite')
    d=inputs();out.mkdir(parents=True,exist_ok=True);base.write_json(out/'prepared.json',d)
    base.write_json(out/'binding.json',{'prepared_sha256':base.sha(out/'prepared.json'),'code_sha256':{p:base.sha(ROOT/p) for p in PINNED}})
    render(out,[],False,prepared=True);print('Prepared two distinct probes; no live calls.')

def load(out):
    b=strict_json((out/'binding.json').read_text(encoding='utf-8'))
    if base.sha(out/'prepared.json')!=b['prepared_sha256'] or set(b['code_sha256'])!=set(PINNED) or any(base.sha(ROOT/p)!=h for p,h in b['code_sha256'].items()):raise RuntimeError('Frozen diagnostic implementation/input changed')
    d=strict_json((out/'prepared.json').read_text(encoding='utf-8'))
    if d!=inputs():raise RuntimeError('Prepared protocol mismatch')
    return d

def inspect_response(outer,status,probe,case):
    details=response_diagnostics(outer,status)
    def failed(code,category):return {'state':'failed','failure_code':code,'diagnostics':{**details,'category':category}}
    if status!=200:return failed('PROVIDER_HTTP',error_category(outer,status))
    if not isinstance(outer,dict) or outer.get('error'):return failed('PROVIDER_RESPONSE','upstream_error')
    if outer.get('model') not in (MODEL,MODEL.removesuffix(':free')):return failed('PROVIDER_MODEL_MISMATCH','unknown')
    if details.get('reported_cost_usd',0)>0:return failed('PROVIDER_NONZERO_COST','nonzero_cost')
    choices=outer.get('choices');choice=choices[0] if isinstance(choices,list) and len(choices)==1 and isinstance(choices[0],dict) else {}
    message=choice.get('message');message=message if isinstance(message,dict) else {}
    if choice.get('finish_reason')!='stop' or choice.get('error') or message.get('tool_calls') or message.get('refusal'):
        return failed('PROVIDER_INCOMPLETE','token_limit' if choice.get('finish_reason')=='length' else 'incomplete_response')
    content=message.get('content')
    if not isinstance(content,str) or not content.strip():return failed('PROVIDER_EMPTY','malformed_response')
    if probe=='READY':return {'state':'ready_match' if content.strip()=='READY' else 'ready_mismatch','exact_ready':content.strip()=='READY','diagnostics':{**details,'category':'complete'}}
    try:
        candidate=strict_json(content);validated=validate_synthesis(candidate,case['evidence_records'])
    except ServiceFault as e:return failed(e.code,'malformed_response')
    except Exception:return failed('JSON_PARSE','malformed_response')
    return {'state':'abstained' if validated['abstained'] else 'draft_requires_review','synthesis':validated,'diagnostics':{**details,'category':'complete'},'semantic_support_verified':False}

def send(probe,case,key,transport=None):
    if transport is not None and not isinstance(transport,httpx.MockTransport):raise ValueError('Only MockTransport supported')
    if not key or any(ord(x)<33 or ord(x)>126 for x in key):raise RuntimeError('Invalid privately supplied credential')
    try:
        with httpx.Client(timeout=60,trust_env=False,follow_redirects=False,transport=transport) as client:
            with client.stream('POST',ENDPOINT,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},content=base.canonical(probe['request'])) as response:
                raw=bytearray()
                for block in response.iter_bytes():
                    raw.extend(block)
                    if len(raw)>131072:return {'state':'failed','failure_code':'RESPONSE_LIMIT','diagnostics':{'http_status':response.status_code,'category':'response_limit'}}
                try:outer=strict_json(raw.decode('utf-8'))
                except Exception:outer=None
                return inspect_response(outer,response.status_code,probe['id'],case)
    except httpx.TimeoutException:return {'state':'failed','failure_code':'TIMEOUT','diagnostics':{'category':'timeout'}}
    except httpx.HTTPError:return {'state':'failed','failure_code':'NETWORK','diagnostics':{'category':'network_error'}}

def check_rows(rows,data):
    known={p['id']:p['request_sha256'] for p in data['probes']};reserved={};finished={}
    for row in rows:
        p=row.get('probe_id')
        if p not in known or row.get('request_sha256')!=known[p] or row.get('model')!=MODEL:raise RuntimeError('Journal input mismatch')
        if row.get('event')=='reserved':
            if p in reserved:raise RuntimeError('Duplicate reservation')
            reserved[p]=row
        elif row.get('event')=='result':
            if p not in reserved or p in finished:raise RuntimeError('Unpaired/duplicate result')
            finished[p]=row
        else:raise RuntimeError('Unknown journal event')
    return reserved,finished

def render(out,rows,mock,prepared=False):
    result={'mode':'prepared_not_run' if prepared else 'mock' if mock else 'live','results':[r for r in rows if r['event']=='result'],'maximum_requests':2,'automatic_retries':0,'semantic_quality_established':False,'root_cause_proven':False,'winner':None}
    prefix='' if prepared else 'mock-' if mock else 'live-';base.write_json(out/(prefix+'summary.json'),result)
    (out/(prefix+'index.html')).write_text('<!doctype html><meta charset="utf-8"><style>body{font:16px system-ui;max-width:1100px;margin:30px auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>Liquid compatibility diagnostic</h1><p>Two distinct probes. API JSON schema omitted; local guidance validation retained. No automatic root-cause conclusion, model selection or application change. Mock answers are fixtures.</p><pre>'+html.escape(json.dumps(result,indent=2,ensure_ascii=False))+'</pre>',encoding='utf-8')

def run(out,mock=False):
    d=load(out);key='FAKE_NOT_LIVE' if mock else os.environ.get('OPENROUTER_API_KEY','').strip()
    if not key:raise RuntimeError('Privately supplied key unavailable; no inference attempted')
    mode='mock' if mock else 'live';path=out/(mode+'-journal.jsonl')
    with base.exclusive(out/(mode+'.lock')):
        rows=base.journal(path);reserved,finished=check_rows(rows,d)
        if set(reserved)-set(finished):raise RuntimeError('Interrupted reservation consumed; stop and review, never retry')
        fatal={'authentication','credit','rate_limit','forbidden','nonzero_cost'}
        if any(r['result'].get('diagnostics',{}).get('category') in fatal for r in finished.values()):raise RuntimeError('Prior account/cost failure; no further requests')
        for p in d['probes']:
            if p['id'] in reserved:continue
            if not mock and reserved:
                delay=6-(time.time()-max(r['epoch'] for r in reserved.values()))
                if delay>0:time.sleep(delay)
            row={'event':'reserved','model':MODEL,'probe_id':p['id'],'request_sha256':p['request_sha256'],'epoch':time.time()}
            base.append(path,row);rows.append(row);reserved[p['id']]=row
            def handler(request):
                content='READY' if p['id']=='READY' else '{"abstained":true,"paragraphs":[]}'
                return httpx.Response(200,json={'model':MODEL,'choices':[{'finish_reason':'stop','message':{'content':content}}],'usage':{'cost':0}})
            start=time.perf_counter();result=send(p,d['case'],key,httpx.MockTransport(handler) if mock else None)
            row={'event':'result','model':MODEL,'probe_id':p['id'],'request_sha256':p['request_sha256'],'latency_seconds':time.perf_counter()-start,'result':result}
            base.append(path,row);rows.append(row);render(out,rows,mock)
            print(mode,p['id'],result['state'],result.get('failure_code'),json.dumps(result.get('diagnostics',{}),sort_keys=True),flush=True)
            if result.get('diagnostics',{}).get('category') in fatal:break
        render(out,rows,mock);print('Consumed reservations:',len(reserved),'; retries:0. Prior failed comparisons unchanged.')

def main():
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group();g.add_argument('--prepare',action='store_true');g.add_argument('--mock',action='store_true');g.add_argument('--live',action='store_true');a=p.parse_args();out=ROOT/OUTPUT
    try:
        if a.prepare:prepare(out)
        elif a.mock or a.live:run(out,mock=a.mock)
        else:print('Prepared:',(out/'binding.json').exists(),'; live reservations file:',(out/'live-journal.jsonl').exists())
    except Exception as e:
        print('Stopped:',str(e) if isinstance(e,RuntimeError) else 'Diagnostic stopped safely; no automatic retry.',file=sys.stderr);raise SystemExit(2)
if __name__=='__main__':main()
