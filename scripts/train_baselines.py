"""Run approved train/development baselines; final test partitions stay unscored."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
# Process-local temporary storage, with no persistent environment changes.
os.environ["TEMP"]=str(ROOT/".tmp")
os.environ["TMP"]=str(ROOT/".tmp")
tempfile.tempdir=str(ROOT/".tmp")

import numpy as np
from threadpoolctl import threadpool_limits
from chainshield.ml.features import feature_frame
from chainshield.ml.train import (build_risk_models,load_order_partitions,train_validate,
                                 save_artifact,sha256)
from chainshield.nlp.baseline import build_text_baseline,load_text_partitions


def make_report(results):
    lines=["# Baseline validation experiments","",
        "All scores below are measured on development/validation partitions. Final test partitions were not fitted, scored, used for selection, or exported.",
        "File integrity scans hash complete prepared files; that does not use test examples in modeling.",
        "Training settings are fixed in configs/training.json. No hyperparameter search was run.","",
        "| Dataset / task | Model | Train | Dev | Macro-F1 | ROC-AUC | AP | Brier | Fit seconds |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    def score(metrics,key):
        value=metrics.get(key)
        return f"{value:.4f}" if value is not None else "-"
    for result in results:
        m=result["metrics"]; meta=result["metadata"]
        lines.append(f"| {meta['dataset']} / {meta['task']} | {meta['model_name']} | "
            f"{m['training_records']} | {m['records']} | {score(m,'macro_f1')} | "
            f"{score(m,'roc_auc')} | {score(m,'average_precision')} | "
            f"{score(m,'brier_score')} | {m['fit_seconds']:.2f} |")
    lines+=["","## Experimental controls","",
        "- DataCo uses chronological order-level partitions and an explicit feature allowlist.",
        "- The majority classifier predicts the training majority; its probabilities are training priors.",
        "- The shipping-mode baseline uses smoothed training-only frequencies and a training-prior fallback for unseen modes.",
        "- Numeric imputation/scaling, categorical encoding, and TF-IDF vocabularies are fitted only on training data.",
        "- India-Nepal tasks retain distinct labels and shared connected-group splits.",
        "- CrisisMMD uses the shared view consistently for informativeness and humanitarian baselines.",
        "- Every saved model was reloaded and its probabilities compared against the full validation batch.",
        "- AP denotes average precision, not trapezoidal PR-AUC.",
        "- Latency values in metrics.json are sequential warm measurements, not concurrent load tests.","",
        "## Limitations and next experiments","",
        "These are baseline development results, not final generalization estimates or production acceptance.",
        "High scores can reflect source-specific wording and templates; semantic near-duplicate and event-held-out studies remain pending.",
        "Shipping-mode correlation does not establish a benefit from changing a shipment's mode.",
        "Uncalibrated text probabilities do not verify incident truth, urgency, or shipment exposure.",
        "BiLSTM, DistilBERT, model interpretation, RAG, LangGraph agents, scenario planning, and dashboard integration remain outstanding.",
        "Model selection and further tuning must use validation data. Evaluate final test partitions only after experiment choices are frozen.",
        "Joblib artifacts are pickle-based: load only locally trained, trusted artifacts after verifying hashes.","",
        "## Warnings",""]
    any_warning=False
    for result in results:
        for warning in result["metrics"]["training_warnings"]:
            any_warning=True
            lines.append(f"- {result['metadata']['dataset']}/{result['metadata']['task']}/{result['metadata']['model_name']}: {warning}")
    if not any_warning:
        lines.append("No training warnings were recorded.")
    lines.append("")
    return "\n".join(lines)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset",required=True,choices=("all","dataco","india_nepal","crisismmd"))
    args=parser.parse_args()
    if Path(sys.prefix).resolve()!=(ROOT/".venv").resolve():
        raise ValueError("Use the approved project-local Python environment")
    if not (ROOT/".tmp").is_dir():
        raise ValueError("Approved project-local temporary directory is missing")
    config_path=ROOT/"configs/training.json"
    config=json.loads(config_path.read_text(encoding="utf-8"))
    if set(config["partitions"])!={"train","dev"}:
        raise ValueError("Only training and development partitions are permitted")
    names=["dataco","india_nepal","crisismmd"] if args.dataset=="all" else [args.dataset]
    destination=ROOT/"artifacts/baselines"
    summary_path=destination/"baseline_summary.json"
    report_path=ROOT/"docs/baseline-experiments.md"
    jobs=[]
    if "dataco" in names:
        jobs.extend(("dataco","shipment_late_risk",model) for model in config["ml"]["models"])
    tasks=[task for task in config["nlp"]["tasks"] if task["dataset"] in names]
    jobs.extend((task["dataset"],task["task"],"tfidf_logistic_regression") for task in tasks)
    for path in [summary_path,report_path]+[destination/d/t/m for d,t,m in jobs]:
        path.resolve().relative_to(ROOT)
        if path.exists():
            raise FileExistsError("Refusing to overwrite baseline output: "+str(path))
    config_hash=sha256(config_path)
    results=[]
    with threadpool_limits(limits=config["threads"]):
        if "dataco" in names:
            directory=ROOT/"data/processed/dataco"
            partitions=load_order_partitions(directory)
            quality=json.loads((directory/"quality.json").read_text())
            if set(quality["feature_columns"])!=set(config["ml"]["numeric_features"]+config["ml"]["categorical_features"]):
                raise ValueError("Training feature specification differs from prepared allowlist")
            X_train=feature_frame(partitions["train"],config["ml"])
            X_dev=feature_frame(partitions["dev"],config["ml"])
            y_train=np.array([int(r["label"]) for r in partitions["train"]])
            y_dev=np.array([int(r["label"]) for r in partitions["dev"]])
            ids=[r["order_id"] for r in partitions["dev"]]
            for name,model in build_risk_models(config).items():
                print("Training dataco/"+name,flush=True)
                metrics,probabilities=train_validate(model,X_train,y_train,X_dev,y_dev,
                    config["ml"]["positive_label"],config["latency_samples"])
                meta={"dataset":"dataco","task":"shipment_late_risk","model_name":name,
                    "model_version":config["experiment_id"]+"/dataco/"+name,
                    "classes":model.classes_.tolist(),"threshold":config["ml"]["threshold"],
                    "feature_spec":config["ml"],"seed":config["seed"],
                    "config_sha256":config_hash,"source_quality_sha256":sha256(directory/"quality.json"),
                    "test_evaluated":False,"training_config":config["ml"]}
                result=save_artifact(destination/"dataco/shipment_late_risk"/name,model,meta,
                                     metrics,ids,y_dev,probabilities,X_dev)
                results.append(result)
                print(f"Saved dataco/{name}: dev ROC-AUC={metrics['roc_auc']:.4f}, macro-F1={metrics['macro_f1']:.4f}",flush=True)
        for task in tasks:
            dataset,name=task["dataset"],task["task"]
            directory=ROOT/"data/processed"/dataset
            partition=load_text_partitions(directory,dataset,name,task.get("view"))
            train,dev=partition["train"],partition["dev"]
            model=build_text_baseline(config)
            print("Training "+dataset+"/"+name+"/tfidf_logistic_regression",flush=True)
            metrics,probabilities=train_validate(model,train["texts"],train["labels"],
                dev["texts"],dev["labels"],task.get("positive_label"),config["latency_samples"])
            meta={"dataset":dataset,"task":name,"view":task.get("view","connected_group"),
                "model_name":"tfidf_logistic_regression",
                "model_version":config["experiment_id"]+"/"+dataset+"/"+name+"/tfidf",
                "classes":model.classes_.tolist(),"seed":config["seed"],
                "config_sha256":config_hash,"source_quality_sha256":sha256(directory/"quality.json"),
                "test_evaluated":False,"training_config":config["nlp"],
                "vocabulary_size":len(model.named_steps["tfidf"].vocabulary_),
                "probability_calibrated":False}
            result=save_artifact(destination/dataset/name/"tfidf_logistic_regression",model,meta,
                metrics,dev["ids"],dev["labels"],probabilities,dev["texts"])
            results.append(result)
            print(f"Saved {dataset}/{name}: dev macro-F1={metrics['macro_f1']:.4f}",flush=True)
    summary={"schema_version":1,"experiment_id":config["experiment_id"],
        "created_at_utc":datetime.now(timezone.utc).isoformat(),
        "config_sha256":config_hash,"test_evaluated":False,"results":results}
    destination.mkdir(parents=True,exist_ok=True)
    with summary_path.open("x",encoding="utf-8") as handle:
        json.dump(summary,handle,indent=2,allow_nan=False)
        handle.write("\n")
    with report_path.open("x",encoding="utf-8") as handle:
        handle.write(make_report(results))
    print("Complete: "+str(len(results))+" saved and reload-verified models; final test partitions unused.",flush=True)


if __name__=="__main__":
    main()
