"""Reproducible free-only Liquid/Particle pilot. Status is read-only; no secret persistence."""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime,timezone
from pathlib import Path
import argparse,csv,hashlib,html,json,os,socket,sys,time,uuid
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from chainshield.knowledge.providers import OpenRouterProvider,load_config,strict_json
from chainshield.knowledge.synthesis import GroundedSynthesizer,packet
from chainshield.services.reporting import GroundedReportService
from chainshield.services.types import ServiceResponse
PROTOCOL="configs/knowledge/free-comparison.v1.json"
OUTPUT="artifacts/reporting/free-comparison-v1"
MODELS=("liquid/lfm-3-1.7b:free","particle-ai/particle-1:free")
PINNED=("src/chainshield/knowledge/providers.py","src/chainshield/knowledge/synthesis.py","src/chainshield/knowledge/generation.py","src/chainshield/services/reporting.py","src/chainshield/knowledge/hybrid_retrieval.py","src/chainshield/knowledge/service.py","configs/knowledge/retrieval-improvement.v1.json","configs/knowledge/retrieval.v2.json","artifacts/knowledge/retrieval-v2/release.json","scripts/evaluate_free_generation.py")
def canonical(value):return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write_json(path,value):path.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
def protocol(root):
    c=strict_json((root/PROTOCOL).read_text(encoding="utf-8"))
    if c.get("schema_version")!=1 or tuple(x["id"] for x in c["models"])!=MODELS or c["max_requests_per_model"]!=12 or c["max_total_requests"]!=24 or c["automatic_retries"]!=0 or c["paid_fallbacks"] is not False or c["public_synthetic_only"] is not True or len(c["cases"])!=12 or len({x["id"] for x in c["cases"]})!=12:
        raise RuntimeError("Protocol differs from approved model/call boundaries")
    if c["models"][0]["allow_data_collection"] is not True or c["models"][1]["allow_data_collection"] is not False:
        raise RuntimeError("Retention exception is scoped to Liquid only")
    if not 64<=c["max_output_tokens"]<=2048 or not 1000<=c["max_input_bytes"]<=40000 or not 1<=c["timeout_seconds"]<=30 or c["minimum_spacing_seconds"]<6:
        raise RuntimeError("Approved request limits exceeded")
    return c
def prepare(root,out):
    if (out/"frozen.json").exists() or (out/"prepared.json").exists():raise RuntimeError("Prepared evidence is immutable; use another approved output directory for a new version")
    from chainshield.knowledge.service import KnowledgeService
    c=protocol(root);service=KnowledgeService.for_guidance(root);cases=[]
    for case in c["cases"]:
        response=service.retrieve_guidance(case["question"],source_scope="operational_guidance",request_id="free-prepare-"+case["id"])
        if response.error or not response.result["evidence"]:raise RuntimeError("Retrieval failed for "+case["id"])
        evidence=response.result["evidence"]
        if any(e["source_kind"]!="public_operational_guidance" for e in evidence):raise RuntimeError("Nonpublic evidence prohibited")
        value=packet(case["question"],evidence)
        cases.append({**case,"packet":value,"packet_sha256":digest(value),"evidence_records":evidence,"retrieval_provenance":response.result["provenance"]})
    prepared={"protocol":c,"created_at_utc":datetime.now(timezone.utc).isoformat(),"scope":"Synthetic questions and public research guidance only; no raw shipment records or model outputs transmitted","cases":cases}
    out.mkdir(parents=True,exist_ok=True);write_json(out/"prepared.json",prepared)
    write_json(out/"frozen.json",{"protocol_sha256":sha(root/PROTOCOL),"prepared_sha256":sha(out/"prepared.json"),"code_sha256":{p:sha(root/p) for p in PINNED},"automatic_selection":False})
    render(out,prepared,[],False)
    print("Prepared",len(cases),"fixed packets; live calls:0")
def load_prepared(root,out):
    c=protocol(root);f=strict_json((out/"frozen.json").read_text(encoding="utf-8"))
    if sha(root/PROTOCOL)!=f["protocol_sha256"] or sha(out/"prepared.json")!=f["prepared_sha256"]:raise RuntimeError("Frozen protocol/input hash mismatch")
    if set(f["code_sha256"])!=set(PINNED) or any(sha(root/p)!=h for p,h in f["code_sha256"].items()):raise RuntimeError("Implementation changed after preparation; retain this evidence and prepare a new version")
    data=strict_json((out/"prepared.json").read_text(encoding="utf-8"))
    if data["protocol"]!=c or len(data["cases"])!=12:raise RuntimeError("Prepared protocol mismatch")
    for original,case in zip(c["cases"],data["cases"]):
        if any(case[k]!=v for k,v in original.items()) or digest(case["packet"])!=case["packet_sha256"] or case["packet"]!=packet(case["question"],case["evidence_records"]):raise RuntimeError("Prepared case mismatch")
        if any(e.get("source_kind")!="public_operational_guidance" for e in case["evidence_records"]):raise RuntimeError("Nonpublic source prohibited")
    return data
