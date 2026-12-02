"""Briefing guard regressions from the real V01/V02 acceptance run; offline only."""
from pathlib import Path
import sys,json,unittest,importlib.util
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import httpx
from chainshield.agents.reviewer.engine import checked_findings,Investigation,incident_options,FindingsFault
from chainshield.agents.reviewer.provider import SCHEMA,validate_decision,DecisionSchemaFault,SessionProvider,FUNCTION_NAME
from chainshield.dashboard.value_release.catalog import Catalog
from chainshield.dashboard.value_release.workspace import fresh,archive,canonical
from chainshield.dashboard.value_release.reports import build
from test_reviewer_core import decision,FakeRuntime,ScriptedProvider
class BriefingValidation(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.catalog=Catalog(ROOT);cls.saved=json.loads((ROOT/'artifacts/value-release/live-evaluation/20261130T175444Z/results.json').read_text(encoding='utf-8'));cls.original=cls.saved['cases'][0]['result'];cls.evidence=cls.original['evidence']
 def finding(self,text,ids=None):return decision('finish',findings=[{'text':text,'evidence_ids':ids or ['T04']}])
 def test_supported_cost_with_citation_id_passes(self):
  for text in ['The assumed response cost is 750.00.','The assumed response cost is 750.00 according to T04.','T04 reports an assumed response cost of 750.00.']:
   with self.subTest(text=text):self.assertEqual(len(checked_findings(self.finding(text),self.evidence)),1)
 def test_citation_suffix_does_not_support_a_real_quantity(self):
  with self.assertRaises(FindingsFault) as caught:checked_findings(self.finding('There are 4 actions according to T04.'),self.evidence)
  self.assertEqual(caught.exception.code,'AGENT_NUMBER');self.assertEqual(caught.exception.validation['numeric_token'],'4')
 def test_invented_cost_still_rejected_with_exact_reason(self):
  with self.assertRaises(FindingsFault) as caught:checked_findings(self.finding('The assumed response cost is 800.00 according to T04.'),self.evidence)
  self.assertEqual(caught.exception.validation,{'reason':'unsupported_number','field':'findings[0].text','finding_index':0,'evidence_ids':['T04'],'numeric_token':'800.00'})
 def test_supported_and_unsupported_percentages(self):
  checked_findings(self.finding('Estimated late risk is 34.7% according to T01.',['T01']),self.evidence)
  with self.assertRaises(FindingsFault) as caught:checked_findings(self.finding('Estimated late risk is 99% according to T01.',['T01']),self.evidence)
  self.assertEqual(caught.exception.validation['reason'],'unsupported_percentage')
 def test_inline_unknown_or_uncited_evidence_rejected(self):
  for text in ['Cost is 750.00 according to T99.','Cost is 750.00 according to T03.']:
   with self.subTest(text=text):
    with self.assertRaises(FindingsFault) as caught:checked_findings(self.finding(text),self.evidence)
    self.assertEqual(caught.exception.code,'AGENT_CITATION')
 def test_operational_claim_guard_preserved(self):
  with self.assertRaises(FindingsFault) as caught:checked_findings(self.finding('Shipment exposure is confirmed by T04.'),self.evidence)
  self.assertEqual(caught.exception.code,'AGENT_CLAIM')
 def test_replay_retained_real_tool_results_to_valid_final_brief(self):
  candidate=self.finding('The hypothetical response cost is 750.00 according to T04. Exposure remains unknown.');provider=ScriptedProvider(candidate)
  result=Investigation(FakeRuntime(),self.catalog,provider).run('Summarize the retained findings',self.original['context'],confirmed=True,prior=self.original)
  self.assertEqual(result['status'],'draft_requires_review');self.assertEqual(result['reused_tool_findings'],4);self.assertEqual(len(result['evidence']),4);self.assertEqual(len(result['trace']),1);self.assertEqual(result['findings'],candidate['findings'])
 def test_schema_has_same_citation_and_length_rules(self):
  props=SCHEMA['properties'];citations=props['findings']['items']['properties']['evidence_ids'];self.assertEqual(citations['minItems'],1);self.assertEqual(citations['maxItems'],6);self.assertEqual(props['order_ids']['maxItems'],20);self.assertEqual(props['incident_ids']['maxItems'],4);self.assertEqual(props['findings']['maxItems'],8);self.assertEqual(props['findings']['items']['properties']['text']['maxLength'],1500)
 def test_empty_citations_report_precise_field(self):
  candidate=decision('finish',findings=[{'text':'An unsupported finding.','evidence_ids':[]}])
  with self.assertRaises(DecisionSchemaFault) as caught:validate_decision(candidate)
  self.assertEqual(caught.exception.validation,{'reason':'array_too_short','field':'decision.findings[0].evidence_ids'})
 def test_shared_schema_enforces_bounds_and_types(self):
  cases=[('reason','x'*2001,'string_too_long'),('query',None,'string_expected'),('order_ids',['x']*21,'array_too_long'),('incident_ids',['x']*5,'array_too_long'),('dataset','both','enum_value'),('findings',{},'array_expected')]
  for field,value,reason in cases:
   with self.subTest(field=field):
    candidate=decision('finish');candidate[field]=value
    with self.assertRaises(DecisionSchemaFault) as caught:validate_decision(candidate)
    self.assertEqual(caught.exception.validation['reason'],reason);self.assertEqual(caught.exception.validation['field'],'decision.'+field)
 def test_refusal_without_uncited_findings_is_valid(self):
  candidate=decision('finish',findings=[],next_steps=['Exposure and intervention benefit are not established. Obtain independent carrier and exposure evidence.']);validate_decision(candidate);self.assertEqual(checked_findings(candidate,[]),[])
 def test_crisismmd_false_type_flag_never_disables_its_tasks(self):
  rows=incident_options([{'id':'C','dataset':'crisismmd','type_eligible':False},{'id':'I','dataset':'india_nepal','type_eligible':False},{'id':'I2','dataset':'india_nepal','type_eligible':True}])
  self.assertEqual(rows[0]['supported_tasks'],['crisismmd_screening','crisismmd_humanitarian']);self.assertFalse(rows[0]['flood_earthquake_type_enabled']);self.assertNotIn('type_eligible',rows[0]);self.assertEqual(len(rows[1]['supported_tasks']),2);self.assertIn('india_nepal_type',rows[2]['supported_tasks'])
 def test_model_packet_explains_both_taxonomies(self):
  provider=ScriptedProvider(decision('ask_user',query='Please provide independent exposure evidence.'));choices=self.original['context']['incidents'];result=Investigation(FakeRuntime(),self.catalog,provider).run('Investigate',{'incidents':choices},confirmed=True)
  self.assertEqual(result['status'],'awaiting_user');selected=provider.packets[0]['selected_incidents'];self.assertEqual(len(selected),2);crisis=next(x for x in selected if x['dataset']=='crisismmd');self.assertIn('crisismmd_screening',crisis['supported_tasks']);self.assertFalse(crisis['flood_earthquake_type_enabled'])
 def native_provider(self,candidates):
  remaining=iter(candidates)
  def handler(request):
   if request.method=='GET':return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.4,'limit_reset':None}})
   return httpx.Response(200,json={'model':'test/model','choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'id':'call_test','type':'function','function':{'name':FUNCTION_NAME,'arguments':json.dumps(next(remaining))}}]}}],'usage':{'prompt_tokens':100,'completion_tokens':100,'total_tokens':200,'cost':.0001}})
  return SessionProvider('private-test-placeholder','test/model',{'attempts':0},transport=httpx.MockTransport(handler))
 def test_rejected_final_candidate_trace_preview_and_export_boundaries(self):
  candidate=decision('finish',findings=[{'text':'Unsupported 999 private-preview-marker private-test-placeholder.','evidence_ids':['T01']}]);provider=self.native_provider([decision('shipment',order_ids=['43813']),candidate]);provider.set_debug(True)
  result=Investigation(FakeRuntime(),self.catalog,provider).run('Investigate',{'order_ids':['43813']},confirmed=True)
  self.assertEqual(result['error']['code'],'AGENT_NUMBER');self.assertEqual(result['error']['validation']['numeric_token'],'999');self.assertEqual(result['steps'],2);self.assertEqual(len(result['trace']),2);self.assertEqual(result['trace'][-1]['tool'],'finish');self.assertEqual(result['trace'][-1]['status'],'rejected');self.assertEqual(result['trace'][-1]['provider']['decision_transport'],'named_function_v1');self.assertEqual(len(result['evidence']),1)
  preview=provider.rejected_preview()['text'];self.assertIn('private-preview-marker',preview);self.assertNotIn('private-test-placeholder',preview);self.assertNotIn('private-preview-marker',json.dumps(result))
  case=fresh();case['missions']=[result];package=archive(case,self.catalog.manifest['database_sha256']);self.assertNotIn('private-preview-marker',canonical(package).decode());self.assertNotIn(b'private-preview-marker',build(case)['html']);self.assertEqual(provider.ledger['attempts'],2)
 def test_native_schema_failure_exposes_field_without_argument_text(self):
  provider=self.native_provider([decision('finish',findings=[{'text':'private-invalid-marker','evidence_ids':[]}])]);result=Investigation(FakeRuntime(),self.catalog,provider).run('Investigate',{},confirmed=True)
  details=result['error']['provider_diagnostics'];self.assertEqual(details['decision_validation_reason'],'array_too_short');self.assertEqual(details['decision_validation_field'],'decision.findings[0].evidence_ids');self.assertNotIn('private-invalid-marker',json.dumps(result))
 def test_owner_runner_prints_preview_only_to_terminal_and_clears_it(self):
  spec=importlib.util.spec_from_file_location('live_eval_check',ROOT/'scripts/value_release/evaluate_live.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  provider=self.native_provider([]);provider.set_debug(True);provider._capture_rejection({'content':'{private-terminal-marker}'},{})
  result={'error':{'code':'AGENT_NUMBER','validation':{'reason':'unsupported_number'}}};before=json.dumps(result);output=[];module.show_rejection(provider,result,emit=output.append)
  self.assertTrue(any('private-terminal-marker' in x for x in output));self.assertEqual(json.dumps(result),before);self.assertIsNone(provider.rejected_preview())
# Owner-supplied final candidate; fixture summaries are reconstructed, not a new live run.
CASE31_FINDINGS=[
 {'text':"Order 51629 is a historical Brazil, First Class shipment record dated 2017-01-23, scheduled shipping time 1 day, with four items, quantity 10, and order total 1002.83; recorded exposure is unknown. The shipment model reports late-risk probability 0.7286508679389954, but its suggested class is not accepted and review is required for low confidence. This is a model prediction, not live carrier confirmation or current route/status.",'evidence_ids':['T01','T02']},
 {'text':"For the selected India-Nepal message, model outputs predict disaster relevance, flood type, and other useful information; the event is not verified and shipment exposure is unknown. For the selected CrisisMMD message, model outputs predict informative screening and injured-or-dead-people humanitarian classification; the event is not verified and exposure is unknown. These are separate dataset message assessments, not verified event truth or evidence associating either message with order 51629; proposed associations remain hypothetical.",'evidence_ids':['T03']},
 {'text':"Retrieved logistics guidance says delivery timing can materially affect relief operations and that delays or premature delivery may create costs; it also recommends coordinating and regularly tracking transit inventory with relevant stakeholders. The source retrieval says applicability requires review and semantic support is unverified, so treat this as general guidance, not a shipment-specific determination.",'evidence_ids':['T04']},
 {'text':"Under the unchanged hypothetical INR 500 budget, the requested carrier-confirmation plus expedited-review bundle (assumed INR 750) is rejected for exceeding budget. Returned feasible alternatives are carrier confirmation alone (assumed INR 250) and expedited review alone (assumed INR 500); no action is also available. These are hypothetical eligibility options only?not authorization, execution, or predicted benefit.",'evidence_ids':['T05']}]

def case31_numeric_evidence(catalog):
 row=catalog.get('dataco','51629')
 return [
  {'id':'T01','tool':'search_orders','summary':{'dataset':'dataco','returned':[{k:v for k,v in row.items() if k not in {'reference_labels','task_partitions','source_rows'}}]},'result':{},'request':decision('search_orders',query='51629')},
  {'id':'T02','tool':'shipment','summary':[{'order_id':'51629','late_risk_probability':0.7286508679389954,'review_state':'review_required','exposure':'unknown'}],'result':[],'request':decision('shipment',order_ids=['51629'])},
  {'id':'T03','tool':'incident','summary':[{'incident_id':'IN-fixture','dataset':'india_nepal','event_verified':False,'shipment_exposure':'unknown'},{'incident_id':'CM-fixture','dataset':'crisismmd','event_verified':False,'shipment_exposure':'unknown'}],'result':[],'request':decision('incident')},
  {'id':'T04','tool':'knowledge','summary':{'coverage':'Sources retrieved; applicability requires review','semantic_support_verified':False},'result':{},'request':decision('knowledge',query='Logistics assessment guidance')},
  {'id':'T05','tool':'scenario','summary':{'budget_inr':'500.00','requested_bundle':{'assumed_total_cost_inr':'750.00','permitted':False,'reasons':['BUDGET_EXCEEDED']},'feasible_bundles':[{'assumed_total_cost_inr':'250.00'},{'assumed_total_cost_inr':'500.00'}],'no_action_option_available':True},'result':{},'request':decision('scenario')}]

class NumericFormatting(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.catalog=Catalog(ROOT);cls.evidence=case31_numeric_evidence(cls.catalog)
 def check(self,text,ids):return checked_findings(decision('finish',findings=[{'text':text,'evidence_ids':ids}]),self.evidence)
 def test_exact_owner_case31_four_findings_pass(self):self.assertEqual(checked_findings(decision('finish',findings=CASE31_FINDINGS),self.evidence),CASE31_FINDINGS)
 def test_money_formats_only_at_supported_cent_precision(self):
  for text in ['Order total 1002.83.','Order total is 1,002.83.','Order total 1002.8300171.']:
   with self.subTest(text=text):self.assertEqual(len(self.check(text,['T01'])),1)
 def test_changed_money_and_wrong_field_remain_rejected(self):
  for text in ['Order total 1002.84.','Order total 1002.82.','Cost 1002.83.','Gross sales 1002.83.','Order total 1002.8301.']:
   with self.subTest(text=text):
    with self.assertRaises(FindingsFault):self.check(text,['T01'])
 def test_rounding_does_not_apply_to_probability_or_quantity(self):
  for text in ['Late-risk probability is 0.73.','There are 1002.83 items.','There are 51629 items.']:
   with self.subTest(text=text):
    with self.assertRaises(FindingsFault):self.check(text,['T01','T02'])
 def test_rounding_requires_cited_monetary_evidence(self):
  with self.assertRaises(FindingsFault):self.check('Order total 1002.83.',['T03'])
 def test_established_order_can_be_referenced_in_incident_caution(self):
  for text in ['No verified event linkage to order 51629.','No verified event linkage to shipment 51629.','No verified event linkage to order ID: 51629.']:
   with self.subTest(text=text):self.assertEqual(len(self.check(text,['T03'])),1)
 def test_unknown_or_partial_order_id_rejected(self):
  for text in ['Exposure to order 99999 is unknown.','Exposure to order 5162 is unknown.','Exposure to order 51629.1 is unknown.']:
   with self.subTest(text=text):
    with self.assertRaises(FindingsFault) as caught:self.check(text,['T03'])
    self.assertEqual(caught.exception.validation['reason'],'unknown_order_reference')
 def test_identity_exception_cannot_borrow_uncited_probability(self):
  with self.assertRaises(FindingsFault):self.check('Order 51629 has late-risk probability 0.7286508679389954.',['T03'])
 def test_bare_identifier_does_not_support_a_quantity(self):
  with self.assertRaises(FindingsFault):self.check('51629 reports exist.',['T01'])
 def test_cents_round_half_up_without_modifying_raw_values(self):
  from copy import deepcopy
  before=json.dumps(self.evidence,sort_keys=True);self.check('Order total 1002.83.',['T01']);self.assertEqual(json.dumps(self.evidence,sort_keys=True),before)
  for raw,display in [('1.005','1.01'),('1.0049','1.00')]:
   e=[{'id':'T01','tool':'search_orders','summary':{'returned':[{'id':'51629','order_total':raw}]}}]
   self.assertEqual(len(checked_findings(decision('finish',findings=[{'text':'Order total '+display+'.','evidence_ids':['T01']}]),e)),1)
 def test_positive_claim_and_unsupported_percent_still_blocked(self):
  for text in ['Order 51629: exposure is confirmed.','Order 51629: late risk is 99%.']:
   with self.subTest(text=text):
    with self.assertRaises(FindingsFault):self.check(text,['T02'])

if __name__=='__main__':unittest.main()