"""Isolated capped GPT-6 Luna evaluation; active endpoint required before inference."""
from pathlib import Path
import argparse,json,os,sys,time,html,math
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
import evaluate_free_generation as base
from chainshield.knowledge.providers import ENDPOINT,SYSTEM as BASE_SYSTEM,strict_json,response_diagnostics,error_category,ProviderFailure
from chainshield.knowledge.synthesis import SCHEMA,packet,GroundedSynthesizer
from chainshield.services.reporting import GroundedReportService
from chainshield.services.types import ServiceResponse
CONFIG='configs/knowledge/luna-acceptance.v1.json'
OUTPUT='artifacts/reporting/luna-acceptance-v1'
MODEL='openai/gpt-6-luna'
PROMPT_REVISION='paragraph-support-and-source-qualifiers-v3'
CONTRACT_INSTRUCTIONS=(
    '\nOutput contract requirements:\n'
    '1. If the evidence is insufficient, set abstained to true and paragraphs to []. '
    'An abstention must contain no paragraphs, explanation or supports. '
    'If abstained is false, return one to six cited paragraphs.\n'
    '2. Every support quote must be one unchanged, contiguous substring of the text field '
    'of the evidence record with that citation_id. Copy it verbatim, preserving all '
    'line breaks, spaces, punctuation and hyphens, including line-end hyphenation. '
    'Do not combine disjoint passages into one quote or repair source wording. '
    'Use shorter contiguous quotations where necessary.\n'
    '3. Every number or percentage written in a paragraph must occur in that same '
    'paragraphs support quotations. Quote the actual numeric statement, including '
    'its qualifications, or omit the number. Do not add numbered list labels inside paragraph text.'
)
CONTENT_INSTRUCTIONS=(
    '\nContent support requirements:\n'
    '4. Preserve the source qualifications, scope, uncertainty and exceptions. '
    'Do not broaden a qualified statement into a general recommendation or turn '
    'guidance into a mandatory rule.\n'
    '5. Each operational claim in a paragraph must be supported by that same '
    'paragraphs own quotations, not just another paragraph or unquoted source text. '
    'Omit claims whose supporting passages have not been quoted. '
    'Retain necessary source conditions and limits when paraphrasing.'
)
SYSTEM=BASE_SYSTEM+CONTRACT_INSTRUCTIONS+CONTENT_INSTRUCTIONS

PINNED=(CONFIG,'scripts/validate_luna_acceptance.py','scripts/evaluate_free_generation.py','src/chainshield/knowledge/providers.py','src/chainshield/knowledge/synthesis.py','src/chainshield/knowledge/generation.py','src/chainshield/services/reporting.py')

def protocol():
    c=strict_json((ROOT/CONFIG).read_text(encoding='utf-8'))
    if c.get('model')!=MODEL or c.get('acceptance_version')!=1 or c.get('prompt_revision')!=PROMPT_REVISION or c.get('max_requests')!=15 or c.get('budget_usd')!=0.5 or c.get('per_request_reservation_usd')!=0.01 or c.get('automatic_retries')!=0 or c.get('max_output_tokens')!=2048 or c.get('timeout_seconds')!=60 or c.get('minimum_spacing_seconds')!=6 or c.get('reasoning_enabled') is not False or c.get('reasoning_effort')!='none' or c.get('allow_data_collection') is not False or c.get('public_synthetic_only') is not True or c.get('paid_fallbacks') is not False or c.get('provider_only')!=['openai'] or c.get('max_price_per_million')!={'prompt':0.1,'completion':0.5,'request':0} or c.get('stop_on_provider_failure') is not True or c.get('continue_after_validation_rejection') is not True:
        raise RuntimeError('Unapproved acceptance protocol')
    if [x['id'] for x in c['cases']]!=['R03','R04','R07']+['N%02d'%i for i in range(1,13)]:raise RuntimeError('Expected three regressions and twelve new questions')
    for collection in ('preserved_v1_sha256','retrieval_bindings_sha256'):
        for rel,value in c[collection].items():
            p=(ROOT/rel).resolve();p.relative_to(ROOT)
            if base.sha(p)!=value:raise RuntimeError('Historical evidence, validators or retrieval bindings changed')
    if base.sha(ROOT/c['source_prepared'])!=c['source_sha256']:raise RuntimeError('Original input binding changed')
    return c

