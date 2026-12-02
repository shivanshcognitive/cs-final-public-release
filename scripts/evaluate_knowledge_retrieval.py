"""Offline development evaluation; reserved questions are never submitted to retrieval."""
from __future__ import annotations
import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime,timezone
import hashlib,html,json,statistics,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def rows(path):
    with Path(path).open(encoding="utf-8") as stream:return [json.loads(line) for line in stream if line.strip()]
def merged_length(intervals,start,end):
    intervals=sorted((max(start,a),min(end,b)) for a,b in intervals if max(start,a)<min(end,b))
    total=0;edge=start
    for a,b in intervals:
        total+=max(0,b-max(a,edge));edge=max(edge,b)
    return total
def fraction(unit,chunks):
    spans=[(s["source_char_start"],s["source_char_end"]) for c in chunks for s in c["source_spans"] if s["block_id"]==unit["block_id"]]
    return merged_length(spans,unit["char_start"],unit["char_end"])/(unit["char_end"]-unit["char_start"])
def relevant(chunk,units):return any(fraction(unit,[chunk])>=0.5 for unit in units)
def metrics(units,ranked,corpus,k):
    if not units:return None
    selected=ranked[:k]
    gold={c["chunk_id"] for c in corpus if relevant(c,units)}
    selected_ids={c["chunk_id"] for c in selected}
    documents={u["document_id"] for u in units}
    ranks=[i+1 for i,c in enumerate(selected) if relevant(c,units)]
    return {"evidence_unit_recall":sum(fraction(u,selected)>=1-1e-10 for u in units)/len(units),
            "chunk_recall":len(selected_ids&gold)/len(gold) if gold else 0.0,
            "document_recall":len(documents&{c["document_id"] for c in selected})/len(documents),
            "hit":float(bool(ranks)),"mrr":1/min(ranks) if ranks else 0.0,
            "reference_chunk_count":len(gold)}
def validate(root,protocol,annotations):
    if digest(root/"knowledge/evaluation/annotations.v2.json")!=protocol["annotations_sha256"]:raise ValueError("Annotations changed after pre-score protocol")
    if digest(root/"knowledge/evaluation/questions.draft.json")!=protocol["draft_sha256"]:raise ValueError("Original draft changed")
    if digest(root/"artifacts/knowledge/retrieval-v1/release.json")!=protocol["release_sha256"]:raise ValueError("Release changed")
    if digest(root/"artifacts/knowledge/ingestion-v1/blocks.jsonl")!=annotations["blocks_sha256"]:raise ValueError("Annotated source blocks changed")
    questions=annotations["annotations"]
    if len({q["question_id"] for q in questions})!=40:raise ValueError("Expected 40 unique questions")
    counts=Counter(q["partition"] for q in questions)
    if dict(counts)!=protocol["partition_counts"]:raise ValueError("Partition counts mismatch")
    families={}
    blocks={b["block_id"]:b for b in rows(root/"artifacts/knowledge/ingestion-v1/blocks.jsonl")}
    for q in questions:
        old=families.setdefault(q["family_id"],q["partition"])
        if old!=q["partition"]:raise ValueError("Family crosses partitions")
        if q["partition"]=="reserved" and q["evidence_units"]:raise ValueError("Reserved annotation not authorized")
        for u in q["evidence_units"]:
            b=blocks[u["block_id"]]
            if u["content_sha256"]!=b["content_sha256"] or u["document_id"]!=b["document_id"]:raise ValueError("Annotation source mismatch")
            if not 0<=u["char_start"]<u["char_end"]<=len(b["text"]):raise ValueError("Invalid annotation span")
    return questions
