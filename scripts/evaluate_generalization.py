"""Run frozen development-only source/event holdouts; resumable by verified fold."""
from __future__ import annotations
import argparse
import csv
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
os.environ["TEMP"]=str(ROOT/".tmp")
os.environ["TMP"]=str(ROOT/".tmp")
tempfile.tempdir=str(ROOT/".tmp")
from threadpoolctl import threadpool_limits
from chainshield.nlp.generalization import (
    load_pool,construct_fold,manifest_bytes,manifest_digest,holdout_metrics,aggregate_predictions,
)
from chainshield.nlp.baseline import build_text_baseline
from chainshield.ml.train import train_validate,save_artifact,sha256


def jobs_for(protocol,config):
    pools,jobs={},[]
    specs={(r["dataset"],r["task"]):r for r in config["nlp"]["tasks"]}
    for kind in ("source_transfer","event_holdout"):
        section=protocol[kind]
        dataset=section["dataset"]
        directory=ROOT/"data/processed"/dataset
        label_map=json.loads((directory/"label_map.json").read_text(encoding="utf-8"))
        for task in section["tasks"]:
            pool=load_pool(directory,dataset,task,section.get("view"))
            classes=sorted(label_map[task] if dataset=="crisismmd" else set(label_map[task].values()))
            positive=specs[(dataset,task)].get("positive_label")
            pools[(dataset,task)]={"rows":pool,"classes":classes,"positive_label":positive}
            domains=sorted({r["domain"] for r in pool})
            if kind=="source_transfer":
                plans=[(r["training_domains"],r["heldout_domain"],
                    "train_"+"_".join(r["training_domains"])+"__holdout_"+r["heldout_domain"])
                    for r in section["directions"]]
                expected={v for r in section["directions"]
                          for v in r["training_domains"]+[r["heldout_domain"]]}
            else:
                expected=set(section["events"])
                plans=[([v for v in domains if v!=held],held,"heldout_"+held)
                       for held in section["events"]]
            if set(domains)!=expected:
                raise ValueError("Source/event list differs from declared protocol")
            for training,held,name in plans:
                fold=construct_fold(pool,training,held,classes)
                jobs.append({"dataset":dataset,"task":task,"kind":kind,"name":name,
                             "classes":classes,"positive_label":positive,"fold":fold})
    if len(jobs)!=protocol["expected_fold_count"]:
        raise ValueError("Declared fold-count mismatch")
    return pools,jobs


def read_completed(directory,expected,heldout):
    marker=json.loads((directory/"completion.json").read_text(encoding="utf-8"))
    required={"model.joblib","metadata.json","metrics.json","dev_predictions.csv","split_manifest.csv"}
    if set(marker["file_sha256"])!=required:
        raise ValueError("Incomplete fold completion record")
    for filename,digest in marker["file_sha256"].items():
        if sha256(directory/filename)!=digest:
            raise ValueError("Completed fold integrity failure: "+filename)
    metadata=json.loads((directory/"metadata.json").read_text(encoding="utf-8"))
    for key,value in expected.items():
        if metadata.get(key)!=value:
            raise ValueError("Completed fold no longer matches the protocol: "+key)
    metrics=json.loads((directory/"metrics.json").read_text(encoding="utf-8"))
    if metrics.get("test_evaluated") is not False or not metrics.get("saved_model_reload_verified"):
        raise ValueError("Completed fold lacks required evaluation evidence")
    with (directory/"dev_predictions.csv").open(encoding="utf-8",newline="") as handle:
        predictions=list(csv.DictReader(handle))
    expected_labels={r["record_id"]:r["label"] for r in heldout}
    if len(predictions)!=len(expected_labels) or {r["record_id"] for r in predictions}!=set(expected_labels):
        raise ValueError("Completed fold prediction coverage differs")
    if any(r["partition"]!="dev" or r["actual_label"]!=expected_labels[r["record_id"]]
           for r in predictions):
        raise ValueError("Invalid completed holdout predictions")
    return (
        {"artifact":directory.as_posix(),"metadata":metadata,"metrics":metrics,
         "completion_sha256":sha256(directory/"completion.json")},
        {"ids":[r["record_id"] for r in predictions],
         "labels":[r["actual_label"] for r in predictions],
         "classes":metadata["classes"],
         "probabilities":[[float(r["probability:"+label]) for label in metadata["classes"]]
                          for r in predictions]},
    )


