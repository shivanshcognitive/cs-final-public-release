"""Offline replay of the owner-reported hosted denial false positive."""
from pathlib import Path
import copy,json,sys,unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from chainshield.agents.reviewer.engine import checked_findings,unsupported_operational_claim,FindingsFault,Investigation
from chainshield.dashboard.value_release.catalog import Catalog
from test_reviewer_core import decision,ScriptedProvider,FakeRuntime

HOSTED_FINDINGS=[
 {'text':"Order 43813 is a historical Dataco record from Angola, Central Africa, using Standard Class, with scheduled shipping of 4 days and exposure marked unknown. The shipment model reports late-risk probability 0.3470093607902527, but its class is unaccepted and requires review for low confidence; this is not verified shipment exposure.",'evidence_ids':['T01','T05']},
 {'text':"For the India-Nepal message, relevance and earthquake type are predicted as disaster and earthquake; event truth is unverified. Humanitarian classification suggests food_and_medicine but remains review-required with no accepted class. For the CrisisMMD message, screening and humanitarian classifications are predicted as informative and other_relevant_information, respectively; these are model classifications, not verified event truth. Both messages report shipment exposure as unknown.",'evidence_ids':['T03']},
 {'text':"Retrieved guidance advises gathering and analyzing logistics information before operational decisions, including intervention feasibility, costs, and timing; applicability requires operator review.",'evidence_ids':['T04']},
 {'text':"The declared carrier-confirmation and expedited-review bundle at the assumed INR 750.00 is permitted only under hypothetical rules and requires review; no action was executed.",'evidence_ids':['T02']}]

class ClaimDenials(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.catalog=Catalog(ROOT)
  cls.pilot=json.loads((ROOT/'artifacts/value-release/live-evaluation/20261130T194920Z/results.json').read_text(encoding='utf-8'))
  cls.original=cls.pilot['cases'][0]['result'];by_tool={e['tool']:e for e in cls.original['evidence']}
  row=cls.catalog.get('dataco','43813');summary={k:v for k,v in row.items() if k not in {'reference_labels','task_partitions','source_rows'}}
  cls.evidence=[{'id':'T01','tool':'search_orders','summary':{'returned':[summary]},'result':{},'request':decision('search_orders',query='43813')}]
  for tool,identifier in [('scenario','T02'),('incident','T03'),('knowledge','T04'),('shipment','T05')]:
   item=copy.deepcopy(by_tool[tool]);item['id']=identifier;cls.evidence.append(item)
 def test_exact_hosted_four_findings_pass(self):
  self.assertEqual(checked_findings(decision('finish',findings=HOSTED_FINDINGS),self.evidence),HOSTED_FINDINGS)
 def test_graph_replays_finish_using_retained_tools(self):
  prior=copy.deepcopy(self.original);prior['evidence']=self.evidence
  result=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(decision('finish',findings=HOSTED_FINDINGS))).run('Review retained evidence',prior['context'],confirmed=True,prior=prior)
  self.assertEqual(result['status'],'draft_requires_review');self.assertEqual(result['findings'],HOSTED_FINDINGS);self.assertEqual(result['reused_tool_findings'],5);self.assertEqual(len(result['trace']),1)
 def test_explicit_denials(self):
  for text in ['This is not verified shipment exposure.','This is NOT verified shipment exposure.','No verified shipment exposure.','There is no evidence that exposure is confirmed.','We do not claim that exposure is confirmed.','The result is not guaranteed.','Exposure is confirmed has not been established.']:
   with self.subTest(text=text):self.assertIsNone(unsupported_operational_claim(text))
 def test_affirmative_claims_rejected(self):
  for text in ['Exposure is confirmed.','Verified shipment exposure.','The result is guaranteed.','Action executed.','Delay prevented.','Savings achieved.']:
   with self.subTest(text=text):self.assertIsNotNone(unsupported_operational_claim(text))
 def test_disclaimer_cannot_hide_an_affirmative_claim(self):
  for text in ['This is not verified shipment exposure. Savings achieved.','No verified shipment exposure, but exposure is confirmed.','This is not verified shipment exposure; action executed.','We do not claim that exposure is confirmed, yet delay prevented.','This is not verified shipment exposure and savings achieved.']:
   with self.subTest(text=text):self.assertIsNotNone(unsupported_operational_claim(text))
 def test_ambiguous_and_double_negation_remain_reviewable(self):
  for text in ['This is not only verified shipment exposure.','This is not unverified shipment exposure; exposure is confirmed.','We do not deny verified shipment exposure.','This is not verified shipment exposure unless the carrier agrees.','No concern exists: verified shipment exposure.','It is not false that exposure is confirmed.']:
   with self.subTest(text=text):self.assertIsNotNone(unsupported_operational_claim(text))
 def test_validation_diagnostic_identifies_the_claim(self):
  candidate=decision('finish',findings=[{'text':'This is not verified shipment exposure; savings achieved.','evidence_ids':['T05']}])
  with self.assertRaises(FindingsFault) as caught:checked_findings(candidate,self.evidence)
  self.assertEqual(caught.exception.code,'AGENT_CLAIM');self.assertEqual(caught.exception.validation['claim_pattern'],'savings achieved')
 def test_existing_live_pilot_findings_still_pass(self):
  for case in self.pilot['cases']:
   result=case['result'];self.assertEqual(checked_findings(result['decision'],result['evidence']),result['findings'])
if __name__=='__main__':unittest.main()