def inputs():
    c=protocol();source=strict_json((ROOT/c['source_prepared']).read_text(encoding='utf-8'));original={x['id']:x for x in source['cases']}
    existing=ROOT/OUTPUT/'prepared.json'
    if existing.exists():
        data=strict_json(existing.read_text(encoding='utf-8'))
        if data.get('protocol')!=c or len(data.get('cases',[]))!=15:raise RuntimeError('Prepared acceptance protocol mismatch')
    else:
        from chainshield.knowledge.service import KnowledgeService
        service=KnowledgeService.for_guidance(ROOT);cases=[]
        old_questions={x['question'].casefold().strip() for x in source['cases']}
        for spec in c['cases']:
            if spec['group']=='regression':
                old=original[spec['source_case_id']]
                case={**old,**spec}
            else:
                if spec['question'].casefold().strip() in old_questions:raise RuntimeError('New question repeats development question')
                response=service.retrieve_guidance(spec['question'],source_scope='operational_guidance',request_id='acceptance-prepare-'+spec['id'])
                if response.error or not response.result or not response.result['evidence']:raise RuntimeError('Retrieval failed during acceptance preparation')
                evidence=response.result['evidence'];value=packet(spec['question'],evidence)
                case={**spec,'packet':value,'packet_sha256':base.digest(value),'evidence_records':evidence,'retrieval_provenance':response.result['provenance']}
            cases.append(case)
        data={'protocol':c,'cases':cases}
    for spec,case in zip(c['cases'],data['cases']):
        if any(case.get(k)!=v for k,v in spec.items()) or case['packet']!=packet(case['question'],case['evidence_records']) or base.digest(case['packet'])!=case['packet_sha256'] or not case['evidence_records'] or any(e.get('source_kind')!='public_operational_guidance' for e in case['evidence_records']):raise RuntimeError('Changed or nonpublic acceptance packet')
        if spec['group']=='regression' and any(case[k]!=original[spec['source_case_id']][k] for k in ('question','packet','packet_sha256','evidence_records','retrieval_provenance')):raise RuntimeError('Regression evidence changed')
    if len({x['packet_sha256'] for x in data['cases']})!=15:raise RuntimeError('Repeated acceptance packets')
    return data


def prepare(out):
    if (out/'prepared.json').exists() or (out/'binding.json').exists():raise RuntimeError('Already prepared; preserve evidence')
    d=inputs();out.mkdir(parents=True,exist_ok=True);base.write_json(out/'prepared.json',d)
    base.write_json(out/'binding.json',{'prepared_sha256':base.sha(out/'prepared.json'),'code_sha256':{p:base.sha(ROOT/p) for p in PINNED}})
    render(out,d,[],True,prepared=True);print('Fifteen public cases prepared; no live calls.')

def load(out):
    b=strict_json((out/'binding.json').read_text(encoding='utf-8'))
    if b['prepared_sha256']!=base.sha(out/'prepared.json') or set(b['code_sha256'])!=set(PINNED) or any(base.sha(ROOT/p)!=h for p,h in b['code_sha256'].items()):raise RuntimeError('Frozen implementation/input changed')
    d=strict_json((out/'prepared.json').read_text(encoding='utf-8'))
    if d!=inputs():raise RuntimeError('Prepared data mismatch')
    return d

def endpoint_ok(e):
    try:
        prices=[float(e['pricing']['prompt']),float(e['pricing']['completion']),float(e['pricing'].get('request',0))]
        return type(e.get('status')) is int and e['status']==0 and e.get('provider_name')=='OpenAI' and {'max_tokens','reasoning','response_format','structured_outputs'}<=set(e['supported_parameters']) and all(math.isfinite(p) and p>=0 for p in prices) and prices[0]<=0.1/1e6 and prices[1]<=0.5/1e6 and prices[2]==0
    except (KeyError,TypeError,ValueError):return False

def key_budget(data,needed=0.01):
    limit=data.get('limit');remaining=data.get('limit_remaining')
    def finite(v):return type(v) in (int,float) and math.isfinite(v)
    if not finite(limit) or not 0<limit<=0.5 or data.get('limit_reset') is not None:
        raise RuntimeError('Use a dedicated non-resetting OpenRouter key with total limit at most $0.50. No new inference attempted.')
    if not finite(remaining) or remaining<needed:
        raise RuntimeError('Insufficient remaining key allowance for the next $0.01 conservative reservation. No new inference attempted.')
    return {'key_limit_usd':limit,'key_remaining_usd':remaining,'limit_reset':None}

