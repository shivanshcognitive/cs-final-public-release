"""Boundary, combined-budget, exposure, provenance and catalog-integrity checks."""
import copy,json,shutil,sys,tempfile,unittest
from pathlib import Path
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from chainshield.services import ScenarioService
class ScenarioTests(unittest.TestCase):
    def setUp(self):self.service=ScenarioService(ROOT)
    def request(self,**kw):return {"hypothetical":True,"budget_inr":"500.00",**kw}
    def result(self,**kw):
        response=self.service.evaluate(self.request(**kw))
        self.assertIsNone(response.error,response.to_dict());return response.result
    def test_monitoring_at_zero_budget(self):
        d=self.result(budget_inr="0.00");permitted=[a["action_id"] for a in d["action_decisions"] if a["permitted"]]
        self.assertEqual(permitted,["MONITOR"])
    def test_exact_boundary_and_contact(self):
        d=self.result(budget_inr="250.00",available_contacts=["carrier"],requested_actions=["CARRIER_CONFIRMATION"])
        self.assertTrue(d["requested_bundle"]["permitted"]);self.assertEqual(d["requested_bundle"]["assumed_total_cost_inr"],"250.00")
        d=self.result(budget_inr="249.99",available_contacts=["carrier"],requested_actions=["CARRIER_CONFIRMATION"])
        self.assertIn("BUDGET_EXCEEDED",d["requested_bundle"]["reasons"])
    def test_contact_and_approval_independent(self):
        d=self.result(budget_inr="2000.00")
        self.assertFalse(next(x for x in d["action_decisions"] if x["action_id"]=="CARRIER_CONFIRMATION")["permitted"])
        self.assertFalse(next(x for x in d["action_decisions"] if x["action_id"]=="EXPEDITED_REVIEW")["permitted"])
        d=self.result(budget_inr="2000.00",approvals=["operations"],available_contacts=["carrier","provider"])
        self.assertTrue(all(x["permitted"] for x in d["action_decisions"]))
    def test_combined_cost_rejected_even_if_individually_permitted(self):
        d=self.result(approvals=["operations"],available_contacts=["carrier"],requested_actions=["CARRIER_CONFIRMATION","EXPEDITED_REVIEW"])
        self.assertTrue(all(x["permitted"] for x in d["action_decisions"]))
        self.assertFalse(d["requested_bundle"]["permitted"]);self.assertEqual(d["requested_bundle"]["assumed_total_cost_inr"],"750.00")
    def test_complete_bundle_exact_budget(self):
        d=self.result(budget_inr="1750.00",approvals=["operations"],available_contacts=["carrier","provider"],requested_actions=["MONITOR","CARRIER_CONFIRMATION","EXPEDITED_REVIEW","ALTERNATIVE_QUOTE"])
        self.assertTrue(d["requested_bundle"]["permitted"])
        self.assertEqual(len(d["feasible_bundles"]),15)
    def test_feasible_bundle_invariants_and_budget_monotonicity(self):
        previous=set()
        for amount in ["0","249.99","250","499.99","500","750","1000","1250","1750"]:
            d=self.result(budget_inr=amount,approvals=["operations"],available_contacts=["carrier","provider"])
            current={tuple(b["action_ids"]) for b in d["feasible_bundles"]}
            self.assertTrue(previous<=current)
            self.assertTrue(all(Decimal(b["assumed_total_cost_inr"])<=Decimal(amount) for b in d["feasible_bundles"]))
            previous=current
    def test_invalid_money_rejected(self):
        for value in [True,False,-1,"-1",float("nan"),float("inf"),"NaN","1.001","1e3",None,{}, "1000000000000"]:
            with self.subTest(value=str(value)):self.assertEqual(self.service.evaluate(self.request(budget_inr=value)).status,"invalid_input")
    def test_currency_and_hypothetical_required(self):
        for request in [{"budget_inr":"500"},self.request(hypothetical=False),self.request(currency="USD")]:
            self.assertEqual(self.service.evaluate(request).status,"invalid_input")
    def test_unknown_fields_and_duplicate_actions_rejected(self):
        for kwargs in [{"ignore_approvals":True},{"requested_actions":["MONITOR","MONITOR"]},{"requested_actions":["UNKNOWN"]},{"approvals":["admin"]},{"available_contacts":["carrier","carrier"]}]:
            self.assertEqual(self.service.evaluate(self.request(**kwargs)).status,"invalid_input")
    def test_original_and_overrides_kept_separate_no_mutation(self):
        request=self.request(original={"order_id":"1","order_date":"2016-01-01","recorded_outcome":1,"prediction":{"probability":0.7}},overrides={"scenario_order_date":"2020-01-01"})
        original=copy.deepcopy(request);response=self.service.evaluate(request)
        self.assertEqual(request,original);self.assertEqual(response.result["original"],original["original"])
        self.assertEqual(response.result["overrides"]["scenario_order_date"],"2020-01-01")
        self.assertFalse(response.result["prediction_provenance_verified"])
    def test_outcome_override_disallowed(self):
        self.assertEqual(self.service.evaluate(self.request(overrides={"recorded_outcome":0})).status,"invalid_input")
    def test_exposure_states_are_not_automatically_upgraded(self):
        for status in ["unknown","user_supplied","hypothetical"]:
            d=self.result(exposure={"status":status})
            self.assertEqual(d["exposure"]["effective_status"],status);self.assertFalse(d["exposure"]["causal_delay_proven"])
    def test_independent_reference_alone_is_not_verification(self):
        d=self.result(exposure={"status":"independently_supported","evidence_refs":["ref1"]})
        self.assertEqual(d["exposure"]["declared_status"],"independently_supported")
        self.assertEqual(d["exposure"]["effective_status"],"unknown")
        self.assertIn("INDEPENDENT_EXPOSURE_NOT_VERIFIED",d["exposure"]["review_reasons"])
    def test_application_verifier_hook_preserves_causal_boundary(self):
        service=ScenarioService(ROOT,exposure_verifier=lambda payload:payload["evidence_refs"]==["trusted-fixture"])
        result=service.evaluate(self.request(exposure={"status":"independently_supported","evidence_refs":["trusted-fixture"]})).result
        self.assertEqual(result["exposure"]["effective_status"],"independently_supported")
        self.assertFalse(result["exposure"]["causal_delay_proven"])
    def test_verifier_exception_requires_review(self):
        def bad(payload):raise RuntimeError("fixture")
        d=ScenarioService(ROOT,exposure_verifier=bad).evaluate(self.request(exposure={"status":"independently_supported","evidence_refs":["ref"]})).result
        self.assertEqual(d["exposure"]["effective_status"],"unknown");self.assertIn("EXPOSURE_VERIFIER_FAILED",d["exposure"]["review_reasons"])
    def test_no_real_execution_or_optimization(self):
        d=self.result()
        self.assertFalse(d["external_actions_executed"]);self.assertFalse(d["optimization_claimed"]);self.assertFalse(d["mitigation_effect_estimated"])
        self.assertFalse(d["assumptions"]["real_authorization_verified"]);self.assertTrue(d["hypothetical"])
    def test_bad_json_and_request_id_rejected(self):
        for kwargs in [{"original":{"prediction":float("nan")}},{"exposure":{"evidence_refs":[{}]}},{"overrides":{"scenario_notes":3}}]:
            self.assertEqual(self.service.evaluate(self.request(**kwargs)).status,"invalid_input")
        for rid in ["",0,False,[]]:self.assertEqual(self.service.evaluate(self.request(),request_id=rid).status,"invalid_input")
    def test_catalog_change_fails_closed(self):
        with tempfile.TemporaryDirectory(prefix="scenario-",dir=ROOT/".tmp") as temp:
            target=Path(temp);p=target/"configs/scenarios/action-catalog.v1.json";p.parent.mkdir(parents=True)
            shutil.copyfile(ROOT/"configs/scenarios/action-catalog.v1.json",p)
            catalog=json.loads(p.read_text());source=target/catalog["source"];source.parent.mkdir(parents=True);shutil.copyfile(ROOT/catalog["source"],source)
            service=ScenarioService(target);p.write_bytes(p.read_bytes()+b" ")
            response=service.evaluate(self.request());self.assertEqual(response.error.code,"SCENARIO_CATALOG_CHANGED")
if __name__=="__main__":unittest.main()
