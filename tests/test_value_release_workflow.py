"""Workflow usability regressions; no paid model requests."""
import unittest,json,sys
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from chainshield.agents.reviewer.engine import tool_summary
from chainshield.agents.reviewer.provider import SessionProvider,SYSTEM,FUNCTION_NAME
from chainshield.dashboard.value_release import app
from chainshield.dashboard.value_release.workspace import DEFAULT_OBJECTIVE,fresh
from chainshield.dashboard.value_release.reports import evidence_text,sections,build
import test_value_release_interface as interface_tests
from test_reviewer_core import decision
import httpx

class Workflow(unittest.TestCase):
 make_app=interface_tests.Interface.make_app
 assert_clean=interface_tests.Interface.assert_clean
 @classmethod
 def setUpClass(cls):
  from chainshield.dashboard.value_release.catalog import Catalog
  cls.catalog=Catalog(ROOT)
 def scenario(self):
  return {'status':'review_required','result':{'budget_inr':'500.00','requested_bundle':{'action_ids':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],'assumed_total_cost_inr':'750.00','permitted':False,'reasons':['BUDGET_EXCEEDED']},'feasible_bundles':[{'action_ids':['CARRIER_CONFIRMATION'],'assumed_total_cost_inr':'250.00','permitted':True,'reasons':['WITHIN_HYPOTHETICAL_RULES']}],'rejected_bundles':[{'action_ids':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],'assumed_total_cost_inr':'750.00','permitted':False,'reasons':['BUDGET_EXCEEDED']}],'no_action_option_available':True}}
 def test_agent_receives_actual_alternatives_and_budget(self):
  value=tool_summary('scenario',self.scenario());self.assertEqual(value['budget_inr'],'500.00');self.assertEqual(value['feasible_bundles'][0]['assumed_total_cost_inr'],'250.00');self.assertEqual(value['rejected_bundles'][0]['reasons'],['BUDGET_EXCEEDED']);self.assertTrue(value['no_action_option_available']);self.assertFalse(value['alternatives_truncated'])
 def test_missing_alternatives_do_not_fabricate_no_action(self):
  value=tool_summary('scenario',{'result':{}});self.assertIsNone(value['no_action_option_available']);self.assertEqual(value['feasible_bundles'],[])
 def test_bounded_alternatives_have_explicit_coverage(self):
  result=self.scenario();result['result']['feasible_bundles']*=20;value=tool_summary('scenario',result);self.assertEqual(len(value['feasible_bundles']),16);self.assertEqual(value['feasible_bundle_count'],20);self.assertTrue(value['alternatives_truncated'])
 def test_scenario_alternatives_in_all_readable_report_formats(self):
  state=fresh();state['scenario_result']=self.scenario();text=str(sections(state));self.assertIn('250.00',text);self.assertIn('available for review',text);self.assertIn('BUDGET_EXCEEDED',text)
  output=build(state);self.assertIn(b'250.00',output['html']);self.assertTrue(output['pdf'].startswith(b'%PDF'));self.assertTrue(output['docx'].startswith(b'PK'))
 def test_scenario_alternatives_visible_in_agent_briefing(self):
  at=self.make_app();state=at.session_state['_reviewer_case'];summary=tool_summary('scenario',self.scenario());state['missions']=[{'id':'display-scenario','objective':'Review declared alternatives','status':'draft_requires_review','trace':[],'evidence':[{'id':'T01','tool':'scenario','summary':summary,'result':self.scenario()}],'findings':[],'next_steps':[]}]
  at.sidebar.radio(key='_reviewer_page').set_value('Investigation room').run();self.assert_clean(at)
  self.assertTrue(any('Declared budget INR: 500.00' in x.value for x in at.markdown));self.assertTrue(any('No-action option: available for review' in x.value for x in at.caption));self.assertTrue(any('250.00' in str(x.value) for x in at.dataframe))
 def test_older_summary_is_labelled_not_recorded(self):
  text=evidence_text({'tool':'scenario','summary':{'requested_bundle':{'permitted':False}}});self.assertIn('not recorded',text);self.assertNotIn('available for review',text)
 def test_new_case_clears_previous_run_selection(self):
  state={'_reviewer_case':fresh(),'_reviewer_run_pick':4}
  with patch.object(app.st,'session_state',state):app.store(fresh())
  self.assertNotIn('_reviewer_run_pick',state)
 def test_guided_cases_share_one_objective(self):
  at=self.make_app()
  for case_id in ['CASE-02','CASE-31']:
   at.sidebar.radio(key='_reviewer_page').set_value('Value evidence & guided cases').run();at.selectbox(key='_value_case_pick').set_value(case_id).run();at.checkbox(key='_value_replace_case').check().run();next(x for x in at.button if x.label=='Start this guided investigation').click().run();self.assert_clean(at);self.assertEqual(at.text_area(key='_reviewer_objective').value,DEFAULT_OBJECTIVE)
 def test_follow_up_automatically_selects_new_run_and_older_is_accessible(self):
  at=self.make_app();candidates=iter([decision('ask_user',query='Clarify the intended comparison.'),decision('finish',next_steps=['Review the available evidence.'])])
  def handler(req):
   if req.method=='GET':return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.4,'limit_reset':None}})
   return httpx.Response(200,json={'model':'test/model','choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'id':'call_workflow','type':'function','function':{'name':FUNCTION_NAME,'arguments':json.dumps(next(candidates))}}]}}],'usage':{'prompt_tokens':40,'completion_tokens':40,'total_tokens':80,'cost':.0001}})
  at.session_state['_reviewer_provider']=SessionProvider('private-test-placeholder','test/model',at.session_state['_reviewer_ledger'],transport=httpx.MockTransport(handler))
  at.sidebar.radio(key='_reviewer_page').set_value('Investigation room').run();at.checkbox(key='_reviewer_agent_consent').check().run();next(x for x in at.button if x.label=='Start agent investigation').click().run();self.assert_clean(at);self.assertEqual(at.selectbox(key='_reviewer_run_pick').value,0)
  at.text_area(key='_reviewer_objective').set_value('Complete the review with available evidence.').run();next(x for x in at.button if x.label=='Start agent investigation').click().run();self.assert_clean(at)
  self.assertEqual(at.selectbox(key='_reviewer_run_pick').value,1);self.assertTrue(at.selectbox(key='_reviewer_run_pick').options[0].startswith('Run 2 | draft requires review'))
  self.assertTrue(any(x.value=='State: draft requires review' for x in at.markdown));at.selectbox(key='_reviewer_run_pick').set_value(0).run();self.assert_clean(at);self.assertTrue(any('Clarify the intended comparison.' in x.value for x in at.info))
 def test_case31_owner_final_replays_with_retained_tool_findings(self):
  import hashlib
  from chainshield.agents.reviewer.engine import Investigation
  from test_reviewer_core import FakeRuntime,ScriptedProvider
  from test_value_release_briefing import CASE31_FINDINGS,case31_numeric_evidence
  context={'order_ids':['51629']};retained=case31_numeric_evidence(self.catalog);prior={'evidence':retained,'context_sha256':hashlib.sha256(json.dumps(context,sort_keys=True).encode()).hexdigest()}
  result=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(decision('finish',findings=CASE31_FINDINGS))).run('Complete the retained CASE-31 assessment',context,confirmed=True,prior=prior)
  self.assertEqual(result['status'],'draft_requires_review');self.assertEqual(result['findings'],CASE31_FINDINGS);self.assertEqual(result['reused_tool_findings'],5);self.assertEqual(len(result['trace']),1)
 def test_default_and_system_keep_unknowns_and_essential_clarification(self):
  self.assertIn('list the missing evidence as next steps',DEFAULT_OBJECTIVE);self.assertIn('without changing the declared budget',DEFAULT_OBJECTIVE);self.assertIn('Use ask_user when ambiguous inputs',SYSTEM);self.assertIn('no_action_option_available',SYSTEM)
if __name__=='__main__':unittest.main()