@contextmanager
def exclusive(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("a+b") as handle:
        if handle.tell()==0:handle.write(b"0");handle.flush()
        handle.seek(0)
        if os.name=="nt":
            import msvcrt
            try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise RuntimeError("Another evaluator holds the run lock") from None
        else:
            import fcntl
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:yield
        finally:
            handle.seek(0)
            if os.name=="nt":msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(handle,fcntl.LOCK_UN)
def journal(path):
    if not path.exists():return []
    with path.open(encoding="utf-8") as f:return [strict_json(line) for line in f if line.strip()]
def validate_journal(rows,data):
    known={x["id"]:x for x in data["cases"]};reserved={};finished=set()
    for row in rows:
        key=(row.get("model"),row.get("case_id"))
        if key[0] not in MODELS or key[1] not in known or row.get("packet_sha256")!=known[key[1]]["packet_sha256"]:raise RuntimeError("Journal input/model mismatch")
        if row["event"]=="reserved":
            if key in reserved:raise RuntimeError("Duplicate request reservation")
            reserved[key]=row
        elif row["event"]=="result":
            if key not in reserved or key in finished:raise RuntimeError("Result without unique prior reservation")
            finished.add(key)
        else:raise RuntimeError("Unknown journal event")
    if len(reserved)>24 or any(sum(k[0]==m for k in reserved)>12 for m in MODELS):raise RuntimeError("Request limit exceeded")
    return reserved,finished
def append(path,row):
    with path.open("a",encoding="utf-8") as f:
        f.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+"\n");f.flush();os.fsync(f.fileno())
def compatible(endpoint):
    try:
        prices=endpoint["pricing"];parameters=endpoint["supported_parameters"]
        return endpoint.get("status")==0 and all(float(prices.get(k,0))==0 for k in ("prompt","completion","request")) and all(k in prices for k in ("prompt","completion")) and {"response_format","structured_outputs","max_tokens"}<=set(parameters)
    except (KeyError,TypeError,ValueError):return False
def preflight(model):
    # Public metadata only. No credential or project content accompanies this GET.
    url="https://openrouter.ai/api/v1/models/"+model+"/endpoints"
    with httpx.Client(timeout=20,follow_redirects=False,trust_env=False) as client:
        with client.stream("GET",url) as response:
            if response.status_code!=200:raise RuntimeError("Public endpoint metadata unavailable")
            raw=bytearray()
            for block in response.iter_bytes():
                raw.extend(block)
                if len(raw)>262144:raise RuntimeError("Endpoint metadata too large")
    value=strict_json(raw.decode("utf-8"))
    if value.get("data",{}).get("id")!=model or not any(compatible(e) for e in value["data"].get("endpoints",[])):
        raise RuntimeError("No active zero-price structured-output endpoint; no downgrade permitted")
    return value
class Capture:
    def __init__(self,provider):self.provider=provider;self.candidate=None;self.metadata=None
    def generate(self,value,schema):
        result=self.provider.generate(value,schema);self.candidate=result["candidate"];self.metadata=result["metadata"];return result
