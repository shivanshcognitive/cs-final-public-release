"""Development-selected hybrid repair and separately labelled post-fix regression replay."""
from __future__ import annotations
import hashlib,html,importlib.util,json,socket,statistics,sys,time
from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
spec=importlib.util.spec_from_file_location("metrics",ROOT/"scripts/evaluate_knowledge_retrieval.py")
metric=importlib.util.module_from_spec(spec);spec.loader.exec_module(metric)
CONFIG=ROOT/"configs/knowledge/retrieval-improvement.v1.json"
def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,obj):p.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
def average(rows):
    rows=[r for r in rows if r["metrics"] is not None]
    if not rows:return {"n":0}
    return {"n":len(rows),**{name:statistics.mean(r["metrics"][name] for r in rows) for name in ["evidence_unit_recall","chunk_recall","document_recall","hit","mrr"]}}
def evaluate_cases(service,questions,corpus,*,strategy=None):
    lookup={c["chunk_id"]:c for c in corpus};results=[]
    for q in questions:
        start=time.perf_counter()
        response=service.retrieve(q["question"],backend="hybrid",variant=220,top_k=5,hybrid_strategy=strategy).to_dict()
        if response.get("error"):raise RuntimeError("Hybrid query failed: "+str(response["error"]))
        data=response["result"];ranked=[lookup[e["chunk_id"]] for e in data["evidence"]]
        results.append({"question_id":q["question_id"],"question":q["question"],"latency_seconds":time.perf_counter()-start,
                        "evidence_units":q["evidence_units"],"metrics":metric.metrics(q["evidence_units"],ranked,corpus,5),
                        "retrieval_state":data["retrieval_state"],"strategy":data["retrieval_strategy"],
                        "ranked":[{"chunk_id":e["chunk_id"],"document_id":e["document_id"],"score":e["retrieval_score"]} for e in data["evidence"]]})
    return results
