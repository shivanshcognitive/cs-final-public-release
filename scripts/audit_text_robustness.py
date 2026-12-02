"""Audit text baselines using only approved training/development data."""
from __future__ import annotations
import csv
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from threadpoolctl import threadpool_limits
from chainshield.data.robustness import (
    template_candidates,near_candidates,grouped_prediction_metrics,subset_prediction_metrics,
)
from chainshield.ml.train import sha256
from chainshield.nlp.baseline import load_text_partitions

POLICY={"seed":42,"maximum_queries":1500,"threshold":0.9,
        "maximum_features":30000,"batch_size":32,"maximum_chars":2000}


def source_metadata(directory,dataset,partition):
    selected={identifier for split in partition.values() for identifier in split["ids"]}
    result={}
    identity="tweet_id" if dataset=="crisismmd" else "record_id"
    with (directory/"canonical.csv").open(encoding="utf-8",newline="") as handle:
        for row in csv.DictReader(handle):
            identifier=row[identity]
            if identifier not in selected:
                continue
            result[identifier]=(
                {"event_name":row["event_name"]} if dataset=="crisismmd" else
                {"collection":row["collection"],"source_file":row["source_file"]})
    if set(result)!=selected:
        raise ValueError("Selected source metadata is incomplete")
    return result


def saved_predictions(result,dev):
    directory=Path(result["artifact"]).resolve()
    directory.relative_to(ROOT/"artifacts/baselines")
    metadata=result["metadata"]
    if sha256(directory/"model.joblib")!=metadata["artifact_sha256"]:
        raise ValueError("Baseline model integrity mismatch")
    path=directory/"dev_predictions.csv"
    if sha256(path)!=metadata["prediction_files"]["dev_predictions.csv"]:
        raise ValueError("Baseline prediction integrity mismatch")
    with path.open(encoding="utf-8",newline="") as handle:
        rows=list(csv.DictReader(handle))
    expected=dict(zip(dev["ids"],dev["labels"]))
    if len(rows)!=len(expected) or {r["record_id"] for r in rows}!=set(expected):
        raise ValueError("Validation predictions do not match selected task/view records")
    if any(r["partition"]!="dev" or r["actual_label"]!=str(expected[r["record_id"]]) for r in rows):
        raise ValueError("Prediction partition or target mismatch")
    return rows


