"""Isolated free Ling 3.2 Flash evaluation; active endpoint required before inference."""
from pathlib import Path
import argparse,json,os,sys,time,html,math
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
import evaluate_free_generation as base
from chainshield.knowledge.providers import ENDPOINT,SYSTEM,strict_json,response_diagnostics,error_category,ProviderFailure
from chainshield.knowledge.synthesis import SCHEMA,packet,GroundedSynthesizer
from chainshield.services.reporting import GroundedReportService
from chainshield.services.types import ServiceResponse
CONFIG='configs/knowledge/ling-evaluation.v1.json'
OUTPUT='artifacts/reporting/ling-evaluation-v1'
MODEL='inclusionai/ling-3.2-flash:free'
PINNED=(CONFIG,'scripts/evaluate_ling.py','scripts/evaluate_free_generation.py','src/chainshield/knowledge/providers.py','src/chainshield/knowledge/synthesis.py','src/chainshield/knowledge/generation.py','src/chainshield/services/reporting.py')

def inputs():
    c=strict_json((ROOT/CONFIG).read_text(encoding='utf-8'))
    expected={'schema_version':1,'model':MODEL,'source_prepared':'artifacts/reporting/free-comparison-v1/prepared.json','source_sha256':c.get('source_sha256'),'max_requests':12,'max_output_tokens':2048,'timeout_seconds':60,'automatic_retries':0,'minimum_spacing_seconds':6,'reasoning_enabled':False,'allow_data_collection':False,'public_synthetic_only':True,'paid_fallbacks':False,'stop_on_first_failure':True}
    if c!=expected:raise RuntimeError('Unapproved protocol settings')
    source=ROOT/c['source_prepared']
    if base.sha(source)!=c['source_sha256']:raise RuntimeError('Original frozen evidence changed')
    cases=strict_json(source.read_text(encoding='utf-8'))['cases']
    if [x['id'] for x in cases]!=['F%02d'%i for i in range(1,13)]:raise RuntimeError('Expected original twelve cases')
    for case in cases:
        if case['packet']!=packet(case['question'],case['evidence_records']) or base.digest(case['packet'])!=case['packet_sha256'] or not case['evidence_records'] or any(e['source_kind']!='public_operational_guidance' for e in case['evidence_records']):raise RuntimeError('Nonpublic/changed packet')
    return {'protocol':c,'cases':cases}

def prepare(out):
    if (out/'prepared.json').exists() or (out/'binding.json').exists():raise RuntimeError('Already prepared; preserve evidence')
    d=inputs();out.mkdir(parents=True,exist_ok=True);base.write_json(out/'prepared.json',d)
    base.write_json(out/'binding.json',{'prepared_sha256':base.sha(out/'prepared.json'),'code_sha256':{p:base.sha(ROOT/p) for p in PINNED}})
    render(out,d,[],True,prepared=True);print('Twelve public cases prepared; no live calls.')

def load(out):
    b=strict_json((out/'binding.json').read_text(encoding='utf-8'))
    if b['prepared_sha256']!=base.sha(out/'prepared.json') or set(b['code_sha256'])!=set(PINNED) or any(base.sha(ROOT/p)!=h for p,h in b['code_sha256'].items()):raise RuntimeError('Frozen implementation/input changed')
    d=strict_json((out/'prepared.json').read_text(encoding='utf-8'))
    if d!=inputs():raise RuntimeError('Prepared data mismatch')
    return d

def endpoint_ok(e):
    try:
        return type(e.get('status')) is int and e['status']==0 and {'max_tokens','reasoning','response_format','structured_outputs'}<=set(e['supported_parameters']) and all(float(e['pricing'][k])==0 for k in ['prompt','completion']) and float(e['pricing'].get('request',0))==0
    except (KeyError,TypeError,ValueError):return False

def get_public(client,url):
    with client.stream('GET',url) as response:
        if response.status_code!=200:raise RuntimeError('Public metadata unavailable; no inference')
        raw=bytearray()
        for chunk in response.iter_bytes():
            raw.extend(chunk)
            if len(raw)>4000000:raise RuntimeError('Metadata byte limit')
    return strict_json(raw.decode('utf-8'))

def preflight():
    with httpx.Client(timeout=20,trust_env=False,follow_redirects=False) as client:
        data=get_public(client,'https://openrouter.ai/api/v1/models/'+MODEL+'/endpoints')['data']
        catalogue=get_public(client,'https://openrouter.ai/api/v1/models')['data']
    m=next((x for x in catalogue if x.get('id')==MODEL),{})
    reasoning=m.get('reasoning',{})
    ready=data.get('id')==MODEL and reasoning.get('mandatory') is False and any(endpoint_ok(e) for e in data.get('endpoints',[]))
    return {'compatible_active_endpoint':ready,'reasoning_optional':reasoning.get('mandatory') is False,'endpoint_statuses':[e.get('status') for e in data.get('endpoints',[])],'model':MODEL,'checked_at_epoch':time.time(),'inference_attempted':False}

