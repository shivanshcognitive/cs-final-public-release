"""Two free-only diagnostic probes. Never retries consumed reservations."""
from __future__ import annotations
from pathlib import Path
from datetime import datetime,timezone
import argparse,hashlib,html,json,os,socket,sys,time
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/"src"),str(ROOT/"scripts")]
import evaluate_free_generation as base
from chainshield.knowledge.providers import OpenRouterProvider,load_config,strict_json
from chainshield.knowledge.synthesis import GroundedSynthesizer,packet
from chainshield.services.reporting import GroundedReportService
from chainshield.services.types import ServiceResponse
CONFIG="configs/knowledge/free-diagnostic.v1.json"
OUTPUT="artifacts/reporting/free-diagnostic-v1"
PINNED=("src/chainshield/knowledge/providers.py","src/chainshield/services/reporting.py","src/chainshield/knowledge/synthesis.py","src/chainshield/knowledge/generation.py","scripts/evaluate_free_generation.py","scripts/diagnose_free_generation.py")
def inputs(root):
    config=strict_json((root/CONFIG).read_text(encoding="utf-8"))
    if config["schema_version"]!=1 or tuple(x["id"] for x in config["models"])!=base.MODELS or config["maximum_total_requests"]!=2 or config["maximum_per_model"]!=1 or config["automatic_retries"]!=0 or config["paid_fallbacks"] is not False or config["public_synthetic_only"] is not True or config["case_id"]!="F01" or config["max_output_tokens"]!=2048 or config["timeout_seconds"]!=30 or config["minimum_spacing_seconds"]<6:
        raise RuntimeError("Diagnostic protocol differs from approved two-probe limits")
    if [x["allow_data_collection"] for x in config["models"]]!=[True,False]:raise RuntimeError("Privacy settings changed")
    for rel,value in config["source_files_sha256"].items():
        p=(root/rel).resolve();p.relative_to(root.resolve())
        if base.sha(p)!=value:raise RuntimeError("Original evidence changed; inspect before continuing")
    source=root/"artifacts/reporting/free-comparison-v1"
    frozen=strict_json((source/"frozen.json").read_text(encoding="utf-8"))
    if base.sha(source/"prepared.json")!=frozen["prepared_sha256"]:raise RuntimeError("Original prepared inputs differ")
    for rel,value in config["source_code_before_patch"].items():
        snapshot=root/OUTPUT/(Path(rel).stem+"-before.py.txt")
        if base.sha(snapshot)!=value or frozen["code_sha256"][rel]!=value:raise RuntimeError("Before-patch source binding mismatch")
    original=strict_json((source/"prepared.json").read_text(encoding="utf-8"))
    case=next(c for c in original["cases"] if c["id"]==config["case_id"])
    if base.digest(case["packet"])!=config["packet_sha256"] or case["packet"]!=packet(case["question"],case["evidence_records"]):raise RuntimeError("Diagnostic packet differs")
    if not case["evidence_records"] or any(e["source_kind"]!="public_operational_guidance" for e in case["evidence_records"]):raise RuntimeError("Only original public evidence permitted")
    rows=base.journal(source/"live-journal.jsonl");counts={}
    for row in rows:
        if row.get("event")=="result":
            g=(row["response"].get("result") or {}).get("generation",{})
            key=row["model"]+" | "+str(g.get("failure_code"))
            counts[key]=counts.get(key,0)+1
    return {"protocol":config,"case":case,"original_failures":counts}
def prepare(root,out):
    if (out/"binding.json").exists() or (out/"prepared.json").exists():raise RuntimeError("Diagnostic preparation already exists; do not overwrite")
    data=inputs(root);out.mkdir(parents=True,exist_ok=True)
    base.write_json(out/"prepared.json",data)
    base.write_json(out/"binding.json",{"config_sha256":base.sha(root/CONFIG),"prepared_sha256":base.sha(out/"prepared.json"),"code_sha256":{rel:base.sha(root/rel) for rel in PINNED}})
    render(out,data,[],False);print("Prepared two diagnostic probes; no live calls made.")
