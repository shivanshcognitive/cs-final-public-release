"""Bounded LangGraph contract tests with mocked tools/provider, never live API calls."""
from pathlib import Path
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import json,unittest,os
from unittest.mock import patch
from chainshield.agents import ChainShieldWorkflow,WorkflowTools
from chainshield.services.types import ServiceResponse,ServiceFault,failed
from test_luna_service import Knowledge,provider,RAW
ROOT=Path(__file__).resolve().parents[1]

class Shipment:
    def __init__(self,fail=False):self.calls=[];self.fail=fail
    def predict(self,record,**kw):
        self.calls.append((deepcopy(record),kw))
        if self.fail:return failed('shipment_risk',kw['request_id'],ServiceFault('INPUT_FEATURE','Invalid fixture shipment'))
        return ServiceResponse('shipment_risk',kw['request_id'],'review_required',{'probability':0.83,'classes':('0','1'),'domain_eligible':kw['domain_eligible'],'order_id':record.get('order_id')})
class Incident:
    def __init__(self,task_error=False):self.calls=[];self.task_error=task_error
    def analyze(self,text,dataset,**kw):
        self.calls.append((text,dataset,kw))
        return ServiceResponse('incident_analysis',kw['request_id'],'review_required',{'dataset':dataset,'task_errors':[{'code':'BROKEN_TASK'}] if self.task_error else [],'hazard_hint':kw['disaster_type_hint'],'type_eligible':kw['type_eligible'],'prediction':{'classes':('a','b')},'shipment_exposure':'unknown'})
class Scenario:
    def __init__(self,fail=False):self.calls=[];self.fail=fail
    def evaluate(self,value,**kw):
        self.calls.append(deepcopy(value))
        if self.fail:return failed('scenario_evaluation',kw['request_id'],ServiceFault('INPUT_MONEY','Invalid budget'))
        return ServiceResponse('scenario_evaluation',kw['request_id'],'review_required',{'hypothetical':True,'original':value.get('original',{}),'overrides':value.get('overrides',{}),'exposure':{'effective_status':'unknown','causal_delay_proven':False},'requested_combination':{'permitted':False,'reasons':['BUDGET_EXCEEDED']}})

def setup(*,p=None,k=None,shipment=None,incident=None,scenario=None):
    k=Knowledge() if k is None else k;shipment=Shipment() if shipment is None else shipment;incident=Incident() if incident is None else incident;scenario=Scenario() if scenario is None else scenario
    tools=WorkflowTools(ROOT,knowledge=k,provider=p,shipment_service=shipment,incident_service=incident,scenario_service=scenario)
    return ChainShieldWorkflow(ROOT,tools=tools),k,shipment,incident,scenario

def request():return {'question':'What should be assessed?','shipment':{'record':{'order_id':'synthetic-1','shipping_mode':'First Class','scheduled_shipping_days':1},'domain_eligible':True},'incidents':[{'dataset':'india_nepal','text':'Flood rescue volunteers need food.','domain_eligible':True,'type_eligible':True,'disaster_type_hint':'flood'},{'dataset':'crisismmd','text':'Families need shelter after a flood.','domain_eligible':True}],'scenario':{'hypothetical':True,'budget_inr':'500','original':{'recorded_outcome':1,'order_date':'2016-01-01'},'overrides':{'scenario_order_date':'2020-01-01'}}}

