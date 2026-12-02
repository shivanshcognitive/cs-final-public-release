"""Direct offline service inspection; writes evidence only with --output-dir."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from chainshield.services import ModelRegistry,ShipmentRiskService,TextClassificationService,IncidentAnalysisService

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output-dir",help="Optional project-relative evidence directory");args=parser.parse_args()
    registry=ModelRegistry(ROOT);shipment=ShipmentRiskService(registry);text=TextClassificationService(registry);incident=IncidentAnalysisService(registry)
    health=registry.health()
    examples=[
      shipment.predict({"order_id":"synthetic-order-01","shipping_mode":"First Class","scheduled_shipping_days":1},domain_eligible=True,request_id="shipment-demo"),
      shipment.predict({"shipping_mode":"Drone","scheduled_shipping_days":4},domain_eligible=True,request_id="unseen-mode-demo"),
      shipment.predict({"shipping_mode":"First Class"},request_id="missing-feature-demo"),
      incident.analyze("Flood rescue volunteers need clean water and food.","india_nepal",domain_eligible=True,disaster_type_hint="flood",incident_id="synthetic-incident-01",request_id="india-demo"),
      incident.analyze("Earthquake damaged roads; rescue volunteers need drinking water.","crisismmd",incident_id="synthetic-incident-02",request_id="crisis-demo"),
      text.predict("Hurricane evacuation warning.","india_nepal_type",domain_eligible=True,disaster_type_hint="hurricane",request_id="unsupported-type-demo"),
    ]
    result={"created_at_utc":datetime.now(timezone.utc).isoformat(),"input_origin":"Synthetic demonstration inputs; no historical exposure or final-test rescoring","health":health,"examples":[e.to_dict() for e in examples],"model_fitting":False,"network_requests":False,"LLM_calls":False}
    print("Model health:",health["status"],"; cached models:",health["cached_models"])
    for e in examples:print(e.request_id,e.service,e.status,e.error.code if e.error else "")
    if args.output_dir:
        target=(ROOT/args.output_dir).resolve();target.relative_to(ROOT);target.mkdir(parents=True,exist_ok=True)
        (target/"service-examples.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")
        print("Saved:",target/"service-examples.json")
    else:print(json.dumps(result,indent=2,allow_nan=False))
    if health["status"]!="ready":raise SystemExit(1)
if __name__=="__main__":main()
