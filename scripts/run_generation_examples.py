"""Offline mocked-provider review with verified archived real service outputs."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,html,json,socket,sys
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from chainshield.services.types import ServiceResponse
from chainshield.services.reporting import GroundedReportService,digest
from chainshield.knowledge.providers import load_config,OpenRouterProvider
from chainshield.knowledge.synthesis import GroundedSynthesizer
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output-dir");args=parser.parse_args()
    def blocked(*a,**k):raise RuntimeError("Offline examples forbid connections")
    socket.socket.connect=blocked;socket.create_connection=blocked
    path=ROOT/"artifacts/reporting/service-v1/examples.json"
    verification=json.loads((path.parent/"verification.json").read_text(encoding="utf-8"))
    if hashlib.sha256(path.read_bytes()).hexdigest()!=verification["files_sha256"]["artifacts/reporting/service-v1/examples.json"]:
        raise RuntimeError("Archived service evidence hash differs")
    prior=json.loads(path.read_text(encoding="utf-8"))["examples"][0]["response"]["result"]
    values={"shipment":prior["model_predictions"]["shipment"],"incidents":prior["model_predictions"]["incidents"],"scenario":prior["scenario_assumptions_and_constraints"],"knowledge":prior["retrieved_guidance"]["retrieval_response"]}
    for key,value in values.items():
        if digest(value)!=prior["validation"]["input_sha256"][key]:raise RuntimeError("Service snapshot mismatch")
        if value["error"] is not None:raise RuntimeError("Expected successful archived service response")
    services={k:ServiceResponse(**v) for k,v in values.items()}
    e=values["knowledge"]["result"]["evidence"][0]
    examples=[]
    for mode in ["cited_draft","invented_citation","unsupported_number","abstained","rate_limit"]:
        requests=[]
        def handler(request):
            requests.append(True)
            if mode=="rate_limit":return httpx.Response(429,text="Synthetic rate limit")
            c={"abstained":mode=="abstained","paragraphs":[]}
            if not c["abstained"]:
                c["paragraphs"]=[{"text":"Consider the cited carrier guidance during planning." if mode!="unsupported_number" else "Maintain 987654321 copies.",
                    "supports":[{"citation_id":e["citation_id"] if mode!="invented_citation" else "fabricated","quote":e["text"]}]}]
            return httpx.Response(200,json={"model":"test/offline","choices":[{"finish_reason":"stop","message":{"content":json.dumps(c)}}],"usage":{"prompt_tokens":30,"completion_tokens":20,"total_tokens":50}})
        config={**load_config(ROOT),"live_enabled":True,"model":"test/offline"}
        engine=GroundedSynthesizer(OpenRouterProvider(config,"FAKE_OFFLINE_ONLY",transport=httpx.MockTransport(handler)))
        response=GroundedReportService(synthesizer=engine).build("Review carrier guidance with the separate shipment, incident and hypothetical scenario results.",**services,request_id="synthesis-"+mode)
        if response.error:raise RuntimeError(response.error.code)
        examples.append({"case":mode,"mocked_provider_requests":len(requests),"response":response.to_dict()})
        print(mode,response.result["generation"]["state"])
    result={"created_at_utc":datetime.now(timezone.utc).isoformat(),"scope":"Mocked HTTP provider with verified archived real model/retrieval/scenario responses; no new inference or live LLM evaluation.","archived_input":str(path.relative_to(ROOT)),"network_blocked":True,"live_provider_calls":0,"new_training":False,"examples":examples}
    if args.output_dir:
        out=(ROOT/args.output_dir).resolve();out.relative_to(ROOT);out.mkdir(parents=True,exist_ok=True)
        (out/"examples.json").write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
        cards=[]
        for x in examples:
            g=x["response"]["result"]["generation"]
            cards.append("<section><h2>"+html.escape(x["case"])+"</h2><p>State: <strong>"+html.escape(g["state"])+"</strong></p><p>"+html.escape(g["free_form_answer"] or g["failure_code"] or "No answer generated.")+"</p><details><summary>Full report and source evidence</summary><pre>"+html.escape(json.dumps(x["response"],indent=2,ensure_ascii=False))+"</pre></details></section>")
        (out/"index.html").write_text('<!doctype html><meta charset="utf-8"><title>ChainShield cited synthesis</title><style>body{font:16px system-ui;max-width:1050px;margin:40px auto;padding:20px;background:#f3f6fa;color:#18334c}section{background:white;padding:20px;margin:18px 0;border:1px solid #ccd8e4;border-radius:8px}pre{white-space:pre-wrap;overflow-wrap:anywhere}strong{color:#165b76}</style><h1>Cited synthesis: offline integration review</h1><p>'+html.escape(result["scope"])+'</p><p>These fixtures demonstrate transport and validation behavior. They do not measure model answer quality or semantic entailment. Every generated draft requires review; numerical service results remain separate.</p>'+"".join(cards),encoding="utf-8")
        print("Saved",out)
    else:print(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
if __name__=="__main__":main()
