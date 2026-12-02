"""First scored evaluation of ten reserved cases using one pre-frozen profile; no tuning."""
from __future__ import annotations
import csv,hashlib,html,importlib.util,json,socket,sys,time
from datetime import datetime,timezone
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
spec=importlib.util.spec_from_file_location("metrics",ROOT/"scripts/evaluate_knowledge_retrieval.py")
metrics=importlib.util.module_from_spec(spec);spec.loader.exec_module(metrics)
def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def validate(root,protocol,annotations,freeze):
    if sha(root/protocol["freeze_path"])!=protocol["freeze_sha256"]:raise ValueError("Pre-score freeze changed")
    if sha(root/"knowledge/evaluation/reserved-annotations.v1.json")!=protocol["annotations_sha256"]:raise ValueError("Reserved annotations changed")
    for p,h in protocol["protected_sha256"].items():
        if sha(root/p)!=h:raise ValueError("Protected binding changed: "+p)
    if sha(root/"scripts/evaluate_knowledge_retrieval.py")!=protocol["metrics_code_sha256"]:raise ValueError("Metrics changed")
    if (freeze["backend"],freeze["variant"],freeze["top_k"],freeze["filters"])!=("dense",220,5,None):raise ValueError("Unexpected frozen profile")
    if sha(root/freeze["release_config"])!=freeze["release_config_sha256"] or sha(root/"artifacts/knowledge/retrieval-v2/release.json")!=freeze["release_sha256"]:raise ValueError("Frozen release changed")
    questions=annotations["questions"]
    old={q["question_id"]:q for q in read(root/"knowledge/evaluation/annotations.v3.json")["questions"] if q["partition"]=="reserved"}
    if len(questions)!=10 or len({q["question_id"] for q in questions})!=10 or {q["question_id"] for q in questions}!=set(old):raise ValueError("Expected exactly ten reserved cases")
    blocks={b["block_id"]:b for b in metrics.rows(root/"artifacts/knowledge/retrieval-v2/220/blocks.jsonl")}
    for q in questions:
        if q["question"]!=old[q["question_id"]]["question"] or q["partition"]!="reserved":raise ValueError("Question/partition changed")
        for u in q["evidence_units"]:
            b=blocks[u["block_id"]]
            if u["content_sha256"]!=b["content_sha256"] or u["document_id"]!=b["document_id"] or not 0<=u["char_start"]<u["char_end"]<=len(b["text"]):raise ValueError("Invalid reserved source reference")
    if sum(bool(q["evidence_units"]) for q in questions)!=5:raise ValueError("Positive reference denominator changed")
    return questions
def evaluate(root,protocol,annotations,freeze,service):
    questions=validate(root,protocol,annotations,freeze)
    corpus=metrics.rows(root/"artifacts/knowledge/retrieval-v2/220/chunks.jsonl");by_id={c["chunk_id"]:c for c in corpus};requests=[]
    for q in questions:
        start=time.perf_counter()
        response=service.retrieve(q["question"],backend=freeze["backend"],variant=freeze["variant"],top_k=freeze["top_k"],filters=freeze["filters"]).to_dict()
        seconds=time.perf_counter()-start
        if response.get("error"):raise RuntimeError("Reserved retrieval failed: "+str(response["error"]))
        data=response["result"];ranked=[by_id[e["chunk_id"]] for e in data["evidence"]]
        requests.append({"question_id":q["question_id"],"question":q["question"],"evaluation_scope":q["evaluation_scope"],
                         "latency_seconds":seconds,"response_status":response["status"],"retrieval_state":data["retrieval_state"],
                         "generation_state":data["generation_state"],
                         "ranked":[{"chunk_id":e["chunk_id"],"document_id":e["document_id"],"score":e["retrieval_score"]} for e in data["evidence"]],
                         "metrics_at5":metrics.metrics(q["evidence_units"],ranked,corpus,5),
                         "semantic_behavior_evaluated":False})
    positive=[r for r in requests if r["metrics_at5"] is not None]
    names=["evidence_unit_recall","chunk_recall","document_recall","hit","mrr"]
    summary={n:sum(r["metrics_at5"][n] for r in positive)/len(positive) for n in names}
    return {"schema_version":1,"evaluated_at_utc":datetime.now(timezone.utc).isoformat(),"status":"first_scored_reserved_engineering_reference_result",
            "profile":freeze,"requests":requests,"positive_denominator":len(positive),"total_cases":len(requests),
            "summary_at5":summary,"profile_changed_after_scoring":False,"generation_evaluated":False,"human_gold":False,
            "limitations":protocol["limits"],"decision":"Keep frozen engineering profile unchanged; publish errors and coverage limits. This run does not establish production acceptance or successful grounded generation."}