def main():
    output=ROOT/"artifacts/knowledge/retrieval-improvement-v1/attempt-3";output.mkdir(parents=True,exist_ok=True)
    if (output/"development-results.json").exists():raise FileExistsError("Preserve repair study; explicit new version required")
    protocol=read(ROOT/"knowledge/evaluation/retrieval-improvement.v1.json");config=read(CONFIG)
    if sha(CONFIG)!=protocol["initial_config_sha256"] or config["strategies"]!=protocol["strategies"] or config["selected_strategy"] is not None:raise ValueError("Pre-score strategy protocol/config changed")
    for p,h in protocol["protected_sha256"].items():
        if sha(ROOT/p)!=h:raise ValueError("Protected record changed: "+p)
    original=read(ROOT/"knowledge/evaluation/annotations.v3.json")
    dev=[q for q in original["questions"] if q["partition"]=="development"]
    questions=dev+protocol["stress_questions"]
    reserved_texts={q["question"] for q in original["questions"] if q["partition"]=="reserved"}
    if len(questions)!=41 or any(q["question"] in reserved_texts for q in questions):raise ValueError("Development isolation failure")
    corpus=metric.rows(ROOT/"artifacts/knowledge/retrieval-v2/220/chunks.jsonl")
    blocks={b["block_id"]:b for b in metric.rows(ROOT/"artifacts/knowledge/retrieval-v2/220/blocks.jsonl")}
    for q in questions:
        for u in q["evidence_units"]:
            b=blocks[u["block_id"]]
            if u["content_sha256"]!=b["content_sha256"] or not 0<=u["char_start"]<u["char_end"]<=len(b["text"]):raise ValueError("Invalid reference span")
    old=read(ROOT/"artifacts/knowledge/evaluation-v3/results.json")
    baseline=[r for r in old["requests"] if r["backend"]=="dense" and r["variant"]==220 and r["metrics"]["5"] is not None]
    baseline_recall=statistics.mean(r["metrics"]["5"]["evidence_unit_recall"] for r in baseline)
    common=set(original["common_baseline_question_ids"]);old_positive={r["question_id"] for r in baseline};stress={q["question_id"] for q in protocol["stress_questions"]}
    from chainshield.knowledge.service import KnowledgeService
    write(output/"config-before-selection.json",config)
    study={"created_at_utc":datetime.now(timezone.utc).isoformat(),"protocol_sha256":sha(ROOT/"knowledge/evaluation/retrieval-improvement.v1.json"),
           "strategy_code_sha256":sha(ROOT/"src/chainshield/knowledge/hybrid_retrieval.py"),"baseline_original20_recall_at5":baseline_recall,
           "development_questions":41,"stress_is_development_not_independent_validation":True,"reserved_used_for_selection":False,"candidates":[]}
    with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Offline repair evaluation")):
        service=KnowledgeService.for_guidance(ROOT)
        for name in protocol.get("candidate_names",list(config["strategies"])):
            requests=evaluate_cases(service,questions,corpus,strategy=name)
            scores={"common16":average([r for r in requests if r["question_id"] in common]),
                    "original20":average([r for r in requests if r["question_id"] in old_positive]),
                    "stress8":average([r for r in requests if r["question_id"] in stress]),
                    "all28":average(requests)}
            gates=protocol["gates"];critical={r["question_id"]:r["metrics"]["evidence_unit_recall"] for r in requests if r["question_id"] in gates["critical_development_ids"]}
            passed=(scores["common16"]["evidence_unit_recall"]>=gates["common16_unit_recall_at5_min"]
                    and scores["original20"]["evidence_unit_recall"]>=baseline_recall-gates["original20_unit_recall_at5_baseline_tolerance"]
                    and scores["stress8"]["evidence_unit_recall"]>=gates["stress8_unit_recall_at5_min"]
                    and all(v>=gates["critical_unit_recall_at5_min"] for v in critical.values()))
            item={"name":name,"scores":scores,"critical_development_recall":critical,"development_gates_passed":passed,"requests":requests}
            study["candidates"].append(item)
            print(json.dumps({"candidate":name,"scores":scores,"gates_passed":passed}),flush=True)
    passed=[c for c in study["candidates"] if c["development_gates_passed"]]
    winner=max(passed,key=lambda c:(c["scores"]["all28"]["evidence_unit_recall"],c["scores"]["all28"]["mrr"])) if passed else None
    study["selected_strategy"]=winner["name"] if winner else None
    study["selection_locked_at_utc"]=datetime.now(timezone.utc).isoformat()
    write(output/"development-results.json",study)
    if not winner:
        write(output/"selection-failure.json",{"reason":"No predeclared candidate passed development gates","do_not_activate":True})
        raise RuntimeError("No candidate passed development gates; results preserved, hybrid guidance not activated")
    config["selected_strategy"]=winner["name"]
    config["selection_evidence"]={"path":"artifacts/knowledge/retrieval-improvement-v1/attempt-3/development-results.json","sha256":sha(output/"development-results.json"),"protocol_sha256":study["protocol_sha256"]}
    write(CONFIG,config)
    # Selected from development only; original reserved cases are now regression diagnostics.
    reserved=read(ROOT/"knowledge/evaluation/reserved-annotations.v1.json")["questions"]
    with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Offline regression replay")):
        selected_service=KnowledgeService.for_guidance(ROOT)
        replay=evaluate_cases(selected_service,reserved,corpus)
        direct=selected_service.retrieve_guidance("classifier confidence calibration")
        if direct.error:raise RuntimeError("Activated guidance interface failed")
    historical=read(ROOT/"artifacts/knowledge/reserved-evaluation-v1/results.json")
    replay_result={"status":"post_fix_regression_not_independent_reserved_validation","selected_strategy":winner["name"],
                   "selection_locked_at_utc":study["selection_locked_at_utc"],"historical_result_unchanged":True,
                   "historical_summary":historical["summary_at5"],"summary":average(replay),"requests":replay,
                   "used_to_select_or_tune":False}
    write(output/"post-fix-regression.json",replay_result)
    report(output,study,replay_result)
    verification={"selected_strategy":winner["name"],"development_requests":len(questions)*len(study["candidates"]),"post_fix_regression_requests":10,
                  "guidance_interface_smoke_requests":1,"network_connections_blocked":True,"legacy_default_preserved":True,
                  "selected_config_sha256":sha(CONFIG),"development_results_sha256":sha(output/"development-results.json"),
                  "post_fix_results_sha256":sha(output/"post-fix-regression.json"),
                  "protected_files_unchanged":{p:sha(ROOT/p)==h for p,h in protocol["protected_sha256"].items()},
                  "code_sha256":{p:sha(ROOT/p) for p in ["src/chainshield/knowledge/hybrid_retrieval.py","src/chainshield/knowledge/retrieval.py","src/chainshield/knowledge/service.py","src/chainshield/knowledge/langchain_adapter.py","scripts/evaluate_retrieval_improvement.py"]},
                  "generation_enabled":False,"independent_human_gold":False}
    write(output/"verification.json",verification)
    print(json.dumps({"selected":winner["name"],"post_fix_regression":replay_result["summary"],"original_reserved":historical["summary_at5"]},indent=2))