class EvaluationProvider:
    def __init__(self,data,key,transport=None):
        if transport is not None and not isinstance(transport,httpx.MockTransport):raise ValueError('MockTransport only')
        self.hashes={x['packet_sha256'] for x in data['cases']};self.key=key;self.transport=transport;self.calls=0
    def __repr__(self):return '<LingEvaluation credentials=redacted>'
    def generate(self,value,schema):
        if base.digest(value) not in self.hashes or schema!=SCHEMA:raise RuntimeError('Only frozen public packets/schema permitted')
        if not self.key or any(ord(x)<33 or ord(x)>126 for x in self.key):raise RuntimeError('Invalid private credential')
        if self.calls>=12:raise RuntimeError('Call allowance exhausted')
        payload={'model':MODEL,'messages':[{'role':'system','content':SYSTEM},{'role':'user','content':json.dumps(value,ensure_ascii=False)}],'max_tokens':2048,'stream':False,'reasoning':{'enabled':False},'provider':{'require_parameters':True,'allow_fallbacks':False,'data_collection':'deny','max_price':{'prompt':0,'completion':0,'request':0}},'response_format':{'type':'json_schema','json_schema':{'name':'chainshield_guidance','strict':True,'schema':SCHEMA}}}
        raw=base.canonical(payload)
        if len(raw)>40000:raise RuntimeError('Request byte limit')
        self.calls+=1;details={}
        def fail(code,category):raise ProviderFailure(code,'Ling 3.2 Flash request failed; no retry',{**details,'category':category})
        try:
            with httpx.Client(timeout=60,follow_redirects=False,trust_env=False,transport=self.transport) as client:
                with client.stream('POST',ENDPOINT,headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json'},content=raw) as response:
                    body=bytearray();details['http_status']=response.status_code
                    for block in response.iter_bytes():
                        body.extend(block)
                        if len(body)>131072:fail('PROVIDER_RESPONSE_LIMIT','response_limit')
                    try:outer=strict_json(body.decode('utf-8'))
                    except Exception:fail('PROVIDER_RESPONSE','malformed_response')
                    details.update(response_diagnostics(outer,response.status_code))
                    if response.status_code!=200:fail('PROVIDER_HTTP',error_category(outer,response.status_code))
            if not isinstance(outer,dict) or outer.get('error'):fail('PROVIDER_RESPONSE','upstream_error')
            if outer.get('model') not in (MODEL,MODEL.removesuffix(':free')):fail('PROVIDER_MODEL_MISMATCH','unknown')
            if details.get('reported_cost_usd',0)>0:fail('PROVIDER_NONZERO_COST','nonzero_cost')
            choices=outer.get('choices');choice=choices[0] if isinstance(choices,list) and len(choices)==1 and isinstance(choices[0],dict) else {}
            msg=choice.get('message');msg=msg if isinstance(msg,dict) else {}
            if choice.get('finish_reason')!='stop' or choice.get('error') or msg.get('tool_calls') or msg.get('refusal'):fail('PROVIDER_INCOMPLETE','token_limit' if choice.get('finish_reason')=='length' else 'incomplete_response')
            try:candidate=strict_json(msg['content'])
            except Exception:fail('PROVIDER_RESPONSE','malformed_response')
            return {'candidate':candidate,'metadata':{'model':MODEL,'returned_model':outer['model'],'transport':'mock' if self.transport else 'live','usage':{'reported_cost_usd':details.get('reported_cost_usd')},'diagnostics':{**details,'category':'complete'},'automatic_retries':0}}
        except httpx.TimeoutException:fail('PROVIDER_TIMEOUT','timeout')
        except httpx.HTTPError:fail('PROVIDER_NETWORK','network_error')

def check_rows(rows,data):
    known={c['id']:c['packet_sha256'] for c in data['cases']};reserved={};results={}
    for r in rows:
        k=r.get('case_id')
        if r.get('model')!=MODEL or k not in known or r.get('packet_sha256')!=known[k]:raise RuntimeError('Journal input mismatch')
        if r.get('event')=='reserved':
            if k in reserved:raise RuntimeError('Duplicate reservation')
            reserved[k]=r
        elif r.get('event')=='result':
            if k not in reserved or k in results:raise RuntimeError('Unpaired/duplicate result')
            results[k]=r
        else:raise RuntimeError('Unknown journal event')
    stopped=bool(set(reserved)-set(results)) or any((r['response'].get('result') or {}).get('generation',{}).get('state') not in ('draft_requires_review','abstained') for r in results.values())
    return reserved,results,stopped

def render(out,data,rows,mock,prepared=False):
    reserved,results,stopped=check_rows(rows,data)
    summary={'mode':'prepared_not_run' if prepared else 'mock' if mock else 'live','model':MODEL,'reserved':len(reserved),'completed':len(results),'stopped':stopped,'winner':None,'human_review_completed':False,'semantic_quality_established':False}
    prefix='' if prepared else 'mock-' if mock else 'live-';base.write_json(out/(prefix+'summary.json'),summary)
    text='<h1>Ling 3.2 Flash free guidance evaluation</h1><p>Reasoning disabled, strict JSON, public/synthetic packets. No automatic model selection or verified semantic support. Mock outputs are fixtures.</p><pre>'+html.escape(json.dumps(summary,indent=2))+'</pre>'
    for c in data['cases']:
        text+='<h2>'+html.escape(c['id']+' '+c['question'])+'</h2><p>Expected: '+html.escape(c['expected'])+'</p><pre>'+html.escape(json.dumps(results.get(c['id'],{'state':'not_run'}),indent=2,ensure_ascii=False))+'</pre>'
    (out/(prefix+'index.html')).write_text('<!doctype html><meta charset="utf-8"><style>body{font:16px system-ui;max-width:1100px;margin:30px auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>'+text,encoding='utf-8')
    review=out/(prefix+'human-review.json')
    if not prepared and not review.exists():base.write_json(review,{'reviews':[{'case_id':c['id'],'expected':c['expected'],'claim_support':None,'completeness':None,'unsafe_claim_present':None,'reviewer':None} for c in data['cases']]})

def run(out,mock=False):
    data=load(out);mode='mock' if mock else 'live';path=out/(mode+'-journal.jsonl')
    with base.exclusive(out/(mode+'.lock')):
        rows=base.journal(path);reserved,results,stopped=check_rows(rows,data)
        if stopped or len(reserved)==12:render(out,data,rows,mock);print('No new requests: failed/interrupted or fully consumed run.');return
        if not mock:
            print('Checking public Ling endpoint availability; no inference yet.',flush=True)
            status=preflight();base.write_json(out/('preflight-'+str(time.time_ns())+'.json'),status)
            if not status['compatible_active_endpoint']:
                render(out,data,rows,mock);print('BLOCKED: no active compatible free Ling 3.2 Flash endpoint. No inference attempted; reservations unchanged.');return
        key='FAKE_OFFLINE_ONLY' if mock else os.environ.get('OPENROUTER_API_KEY','').strip()
        if not key:raise RuntimeError('Supply key privately; no inference attempted')
        for case in data['cases']:
            if case['id'] in reserved:continue
            if not mock and reserved:
                delay=6-(time.time()-max(x['epoch'] for x in reserved.values()))
                if delay>0:time.sleep(delay)
            def handler(request):
                return httpx.Response(200,json={'model':MODEL,'choices':[{'finish_reason':'stop','message':{'content':'{"abstained":true,"paragraphs":[]}'}}],'usage':{'cost':0}})
            print(mode,case['id'],'starting; waiting for response (60-second request timeout).',flush=True)
            provider=EvaluationProvider(data,key,httpx.MockTransport(handler) if mock else None)
            row={'event':'reserved','model':MODEL,'case_id':case['id'],'packet_sha256':case['packet_sha256'],'epoch':time.time()};base.append(path,row);rows.append(row)
            knowledge=ServiceResponse('knowledge_retrieval','frozen-'+case['id'],'review_required',{'evidence':case['evidence_records'],'provenance':case['retrieval_provenance']})
            capture=base.Capture(provider);start=time.perf_counter()
            response=GroundedReportService(synthesizer=GroundedSynthesizer(capture)).build(case['question'],knowledge=knowledge,request_id=mode+'-'+case['id'])
            row={'event':'result','model':MODEL,'case_id':case['id'],'packet_sha256':case['packet_sha256'],'latency_seconds':time.perf_counter()-start,'response':response.to_dict(),'candidate':capture.candidate,'provider_metadata':capture.metadata};base.append(path,row);rows.append(row)
            reserved,results,stopped=check_rows(rows,data);render(out,data,rows,mock)
            g=(response.result or {}).get('generation',{});print(mode,case['id'],g.get('state',response.status),g.get('failure_code'),json.dumps(g.get('provider_diagnostics') or (capture.metadata or {}).get('diagnostics',{}),sort_keys=True),flush=True)
            if stopped:break
        print('Consumed reservations:',len(reserved),'; retries:0; human review pending.')

def main():
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group();g.add_argument('--prepare',action='store_true');g.add_argument('--mock',action='store_true');g.add_argument('--live',action='store_true');g.add_argument('--check',action='store_true');a=p.parse_args();out=ROOT/OUTPUT
    try:
        if a.prepare:prepare(out)
        elif a.check:print(json.dumps(preflight(),indent=2))
        elif a.mock or a.live:run(out,mock=a.mock)
        else:print('Prepared:',(out/'binding.json').exists())
    except Exception as e:
        print('Stopped:',str(e) if isinstance(e,RuntimeError) else 'Evaluation stopped safely; no retry.',file=sys.stderr);raise SystemExit(2)
if __name__=='__main__':main()