class AgentWorkflowTests(unittest.TestCase):
    def test_combined_all_datasets_kept_separate(self):
        wf,k,s,i,sc=setup();data=request();before=deepcopy(data);out=wf.invoke(data,request_id='combined')
        self.assertIsNone(out.error,out.to_dict());self.assertEqual(data,before)
        v=out.result;self.assertEqual(v['engine'],'langgraph');self.assertEqual(v['status'],'completed_requires_review')
        self.assertEqual([e['node'] for e in v['trace']],['validate_input','intelligence','knowledge','planning','report','validate_output'])
        self.assertEqual(len(s.calls),1);self.assertEqual([c[1] for c in i.calls],['india_nepal','crisismmd']);self.assertEqual(len(k.calls),1)
        self.assertTrue(all(v['validation'].values()));self.assertFalse(v['provenance']['causal_shipment_link_established'])
        incident=v['report']['result']['model_predictions']['incidents']['result']
        self.assertFalse(incident['taxonomies_merged']);self.assertEqual(len(incident['dataset_reports']),2)
        self.assertEqual(v['scenario']['result']['original']['recorded_outcome'],1)
        self.assertFalse(v['scenario']['result']['requested_combination']['permitted'])
    def test_individual_dataset_paths_no_knowledge_or_llm(self):
        data=request()
        for case in ({'shipment':data['shipment']},{'incidents':[data['incidents'][0]]},{'incidents':[data['incidents'][1]]},{'scenario':data['scenario']}):
            with self.subTest(case=list(case)):
                p,calls=provider();wf,k,*_=setup(p=p);out=wf.invoke(case)
                self.assertIsNone(out.error,out.to_dict());self.assertEqual(k.calls,[]);self.assertEqual(calls,[])
                self.assertEqual(out.result['report']['result']['generation']['state'],'no_evidence')
    def test_single_incident_not_wrapped_as_merged_taxonomy(self):
        wf,*_=setup();out=wf.invoke({'incidents':[request()['incidents'][0]]})
        value=out.result['report']['result']['model_predictions']['incidents']
        self.assertEqual(value,out.result['intelligence']['incidents'][0]);self.assertEqual(value['result']['dataset'],'india_nepal')
    def test_generation_uses_existing_service_once(self):
        p,calls=provider();wf,k,*_=setup(p=p);data=request();data.update(generate=True,public_synthetic_input_confirmed=True)
        out=wf.invoke(data)
        self.assertIsNone(out.error,out.to_dict());self.assertEqual(out.result['report']['result']['generation']['state'],'draft_requires_review')
        self.assertEqual(len(k.calls),1);self.assertEqual([c.method for c in calls],['GET','POST'])
        sent=json.loads(json.loads(calls[-1].content)['messages'][-1]['content'])
        self.assertEqual(set(sent),{'question','evidence'});self.assertNotIn('recorded_outcome',json.dumps(sent));self.assertNotIn('synthetic-1',json.dumps(sent))
        self.assertEqual(out.result['report']['result']['generation_audit']['metadata']['raw_candidate'],RAW)
    def test_no_evidence_no_provider(self):
        p,calls=provider();wf,k,*_=setup(p=p,k=Knowledge([]));out=wf.invoke({'question':'q','generate':True,'public_synthetic_input_confirmed':True})
        self.assertIsNone(out.error);self.assertEqual(calls,[]);self.assertEqual(out.result['report']['result']['generation']['state'],'no_evidence')
    def test_validation_rejects_before_any_tool(self):
        cases=[{}, {'api_key':'never-accept-a-key'}, {'question':''},{'question':'q','generate':1},{'question':'q','generate':True},{'question':'q','generate':True,'public_synthetic_input_confirmed':True,'source_scope':'mixed'},{'shipment':{'record':{},'domain_eligible':1}},{'incidents':[{'dataset':'other','text':'x'}]},{'incidents':[{'dataset':'india_nepal','text':'x'},{'dataset':'india_nepal','text':'y'}]},{'incidents':[{'dataset':'crisismmd','text':'x','tools':[]}]},{'question':'q','knowledge':{}},{'question':'q','roles':['admin']},{'question':'q','schema_version':'2'},{'question':'x'*2001},{'incidents':[{'dataset':'crisismmd','text':'x'*20001}]},{'question':'q','scenario':[]},{'question':'q','source_scope':[]},{'question':'q','public_synthetic_input_confirmed':1},{'question':'q','resume':True}]
        for case in cases:
            with self.subTest(case=str(list(case))):
                p,calls=provider();wf,k,s,i,sc=setup(p=p);out=wf.invoke(case)
                self.assertEqual(out.status,'invalid_input',out.to_dict());self.assertEqual(k.calls+s.calls+i.calls+sc.calls+calls,[])
                self.assertEqual(len(out.result['trace']),1)
    def test_nonfinite_and_oversize_input(self):
        for case in ({'shipment':{'record':{'x':float('nan')}}},{'scenario':{'padding':'x'*100001}}):
            wf,*_=setup();out=wf.invoke(case);self.assertEqual(out.status,'invalid_input')
    def test_invalid_request_id_no_tools(self):
        wf,k,s,i,sc=setup();out=wf.invoke({'question':'q'},request_id=[])
        self.assertEqual(out.status,'invalid_input');self.assertEqual(k.calls+s.calls+i.calls+sc.calls,[])
    def test_failed_shipment_blocks_paid_generation_keeps_other_results(self):
        p,calls=provider();wf,k,*_=setup(p=p,shipment=Shipment(fail=True));data=request();data.update(generate=True,public_synthetic_input_confirmed=True)
        out=wf.invoke(data);self.assertIsNone(out.error,out.to_dict());self.assertEqual(out.result['status'],'partial')
        self.assertTrue(out.result['generation_blocked_by_upstream_failure']);self.assertEqual(calls,[]);self.assertEqual(len(out.result['intelligence']['incidents']),2)
    def test_partial_incident_task_failure_blocks_generation(self):
        p,calls=provider();wf,*_=setup(p=p,incident=Incident(task_error=True));data=request();data.update(generate=True,public_synthetic_input_confirmed=True)
        out=wf.invoke(data);self.assertTrue(out.result['generation_blocked_by_upstream_failure']);self.assertEqual(calls,[])
    def test_failed_scenario_blocks_generation(self):
        p,calls=provider();wf,*_=setup(p=p,scenario=Scenario(fail=True));data=request();data.update(generate=True,public_synthetic_input_confirmed=True)
        out=wf.invoke(data);self.assertTrue(out.result['generation_blocked_by_upstream_failure']);self.assertEqual(calls,[])
    def test_knowledge_failure_no_fallback_or_generation(self):
        class BrokenKnowledge:
            def retrieve_guidance(self,q,**kw):return failed('knowledge_retrieval',kw['request_id'],ServiceFault('INDEX_UNAVAILABLE','Unavailable'))
        p,calls=provider();wf,*_=setup(p=p,k=BrokenKnowledge());data=request();data.update(generate=True,public_synthetic_input_confirmed=True)
        out=wf.invoke(data);self.assertEqual(out.result['status'],'partial');self.assertEqual(calls,[])
    def test_missing_provider_explicit_partial(self):
        wf,*_=setup();out=wf.invoke({'question':'q','generate':True,'public_synthetic_input_confirmed':True})
        self.assertEqual(out.result['status'],'partial');self.assertEqual(out.result['report']['result']['generation']['failure_code'],'PROVIDER_DISABLED')
    def test_provider_failure_no_retry_preserves_predictions(self):
        p,calls=provider(status=429,body={'error':{'code':429,'message':'rate limit'}});wf,*_=setup(p=p);data=request();data.update(generate=True,public_synthetic_input_confirmed=True)
        out=wf.invoke(data);self.assertEqual(out.result['status'],'partial');self.assertEqual(len(calls),2);self.assertTrue(all(out.result['validation'].values()))
    def test_rejected_candidate_audit_preserved(self):
        bad=deepcopy(RAW);bad['paragraphs'][0]['supports'][0]['quote']='Invented'
        p,_=provider(candidate=bad);wf,*_=setup(p=p);out=wf.invoke({'question':'q','generate':True,'public_synthetic_input_confirmed':True})
        self.assertEqual(out.result['status'],'partial');r=out.result['report']['result'];self.assertEqual(r['generation']['state'],'rejected');self.assertEqual(r['generation_audit']['metadata']['raw_candidate'],bad)
    def test_abstention_valid_workflow_outcome(self):
        p,_=provider(candidate={'abstained':True,'paragraphs':[]});wf,*_=setup(p=p);out=wf.invoke({'question':'q','generate':True,'public_synthetic_input_confirmed':True})
        self.assertEqual(out.result['status'],'completed_requires_review');self.assertEqual(out.result['report']['result']['generation']['state'],'abstained')
    def test_no_eligibility_inferred_from_text(self):
        wf,k,s,i,sc=setup();wf.invoke({'shipment':{'record':{}},'incidents':[{'dataset':'india_nepal','text':'flood earthquake','disaster_type_hint':'flood'}]})
        self.assertFalse(s.calls[0][1]['domain_eligible']);self.assertFalse(i.calls[0][2]['type_eligible']);self.assertFalse(i.calls[0][2]['domain_eligible'])
    def test_unexpected_tool_failure_stops_no_message_leak(self):
        class Exploding(Shipment):
            def predict(self,*a,**k):raise RuntimeError('PRIVATE_EXCEPTION_TEXT')
        wf,k,*_=setup(shipment=Exploding());out=wf.invoke(request())
        self.assertEqual(out.status,'error');self.assertEqual(out.error.code,'WORKFLOW_NODE_FAILED');self.assertEqual(k.calls,[]);self.assertNotIn('PRIVATE_EXCEPTION_TEXT',json.dumps(out.to_dict()))
    def test_wrong_service_response_stops(self):
        class Wrong(Shipment):
            def predict(self,*a,**k):return ServiceResponse('knowledge_retrieval','x','ok',{})
        wf,*_=setup(shipment=Wrong());out=wf.invoke(request());self.assertEqual(out.error.code,'WORKFLOW_TOOL_RESPONSE')
    def test_numeric_tampering_is_rejected(self):
        wf,*_=setup();original=wf.tools.report
        def corrupt(*args,**kwargs):
            out=original(*args,**kwargs);out.result['model_predictions']['shipment']['result']['probability']=0
            return out
        wf.tools.report=corrupt;out=wf.invoke(request());self.assertEqual(out.error.code,'WORKFLOW_INTEGRITY')
    def test_evidence_tampering_is_rejected(self):
        wf,*_=setup();original=wf.tools.report
        def corrupt(*args,**kwargs):
            out=original(*args,**kwargs);out.result['retrieved_guidance']['evidence'][0]['text']='Changed'
            return out
        wf.tools.report=corrupt;out=wf.invoke(request());self.assertEqual(out.error.code,'WORKFLOW_INTEGRITY')
    def test_close_removes_provider_and_session_isolation(self):
        p,_=provider();wf,*_=setup(p=p);other,*_=setup()
        wf.close();out=wf.invoke({'question':'q','generate':True,'public_synthetic_input_confirmed':True})
        self.assertEqual(out.result['report']['result']['generation']['failure_code'],'PROVIDER_CLOSED');self.assertIsNone(other.invoke({'question':'q'}).error)
    def test_concurrent_requests_do_not_mix_results(self):
        wf,*_=setup()
        def run(n):return wf.invoke({'shipment':{'record':{'order_id':str(n)}}},request_id='request-'+str(n)).to_dict()
        with ThreadPoolExecutor(max_workers=2) as pool:rows=list(pool.map(run,range(4)))
        for n,out in enumerate(rows):
            self.assertEqual(out['request_id'],'request-'+str(n));self.assertEqual(out['result']['intelligence']['shipment']['result']['order_id'],str(n))
    def test_external_tracing_is_disabled(self):
        with patch.dict(os.environ,{'LANGSMITH_TRACING':'true','LANGCHAIN_TRACING_V2':'true'}):
            wf,*_=setup();out=wf.invoke({'question':'q'})
        self.assertIsNone(out.error,out.to_dict());self.assertFalse(out.result['provenance']['external_tracing'])
    def test_graph_is_real_bounded_and_has_no_checkpoint(self):
        wf,*_=setup();graph=wf._graph.get_graph()
        self.assertEqual(set(graph.nodes),{'__start__','__end__','validate_input','intelligence','knowledge','planning','report','validate_output'})
        self.assertIsNone(wf._graph.checkpointer)
if __name__=='__main__':unittest.main()