def markdown(results,aggregate):
    lines=["# Source and event generalization validation","",
        "Fixed-setting TF-IDF/logistic experiments on eligible original train/development records only.",
        "Final test partitions were not fitted, scored, tuned, or exported.","",
        "## Protocol","",
        "- Six reciprocal source-transfer folds: original to India and India to original for three separate tasks.",
        "- Fourteen event folds: leave one of seven CrisisMMD events out, separately for two tasks.",
        "- Shared CrisisMMD view; all messages from the held-out event excluded from that fold's training.",
        "- Training records sharing exact normalized text or a connected group with held-out records are purged.",
        "- Previously fixed TF-IDF/logistic settings; no tuning on these holdout scores.",
        "- Complete original train/development pool held out exactly once per task across folds.",
        "- Mechanical templates and semantic near-duplicates are not automatically removed.",
        "- Protocol snapshot is saved before training; completed folds have integrity markers for resumption.","",
        "## Fold results","",
        "| Dataset / task | Held-out domain | Training | Held out | Purged | Global macro-F1 | Supported-class macro-F1 | Accuracy |",
        "|---|---|---:|---:|---:|---:|---:|---:|"]
    for result in results:
        meta,metrics=result["metadata"],result["metrics"]
        lines.append(f"| {meta['dataset']} / {meta['task']} | {meta['heldout_domain']} | "
            f"{metrics['training_records']} | {metrics['records']} | {meta['purged_training_rows']} | "
            f"{metrics['macro_f1']:.4f} | {metrics['macro_f1_supported_classes']:.4f} | {metrics['accuracy']:.4f} |")
    lines+=["","## Pooled out-of-domain development predictions","",
        "| Dataset / task | Folds | Held-out records | Macro-F1 | Accuracy |",
        "|---|---:|---:|---:|---:|"]
    for item in aggregate:
        metrics=item["metrics"]
        lines.append(f"| {item['dataset']} / {item['task']} | {metrics['fold_count']} | "
            f"{metrics['records']} | {metrics['macro_f1']:.4f} | {metrics['accuracy']:.4f} |")
    lines+=["","## Interpretation and limits","",
        "These are genuinely source/event-exclusive fitted models, rather than a breakdown of mixed-source validation predictions.",
        "Each fold excludes its own held-out domain; other folds may train on that domain as part of cross-validation.",
        "The original development data previously informed baseline comparisons. These stress experiments are not an untouched final test.",
        "Mixed-split validation and domain holdouts have different training/evaluation cohorts; score differences are not paired estimates of domain shift.",
        "Original-source is a provenance category, not proof of representative coverage of all Nepal or regional posts.",
        "Global macro-F1 includes declared classes absent from a particular held-out event; supported-class macro-F1 and per-class supports clarify that distinction.",
        "Small rare-class supports, rounded source IDs, templates, paraphrases and related events constrain generalization claims.",
        "High or low scores do not automatically change project scope, supported labels or original partitions.",
        "Apply this frozen protocol to neural comparisons. Final testing follows model/threshold/label decisions and experiment freeze.",
        "Files named dev_predictions.csv contain held-out-domain development predictions; their dev marker does not mean the original mixed-source dev partition.",
        "Every saved model passed probability-equivalence verification after reloading. Existing baseline artifacts were preserved.","",
        "## Training warnings",""]
    warnings_found=False
    for result in results:
        for warning in result["metrics"]["training_warnings"]:
            warnings_found=True
            lines.append("- "+result["metadata"]["model_version"]+": "+warning)
    if not warnings_found:
        lines.append("No training warnings recorded.")
    return "\n".join(lines)+"\n"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume",action="store_true",help="Verify and reuse completed folds from an interrupted run")
    args=parser.parse_args()
    if Path(sys.prefix).resolve()!=(ROOT/".venv").resolve() or not (ROOT/".tmp").is_dir():
        raise ValueError("Use the approved local environment and temporary directory")
    protocol_path=ROOT/"configs/generalization.json"
    config_path=ROOT/"configs/training.json"
    protocol=json.loads(protocol_path.read_text(encoding="utf-8"))
    config=json.loads(config_path.read_text(encoding="utf-8"))
    if sha256(config_path)!=protocol["training_config_sha256"] or config["seed"]!=protocol["seed"]:
        raise ValueError("Frozen training configuration changed")
    if set(protocol["eligible_original_partitions"])!={"train","dev"}:
        raise ValueError("Final-test inclusion forbidden")
    destination=ROOT/"artifacts/generalization"
    report_path=ROOT/"docs/generalization-validation.md"
    if report_path.exists() or (destination/"summary.json").exists():
        raise FileExistsError("Generalization already completed; do not overwrite evidence")
    if destination.exists() and not args.resume:
        raise FileExistsError("Use --resume to verify an interrupted run")
    if args.resume and not (destination/"protocol.json").is_file():
        raise ValueError("No resumable protocol snapshot")
    pools,jobs=jobs_for(protocol,config)
    print(f"Declared {len(jobs)} folds; class-support and isolation preflight passed.",flush=True)
    implementation={name:sha256(ROOT/name) for name in (
        "src/chainshield/nlp/generalization.py","scripts/evaluate_generalization.py",
        "src/chainshield/nlp/baseline.py","src/chainshield/ml/train.py")}
    protected={}
    for dataset in ("india_nepal","crisismmd"):
        directory=ROOT/"data/processed"/dataset
        quality=json.loads((directory/"quality.json").read_text(encoding="utf-8"))
        protected[(directory/"quality.json").relative_to(ROOT).as_posix()]=sha256(directory/"quality.json")
        for filename,digest in quality["output_sha256"].items():
            protected[(directory/filename).relative_to(ROOT).as_posix()]=digest
    baseline_path=ROOT/"artifacts/baselines/baseline_summary.json"
    protected[baseline_path.relative_to(ROOT).as_posix()]=sha256(baseline_path)
    baseline=json.loads(baseline_path.read_text(encoding="utf-8"))
    for result in baseline["results"]:
        path=Path(result["artifact"])/"model.joblib"
        path.resolve().relative_to(ROOT)
        protected[path.relative_to(ROOT).as_posix()]=result["metadata"]["artifact_sha256"]
    for name,digest in protected.items():
        if sha256(ROOT/name)!=digest:
            raise ValueError("Protected existing evidence changed: "+name)
    binding={"protocol_sha256":sha256(protocol_path),"implementation_sha256":implementation,
             "protected_files_sha256":protected,"training_config":config}
    if args.resume:
        snapshot=json.loads((destination/"protocol.json").read_text(encoding="utf-8"))
        if snapshot["binding"]!=binding:
            raise ValueError("Resume binding differs from the original run")
    else:
        destination.mkdir(parents=True)
        with (destination/"protocol.json").open("x",encoding="utf-8") as handle:
            json.dump({"declared_at_utc":datetime.now(timezone.utc).isoformat(),
                       "protocol":protocol,"binding":binding},handle,indent=2)
            handle.write("\n")
    results=[]
    predictions={key:[] for key in pools}
    with threadpool_limits(limits=protocol["threads"]):
        for number,job in enumerate(jobs,1):
            dataset,task,name=job["dataset"],job["task"],job["name"]
            fold=job["fold"]
            train,held=fold["training"],fold["heldout"]
            output=destination/dataset/task/name
            expected={"dataset":dataset,"task":task,"classes":job["classes"],
                "model_name":"tfidf_logistic_regression",
                "model_version":protocol["protocol_id"]+"/"+dataset+"/"+task+"/"+name,
                "fold_name":name,"kind":job["kind"],"training_domains":fold["training_domains"],
                "heldout_domain":fold["heldout_domain"],"purged_training_rows":fold["purged_training_rows"],
                "invariants":fold["invariants"],"split_plan_sha256":manifest_digest(fold["manifest"]),
                "protocol_sha256":sha256(protocol_path),"training_config_sha256":sha256(config_path),
                "source_quality_sha256":sha256(ROOT/"data/processed"/dataset/"quality.json"),
                "development_only":True,"test_evaluated":False}
            print(f"[{number}/{len(jobs)}] {dataset}/{task}/{name}: train={len(train)}, heldout={len(held)}",flush=True)
            if output.exists():
                if not args.resume or not (output/"completion.json").is_file():
                    raise ValueError("Partial fold found; inspect rather than overwrite: "+str(output))
                result,fold_predictions=read_completed(output,expected,held)
                print("  Reused integrity-verified completed fold",flush=True)
            else:
                model=build_text_baseline(config)
                X_train=[r["text"] for r in train]
                y_train=[r["label"] for r in train]
                X_held=[r["text"] for r in held]
                labels=[r["label"] for r in held]
                ids=[r["record_id"] for r in held]
                metrics,probabilities=train_validate(model,X_train,y_train,X_held,labels,
                    job["positive_label"],config["latency_samples"])
                metrics.update(holdout_metrics(labels,probabilities,model.classes_,job["positive_label"]))
                if model.classes_.tolist()!=job["classes"]:
                    raise ValueError("Trained classes differ from declared ordering")
                metadata=dict(expected,training_label_counts=fold["training_label_counts"],
                              heldout_label_counts=fold["heldout_label_counts"],seed=protocol["seed"])
                result=save_artifact(output,model,metadata,metrics,ids,labels,probabilities,X_held)
                with (output/"split_manifest.csv").open("xb") as handle:
                    handle.write(manifest_bytes(fold["manifest"]))
                with (output/"completion.json").open("x",encoding="utf-8") as handle:
                    json.dump({"completed_at_utc":datetime.now(timezone.utc).isoformat(),
                        "file_sha256":{filename:sha256(output/filename) for filename in (
                        "model.joblib","metadata.json","metrics.json","dev_predictions.csv","split_manifest.csv")}},
                        handle,indent=2)
                    handle.write("\n")
                result["completion_sha256"]=sha256(output/"completion.json")
                fold_predictions={"ids":ids,"labels":labels,"classes":model.classes_.tolist(),
                                  "probabilities":probabilities}
            results.append(result)
            predictions[(dataset,task)].append(fold_predictions)
            print(f"  Held-out macro-F1={result['metrics']['macro_f1']:.4f}",flush=True)
    aggregate=[]
    for (dataset,task),pool in pools.items():
        metrics=aggregate_predictions(predictions[(dataset,task)],
            [r["record_id"] for r in pool["rows"]],pool["classes"],pool["positive_label"])
        aggregate.append({"dataset":dataset,"task":task,"metrics":metrics})
    for name,digest in protected.items():
        if sha256(ROOT/name)!=digest:
            raise ValueError("Existing evidence changed during the experiment: "+name)
    summary={"schema_version":1,"protocol_id":protocol["protocol_id"],
        "created_at_utc":datetime.now(timezone.utc).isoformat(),
        "protocol_sha256":sha256(protocol_path),"fold_count":len(results),
        "test_evaluated":False,"original_datasets_changed":False,"original_baselines_changed":False,
        "results":results,"aggregate":aggregate}
    with (destination/"summary.json").open("x",encoding="utf-8") as handle:
        json.dump(summary,handle,indent=2,allow_nan=False)
        handle.write("\n")
    with report_path.open("x",encoding="utf-8") as handle:
        handle.write(markdown(results,aggregate))
    print(f"Complete: {len(results)} domain-exclusive models; reload, coverage and evidence-preservation checks passed.",flush=True)


if __name__=="__main__":
    main()
