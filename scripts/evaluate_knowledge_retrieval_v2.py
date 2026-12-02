"""Expanded retrieval development evaluation with preserved baseline and reserved isolation."""
from __future__ import annotations
import argparse,csv,hashlib,html,importlib.util,json,socket,statistics,sys,time
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
spec=importlib.util.spec_from_file_location("baseline_metrics",ROOT/"scripts/evaluate_knowledge_retrieval.py")
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def validate(root,protocol,annotations):
    for p,h in protocol["input_sha256"].items():
        if sha(root/p)!=h:raise ValueError("Pinned input differs: "+p)
    if sha(root/protocol["metrics_reused_from"])!=protocol["metrics_code_sha256"]:raise ValueError("Metric implementation changed")
    questions=annotations["questions"];ids=[q["question_id"] for q in questions]
    if len(ids)!=43 or len(set(ids))!=43:raise ValueError("Expected43 distinct questions")
    dev=[q for q in questions if q["partition"]=="development"];reserved=[q for q in questions if q["partition"]=="reserved"]
    if len(dev)!=33 or len(reserved)!=10:raise ValueError("Partition mismatch")
    old=read(root/"knowledge/evaluation/annotations.v2.json")["annotations"];old_map={q["question_id"]:q for q in old}
    for q in questions:
        if q["question_id"] in old_map:
            original=old_map[q["question_id"]]
            if q["question"]!=original["question"] or q["partition"]!=original["partition"]:raise ValueError("Original question/partition changed")
            if q["question_id"] in annotations["common_baseline_question_ids"] and q["evidence_units"]!=original["evidence_units"]:raise ValueError("Comparable references changed")
    reserved_families={q["family_id"] for q in reserved}
    if any(q["family_id"] in reserved_families for q in dev):raise ValueError("Family leakage into development")
    blocks={}
    for v in [160,220]:
        blocks.update({b["block_id"]:b for b in base.rows(root/f"artifacts/knowledge/retrieval-v2/{v}/blocks.jsonl")})
    for q in dev:
        for unit in q["evidence_units"]:
            b=blocks[unit["block_id"]]
            if unit["content_sha256"]!=b["content_sha256"] or unit["document_id"]!=b["document_id"] or not 0<=unit["char_start"]<unit["char_end"]<=len(b["text"]):raise ValueError("Invalid source annotation")
    return dev,reserved
def aggregate(requests,k):
    scored=[r for r in requests if r["metrics"][str(k)] is not None]
    if not scored:return {"n":0}
    names=["evidence_unit_recall","chunk_recall","document_recall","hit","mrr"]
    result={"n":len(scored),**{n:statistics.mean(r["metrics"][str(k)][n] for r in scored) for n in names}}
    result["indexed_unit_availability"]=statistics.mean(r["indexed_unit_availability"] for r in scored)
    available=[r for r in scored if r["retrievable_unit_metrics"][str(k)] is not None]
    result["retrievable_unit_recall"]=statistics.mean(r["retrievable_unit_metrics"][str(k)]["evidence_unit_recall"] for r in available) if available else None
    return result
