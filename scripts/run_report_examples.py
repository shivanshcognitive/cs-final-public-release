"""Real offline service integration plus labelled selector fixtures; optional evidence export."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,html,json,socket,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from chainshield.services import ModelRegistry,ShipmentRiskService,IncidentAnalysisService,ScenarioService
from chainshield.services.reporting import GroundedReportService
from chainshield.knowledge.service import KnowledgeService
class FixtureSelector:
    """Deterministic wiring fixture, not an LLM or relevance evaluator."""
    def __init__(self,mode):self.mode=mode
    def select(self,packet):
        if self.mode=="failure":raise RuntimeError("Synthetic provider failure")
        if self.mode=="fabricated":return {"guidance":[{"citation_id":"fabricated","quote":"Invented"}]}
        e=packet["evidence"][0]
        return {"guidance":[{"citation_id":e["citation_id"],"quote":e["text"]}]}
def main():
    p=argparse.ArgumentParser();p.add_argument("--output-dir");args=p.parse_args()
    def blocked(*a,**k):raise RuntimeError("Network prohibited in offline examples")
    socket.socket.connect=blocked;socket.create_connection=blocked
    registry=ModelRegistry(ROOT)
    shipment=ShipmentRiskService(registry).predict({"order_id":"synthetic-report-order","shipping_mode":"First Class","scheduled_shipping_days":1},domain_eligible=True,request_id="report-shipment")
    incident=IncidentAnalysisService(registry).analyze("Flood rescue volunteers need drinking water and food.","india_nepal",domain_eligible=True,disaster_type_hint="flood",incident_id="synthetic-report-incident",request_id="report-incident")
    scenario=ScenarioService(ROOT).evaluate({"hypothetical":True,"budget_inr":"500","available_contacts":["carrier"],"approvals":["operations"],"requested_actions":["CARRIER_CONFIRMATION","EXPEDITED_REVIEW"],"original":{"order_id":"synthetic-report-order"},"exposure":{"status":"unknown"}},request_id="report-scenario")
    knowledge=KnowledgeService.for_guidance(ROOT).retrieve_guidance("What carrier checks support road transport planning?",source_scope="operational_guidance",request_id="report-knowledge")
    for response in [shipment,incident,scenario,knowledge]:
        if response.error is not None:raise RuntimeError("Upstream failed: "+response.service+":"+response.error.code)
    examples=[]
    for mode in ["unavailable","exact_excerpt_fixture","fabricated","failure"]:
        selector=None if mode=="unavailable" else FixtureSelector(mode)
        response=GroundedReportService(selector=selector).build("Review this hypothetical shipment and incident independently; provide carrier guidance.",shipment=shipment,incidents=incident,scenario=scenario,knowledge=knowledge,request_id="report-"+mode)
        if response.error:raise RuntimeError(response.error.code)
        examples.append({"case":mode,"selector_is_fixture":True,"response":response.to_dict()})
        print(mode,response.result["generation"]["state"])
    result={"created_at_utc":datetime.now(timezone.utc).isoformat(),"scope":"Synthetic inputs with real frozen model inference, repaired hybrid retrieval and deterministic scenario service. Selectors are fixtures, not an LLM evaluation.","network_blocked":True,"classifier_training":False,"live_provider_calls":False,"examples":examples}
    if args.output_dir:
        target=(ROOT/args.output_dir).resolve();target.relative_to(ROOT)
        target.mkdir(parents=True,exist_ok=True)
        payload=json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n"
        (target/"examples.json").write_text(payload,encoding="utf-8")
        cards="".join("<h2>"+html.escape(x["case"])+"</h2><pre>"+html.escape(json.dumps(x["response"],indent=2,ensure_ascii=False))+"</pre>" for x in examples)
        (target/"index.html").write_text('<!doctype html><meta charset="utf-8"><title>ChainShield grounded reporting</title><style>body{font:16px system-ui;max-width:1100px;margin:40px auto;padding:20px;background:#f5f7fa;color:#182b42}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:20px;border:1px solid #ccd6e0}h1,h2{color:#154e75}</style><h1>Grounded reporting: offline integration review</h1><p>'+html.escape(result["scope"])+'</p><p>Exact citation and excerpt matching do not establish relevance, completeness, currency or jurisdiction. Every report requires review. No actions executed or causal exposure inferred.</p>'+cards,encoding="utf-8")
        print("Evidence:",target)
    else:print(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
if __name__=="__main__":main()
