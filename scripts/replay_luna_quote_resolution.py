"""Replay saved Luna answers with audited source-span restoration; zero API calls."""
from pathlib import Path
import argparse,hashlib,html,json,socket,sys
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
import validate_luna_acceptance as acceptance
from chainshield.knowledge.quote_resolution import resolve_quotes,VERSION
from chainshield.knowledge.synthesis import validate_synthesis
from chainshield.services.types import ServiceFault
OUTPUT='artifacts/reporting/luna-quote-resolution-v1'

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write_new(path,value):
    with path.open('x',encoding='utf-8') as f:f.write(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n')

def validation(candidate,evidence):
    try:
        result=validate_synthesis(candidate,evidence)
        return {'state':'abstained' if result['abstained'] else 'draft_requires_review','failure_code':None,'validation':result['validation']}
    except ServiceFault as error:return {'state':'rejected','failure_code':error.code}

def run(root=ROOT,out=None):
    root=Path(root).resolve();out=Path(out or root/OUTPUT).resolve();out.relative_to(root/OUTPUT)
    if any((out/p).exists() for p in ['summary.json','cases.json','bindings.json','index.html']):raise RuntimeError('Replay output already exists; retain it instead of overwriting')
    data=acceptance.load(root/acceptance.OUTPUT)
    source=root/acceptance.OUTPUT
    rows=acceptance.base.journal(source/'live-journal.jsonl')
    reserved,results,stopped=acceptance.check_rows(rows,data)
    if len(results)!=15 or len(reserved)!=15:raise RuntimeError('Replay requires the completed fifteen-case saved run')
    protected=[acceptance.CONFIG,'scripts/validate_luna_acceptance.py',acceptance.OUTPUT+'/prepared.json',acceptance.OUTPUT+'/binding.json',acceptance.OUTPUT+'/live-journal.jsonl',acceptance.OUTPUT+'/live-summary.json','src/chainshield/knowledge/generation.py','src/chainshield/knowledge/synthesis.py','src/chainshield/knowledge/providers.py','src/chainshield/services/reporting.py']
    before={p:sha(root/p) for p in protected};records=[]
    for case in data['cases']:
        original=results[case['id']];candidate=original.get('candidate')
        raw_check=validation(candidate,case['evidence_records'])
        old=original['response']['result']['generation']
        if raw_check['state']!=old['state'] or raw_check['failure_code']!=old.get('failure_code'):raise RuntimeError('Raw replay differs from preserved original validation')
        try:
            resolution=resolve_quotes(candidate,case['evidence_records'])
            resolved_check=validation(resolution['candidate'],case['evidence_records'])
        except ServiceFault as error:
            resolution={'candidate':candidate,'audit':[],'changed_count':0,'unresolved_count':0,'failure_code':error.code}
            resolved_check={'state':'rejected','failure_code':error.code}
        records.append({'case_id':case['id'],'group':case['group'],'question':case['question'],'expected':case['expected'],'raw_candidate':candidate,'raw_validation':raw_check,'resolution':resolution,'resolved_validation':resolved_check,'semantic_support_verified':False})
    def matches(c,field):return c[field]['state']==('abstained' if c['expected']=='abstain' else 'draft_requires_review')
    groups={}
    for group in ['regression','new_question']:
        cc=[c for c in records if c['group']==group]
        groups[group]={'cases':len(cc),'raw_expected_state_matches':sum(matches(c,'raw_validation') for c in cc),'resolved_expected_state_matches':sum(matches(c,'resolved_validation') for c in cc)}
    summary={'mode':'offline_postprocessing_replay','resolver_version':VERSION,'cases':15,'raw_expected_state_matches':sum(matches(c,'raw_validation') for c in records),'resolved_expected_state_matches':sum(matches(c,'resolved_validation') for c in records),'changed_cases':[c['case_id'] for c in records if c['resolution']['changed_count']],'restored_quotes':sum(c['resolution']['changed_count'] for c in records),'unresolved_quotes':sum(c['resolution']['unresolved_count'] for c in records),'groups':groups,'new_model_calls':0,'new_cost_usd':0,'new_model_evaluation':False,'original_validator_unchanged':True,'raw_outputs_and_sources_unchanged':True,'semantic_support_verified':False,'independent_human_review_completed':False,'acceptance_granted':False,'application_generation_enabled':False,'remaining_content_findings':'Previous source/paragraph-support and source-quality findings remain open; this helper only resolves formatting. It does not repair or approve prose.'}
    after={p:sha(root/p) for p in protected}
    if before!=after:raise RuntimeError('Protected source or historical files changed')
    acceptance.load(source)
    out.mkdir(parents=True,exist_ok=True)
    write_new(out/'bindings.json',{'protected_input_sha256':before,'implementation_sha256':{p:sha(root/p) for p in ['src/chainshield/knowledge/quote_resolution.py','scripts/replay_luna_quote_resolution.py']}})
    write_new(out/'summary.json',summary);write_new(out/'cases.json',records)
    esc=lambda value:html.escape(str(value));pretty=lambda value:esc(json.dumps(value,indent=2,ensure_ascii=False))
    page='<h1>Audited quotation restoration: offline replay</h1><p><b>These are replayed historical answers, not new model results.</b> Original live acceptance remains13/15. Any improved structural result below includes deterministic postprocessing. No validator relaxation, paid calls, source rewriting or semantic acceptance.</p><pre>'+pretty(summary)+'</pre><table><tr><th>Case</th><th>Raw validation</th><th>After restoration</th><th>Quotes restored</th></tr>'
    for c in records:page+='<tr><td>'+esc(c['case_id'])+'</td><td>'+esc(c['raw_validation']['state'])+'</td><td>'+esc(c['resolved_validation']['state'])+'</td><td>'+esc(c['resolution']['changed_count'])+'</td></tr>'
    page+='</table>'
    for c in records:
        page+='<section><h2>'+esc(c['case_id']+': '+c['question'])+'</h2>'
        for a in c['resolution']['audit']:
            if a['status']!='already_exact':page+='<h3>'+esc(a['status'])+'</h3><pre>'+pretty(a)+'</pre>'
        page+='<details><summary>Raw candidate, copied candidate, exact offsets and validation</summary><pre>'+pretty(c)+'</pre></details></section>'
    with (out/'index.html').open('x',encoding='utf-8') as f:f.write('<!doctype html><meta charset="utf-8"><style>body{font:16px system-ui;max-width:1200px;margin:30px auto;padding:16px}pre{white-space:pre-wrap;overflow-wrap:anywhere}td,th{border:1px solid #bacada;padding:8px;text-align:left}table{border-collapse:collapse}section{margin:25px 0;padding:14px;background:#f2f6fa}</style>'+page)
    print(json.dumps(summary,indent=2));return summary

def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    def blocked(*a,**k):raise RuntimeError('Offline replay forbids external connections')
    socket.socket.connect=blocked;socket.create_connection=blocked
    try:run()
    except Exception as error:
        print('Stopped:',str(error) if isinstance(error,RuntimeError) else 'Replay failed safely; no API call.',file=sys.stderr);raise SystemExit(2)
if __name__=='__main__':main()