def evaluate(root,protocol,annotations,service):
    dev,reserved=validate(root,protocol,annotations)
    baseline=read(root/"artifacts/knowledge/evaluation-v2/results.json")
    common=set(protocol["cohorts"]["common_baseline"]);new=set(protocol["cohorts"]["newly_annotated_or_new_probes"])
    results=[];summaries=[]
    for cfg in protocol["configurations"]:
        variant=cfg["variant"];backend=cfg["backend"]
        corpus=base.rows(root/f"artifacts/knowledge/retrieval-v2/{variant}/chunks.jsonl")
        by_chunk={c["chunk_id"]:c for c in corpus};config_results=[]
        for q in dev:
            units=q["evidence_units"]
            available=[u for u in units if base.fraction(u,corpus)>=1-1e-10]
            start=time.perf_counter()
            response=service.retrieve(q["question"],variant=variant,backend=backend,top_k=10).to_dict()
            elapsed=time.perf_counter()-start
            if response.get("error"):raise RuntimeError("Retrieval failure for "+q["question_id"]+": "+str(response["error"]))
            data=response["result"];ranked=[by_chunk[e["chunk_id"]] for e in data["evidence"]]
            item={"question_id":q["question_id"],"family_id":q["family_id"],"scenario_ids":q["scenario_ids"],"question":q["question"],**cfg,
                  "cohort":"common_baseline" if q["question_id"] in common else "extended" if q["question_id"] in new else "coverage_or_behavior_only",
                  "annotation_status":q["annotation_status"],"evidence_unit_count":len(units),
                  "indexed_evidence_units":len(available),"indexed_unit_availability":len(available)/len(units) if units else None,
                  "latency_seconds":elapsed,"request_sequence":len(config_results)+1,
                  "response_status":response["status"],"retrieval_state":data["retrieval_state"],
                  "generation_state":data["generation_state"],
                  "ranked":[{"chunk_id":e["chunk_id"],"document_id":e["document_id"],"score":e["retrieval_score"]} for e in data["evidence"]],
                  "metrics":{str(k):base.metrics(units,ranked,corpus,k) for k in protocol["k_values"]},
                  "retrievable_unit_metrics":{str(k):base.metrics(available,ranked,corpus,k) for k in protocol["k_values"]}}
            results.append(item);config_results.append(item)
        cohorts={name:{str(k):aggregate([r for r in config_results if name=="all_annotated" or r["cohort"]==name],k) for k in protocol["k_values"]} for name in ["common_baseline","extended","all_annotated"]}
        old=[r for r in baseline["requests"] if r["backend"]==backend and r["variant"]==variant and r["question_id"] in common]
        old_mean={n:statistics.mean(x["metrics"]["5"][n] for x in old) for n in ["evidence_unit_recall","chunk_recall","document_recall","hit","mrr"]}
        current=cohorts["common_baseline"]["5"]
        delta={n:current[n]-value for n,value in old_mean.items()}
        summary={**cfg,"development_requests":len(config_results),"cohorts":cohorts,"saved_v1_common_at5":old_mean,
                 "delta_common_at5":delta,"regression_flag":delta["evidence_unit_recall"]<-.05,
                 "first_request_seconds":config_results[0]["latency_seconds"],
                 "later_request_median_seconds":statistics.median(r["latency_seconds"] for r in config_results[1:])}
        summaries.append(summary)
    if len(results)!=protocol["expected_requests"]:raise ValueError("Unexpected request count")
    reserved_texts={q["question"] for q in reserved}
    if any(r["question"] in reserved_texts for r in results):raise ValueError("Reserved question submitted")
    return {"schema_version":3,"created_at_utc":datetime.now(timezone.utc).isoformat(),"status":"expanded_development_engineering_reference_only",
            "protocol_sha256":sha(root/"knowledge/evaluation/protocol.v3.json"),"annotations_sha256":sha(root/"knowledge/evaluation/annotations.v3.json"),
            "requests":results,"summaries":summaries,"reserved_questions_submitted":0,"development_questions":33,
            "annotated_questions":20,"common_baseline_questions":16,"extended_questions":4,
            "no_default_changed":True,"no_winner_promoted":True,"generation_evaluated":False,"semantic_abstention_evaluated":False,
            "decision":"Keep v1 default pending regression diagnosis; do not freeze a new winner." if any(s["regression_flag"] for s in summaries) else "No material common-cohort regression under the predefined gate. Keep v1 default until source/review and configuration-freeze decisions are completed.",
            "limitations":protocol["limitations"]}
