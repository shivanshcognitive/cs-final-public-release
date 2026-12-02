import unittest,sys,json,math
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from chainshield.services.value_release.runtime import ValueRuntime
from chainshield.dashboard.value_release.catalog import Catalog
from chainshield.dashboard.value_release.workspace import shipment_input
from chainshield.agents.reviewer.engine import Investigation
from test_reviewer_core import ScriptedProvider,decision
class ValueService(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.runtime=ValueRuntime(ROOT);cls.catalog=Catalog(ROOT);cls.pack=json.loads((ROOT/'data/value-release/walkthroughs.json').read_text(encoding='utf-8'))
 def test_forty_unique_cases_and_actual_probabilities(self):
  seen=set();groups={}
  for item in self.pack['cases']:
   self.assertNotIn(item['order_id'],seen);seen.add(item['order_id']);row=self.catalog.get('dataco',item['order_id']);response=self.runtime.shipment(shipment_input(row),True)
   self.assertIsNone(response.get('error'),response);result=response['result'];p=result['details']['late_risk_probability'];self.assertAlmostEqual(p,item['research_candidate_probability'],places=6)
   explanation=result['explanation'];total=explanation['intercept']+sum(x['contribution'] for x in explanation['terms'])+explanation['unshown_contribution'];self.assertAlmostEqual(1/(1+math.exp(-total)),p,places=5)
   groups.setdefault(row['shipping_mode'],set()).add(round(p,6));self.assertEqual(result['details']['shipment_exposure'],'unknown')
   self.assertEqual({m['dataset'] for m in item['messages']},{'india_nepal','crisismmd'})
  self.assertEqual(len(seen),40);self.assertTrue(all(len(x)>1 for x in groups.values()),groups)
 def test_provider_and_archive_accept_plain_json_contract(self):
  from chainshield.dashboard.release.continuity import scan
  from chainshield.agents.reviewer.engine import tool_summary
  row=self.catalog.get('dataco','59395');response=self.runtime.shipment(shipment_input(row),True);scan(response);scan(tool_summary('shipment',[{'id':'59395','response':response}]))
 def test_source_mismatch_rejected(self):
  row=self.catalog.get('dataco','59395');record=shipment_input(row);record['scheduled_shipping_days']=99
  self.assertEqual(self.runtime.shipment(record,True)['error']['code'],'INPUT_SOURCE_MISMATCH')
 def test_manual_fallback_explicit(self):
  response=self.runtime.shipment({'order_id':'USER-NEW','shipping_mode':'Standard Class','scheduled_shipping_days':4},True)
  self.assertIsNone(response.get('error'),response);self.assertEqual(response['result']['details']['estimator_route'],'frozen_shipping_profile_fallback')
 def test_unknown_domain_requires_review(self):
  row=self.catalog.get('dataco','59395');result=self.runtime.shipment(shipment_input(row),False)
  self.assertIn('DOMAIN_UNCONFIRMED',result['result']['reason_codes'])
 def test_agent_uses_same_service(self):
  row=self.catalog.get('dataco','59395');provider=ScriptedProvider(decision('shipment',order_ids=['59395']),decision('finish',findings=[{'text':'Inspect the historical shipment estimate before deciding.','evidence_ids':['T01']}]))
  result=Investigation(self.runtime,self.catalog,provider).run('Assess order',{'order_ids':['59395']},confirmed=True)
  self.assertEqual(result['status'],'draft_requires_review');self.assertEqual(result['evidence'][0]['result'][0]['response']['result']['model_id'],'dataco_full_risk_value_v1')
 def test_feature_store_excludes_outcomes(self):
  registry,records,model=self.runtime.assets();self.assertEqual(len(records),65752)
  fields=set(registry['feature_spec']['numeric_features']+registry['feature_spec']['categorical_features'])
  self.assertEqual(len(fields),18)
  self.assertTrue(all(set(row)==fields for row in records.values()))
if __name__=='__main__':unittest.main()