def load(root,out):
    current=inputs(root)
    binding=strict_json((out/"binding.json").read_text(encoding="utf-8"))
    if base.sha(root/CONFIG)!=binding["config_sha256"] or base.sha(out/"prepared.json")!=binding["prepared_sha256"] or set(binding["code_sha256"])!=set(PINNED) or any(base.sha(root/p)!=h for p,h in binding["code_sha256"].items()):
        raise RuntimeError("Diagnostic inputs/code changed after preparation")
    data=strict_json((out/"prepared.json").read_text(encoding="utf-8"))
    if data!=current:raise RuntimeError("Diagnostic preparation/source mismatch")
    return data
def validate_rows(rows,packet_hash):
    reserved={};finished=set()
    for row in rows:
        model=row.get("model")
        if model not in base.MODELS or row.get("packet_sha256")!=packet_hash:raise RuntimeError("Diagnostic journal model/packet mismatch")
        if row.get("event")=="reserved":
            if model in reserved:raise RuntimeError("Duplicate diagnostic reservation")
            reserved[model]=row
        elif row.get("event")=="result":
            if model not in reserved or model in finished:raise RuntimeError("Diagnostic result lacks unique reservation")
            finished.add(model)
        else:raise RuntimeError("Unknown diagnostic journal event")
    if len(reserved)>2:raise RuntimeError("Two-probe allowance exceeded")
    return reserved,finished
def run(root,out,*,mock=False):
    data=load(root,out);case=data["case"];config=data["protocol"]
    key="FAKE_DIAGNOSTIC_KEY" if mock else os.environ.get("OPENROUTER_API_KEY","").strip()
    if not key:raise RuntimeError("API key unavailable. Supply it privately; no probe was made.")
    mode="mock" if mock else "live";path=out/(mode+"-journal.jsonl")
    with base.exclusive(out/(mode+".lock")):
        rows=base.journal(path);reserved,finished=validate_rows(rows,case["packet_sha256"])
        for entry in config["models"]:
            model=entry["id"]
            if model in reserved:continue
            if not mock and reserved:
                remaining=config["minimum_spacing_seconds"]-(time.time()-max(x["epoch"] for x in reserved.values()))
                if remaining>0:time.sleep(remaining)
            reservation={"event":"reserved","model":model,"packet_sha256":case["packet_sha256"],"epoch":time.time()}
            base.append(path,reservation);rows.append(reservation);reserved[model]=reservation
            settings={**load_config(root),"live_enabled":True,"model":model,"max_calls":1,"max_output_tokens":config["max_output_tokens"],"timeout_seconds":config["timeout_seconds"]}
            def handler(request):
                # Illustrative branches only, NOT a diagnosis of the real failed run.
                if model==base.MODELS[0]:
                    return httpx.Response(200,json={"model":model,"choices":[{"finish_reason":"length","message":{"content":""}}],"usage":{"prompt_tokens":1200,"completion_tokens":2048,"total_tokens":3248,"completion_tokens_details":{"reasoning_tokens":2048},"cost":0}})
                return httpx.Response(404,json={"error":{"code":404,"message":"No endpoints found matching your data policy. FAKE_DO_NOT_PERSIST"}})
            provider=OpenRouterProvider(settings,key,allow_live=not mock,transport=httpx.MockTransport(handler) if mock else None,
                evaluation_policy={"public_synthetic_only":True,"allow_data_collection":entry["allow_data_collection"],"packet_sha256s":[case["packet_sha256"]]})
            knowledge=ServiceResponse("knowledge_retrieval","diagnostic-F01","review_required",{"evidence":case["evidence_records"],"provenance":case["retrieval_provenance"]})
            start=time.perf_counter()
            response=GroundedReportService(synthesizer=GroundedSynthesizer(provider)).build(case["question"],knowledge=knowledge,request_id="diagnostic-"+mode)
            result={"event":"result","model":model,"packet_sha256":case["packet_sha256"],"latency_seconds":time.perf_counter()-start,"response":response.to_dict()}
            base.append(path,result);rows.append(result)
            render(out,data,rows,mock)
            g=(response.result or {}).get("generation",{})
            safe=g.get("provider_diagnostics") or (g.get("provider_metadata") or {}).get("diagnostics") or {}
            print(mode,model,g.get("state",response.status),g.get("failure_code"),json.dumps(safe,sort_keys=True),flush=True)
            if g.get("failure_code")=="PROVIDER_NONZERO_COST":raise RuntimeError("Nonzero cost reported; stop.")
        render(out,data,rows,mock);print("Diagnostic reservations:",len(reserved),"; no retries; original comparison unchanged.")
