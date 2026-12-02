"""Two-minute CPU training progress and provisional workload-based ETA; no fitting."""
from pathlib import Path
from datetime import datetime,timezone
import json,os,re,math,time,statistics,runpy,sys,hashlib
RUN=Path(__file__).resolve().parent
WORK=RUN/"workspace"
def utc():return datetime.now(timezone.utc).isoformat()
def atomic(path,value):
    pending=path.with_suffix(path.suffix+".pending");pending.write_text(json.dumps(value,indent=2)+"\n",encoding="utf-8");os.replace(pending,path)
def clock_time(seconds):
    minutes=max(0,round(seconds/60));return f"{minutes//60}h {minutes%60:02d}m"
def plans():
    path=RUN/"eta-workload-plan.json"
    if path.exists():return json.loads(path.read_text())
    os.environ.update(CUDA_VISIBLE_DEVICES="-1",HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",OMP_NUM_THREADS="2",TOKENIZERS_PARALLELISM="false")
    sys.path.insert(0,str(WORK/"src"))
    module=runpy.run_path(str(WORK/"scripts/train_neural.py"),run_name="eta_plan_only")
    config=json.loads((WORK/"configs/neural.json").read_text());protocol=json.loads((WORK/config["generalization_protocol"]).read_text())
    jobs,_=module["plans"](config,protocol)
    result=[]
    for job in jobs:
        spec=config[job["model"]]
        result.append({"id":job["id"],"kind":job["kind"],"name":job["name"],"model":job["model"],"records":len(job["train"]["ids"]),
            "epochs":spec["epochs"],"batch_size":spec["batch_size"],"directory":f"artifacts/neural/{job['kind']}/{job['id']}/{job['name']}"})
    atomic(path,result);return result
def read_completed(jobs):
    results=[]
    for job in jobs:
        directory=WORK/job["directory"];marker=directory/"completion.json"
        if not marker.exists():continue
        record=json.loads(marker.read_text())
        for name in ("metadata.json","metrics.json"):
            if hashlib.sha256((directory/name).read_bytes()).hexdigest()!=record["file_sha256"][name]:raise ValueError("Completed metadata/metrics changed")
        metrics=json.loads((directory/"metrics.json").read_text())
        results.append((job,metrics))
    return results
def snapshot(jobs):
    queue=json.loads((RUN/"queue.json").read_text());completed=read_completed(jobs)
    done={j["directory"] for j,_ in completed};rates={};sources={}
    for family in sorted({j["id"] for j in jobs}):
        domain=[];primary=[]
        for j,m in completed:
            if j["id"]!=family:continue
            seconds=m.get("training_wall_seconds")
            if seconds and seconds>0:
                (domain if j["kind"]=="generalization" else primary).append(seconds/(j["records"]*j["epochs"]))
        values=domain or primary
        if values:rates[family]=statistics.median(values);sources[family]="completed domain timings" if domain else "primary-run timing proxy (includes validation/checkpoint overhead)"
    active=next((j for j in queue["jobs"] if j["status"]=="running"),None)
    current=None;progress=None;last_line=""
    if active and active.get("log"):
        path=RUN/active["log"]
        with path.open(encoding="utf-8",errors="replace") as f:
            f.seek(max(0,path.stat().st_size-200000));tail=f.read()
        matches=list(re.finditer(r"[d+/d+] Training ([^/s]+)/([^:s]+): train=(d+)",tail))
        if matches:
            match=matches[-1];family,name,_=match.groups()
            current=next((j for j in jobs if j["id"]==family and j["name"]==name and j["directory"] not in done),None)
            section=tail[match.end():];epochs=re.findall(r"Epoch (d+)/(d+), batch (d+)/(d+)",section)
            if epochs:
                e,n,b,total=map(int,epochs[-1]);progress={"epoch":e,"epochs":n,"batch":b,"batches":total}
        lines=[line.strip() for line in tail.splitlines() if line.strip()]
        last_line=lines[-1] if lines else ""
    seconds=0.;missing=[]
    for job in jobs:
        if job["directory"] in done:continue
        if job["id"] not in rates:missing.append(job["id"]);continue
        remaining=float(job["epochs"])
        if current and current["directory"]==job["directory"] and progress:
            remaining=max(0,remaining-(progress["epoch"]-1+progress["batch"]/progress["batches"]))
        seconds+=job["records"]*remaining*rates[job["id"]]
    estimate=None
    if not missing:
        estimate={"training_seconds_central":seconds,"planning_range_seconds":[.6*seconds,1.5*seconds],
             "description":"Planning range, not a statistical confidence interval or guaranteed deadline",
             "excludes":"Post-training evaluation/reporting time is not yet measured.","rate_sources":sources}
    return {"timestamp_utc":utc(),"queue_status":queue["status"],"active_stage":queue.get("active_job"),
       "neural_completed":len(done),"neural_total":len(jobs),"remaining_neural_fits":len(jobs)-len(done),
       "active_neural":current,"epoch_progress":progress,"latest_worker_line":last_line,"eta":estimate,
       "timing_not_yet_available_for":sorted(set(missing)),"final_test_scoring":False}
def publish(state,final=False):
    atomic(RUN/"progress-eta.json",state)
    progress=state.get("epoch_progress");current=state.get("active_neural")
    detail=(current["id"]+"/"+current["name"]) if current else str(state.get("active_stage"))
    if progress:detail+=f"; epoch {progress['epoch']}/{progress['epochs']}, batch {progress['batch']}/{progress['batches']}"
    eta=state.get("eta")
    if eta and state["remaining_neural_fits"]:
        lo,hi=eta["planning_range_seconds"];message=f"provisional training ETA {clock_time(lo)} - {clock_time(hi)}; evaluation time additional/unmeasured"
    elif state["remaining_neural_fits"]==0:message="neural training complete; evaluation "+state["queue_status"]
    else:message="ETA unavailable: insufficient completed timing evidence"
    line=f"{state['timestamp_utc']} | {state['queue_status']} | neural {state['neural_completed']}/{state['neural_total']} complete | {detail} | {message}"
    with (RUN/"progress-every-2-minutes.log").open("a",encoding="utf-8") as f:f.write(line+"\n")
    print(line,flush=True)
def completion_report(state):
    rows=[]
    for base in ("artifacts/baselines","artifacts/research-v2/selected","artifacts/generalization","artifacts/neural"):
        for path in (WORK/base).glob("**/completion.json"):
            meta=path.parent/"metadata.json";metrics=path.parent/"metrics.json"
            if not meta.exists() or not metrics.exists():continue
            m=json.loads(metrics.read_text());d=json.loads(meta.read_text())
            rows.append({"artifact":path.parent.relative_to(WORK).as_posix(),"dataset":d.get("dataset"),"task":d.get("task"),
                "model":d.get("model_name",d.get("model")),"kind":d.get("kind","classical"),
                "macro_f1":m.get("macro_f1"),"accuracy":m.get("accuracy"),"roc_auc":m.get("roc_auc"),
                "selected_epoch":m.get("selected_epoch"),"evaluation_records":m.get("records"),"test_evaluated":m.get("test_evaluated",False)})
    result={"finished_at_utc":utc(),"queue_status":state["queue_status"],"results":rows,"final_test_scoring":False,
        "interpretation":"Development/source-event-held-out research results; calibration, frozen final tests and application delivery remain separate."}
    atomic(RUN/"completion-results.json",result)
    lines=["# Local CPU training results","", "Queue status: "+state["queue_status"],"",
        "Development/source-event-held-out research only. Final tests remain sealed.","",
        "| Dataset | Task | Model / fold | Macro-F1 |","|---|---|---|---:|"]
    for row in rows:
        score="-" if row["macro_f1"] is None else f"{row['macro_f1']:.4f}"
        lines.append(f"| {row['dataset']} | {row['task']} | {row['artifact']} | {score} |")
    (RUN/"completion-results.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
def main():
    jobs=plans();next_tick=0.
    while True:
        state=snapshot(jobs);finished=state["queue_status"] in ("completed","failed")
        if time.monotonic()>=next_tick or finished:
            publish(state,finished);next_tick=time.monotonic()+120
        if finished:completion_report(state);break
        time.sleep(5)
if __name__=="__main__":main()