def write_csv(path,rows,fields):
    with path.open("x",encoding="utf-8",newline="") as handle:
        writer=csv.DictWriter(handle,fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def report_markdown(reports):
    lines=["# Text robustness audit","",
        "Diagnostic audit of existing training and validation partitions. No test evaluation, retraining, or dataset edits were performed.",
        "Candidates identify mechanical resemblance and require review; they do not establish leakage or semantic equivalence.","",
        "## Method","",
        "- Character TF-IDF: 3-5 character grams within word boundaries, vocabulary fitted only on training text.",
        "- At most 1,500 deterministic hash-sampled validation queries per task, cosine threshold 0.90.",
        "- All selected training texts are searched in batches of 32; vocabulary cap 30,000; character cap 2,000.",
        "- Template signatures normalize URLs, user mentions, numeric values, whitespace, and a leading retweet marker.",
        "- Place names, disaster terms, and lexical content are preserved; signatures need at least five lexical tokens.",
        "- Source/event metrics are breakdowns of existing validation predictions, not held-out-domain experiments.",
        "- No raw tweet text is copied into candidate CSVs.","",
        "## Summary","",
        "| Dataset / task | Dev rows | Template candidates | Near candidates / queried | Overall macro-F1 | Unflagged sampled macro-F1 |",
        "|---|---:|---:|---:|---:|---:|"]
    for report in reports:
        subset=report["subsets"]
        overall=subset["all_validation"]
        unflagged=subset["sampled_neither_detector_flagged"]
        value=unflagged["macro_f1_global_classes"]
        formatted=f"{value:.4f}" if value is not None else "-"
        near=report["near_duplicate_summary"]
        lines.append(f"| {report['dataset']} / {report['task']} | {overall['records']} | "
            f"{report['template_summary']['dev_candidate_rows']} | "
            f"{near['candidate_rows']} / {near['query_count']} | "
            f"{overall['macro_f1_global_classes']:.4f} | {formatted} |")
    for report in reports:
        lines+=["","## "+report["dataset"]+" / "+report["task"],"",
            f"Validation view: {report['view']}. Train rows: {report['training_rows']}; validation rows: {report['validation_rows']}.",
            f"Exact normalized train/validation overlaps: {report['exact_text_overlap_groups']}.",
            f"Near-neighbor median cosine: {report['near_duplicate_summary']['nearest_cosine_median']:.4f}; "
            f"p95: {report['near_duplicate_summary']['nearest_cosine_p95']:.4f}.",""]
        for field,groups in report["source_breakdowns"].items():
            lines += ["### Validation breakdown by "+field,"",
                "| Group | Train records | Dev records | Accuracy | Macro-F1 (supported classes) | Macro-F1 (global classes) |",
                "|---|---:|---:|---:|---:|---:|"]
            counts=report["training_source_counts"][field]
            for group,metrics in groups.items():
                lines.append(f"| {group.replace('|','/')} | {counts.get(group,0)} | {metrics['records']} | "
                    f"{metrics['accuracy']:.4f} | {metrics['macro_f1_supported_classes']:.4f} | "
                    f"{metrics['macro_f1_global_classes']:.4f} |")
        lines+=["","### Candidate-sensitive validation subsets","",
            "| Subset | Records | Accuracy | Macro-F1 (global classes) |",
            "|---|---:|---:|---:|"]
        for name,metrics in report["subsets"].items():
            accuracy=f"{metrics['accuracy']:.4f}" if metrics["accuracy"] is not None else "-"
            macro=f"{metrics['macro_f1_global_classes']:.4f}" if metrics["macro_f1_global_classes"] is not None else "-"
            lines.append(f"| {name} | {metrics['records']} | {accuracy} | {macro} |")
    lines+=["","## Interpretation and limitations","",
        "High near-neighbor similarity can arise from topical vocabulary, shared hashtags, quotations, retweets, or source templates. Numerical changes may change factual meaning.",
        "A low candidate rate does not establish semantic independence. The nearest-neighbor audit samples validation queries and has a bounded vocabulary.",
        "The unflagged sampled subset is not a new clean benchmark: other duplicates may remain and class/source composition differs from the full validation set.",
        "Global-class macro-F1 includes zero-support classes; supported-class macro-F1 includes only labels present in that subgroup's true targets. Compare with class counts in audit.json.",
        "Source and event breakdowns use a model trained on the existing mixed training set. They cannot demonstrate transfer to a new source or unseen event.",
        "Source-authenticity concerns and rounded source IDs remain documented limitations; similarity alone does not establish synthetic data.",
        "Any future exclusion policy must be reviewed and versioned before generating new splits or selecting models. Existing datasets and models were not changed.",
        "Final test partitions remain unused. A separate, predeclared held-out-domain/event experiment is still needed for stronger generalization evidence.",""]
    return "\n".join(lines)


def main():
    destination=ROOT/"artifacts/baselines/robustness"
    report_path=ROOT/"docs/text-robustness.md"
    if destination.exists() or report_path.exists():
        raise FileExistsError("Refusing to overwrite an existing robustness audit")
    summary_path=ROOT/"artifacts/baselines/baseline_summary.json"
    baseline=json.loads(summary_path.read_text(encoding="utf-8"))
    results=[r for r in baseline["results"] if r["metadata"]["dataset"] in {"india_nepal","crisismmd"}]
    reports=[]
    outputs=[]
    with threadpool_limits(limits=2):
        for result in results:
            metadata=result["metadata"]
            dataset,task=metadata["dataset"],metadata["task"]
            print("Auditing "+dataset+"/"+task,flush=True)
            started=perf_counter()
            directory=ROOT/"data/processed"/dataset
            partition=load_text_partitions(directory,dataset,task,
                metadata["view"] if dataset=="crisismmd" else None)
            train,dev=partition["train"],partition["dev"]
            sources=source_metadata(directory,dataset,partition)
            predictions=saved_predictions(result,dev)
            classes=[str(c) for c in metadata["classes"]]
            templates,template_summary=template_candidates(train,dev)
            print(f"  Template candidates: {len(templates)} / {len(dev['ids'])}",flush=True)
            neighbors,near_summary=near_candidates(train,dev,**POLICY)
            print(f"  Near candidates: {near_summary['candidate_rows']} / {near_summary['query_count']}",flush=True)
            fields=["event_name"] if dataset=="crisismmd" else ["collection","source_file"]
            source_counts={field:{} for field in fields}
            for field in fields:
                for identifier in train["ids"]:
                    group=sources[identifier][field]
                    source_counts[field][group]=source_counts[field].get(group,0)+1
            # Check exact normalized text independently of candidate thresholds.
            from chainshield.data.india_nepal import text_key
            overlap={text_key(text) for text in train["texts"]}&{text_key(text) for text in dev["texts"]}
            audit={
                "dataset":dataset,"task":task,"view":metadata["view"],
                "training_rows":len(train["ids"]),"validation_rows":len(dev["ids"]),
                "baseline_model_version":metadata["model_version"],
                "baseline_predictions_sha256":metadata["prediction_files"]["dev_predictions.csv"],
                "source_quality_sha256":sha256(directory/"quality.json"),
                "exact_text_overlap_groups":len(overlap),
                "template_summary":template_summary,"near_duplicate_summary":near_summary,
                "training_source_counts":source_counts,
                "source_breakdowns":{field:grouped_prediction_metrics(predictions,sources,field,classes)
                                     for field in fields},
                "subsets":subset_prediction_metrics(predictions,templates,neighbors,classes),
                "audit_seconds":perf_counter()-started,"test_evaluated":False,
            }
            if overlap:
                raise ValueError("Unexpected exact-text overlap; report rather than silently continue")
            reports.append(audit)
            outputs.append((dataset,task,templates,neighbors,audit))
    # Persist only after every task has passed its source and prediction checks.
    template_fields=["dev_record_id","train_record_id","signature_sha256","training_group_size",
                     "distinct_text_training_matches","dev_label","train_label","labels_agree"]
    near_fields=["dev_record_id","train_record_id","cosine_similarity","candidate",
                 "exact_normalized_text","dev_label","train_label","labels_agree"]
    for dataset,task,templates,neighbors,audit in outputs:
        directory=destination/dataset/task
        directory.mkdir(parents=True,exist_ok=True)
        write_csv(directory/"template_candidates.csv",templates,template_fields)
        write_csv(directory/"nearest_neighbors.csv",neighbors,near_fields)
        audit["output_sha256"]={name:sha256(directory/name) for name in
                               ("template_candidates.csv","nearest_neighbors.csv")}
        with (directory/"audit.json").open("x",encoding="utf-8") as handle:
            json.dump(audit,handle,indent=2,allow_nan=False)
            handle.write("\n")
    summary={"schema_version":1,"created_at_utc":datetime.now(timezone.utc).isoformat(),
        "baseline_summary_sha256":sha256(summary_path),"policy":POLICY,
        "test_evaluated":False,"datasets_changed":False,"models_retrained":False,
        "code_sha256":{"src/chainshield/data/robustness.py":sha256(ROOT/"src/chainshield/data/robustness.py"),
                       "scripts/audit_text_robustness.py":sha256(Path(__file__))},
        "results":reports}
    with (destination/"summary.json").open("x",encoding="utf-8") as handle:
        json.dump(summary,handle,indent=2,allow_nan=False)
        handle.write("\n")
    with report_path.open("x",encoding="utf-8") as handle:
        handle.write(report_markdown(reports))
    print("Audit complete for "+str(len(reports))+" text baselines; existing artifacts unchanged.",flush=True)


if __name__=="__main__":
    main()