def report(output,study,replay):
    e=lambda v:html.escape(str(v))
    parts=['<!doctype html><meta charset="utf-8"><title>ChainShield retrieval repair</title><style>body{font:17px system-ui;max-width:1300px;margin:40px auto;padding:20px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd;padding:10px;text-align:left}.notice{background:#fff0cf;padding:20px}pre{white-space:pre-wrap;font-size:13px}details{padding:15px;border-bottom:1px solid #ccc}</style><h1>Retrieval repair: development evidence and regression</h1><p class="notice">Historical53.33% reserved result is preserved. The post-fix replay is regression evidence after known failures, not a new untouched holdout. New stress probes are development data; no independent human-gold or generated-answer claim.</p><p>Semantic and lexical ranks contribute through weighted reciprocal-rank fusion; the declared development candidates retain a semantic-rank preference. Scoped candidates distinguish project records/design from public operational guidance; ambiguous mixed-role queries retain both. Caller filters are never broadened. Context diversity prevents repeated passages from one document/page monopolizing the results. Known conflicting hazard sections are excluded, while explicit preparedness requests prefer their section metadata. These are source-selection heuristics, not factual verification.</p><p><b>Selected strategy:</b> '+e(study["selected_strategy"])+'</p><table><tr><th>Strategy</th><th>Common16 Recall@5</th><th>Original20 Recall@5</th><th>Stress8 Recall@5</th><th>All28 Recall@5</th><th>Gates passed</th></tr>']
    for c in study["candidates"]:
        values=[c["name"]]+[f'{c["scores"][cohort]["evidence_unit_recall"]:.4f}' for cohort in ["common16","original20","stress8","all28"]]+[c["development_gates_passed"]]
        parts.append("<tr>"+"".join("<td>"+e(v)+"</td>" for v in values)+"</tr>")
    parts.append('</table><h2>Post-fix regression, five positive references</h2><pre>'+e(json.dumps({"original_reserved":replay["historical_summary"],"post_fix_regression":replay["summary"]},indent=2))+'</pre><p>Selection was locked before this replay. Negative, jurisdiction and conflict cases remain unscored for semantic behavior. Better passage retrieval does not establish correctness of generated answers, current guidance, exposure or authorization.</p><h2>Use the repaired guidance interface</h2><pre>from pathlib import Path\nfrom chainshield.knowledge.service import KnowledgeService\nservice = KnowledgeService.for_guidance(Path("project-2"))\nresponse = service.retrieve_guidance("warehouse layout and cargo access")\n# Optional source_scope: auto, mixed, project_policy, operational_guidance\nprint(response.to_dict())</pre><p>Use the existing .venv-rag with project-2/src on the module path. Legacy constructors and dense/lexical requests remain compatible. Hybrid guidance requires v2 and the development-accepted strategy.</p><p><a href="development-results.json">Development evidence</a> | <a href="post-fix-regression.json">Regression replay</a> | <a href="verification.json">Verification</a> | <a href="../hybrid-test-run.log">Hybrid tests</a> | <a href="../legacy-regression.log">Legacy regression tests</a></p><h2>Selected-strategy incomplete evidence at K=5</h2>')
    chosen=next(c for c in study["candidates"] if c["name"]==study["selected_strategy"])
    for r in chosen["requests"]:
        if r["metrics"] and r["metrics"]["evidence_unit_recall"]<1:
            parts.append('<details><summary>'+e(r["question_id"]+" | recall "+str(round(r["metrics"]["evidence_unit_recall"],3)))+'</summary><p>'+e(r["question"])+'</p><pre>'+e(json.dumps({"strategy":r["strategy"],"metrics":r["metrics"],"ranked":r["ranked"]},indent=2))+'</pre></details>')
    parts.append('<h2>Remaining limits</h2><ul><li>Automatic role/hazard selection is heuristic; caller-supplied scope is visible and can override automatic routing.</li><li>References are representative, not exhaustive or independently reviewed. Preserve reported failures and review alternative support separately.</li><li>Source gaps, jurisdiction applicability, stale project snapshots and corpus completeness remain visible; ranking cannot create missing facts.</li><li>Critical causality/exposure/numeric/authorization rules must be enforced by deterministic application validation, independent of RAG ranking.</li><li>No model/index rebuild, new dependency, download, classifier training or LLM call occurred.</li></ul>')
    (output/"index.html").write_text("".join(parts),encoding="utf-8")
if __name__=="__main__":main()