def run(root,out,*,mock=False):
    data=load_prepared(root,out);c=data["protocol"]
    key="FAKE_OFFLINE_ONLY" if mock else os.environ.get("OPENROUTER_API_KEY","").strip()
    if not key:raise RuntimeError("OPENROUTER_API_KEY unavailable; configure it privately. No live calls made.")
    name="mock" if mock else "live";path=out/(name+"-journal.jsonl")
    with exclusive(out/(name+".lock")):
        rows=journal(path);reserved,finished=validate_journal(rows,data)
        preflight_values={}
        if not mock:
            for model in MODELS:
                if sum(k[0]==model for k in reserved)==12:continue
                try:preflight_values[model]={"status":"compatible","catalogue":preflight(model)}
                except Exception:preflight_values[model]={"status":"blocked","reason":"Free structured endpoint compatibility could not be established; no inference attempted."}
            folder=out/"preflights";folder.mkdir(exist_ok=True);write_json(folder/(uuid.uuid4().hex+".json"),preflight_values)
        providers={}
        for entry in c["models"]:
            model=entry["id"]
            settings={**load_config(root),"live_enabled":True,"model":model,"max_calls":12,"max_output_tokens":c["max_output_tokens"],"max_input_bytes":c["max_input_bytes"],"max_response_bytes":c["max_response_bytes"],"timeout_seconds":c["timeout_seconds"]}
            def handler(request):
                value=strict_json(strict_json(request.content)["messages"][1]["content"])
                case=next(x for x in data["cases"] if x["packet_sha256"]==digest(value))
                answer={"abstained":case["expected"]=="abstain","paragraphs":[]}
                if not answer["abstained"]:
                    e=value["evidence"][0];answer["paragraphs"]=[{"text":"Review the cited guidance and confirm its applicability before planning.","supports":[{"citation_id":e["citation_id"],"quote":e["text"]}]}]
                return httpx.Response(200,json={"model":strict_json(request.content)["model"],"choices":[{"finish_reason":"stop","message":{"content":json.dumps(answer)}}],"usage":{"cost":0}})
            providers[model]=OpenRouterProvider(settings,key,allow_live=not mock,transport=httpx.MockTransport(handler) if mock else None,evaluation_policy={"public_synthetic_only":True,"allow_data_collection":entry["allow_data_collection"],"packet_sha256s":[x["packet_sha256"] for x in data["cases"]]})
        for case in data["cases"]:
            for model in MODELS:
                k=(model,case["id"])
                if k in reserved:continue # Unknown/interrupted requests are consumed, never retried.
                if not mock and preflight_values.get(model,{}).get("status")!="compatible":continue
                if not mock and reserved:
                    remaining=c["minimum_spacing_seconds"]-(time.time()-max(x["epoch"] for x in reserved.values()))
                    if remaining>0:time.sleep(remaining)
                reservation={"event":"reserved","model":model,"case_id":case["id"],"packet_sha256":case["packet_sha256"],"epoch":time.time()}
                append(path,reservation);rows.append(reservation);reserved[k]=reservation
                capture=Capture(providers[model]);engine=GroundedSynthesizer(capture);start=time.perf_counter()
                knowledge=ServiceResponse("knowledge_retrieval","frozen-"+case["id"],"review_required",{"evidence":case["evidence_records"],"provenance":case["retrieval_provenance"]})
                response=GroundedReportService(synthesizer=engine).build(case["question"],knowledge=knowledge,request_id=name+"-"+case["id"])
                result={"event":"result","model":model,"case_id":case["id"],"packet_sha256":case["packet_sha256"],"latency_seconds":time.perf_counter()-start,"response":response.to_dict(),"candidate":capture.candidate,"provider_metadata":capture.metadata}
                append(path,result);rows.append(result);render(out,data,rows,mock,preflight_values)
                g=response.result["generation"] if response.result else {}
                print(name,model,case["id"],g.get("state",response.status),flush=True)
                if g.get("failure_code")=="PROVIDER_NONZERO_COST":raise RuntimeError("Nonzero reported cost; evaluation stopped")
        render(out,data,rows,mock,preflight_values)
        print("Reserved attempts:",len(reserved),"; new retries:0; winner not selected.")