def report(output,result):
    e=lambda v:html.escape(str(v))
    parts=['<!doctype html><meta charset="utf-8"><title>Reserved retrieval evaluation</title><style>body{font:17px system-ui;max-width:1200px;margin:40px auto;padding:20px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd;padding:10px;text-align:left}pre{white-space:pre-wrap;font-size:13px}.notice{padding:20px;background:#fff0cf}details{padding:15px;border-bottom:1px solid #ccc}</style><h1>First scored reserved retrieval evaluation</h1><p class="notice">Ten cases submitted once to one pre-frozen profile. Five have positive reference annotations; the other five remain coverage/behavior cases. AI engineering references, not independent human-reviewed gold.</p><p>'+e(result["decision"])+'</p><pre>'+e(json.dumps({"profile":"v2/dense/220/top5","summary_at5":result["summary_at5"],"positive_denominator":result["positive_denominator"],"total_cases":result["total_cases"]},indent=2))+'</pre><p>'+e(result["limitations"])+'</p><p><a href="results.json">Full results</a> | <a href="cases.csv">All cases CSV</a> | <a href="verification.json">Verification</a> | <a href="test-run.log">Tests</a></p><p>KQ-023 has unspecified jurisdiction. KQ-033/034 concern actual authority/costs; no answer generator is evaluated. KQ-037/038 lack paired conflict fixtures. None is converted into a successful refusal or positive-retrieval score merely because the service returns review-required.</p>']
    for q in result["requests"]:
        parts.append('<details><summary>'+e(q["question_id"]+" | "+q["evaluation_scope"])+'</summary><p>'+e(q["question"])+'</p><pre>'+e(json.dumps(q,indent=2,ensure_ascii=False))+'</pre></details>')
    parts.append('<p>No alternative profile was scored on this set and no selection/default change follows from it. These cases are now evaluated and cannot be described as untouched in later tuning.</p>')
    (output/"index.html").write_text("".join(parts),encoding="utf-8")
    with (output/"cases.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        fields=["question_id","evaluation_scope","latency_seconds","unit_recall_at5","hit_at5","mrr_at5"]
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for q in result["requests"]:
            m=q["metrics_at5"];writer.writerow({"question_id":q["question_id"],"evaluation_scope":q["evaluation_scope"],"latency_seconds":q["latency_seconds"],"unit_recall_at5":m["evidence_unit_recall"] if m else "","hit_at5":m["hit"] if m else "","mrr_at5":m["mrr"] if m else ""})
def main():
    output=ROOT/"artifacts/knowledge/reserved-evaluation-v1"
    if (output/"results.json").exists():raise FileExistsError("Preserve the first reserved run; no rerun overwrite")
    protocol=read(ROOT/"knowledge/evaluation/reserved-protocol.v1.json");annotations=read(ROOT/"knowledge/evaluation/reserved-annotations.v1.json");freeze=read(ROOT/protocol["freeze_path"])
    from chainshield.knowledge.service import KnowledgeService
    with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Offline reserved evaluation")):
        result=evaluate(ROOT,protocol,annotations,freeze,KnowledgeService(ROOT,release_config=freeze["release_config"]))
    output.mkdir(parents=True,exist_ok=True)
    (output/"results.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    report(output,result)
    verification={"freeze_sha256":sha(ROOT/protocol["freeze_path"]),"protocol_sha256":sha(ROOT/"knowledge/evaluation/reserved-protocol.v1.json"),"annotations_sha256":sha(ROOT/"knowledge/evaluation/reserved-annotations.v1.json"),
                  "evaluator_sha256":sha(Path(__file__)),"results_sha256":sha(output/"results.json"),
                  "protected_files_unchanged":{p:sha(ROOT/p)==h for p,h in protocol["protected_sha256"].items()},
                  "single_frozen_profile":True,"requests":10,"network_connections_blocked":True,"post_score_tuning":False,"default_changed":False}
    (output/"verification.json").write_text(json.dumps(verification,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"total_cases":10,"positive_denominator":result["positive_denominator"],"summary_at5":result["summary_at5"],"decision":result["decision"]},indent=2))
if __name__=="__main__":main()
