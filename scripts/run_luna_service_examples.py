"""Generate separate offline shared-service examples; all HTTP responses are fixtures."""
from pathlib import Path
import sys,json,html
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"tests")]
from test_luna_service import provider,Knowledge,RAW
from chainshield.services.guidance import GuidanceService
from chainshield.services.types import ServiceResponse

def main():
    out=ROOT/"artifacts/reporting/luna-service-v1"
    if (out/"examples.json").exists():raise RuntimeError("Preserve existing examples; no overwrite")
    out.mkdir(parents=True,exist_ok=True)
    p,_=provider();service=GuidanceService(ROOT,knowledge=Knowledge(),provider=p)
    shipment=ServiceResponse("shipment_risk","fixture-model","review_required",{"probability":0.83,"illustrative_fixture":True})
    rows={"retrieval_only":service.answer("What should be assessed?",shipment=shipment).to_dict(),"consent_missing":service.answer("What should be assessed?",generate=True,shipment=shipment).to_dict(),"mock_draft":service.answer("What should be assessed?",generate=True,public_synthetic_input_confirmed=True,shipment=shipment).to_dict()}
    bad=json.loads(json.dumps(RAW));bad["paragraphs"][0]["supports"][0]["quote"]="Unfounded quote"
    rejected,_=provider(candidate=bad)
    rows["mock_rejected"]=GuidanceService(ROOT,knowledge=Knowledge(),provider=rejected).answer("q",generate=True,public_synthetic_input_confirmed=True).to_dict()
    summary={"mode":"offline_mock","live_calls":0,"cost_usd":0,"semantic_quality_established":False,"default_live_enabled":False,"states":{k:v["result"]["generation"]["state"] for k,v in rows.items()}}
    (out/"examples.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
    (out/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    (out/"index.html").write_text('<!doctype html><meta charset="utf-8"><title>Shared Luna service: offline verification</title><h1>Shared guidance service</h1><p>Mock transport and evidence fixtures. This report establishes software behavior, not live content quality. Historical model/provider evaluations remain unchanged.</p><pre>'+html.escape(json.dumps(summary,indent=2))+'</pre>'+''.join('<h2>'+html.escape(k)+'</h2><pre>'+html.escape(json.dumps(v,indent=2))+'</pre>' for k,v in rows.items()),encoding="utf-8")
    print(json.dumps(summary))
if __name__=="__main__":main()
