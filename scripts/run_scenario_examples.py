"""Persist synthetic scenario examples; not model inference or operational execution."""
import html,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from chainshield.services import ScenarioService
CASES=[
("zero_budget",{"hypothetical":True,"budget_inr":"0.00"}),
("carrier_boundary",{"hypothetical":True,"budget_inr":"250.00","available_contacts":["carrier"],"requested_actions":["CARRIER_CONFIRMATION"]}),
("combined_over_budget",{"hypothetical":True,"budget_inr":"500.00","available_contacts":["carrier"],"approvals":["operations"],"requested_actions":["CARRIER_CONFIRMATION","EXPEDITED_REVIEW"]}),
("missing_approval",{"hypothetical":True,"budget_inr":"500.00","requested_actions":["EXPEDITED_REVIEW"]}),
("missing_provider",{"hypothetical":True,"budget_inr":"1000.00","requested_actions":["ALTERNATIVE_QUOTE"]}),
("all_prerequisites",{"hypothetical":True,"budget_inr":"1750.00","approvals":["operations"],"available_contacts":["carrier","provider"],"requested_actions":["MONITOR","CARRIER_CONFIRMATION","EXPEDITED_REVIEW","ALTERNATIVE_QUOTE"]}),
("separate_date_override",{"hypothetical":True,"budget_inr":"250.00","original":{"order_id":"synthetic-example","order_date":"2016-01-01","recorded_outcome":1,"prediction":{"probability":0.7,"source":"synthetic_fixture_not_model_inference"}},"overrides":{"scenario_order_date":"2020-01-01"},"exposure":{"status":"hypothetical"}}),
("unverified_evidence_reference",{"hypothetical":True,"budget_inr":"0.00","exposure":{"status":"independently_supported","evidence_refs":["synthetic-unverified-reference"]}}),
("invalid_currency",{"hypothetical":True,"budget_inr":"250.00","currency":"USD"}),
("invalid_numeric",{"hypothetical":True,"budget_inr":"0.001"})]
def main():
    output=ROOT/"artifacts/scenarios/service-v1";output.mkdir(parents=True,exist_ok=True)
    if (output/"examples.json").exists():raise FileExistsError("Preserve saved examples; new revision required")
    service=ScenarioService(ROOT)
    examples=[{"case":name,"request":request,"response":service.evaluate(request).to_dict()} for name,request in CASES]
    expected_invalid={"invalid_currency","invalid_numeric"}
    for case in examples:
        if case["case"] in expected_invalid:
            if case["response"]["status"]!="invalid_input":raise RuntimeError("Expected invalid input")
        elif case["response"]["error"]:raise RuntimeError("Unexpected scenario error")
    data={"status":"synthetic_service_demonstration_not_end_to_end_or_model_inference","cases":examples,"health":service.health()}
    (output/"examples.json").write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    esc=lambda x:html.escape(str(x))
    parts=['<!doctype html><meta charset="utf-8"><title>ChainShield scenario service</title><style>body{font:17px system-ui;max-width:1200px;margin:40px auto;padding:20px}pre{white-space:pre-wrap;font-size:13px}.notice{background:#fff0cf;padding:20px}details{padding:15px;border-bottom:1px solid #ccc}</style><h1>Deterministic scenario service</h1><p class="notice">Synthetic costs and declarations only. Eligibility is not real authorization. No external actions, real price lookup, route optimization or mitigation-effect prediction.</p><p>Individual and combined action costs, approval and contact prerequisites are checked. Original values remain separate from scenario overrides; example predictions are synthetic fixtures, not trained-model inference.</p><p><a href="examples.json">Full examples</a> | <a href="test-run.log">Scenario tests</a> | <a href="verification.json">Verification</a></p>']
    for case in examples:parts.append('<details><summary>'+esc(case["case"]+" | "+case["response"]["status"])+'</summary><pre>'+esc(json.dumps(case,indent=2))+'</pre></details>')
    (output/"index.html").write_text("".join(parts),encoding="utf-8")
    print(json.dumps({"cases":len(examples),"health":service.health(),"external_execution":False},indent=2))
if __name__=="__main__":main()
