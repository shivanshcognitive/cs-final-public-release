"""Mission plans and supervision are actual LangGraph; model outputs here are labelled fixtures."""
from copy import deepcopy
import unittest
from chainshield.agents.missions import prepare_plan,MissionWorkflow,compare_references
from chainshield.services.types import ServiceResponse,ServiceFault
from test_dashboard import ROWS

class FixtureWorkflow:
    def __init__(self):self.calls=[]
    def invoke(self,request):
        self.calls.append(deepcopy(request));data=deepcopy(ROWS['combined_all_datasets']);intel=data['result']['intelligence']
        if request.get('shipment') is None:intel['shipment']=None
        if not request.get('incidents'):intel['incidents']=[]
        if request.get('scenario') is None:data['result']['scenario']=None
        if not request.get('question'):data['result']['knowledge']=None
        return ServiceResponse(data['service'],data['request_id'],data['status'],data['result'])

def request():return {'question':'What should be assessed?','shipment':{'record':{'order_id':'demo','shipping_mode':'First Class','scheduled_shipping_days':1,'recorded_outcome':1,'label':1},'domain_eligible':True},'incidents':[{'incident_id':'signal-a','dataset':'india_nepal','text':'Flood rescue volunteers need food.','domain_eligible':True,'type_eligible':True}],'scenario':{'hypothetical':True,'budget_inr':'500','original':{'order_id':'demo','recorded_outcome':1}}}
def context():return {'source_mode':'Dataset replay','source_manifest_sha256':'a'*64,'partition':'dev','order_id':'demo','signal_ids':['signal-a']}

class MissionTests(unittest.TestCase):
    def test_plan_strips_recorded_targets_from_execution_inputs(self):
        source=request();before=deepcopy(source);plan=prepare_plan('Shipment investigation',source,context())
        self.assertEqual(set(plan['execution_request']['shipment']['record']),{'order_id','shipping_mode','scheduled_shipping_days'});self.assertNotIn('recorded_outcome',plan['execution_request']['scenario']['original']);self.assertEqual(source,before)
    def test_goal_routes_actual_required_tools(self):
        triage=prepare_plan('Signal triage',request(),context());self.assertIsNone(triage['execution_request']['shipment']);self.assertIsNone(triage['execution_request']['scenario'])
        response=prepare_plan('Response feasibility',request(),context());self.assertIsNone(response['execution_request']['shipment']);self.assertEqual(response['execution_request']['incidents'],[])
        audit=prepare_plan('Prediction audit',request(),context());self.assertIsNone(audit['execution_request']['question']);self.assertIsNone(audit['execution_request']['scenario'])
    def test_missing_goal_inputs_rejected_before_tools(self):
        value=request();value['incidents']=[]
        with self.assertRaises(ServiceFault):prepare_plan('Signal triage',value,context())
        with self.assertRaises(ServiceFault):prepare_plan('unbounded arbitrary agent',request(),context())
    def test_changed_or_unapproved_plan_stops_before_execution(self):
        core=FixtureWorkflow();agent=MissionWorkflow(core);plan=prepare_plan('Shipment investigation',request(),context());out=agent.invoke(plan,'wrong')
        self.assertEqual(out.error.code,'MISSION_APPROVAL');self.assertEqual(core.calls,[])
        changed=deepcopy(plan);changed['tools'][0]['purpose']='tampered';out=agent.invoke(changed,changed['plan_sha256']);self.assertEqual(out.error.code,'MISSION_APPROVAL');self.assertEqual(core.calls,[])
    def test_source_change_changes_approval_hash(self):
        a=prepare_plan('Shipment investigation',request(),context());changed=context();changed['source_mode']='Hypothetical sandbox';b=prepare_plan('Shipment investigation',request(),changed);self.assertNotEqual(a['plan_sha256'],b['plan_sha256'])
    def test_actual_graph_streams_steps_and_retains_nested_execution(self):
        core=FixtureWorkflow();agent=MissionWorkflow(core);plan=prepare_plan('Shipment investigation',request(),context());events=[];out=agent.invoke(plan,plan['plan_sha256'],observer=lambda node,trace:events.append(node))
        self.assertIsNone(out.error,out.to_dict());self.assertEqual(events,['confirm_plan','execute_tools','validate_and_compare','brief_operator','next_review_actions']);self.assertEqual(len(core.calls),1);self.assertFalse(out.result['provenance']['actions_executed'])
    def test_reference_labels_never_forwarded_to_core(self):
        core=FixtureWorkflow();agent=MissionWorkflow(core);plan=prepare_plan('Prediction audit',request(),context());refs={'shipment':{'dataco_risk':'0'},'incidents':{}}
        out=agent.invoke(plan,plan['plan_sha256'],references=refs);self.assertIsNone(out.error);self.assertNotIn('references',core.calls[0]);self.assertNotIn('label',core.calls[0]['shipment']['record']);self.assertEqual(len(out.result['reference_comparisons']),1);self.assertEqual(out.result['reference_comparisons'][0]['recorded_label'],'0')
    def test_guarded_missing_task_has_no_fabricated_comparison(self):
        rows=compare_references({'result':{'intelligence':{'shipment':None,'incidents':[]}}},{'shipment':{'dataco_risk':'0'}});self.assertEqual(rows,[])
    def test_snapshot_integrity_failure_is_not_accepted(self):
        class Broken(FixtureWorkflow):
            def invoke(self,value):
                out=super().invoke(value);out.result['validation']['request_unchanged']=False;return out
        plan=prepare_plan('Shipment investigation',request(),context());out=MissionWorkflow(Broken()).invoke(plan,plan['plan_sha256']);self.assertEqual(out.error.code,'MISSION_INTEGRITY')
if __name__=='__main__':unittest.main()