def report(output,result):
    e=lambda x:html.escape(str(x))
    parts=['<!doctype html><meta charset="utf-8"><title>ChainShield v2 retrieval evaluation</title><style>body{font:16px system-ui;max-width:1350px;margin:35px auto;padding:20px;color:#1b3045}table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccd;padding:10px;text-align:left;vertical-align:top}th{background:#e4eef7}.notice{background:#fff1d0;padding:20px}details{padding:12px;border-bottom:1px solid #ccc}pre{white-space:pre-wrap;font-size:13px}</style><h1>Expanded retrieval: scenario-focused development evaluation</h1><p class="notice">132 offline requests;33 development questions;10 reserved questions excluded. AI engineering-reference annotations, not independent human gold. No generated-answer or complete operational-scenario score.</p><p>'+e(result["decision"])+'</p><p><a href="results.json">Full results</a> | <a href="requests.csv">Per-request CSV</a> | <a href="report.md">Markdown report</a> | <a href="verification.json">Verification</a> | <a href="test-run.log">Test log</a></p><h2>Unchanged16-question baseline comparison at K=5</h2><table><tr><th>Backend</th><th>Tokens</th><th>V1 unit recall</th><th>V2 unit recall</th><th>Delta</th><th>V2 Hit</th><th>V2 MRR</th><th>Regression gate</th></tr>']
    md=["# Expanded retrieval development evaluation","",result["decision"],"","132 requests,33 development questions,20 annotated cases. Ten reserved questions remain unscored. AI representative references are not human-reviewed gold.","","## Comparable16-question cohort at K=5","","| Backend | Tokens | V1 unit recall | V2 unit recall | Delta | V2 Hit | V2 MRR |","|---|---:|---:|---:|---:|---:|---:|"]
    for s in result["summaries"]:
        c=s["cohorts"]["common_baseline"]["5"];old=s["saved_v1_common_at5"];delta=s["delta_common_at5"]
        values=[s["backend"],s["variant"],f'{old["evidence_unit_recall"]:.4f}',f'{c["evidence_unit_recall"]:.4f}',f'{delta["evidence_unit_recall"]:+.4f}',f'{c["hit"]:.4f}',f'{c["mrr"]:.4f}',s["regression_flag"]]
        parts.append("<tr>"+"".join("<td>"+e(x)+"</td>" for x in values)+"</tr>")
        md.append("| "+" | ".join(str(x) for x in values[:-1])+" |")
    parts.append('</table><h2>Extended scenario evidence at K=5</h2><p>Four cases: newly annotated KQ-022 plus three exploratory logistics/flood probes. No v1 score is claimed for these references. Raw unit recall keeps unavailable units in its denominator. Retrievable-unit recall uses only units present in that variant and must not be mistaken for full coverage.</p><table><tr><th>Backend / tokens</th><th>N</th><th>Indexed unit availability</th><th>Raw unit recall</th><th>Retrievable-unit recall</th><th>Hit</th></tr>')
    md+=["","## Extended evidence at K=5","","| Backend / tokens | N | Indexed availability | Raw unit recall | Retrievable-unit recall | Hit |","|---|---:|---:|---:|---:|---:|"]
    for s in result["summaries"]:
        c=s["cohorts"]["extended"]["5"]
        values=[s["backend"]+" / "+str(s["variant"]),c["n"],f'{c["indexed_unit_availability"]:.4f}',f'{c["evidence_unit_recall"]:.4f}',f'{c["retrievable_unit_recall"]:.4f}',f'{c["hit"]:.4f}']
        parts.append("<tr>"+"".join("<td>"+e(x)+"</td>" for x in values)+"</tr>");md.append("| "+" | ".join(str(x) for x in values)+" |")
    notes=["Sixteen unchanged references provide the direct v1/v2 comparison; no reference was revised after seeing this run.",
           "160 includes21 added source rows;220 includes23. Report source coverage separately from token-budget effects.",
           "KQ-021 remains unscored for positive relevance: jurisdiction is unspecified. Generic guidance does not establish applicability.",
           "Risk-definition and situation-reporting coverage remains open. Negative/tool/conflict cases record retrieval behavior, not successful refusal.",
           "Annotations are representative, not exhaustive; relevant unannotated passages can appear as apparent misses. Any adjudication must be a new version.",
           "First dense160 request loads the encoder;dense220 reuses it. Timing is sequential local use, not a load test.",
           "No source filters, rewrites, rerankers, thresholds, index changes or classifier retraining were introduced.",
           "Research integration gaps remain: actual grounded generation, deterministic scenarios, LangGraph and dashboard/end-to-end journeys."]
    parts.append("</table><h2>Interpretation and next implementation work</h2><ul>"+"".join("<li>"+e(x)+"</li>" for x in notes)+"</ul>")
    md+=["","## Interpretation and next work",""]+["- "+n for n in notes]
    parts.append('<h2>Misses and partial evidence recovery at K=5</h2>')
    misses=[r for r in result["requests"] if r["metrics"]["5"] and r["metrics"]["5"]["evidence_unit_recall"]<1]
    for r in misses:
        parts.append('<details><summary>'+e(r["question_id"]+" | "+r["backend"]+" / "+str(r["variant"])+" | unit recall "+str(round(r["metrics"]["5"]["evidence_unit_recall"],3)))+'</summary><p>'+e(r["question"])+'</p><pre>'+e(json.dumps({"availability":r["indexed_unit_availability"],"metrics":r["metrics"]["5"],"ranked":r["ranked"][:5]},indent=2))+'</pre></details>')
    parts.append('<h2>Latency</h2><pre>'+e(json.dumps([{k:s[k] for k in ["backend","variant","first_request_seconds","later_request_median_seconds"]} for s in result["summaries"]],indent=2))+'</pre>')
    (output/"index.html").write_text("".join(parts),encoding="utf-8")
    (output/"report.md").write_text("\n".join(md)+"\n",encoding="utf-8")
    fields=["question_id","backend","variant","cohort","annotation_status","evidence_unit_count","indexed_evidence_units","indexed_unit_availability","latency_seconds","unit_recall_at5","hit_at5","mrr_at5","scenario_ids"]
    with (output/"requests.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for r in result["requests"]:
            row={k:r[k] for k in fields if k in r};m=r["metrics"]["5"]
            row.update(unit_recall_at5=m["evidence_unit_recall"] if m else "",hit_at5=m["hit"] if m else "",mrr_at5=m["mrr"] if m else "",scenario_ids=";".join(r["scenario_ids"]))
            writer.writerow(row)
def main():
    output=ROOT/"artifacts/knowledge/evaluation-v3"
    if (output/"results.json").exists():raise FileExistsError("Preserve existing evaluation results")
    protocol=read(ROOT/"knowledge/evaluation/protocol.v3.json");annotations=read(ROOT/"knowledge/evaluation/annotations.v3.json")
    from chainshield.knowledge.service import KnowledgeService
    with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Offline evaluation")):
        result=evaluate(ROOT,protocol,annotations,KnowledgeService(ROOT,release_config="configs/knowledge/retrieval.v2.json"))
    output.mkdir(parents=True,exist_ok=True)
    (output/"results.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    report(output,result)
    verification={"schema_version":3,"evaluator_sha256":sha(Path(__file__)),"protocol_sha256":result["protocol_sha256"],"annotations_sha256":result["annotations_sha256"],
                  "results_sha256":sha(output/"results.json"),"requests":len(result["requests"]),"reserved_submitted":0,"network_connections_blocked":True,
                  "inputs_unchanged":{p:sha(ROOT/p)==h for p,h in protocol["input_sha256"].items()},"no_index_or_default_changes":True,"generation_enabled":False}
    (output/"verification.json").write_text(json.dumps(verification,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"requests":len(result["requests"]),"decision":result["decision"],"summaries":result["summaries"]},indent=2))
if __name__=="__main__":main()