def render(out,data,rows,mock):
    reserved={r["model"] for r in rows if r["event"]=="reserved"}
    results={r["model"]:r for r in rows if r["event"]=="result"}
    mode="mock" if mock else "live";prefix=mode+"-" if rows else ""
    summary=[]
    for entry in data["protocol"]["models"]:
        model=entry["id"];row=results.get(model)
        g=((row["response"].get("result") or {}).get("generation",{}) if row else {})
        details=g.get("provider_diagnostics") or (g.get("provider_metadata") or {}).get("diagnostics") or {}
        summary.append({"model":model,"state":g.get("state","interrupted_not_retried" if model in reserved else "not_run"),"failure_code":g.get("failure_code"),"safe_diagnostics":details,"latency_seconds":row["latency_seconds"] if row else None})
    value={"mode":mode if rows else "prepared_not_run","results":summary,"mock_responses_are_illustrative":bool(mock),"live_quality_evaluated":False,"raw_provider_errors_persisted":False,"original_comparison_modified":False,"winner":None}
    base.write_json(out/(prefix+"summary.json"),value)
    cards=[]
    for item in summary:
        details=item["safe_diagnostics"]
        fields=[("HTTP status",details.get("http_status")),("Completion reason",details.get("finish_reason")),("Safe category (heuristic)",details.get("category")),("Content returned",details.get("has_content")),("Refusal flag",details.get("has_refusal")),("Tool-call flag",details.get("has_tool_calls")),("Completion tokens",details.get("completion_tokens")),("Reasoning tokens",details.get("reasoning_tokens"))]
        table="".join("<tr><th>"+html.escape(label)+"</th><td>"+html.escape(str(value) if value is not None else "Not available")+"</td></tr>" for label,value in fields)
        cards.append("<section><h2>"+html.escape(item["model"])+"</h2><p>State: <b>"+html.escape(item["state"])+"</b>; code: "+html.escape(item["failure_code"] or "none")+"</p><table>"+table+"</table></section>")
    banner="Illustrative mocked diagnostic behavior. These are NOT the causes observed in the real run." if mock and rows else "Two live diagnostic probes; no answer-quality winner is selected." if rows else "Ready for two probes. No new live responses exist yet."
    page='<!doctype html><meta charset="utf-8"><title>ChainShield provider diagnostics</title><style>body{font:17px system-ui;background:#eef4fa;color:#19384e;max-width:1050px;margin:35px auto;padding:20px}section{background:white;border:1px solid #c9d7e3;border-radius:10px;padding:22px;margin:20px 0}table{border-collapse:collapse;width:100%}td,th{border:1px solid #d0dce7;padding:10px;text-align:left}aside{padding:20px;background:#fff2d7}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>Free-provider diagnostic probes</h1><aside>'+html.escape(banner)+'</aside><p>Original run:Liquid12 PROVIDER_INCOMPLETE;Particle12 PROVIDER_HTTP. The original log did not retain precise completion reasons or HTTP status; those causes remain unknown until new live probes are inspected.</p>'+"".join(cards)+'<p>Only typed, allowlisted facts are stored. Categories classify limited provider message patterns and are not definitive root-cause proof. No raw error body, credentials or headers are retained. Token, schema and privacy policies remain unchanged.</p>'
    (out/(prefix+"index.html")).write_text(page,encoding="utf-8")
def main():
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group()
    g.add_argument("--prepare",action="store_true");g.add_argument("--mock",action="store_true");g.add_argument("--live",action="store_true")
    args=p.parse_args();out=ROOT/OUTPUT
    if not (args.prepare or args.mock or args.live):
        print("Diagnostic prepared:",(out/"binding.json").exists(),"; key available:",bool(os.environ.get("OPENROUTER_API_KEY","").strip()),"; live journal exists:",(out/"live-journal.jsonl").exists());return
    if not args.live:
        def blocked(*a,**k):raise RuntimeError("Offline diagnostic forbids connections")
        socket.socket.connect=blocked;socket.create_connection=blocked
    try:
        if args.prepare:prepare(ROOT,out)
        else:run(ROOT,out,mock=args.mock)
    except Exception as error:
        print("Stopped:",str(error) if isinstance(error,RuntimeError) else "Diagnostic could not complete safely.",file=sys.stderr);raise SystemExit(2)
if __name__=="__main__":main()