def evaluate(root,protocol,annotations,service):
    questions=validate(root,protocol,annotations);results=[];summaries=[]
    for config in protocol["configurations"]:
        variant=config["variant"];backend=config["backend"]
        corpus=rows(root/f"artifacts/knowledge/retrieval-v1/{variant}/chunks.jsonl")
        chunk_map={c["chunk_id"]:c for c in corpus}
        per_config=[]
        for q in questions:
            if q["partition"]!="development":continue
            start=time.perf_counter()
            response=service.retrieve(q["question"],backend=backend,variant=variant,top_k=10).to_dict()
            seconds=time.perf_counter()-start
            if response["status"]=="error" or response.get("error"):raise RuntimeError(f"Retrieval failed for {q['question_id']}: {response.get('error')}")
            data=response["result"]
            retrieved=data["evidence"]
            ranked=[chunk_map[e["chunk_id"]] for e in retrieved]
            item={"question_id":q["question_id"],"family_id":q["family_id"],"question":q["question"],**config,
                  "annotation_status":q["annotation_status"],"latency_seconds":seconds,
                  "request_sequence_in_configuration":len(per_config)+1,
                  "retrieval_state":data["retrieval_state"],"response_status":response["status"],
                  "generation_state":data["generation_state"],
                  "ranked":[{"chunk_id":e["chunk_id"],"document_id":e["document_id"],"score":e["retrieval_score"]} for e in retrieved],
                  "metrics":{str(k):metrics(q["evidence_units"],ranked,corpus,k) for k in protocol["k_values"]}}
            per_config.append(item);results.append(item)
        scored=[x for x in per_config if x["metrics"]["5"] is not None]
        summary={**config,"development_requests":len(per_config),"annotated_denominator":len(scored),
                 "coverage_states":dict(Counter(q["annotation_status"] for q in questions if q["partition"]=="development")),
                 "first_request_seconds":per_config[0]["latency_seconds"],
                 "subsequent_request_median_seconds":statistics.median(x["latency_seconds"] for x in per_config[1:]),
                 "metrics":{str(k):{m:statistics.mean(x["metrics"][str(k)][m] for x in scored)
                       for m in ["evidence_unit_recall","chunk_recall","document_recall","hit","mrr"]} for k in protocol["k_values"]}}
        summaries.append(summary)
    return {"schema_version":2,"created_at_utc":datetime.now(timezone.utc).isoformat(),
            "status":"development_engineering_reference_only",
            "protocol_sha256":digest(root/"knowledge/evaluation/protocol.v2.json"),
            "annotations_sha256":digest(root/"knowledge/evaluation/annotations.v2.json"),
            "release_sha256":protocol["release_sha256"],"reserved_questions_submitted":0,
            "scored_question_ids":sorted({x["question_id"] for x in results if x["metrics"]["5"] is not None}),
            "all_development_question_ids":sorted({x["question_id"] for x in results}),
            "configuration_summaries":summaries,"requests":results,
            "no_winner_promoted":True,"semantic_abstention_evaluated":False,"generation_evaluated":False,
            "limitations":["AI annotations are representative, not exhaustive or independently reviewed.",
                          "Two questions per family are correlated; small engineering benchmark, no population generalization.",
                          "Coverage gaps remain in denominators of coverage reporting, not in positive relevance metrics.",
                          "Document recovery can retrieve the wrong passage; evidence-unit recall is stricter.",
                          "No score threshold or automatic routing/abstention selected."]}