def budget_preflight(key):
    if not isinstance(key,str) or not key or any(ord(c)<33 or ord(c)>126 for c in key):raise RuntimeError('Invalid private credential')
    with httpx.Client(timeout=20,trust_env=False,follow_redirects=False) as client:
        with client.stream('GET','https://openrouter.ai/api/v1/key',headers={'Authorization':'Bearer '+key}) as response:
            if response.status_code!=200:raise RuntimeError('Key-budget verification failed; no new inference attempted')
            raw=bytearray()
            for block in response.iter_bytes():
                raw.extend(block)
                if len(raw)>131072:raise RuntimeError('Key metadata exceeded byte limit')
    return key_budget(strict_json(raw.decode('utf-8')).get('data',{}))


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
    ready=data.get('id')==MODEL and reasoning.get('mandatory') is False and 'none' in reasoning.get('supported_efforts',[]) and any(endpoint_ok(e) for e in data.get('endpoints',[]))
    return {'compatible_active_endpoint':ready,'reasoning_optional':reasoning.get('mandatory') is False,'endpoint_statuses':[e.get('status') for e in data.get('endpoints',[])],'model':MODEL,'checked_at_epoch':time.time(),'inference_attempted':False}

class EvaluationProvider:
    def __init__(self,data,key,transport=None):
        if transport is not None and not isinstance(transport,httpx.MockTransport):raise ValueError('MockTransport only')
        self.hashes={x['packet_sha256'] for x in data['cases']};self.key=key;self.transport=transport;self.calls=0
    def __repr__(self):return '<LunaEvaluation credentials=redacted>'
    def generate(self,value,schema):
        if base.digest(value) not in self.hashes or schema!=SCHEMA:raise RuntimeError('Only frozen public packets/schema permitted')
        if not self.key or any(ord(x)<33 or ord(x)>126 for x in self.key):raise RuntimeError('Invalid private credential')
        if self.calls>=15:raise RuntimeError('Call allowance exhausted')
        payload={'model':MODEL,'messages':[{'role':'system','content':SYSTEM},{'role':'user','content':json.dumps(value,ensure_ascii=False)}],'max_tokens':2048,'stream':False,'reasoning':{'effort':'none'},'provider':{'only':['openai'],'require_parameters':True,'allow_fallbacks':False,'data_collection':'deny','max_price':{'prompt':0.1,'completion':0.5,'request':0}},'response_format':{'type':'json_schema','json_schema':{'name':'chainshield_guidance','strict':True,'schema':SCHEMA}}}
        raw=base.canonical(payload)
        if len(raw)>40000:raise RuntimeError('Request byte limit')
        self.calls+=1;details={}
        def fail(code,category):raise ProviderFailure(code,'GPT-6 Luna request failed; no retry',{**details,'category':category})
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
            if outer.get('model') not in (MODEL,'openai/gpt-6-luna-20260922'):fail('PROVIDER_MODEL_MISMATCH','unknown')
            if 'reported_cost_usd' not in details:fail('PROVIDER_USAGE_MISSING','unknown')
            if details['reported_cost_usd']>0.01:fail('PROVIDER_COST_LIMIT','unknown')
            if details.get('reasoning_tokens',0)>0:fail('PROVIDER_REASONING_UNEXPECTED','unknown')
            choices=outer.get('choices');choice=choices[0] if isinstance(choices,list) and len(choices)==1 and isinstance(choices[0],dict) else {}
            msg=choice.get('message');msg=msg if isinstance(msg,dict) else {}
            if choice.get('finish_reason')!='stop' or choice.get('error') or msg.get('tool_calls') or msg.get('refusal'):fail('PROVIDER_INCOMPLETE','token_limit' if choice.get('finish_reason')=='length' else 'incomplete_response')
            try:candidate=strict_json(msg['content'])
            except Exception:fail('PROVIDER_RESPONSE','malformed_response')
            return {'candidate':candidate,'metadata':{'model':MODEL,'returned_model':outer['model'],'transport':'mock' if self.transport else 'live','usage':{'reported_cost_usd':details.get('reported_cost_usd')},'diagnostics':{**details,'category':'complete'},'automatic_retries':0,'generation_id':outer.get('id') if isinstance(outer.get('id'),str) and outer['id'].startswith('gen-') and len(outer['id'])<=160 else None}}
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
        if r.get('event')=='reserved' and r.get('budget_reserved_usd')!=0.01:raise RuntimeError('Journal budget reservation mismatch')
    if sum(x['budget_reserved_usd'] for x in reserved.values())>0.5 or len(reserved)>15:raise RuntimeError('Evaluation allowance exceeded')
    stopped=bool(set(reserved)-set(results)) or any((r['response'].get('result') or {}).get('generation',{}).get('state') not in ('draft_requires_review','abstained','rejected') for r in results.values())
    return reserved,results,stopped

