"""Offline real-model/retrieval/scenario workflow demonstration; no hosted LLM calls."""
from pathlib import Path
import sys,socket,json,html,argparse,time,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from chainshield.agents import ChainShieldWorkflow
CASES={
 'shipment_only':{'shipment':{'record':{'order_id':'synthetic-workflow-1','shipping_mode':'First Class','scheduled_shipping_days':1},'domain_eligible':True}},
 'india_nepal_only':{'incidents':[{'dataset':'india_nepal','text':'Flood rescue volunteers need clean water and food.','domain_eligible':True,'type_eligible':True,'disaster_type_hint':'flood'}]},
 'crisismmd_only':{'incidents':[{'dataset':'crisismmd','text':'Families lost homes after the earthquake and need temporary shelter.','domain_eligible':True}]},
 'knowledge_only':{'question':'What should a humanitarian logistics assessment investigate before a response is planned?'},
 'combined_all_datasets':{'question':'What carrier checks support road transport planning?','shipment':{'record':{'order_id':'synthetic-workflow-2','shipping_mode':'First Class','scheduled_shipping_days':1},'domain_eligible':True},'incidents':[{'dataset':'india_nepal','text':'Flood rescue volunteers need water and food.','domain_eligible':True,'type_eligible':True,'disaster_type_hint':'flood'},{'dataset':'crisismmd','text':'Earthquake survivors need shelter and medical assistance.','domain_eligible':True}],'scenario':{'hypothetical':True,'budget_inr':'500','available_contacts':['carrier'],'approvals':['operations'],'requested_actions':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],'original':{'order_id':'synthetic-workflow-2','order_date':'2016-01-01','recorded_outcome':1},'overrides':{'scenario_order_date':'2020-01-01'},'exposure':{'status':'independently_supported','evidence_refs':['synthetic-unverified-reference']}}},
 'unsupported_hazard_review':{'incidents':[{'dataset':'india_nepal','text':'Hurricane winds damaged houses.','domain_eligible':True,'type_eligible':True,'disaster_type_hint':'hurricane'}]},
 'invalid_budget_partial':{'question':'What should be assessed for logistics planning?','scenario':{'hypothetical':True,'budget_inr':'not-money'}},
 'invalid_request_rejected':{'question':'q','roles':['admin']},
}

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',default='examples');args=p.parse_args()
    base=(ROOT/'artifacts/agents/langgraph-v1').resolve();out=(base/args.output).resolve();out.relative_to(base)
    if (out/'examples.json').exists():raise RuntimeError('Preserve previous examples; use a separate approved revision')
    def blocked(*a,**k):raise RuntimeError('Offline workflow examples prohibit network')
    socket.socket.connect=blocked;socket.socket.connect_ex=blocked
    workflow=ChainShieldWorkflow(ROOT);rows=[]
    for name,value in CASES.items():
        start=time.perf_counter();response=workflow.invoke(value,request_id='example-'+name)
        expected='invalid_input' if name=='invalid_request_rejected' else 'review_required'
        if response.status!=expected:raise RuntimeError('Unexpected example outcome: '+name+':'+str(response.to_dict()))
        if response.result and name!='invalid_request_rejected' and not all(response.result['validation'].values()):raise RuntimeError('Boundary check failed')
        rows.append({'case':name,'request':value,'seconds':round(time.perf_counter()-start,3),'response':response.to_dict()});print(name,response.status,(response.result or {}).get('status'),flush=True)
    workflow.close();out.mkdir(parents=True,exist_ok=True)
    summary={'mode':'real_local_services_no_generation','cases':len(rows),'network_blocked':True,'live_model_calls':0,'cost_usd':0,'classifier_training':False,'semantic_or_causal_claims_validated':False,'cases_by_status':{status:sum(x['response']['status']==status for x in rows) for status in ['review_required','invalid_input']}}
    (out/'examples.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    (out/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    esc=lambda x:html.escape(str(x));cards=[]
    for row in rows:cards.append('<h2>'+esc(row['case'])+'</h2><pre>'+esc(json.dumps(row,indent=2,ensure_ascii=False))+'</pre>')
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>ChainShield LangGraph workflow</title><style>body{font:16px system-ui;max-width:1150px;margin:30px auto;padding:20px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f0f4f8;padding:18px}</style><h1>LangGraph: real local-service workflows</h1><p>Synthetic inputs, saved classifiers, local MiniLM/FAISS retrieval and hypothetical constraints. Generation disabled. Traces show service orchestration, not unrestricted autonomous decisions. No incident-shipment exposure is established.</p><pre>'+esc(json.dumps(summary,indent=2))+'</pre>'+''.join(cards),encoding='utf-8')
    (out/'workflow.mmd').write_text(workflow._graph.get_graph().draw_mermaid(),encoding='utf-8')
    print(json.dumps(summary))
if __name__=='__main__':main()