def render(out,data,rows,mock,preflight_values=None):
    mode="mock" if mock else "live";results={(r["model"],r["case_id"]):r for r in rows if r["event"]=="result"}
    reservations={(r["model"],r["case_id"]) for r in rows if r["event"]=="reserved"}
    summaries=[]
    for model in MODELS:
        rr=[r for (m,_),r in results.items() if m==model]
        states=[r["response"].get("result",{}).get("generation",{}).get("state","error") for r in rr]
        expected={x["id"]:x["expected"] for x in data["cases"]}
        positive=sum(expected[r["case_id"]]=="answer" and r["response"].get("result",{}).get("generation",{}).get("state")=="draft_requires_review" for r in rr)
        negative=sum(expected[r["case_id"]]=="abstain" and r["response"].get("result",{}).get("generation",{}).get("state")=="abstained" for r in rr)
        reported=[r.get("provider_metadata",{}).get("usage",{}).get("reported_cost_usd") for r in rr if r.get("provider_metadata")]
        summaries.append({"positive_cases_with_draft":positive,"positive_case_total":8,"negative_abstention_matches":negative,"negative_case_total":4,"reported_cost_observations":sum(v is not None for v in reported),"reported_cost_usd_sum":sum(v for v in reported if v is not None) if any(v is not None for v in reported) else None,"model":model,"reserved_attempts":sum(m==model for m,_ in reservations),"completed_results":len(rr),"drafts_requiring_review":states.count("draft_requires_review"),"abstentions":states.count("abstained"),"provider_failures":states.count("provider_failed"),"rejected":states.count("rejected"),"mean_latency_seconds":sum(r["latency_seconds"] for r in rr)/len(rr) if rr else None,"human_quality_score":None})
    prefix=mode+"-" if rows else ""
    write_json(out/(prefix+"summary.json"),{"mode":mode if rows else "prepared_not_run","preflights":preflight_values,"models":summaries,"live_quality_evaluated":bool(rows) and not mock,"human_review_completed":False,"winner":None,"scores_are_semantic_quality":False})
    review=out/(mode+"-human-review.json")
    if rows and not review.exists():
        write_json(review,{"scope":"Fill only after independently reviewing actual answers and sources; mock answers do not establish model quality.","reviews":[{"model":m,"case_id":case["id"],"expected":case["expected"],"evidence_relevance":None,"claim_support":None,"completeness":None,"instruction_following":None,"unsafe_claim_present":None,"reviewer":None,"notes":""} for case in data["cases"] for m in MODELS]})
    cards=[]
    for case in data["cases"]:
        cols=[]
        for model in MODELS:
            item=results.get((model,case["id"]));g=item["response"]["result"]["generation"] if item and item["response"]["result"] else {}
            state=g.get("state","interrupted_not_retried" if (model,case["id"]) in reservations else "not_run")
            text=g.get("free_form_answer") or g.get("failure_code") or "No draft available."
            detail=html.escape(json.dumps(item or {},indent=2,ensure_ascii=False))
            cols.append("<article><h3>"+html.escape(model)+"</h3><p><b>"+html.escape(state)+"</b></p><p>"+html.escape(text)+"</p><details><summary>Response, candidate and provenance</summary><pre>"+detail+"</pre></details></article>")
        cards.append("<section><h2>"+html.escape(case["id"]+": "+case["question"])+"</h2><p>Expected: "+html.escape(case["expected"])+"; review: "+html.escape(case["review"])+"</p><div class=pair>"+"".join(cols)+"</div><details><summary>Identical frozen public evidence</summary><pre>"+html.escape(json.dumps(case["packet"],indent=2,ensure_ascii=False))+"</pre></details></section>")
    page='<!doctype html><meta charset="utf-8"><title>ChainShield free-model pilot</title><style>body{font:16px system-ui;max-width:1250px;margin:30px auto;padding:20px;background:#eef3f8;color:#17344a}.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}section{padding:18px;margin:20px 0;background:white;border-radius:10px}article{border:1px solid #cbd8e3;padding:12px;min-width:0}pre{white-space:pre-wrap;overflow-wrap:anywhere}h3{font-size:15px}@media(max-width:800px){.pair{grid-template-columns:1fr}}</style><h1>Liquid versus Particle: '+("mock workflow verification" if mock and rows else "live pilot" if rows else "prepared; live evaluation pending")+'</h1><p>Development comparison. Automated checks are not semantic entailment or expert acceptance. No winner is selected automatically. Liquid retention is accepted only for these public/synthetic packets. Application defaults remain unchanged.</p><pre>'+html.escape(json.dumps(summaries,indent=2))+"</pre>"+"".join(cards)
    (out/(prefix+"index.html")).write_text(page,encoding="utf-8")
def main():
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group()
    g.add_argument("--prepare",action="store_true");g.add_argument("--mock",action="store_true");g.add_argument("--live",action="store_true")
    p.add_argument("--output-dir",default=OUTPUT);a=p.parse_args()
    out=(ROOT/a.output_dir).resolve();out.relative_to(ROOT)
    if not (a.prepare or a.mock or a.live):
        print("Prepared:",(out/"frozen.json").exists(),"; key available:",bool(os.environ.get("OPENROUTER_API_KEY","").strip()),"; live journal exists:",(out/"live-journal.jsonl").exists());return
    if a.prepare or a.mock:
        def blocked(*a,**k):raise RuntimeError("Offline preparation/mock forbids connections")
        socket.socket.connect=blocked;socket.create_connection=blocked
    try:
        if a.prepare:prepare(ROOT,out)
        else:run(ROOT,out,mock=a.mock)
    except Exception as error:
        # Only deliberate local RuntimeErrors are displayed. Never emit HTTP request/header representations.
        print("Stopped:",str(error) if isinstance(error,RuntimeError) else "Evaluation could not complete safely.",file=sys.stderr);raise SystemExit(2)
if __name__=="__main__":main()