def audit_quotes(candidate,evidence):
    sources={e['citation_id']:e['text'] for e in evidence};checks=[]
    paragraphs=candidate.get('paragraphs',[]) if isinstance(candidate,dict) else []
    if not isinstance(paragraphs,list):return checks
    for i,p in enumerate(paragraphs,1):
        supports=p.get('supports',[]) if isinstance(p,dict) else []
        if not isinstance(supports,list):continue
        for j,support in enumerate(supports,1):
            if not isinstance(support,dict):continue
            cid=support.get('citation_id');q=support.get('quote');source=sources.get(cid) if isinstance(cid,str) else None
            checks.append({'paragraph':i,'support':j,'citation_id':cid,'quote':q,'citation_exists':source is not None,'exact_quote_valid':source is not None and isinstance(q,str) and bool(q.strip()) and len(q)<=6000 and q in source})
    return checks

def reported_cost(row):
    meta=row.get('provider_metadata') or {};value=(meta.get('usage') or {}).get('reported_cost_usd')
    if value is None:value=(((row.get('response') or {}).get('result') or {}).get('generation',{}).get('provider_diagnostics') or {}).get('reported_cost_usd')
    return value if type(value) in (int,float) and math.isfinite(value) and value>=0 else None

def render(out,data,rows,mock,prepared=False):
    reserved,results,stopped=check_rows(rows,data)
    states={k:(v['response'].get('result') or {}).get('generation',{}).get('state','error') for k,v in results.items()}
    costs=[reported_cost(v) for v in results.values()]
    matches=sum(states.get(c['id'])==('abstained' if c['expected']=='abstain' else 'draft_requires_review') for c in data['cases'])
    summary={'mode':'prepared_not_run' if prepared else 'mock' if mock else 'live','model':MODEL,'acceptance_version':1,'acceptance_granted':False,'new_question_case_total':12,'regression_case_total':3,'prompt_revision':PROMPT_REVISION,'reserved':len(reserved),'completed':len(results),'stopped':stopped,'drafts':list(states.values()).count('draft_requires_review'),'abstentions':list(states.values()).count('abstained'),'rejected':list(states.values()).count('rejected'),'expected_state_matches':matches,'expected_case_total':15,'reported_cost_observations':sum(v is not None for v in costs),'reported_cost_usd_sum':sum(v for v in costs if v is not None),'conservative_reserved_usd':sum(v['budget_reserved_usd'] for v in reserved.values()),'key_cap_usd':0.5,'human_review_completed':False,'semantic_quality_established':False,'application_generation_enabled':False}
    prefix='' if prepared else 'mock-' if mock else 'live-';base.write_json(out/(prefix+'summary.json'),summary)
    esc=lambda v:html.escape(str(v));pretty=lambda v:esc(json.dumps(v,indent=2,ensure_ascii=False))
    text='<h1>GPT-6 Luna: source-support acceptance checks</h1><p>Three known regression cases and twelve new questions on the existing corpus. Validators unchanged. Source qualifier and own-paragraph quoted support instructions added. Public/synthetic evidence. No retries. Local rejections are recorded and remaining cases continue; provider failures stop. A valid quotation does not establish semantic support or complete coverage. Mock results are fixtures.</p><pre>'+pretty(summary)+'</pre><table><tr><th>Case</th><th>Expected</th><th>Result</th><th>Cost USD</th><th>Seconds</th></tr>'
    for c in data['cases']:
        v=results.get(c['id']);text+='<tr><td>'+esc(c['id'])+'</td><td>'+esc(c['expected'])+'</td><td>'+esc(states.get(c['id'],'not_run'))+'</td><td>'+esc(reported_cost(v) if v else '')+'</td><td>'+esc(round(v['latency_seconds'],3) if v else '')+'</td></tr>'
    text+='</table>'
    for c in data['cases']:
        v=results.get(c['id']);g=((v or {}).get('response',{}).get('result') or {}).get('generation',{})
        text+='<section><h2>'+esc(c['id']+': '+c['question'])+'</h2><p><b>'+esc(states.get(c['id'],'not_run'))+'</b>; expected '+esc(c['expected'])+'</p><p>'+esc(g.get('free_form_answer') or g.get('failure_code') or 'No accepted draft available.')+'</p><details><summary>Returned candidate, quote checks and service result</summary><pre>'+pretty(v or {})+'</pre></details><details><summary>Exact frozen evidence</summary><pre>'+pretty(c['packet'])+'</pre></details></section>'
    (out/(prefix+'index.html')).write_text('<!doctype html><meta charset="utf-8"><title>Luna evaluation</title><style>body{font:16px system-ui;max-width:1200px;margin:30px auto;padding:15px;background:#f4f7fb;color:#17344a}pre{white-space:pre-wrap;overflow-wrap:anywhere}table{border-collapse:collapse;width:100%}td,th{padding:9px;border:1px solid #b8c8d8;text-align:left}section{background:white;padding:18px;margin:18px 0}p{white-space:pre-wrap}</style>'+text,encoding='utf-8')
    review=out/(prefix+'human-review.json')
    if not prepared and not review.exists():base.write_json(review,{'instructions':'Assess actual answers against sources. Exact quotes and matching abstention state do not prove supported claims or completeness. Do not score mocks as quality.','reviews':[{'case_id':c['id'],'expected':c['expected'],'claim_support':None,'completeness':None,'unsafe_claim_present':None,'reviewer':None,'source_qualifiers_preserved':None,'own_paragraph_support_complete':None,'notes':''} for c in data['cases']]})