def report(output,result,root):
    esc=lambda x:html.escape(str(x))
    table=[]
    for s in result["configuration_summaries"]:
        m=s["metrics"]["5"]
        table.append("<tr>"+"".join("<td>"+esc(x)+"</td>" for x in [s["backend"],s["variant"],s["annotated_denominator"],
             f'{m["evidence_unit_recall"]:.3f}',f'{m["chunk_recall"]:.3f}',f'{m["document_recall"]:.3f}',
             f'{m["hit"]:.3f}',f'{m["mrr"]:.3f}',f'{s["first_request_seconds"]:.3f}',f'{s["subsequent_request_median_seconds"]:.3f}'])+"</tr>")
    details=[]
    for x in result["requests"]:
        details.append("<details><summary>"+esc(f'{x["question_id"]} | {x["backend"]} | {x["variant"]} | {x["annotation_status"]}')+"</summary><p>"+esc(x["question"])+"</p><pre>"+esc(json.dumps({"metrics":x["metrics"],"ranked":x["ranked"]},indent=2))+"</pre></details>")
    page="""<!doctype html><meta charset="utf-8"><title>ChainShield retrieval development review</title>
<style>body{font:16px system-ui;max-width:1250px;margin:35px auto;padding:20px;color:#182634}table{border-collapse:collapse;width:100%}td,th{padding:9px;border:1px solid #ccd}th{background:#e6f0f7}pre{white-space:pre-wrap;font-size:13px}details{padding:10px;border-bottom:1px solid #ccc}.warning{padding:20px;background:#fff0cf}</style>
<h1>Retrieval development evidence</h1>
<p class="warning">Engineering-reference evaluation only. No independent expert gold, no generated answers, no held-out score and no winner promotion.</p>
<p>All 40 draft questions retained: 30 development, 10 reserved. Four configurations submit only the 30 development texts. Sixteen have explicit relevance spans; other cases remain visible as coverage or behavior gaps.</p>
<h2>At K=5</h2><p>Unit recall requires complete annotated source-span recovery across retrieved chunks. Chunk recall uses reference chunks covering at least half an annotated unit. Document recall is weaker: it can count the wrong passage in a relevant document. Hit and MRR use the same half-unit relevance rule.</p>
<table><tr><th>Backend</th><th>Tokens</th><th>N</th><th>Unit recall</th><th>Chunk recall</th><th>Document recall</th><th>Hit</th><th>MRR</th><th>First s</th><th>Later median s</th></tr>"""+"".join(table)+"</table>"
    page+="<h2>Coverage states (30 development cases)</h2><pre>"+esc(json.dumps(result["configuration_summaries"][0]["coverage_states"],indent=2))+"</pre>"
    page+="<h2>Interpretation and limits</h2><ul>"+"".join("<li>"+esc(x)+"</li>" for x in result["limitations"])+"</ul>"
    page+="<p>First-request timing includes cold loads for that request; later timings are sequential warm use, not load testing. Dense and lexical scores are uncalibrated similarities. Negative-case retrieval is recorded but never counted as correct refusal or factual support.</p>"
    page+='<p><a href="results.json">Complete numeric results</a> | <a href="../corpus-review-v2/index.html">PDF corpus review</a></p><h2>Per-case diagnostics</h2>'+"".join(details)
    (output/"index.html").write_text(page,encoding="utf-8")
def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--output-dir",default="artifacts/knowledge/evaluation-v2")
    args=parser.parse_args();output=(ROOT/args.output_dir).resolve()
    if ROOT not in output.parents:raise ValueError("Output must be inside project-2")
    if (output/"results.json").exists():raise FileExistsError("Refusing to replace recorded evaluation")
    protocol=read(ROOT/"knowledge/evaluation/protocol.v2.json");annotations=read(ROOT/"knowledge/evaluation/annotations.v2.json")
    from chainshield.knowledge.service import KnowledgeService
    result=evaluate(ROOT,protocol,annotations,KnowledgeService(ROOT))
    output.mkdir(parents=True,exist_ok=True)
    (output/"results.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    report(output,result,ROOT)
    verification={"evaluator_sha256":digest(Path(__file__)),"results_sha256":digest(output/"results.json"),
                  "protocol_sha256":result["protocol_sha256"],"annotations_sha256":result["annotations_sha256"],
                  "reserved_questions_submitted":0,"requests":len(result["requests"]),
                  "protected_files_unchanged":{p:digest(ROOT/p)==value for p,value in protocol["protected_files"].items() if p!="configs/research-v2/work-register.json"}}
    (output/"verification.json").write_text(json.dumps(verification,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"requests":len(result["requests"]),"reserved":0,"summaries":result["configuration_summaries"]},indent=2))
if __name__=="__main__":main()