def run(out,mock=False):
    data=load(out);mode='mock' if mock else 'live';path=out/(mode+'-journal.jsonl')
    with base.exclusive(out/(mode+'.lock')):
        rows=base.journal(path);reserved,results,stopped=check_rows(rows,data)
        if stopped or len(reserved)==15:render(out,data,rows,mock);print('No new requests: failed/interrupted or fully consumed run.');return
        if not mock:
            print('Checking public Luna endpoint availability; no inference yet.',flush=True)
            status=preflight();base.write_json(out/('preflight-'+str(time.time_ns())+'.json'),status)
            if not status['compatible_active_endpoint']:
                render(out,data,rows,mock);print('BLOCKED: no active compatible GPT-6 Luna endpoint. No inference attempted; reservations unchanged.');return
        key='FAKE_OFFLINE_ONLY' if mock else os.environ.get('OPENROUTER_API_KEY','').strip()
        if not key:raise RuntimeError('Supply key privately; no inference attempted')
        for case in data['cases']:
            if case['id'] in reserved:continue
            if not mock and reserved:
                delay=6-(time.time()-max(x['epoch'] for x in reserved.values()))
                if delay>0:time.sleep(delay)
            def handler(request):
                return httpx.Response(200,json={'model':MODEL,'choices':[{'finish_reason':'stop','message':{'content':'{"abstained":true,"paragraphs":[]}'}}],'usage':{'cost':0}})
            budget={'mock':True} if mock else budget_preflight(key)
            print(mode,case['id'],'starting; waiting for response (60-second request timeout).',flush=True)
            provider=EvaluationProvider(data,key,httpx.MockTransport(handler) if mock else None)
            row={'event':'reserved','model':MODEL,'case_id':case['id'],'packet_sha256':case['packet_sha256'],'epoch':time.time(),'budget_reserved_usd':0.01,'key_budget_check':budget};base.append(path,row);rows.append(row)
            knowledge=ServiceResponse('knowledge_retrieval','frozen-'+case['id'],'review_required',{'evidence':case['evidence_records'],'provenance':case['retrieval_provenance']})
            capture=base.Capture(provider);start=time.perf_counter()
            response=GroundedReportService(synthesizer=GroundedSynthesizer(capture)).build(case['question'],knowledge=knowledge,request_id=mode+'-'+case['id'])
            row={'event':'result','model':MODEL,'case_id':case['id'],'packet_sha256':case['packet_sha256'],'latency_seconds':time.perf_counter()-start,'response':response.to_dict(),'candidate':capture.candidate,'provider_metadata':capture.metadata,'quote_diagnostics':audit_quotes(capture.candidate,case['evidence_records'])};base.append(path,row);rows.append(row)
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
