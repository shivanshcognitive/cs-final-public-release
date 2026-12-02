"""Baseline training, validation metrics, and development-only artifact export."""
from __future__ import annotations
import csv
import hashlib
import importlib.metadata
import json
from pathlib import Path
from time import perf_counter
import warnings
import joblib
import numpy as np
from sklearn.calibration import calibration_curve
from sklearn.dummy import DummyClassifier
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,average_precision_score,brier_score_loss,classification_report,
    confusion_matrix,f1_score,log_loss,precision_recall_curve,roc_auc_score,roc_curve,
)
from sklearn.pipeline import Pipeline
from xgboost import XGBClassifier
from .features import feature_frame,preprocessor,ShippingModeClassifier

ALLOWED_PARTITIONS={"train","dev"}


def sha256(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda:handle.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_processed(directory):
    quality=json.loads((directory/"quality.json").read_text(encoding="utf-8"))
    for filename,expected in quality["output_sha256"].items():
        if sha256(directory/filename)!=expected:
            raise ValueError("Processed artifact checksum mismatch: "+filename)
    return quality


def load_order_partitions(directory):
    verify_processed(directory)
    result={s:[] for s in ("train","dev")}
    with (directory/"canonical.csv").open(encoding="utf-8",newline="") as handle:
        for row in csv.DictReader(handle):
            if row["split"] in ALLOWED_PARTITIONS and row["eligible"]=="1":
                result[row["split"]].append(row)
    if any(not rows for rows in result.values()):
        raise ValueError("Training and validation orders are required")
    return result


def evaluate_predictions(y,probabilities,classes,positive_label=None):
    classes=np.asarray(classes)
    probabilities=np.asarray(probabilities,dtype=float)
    y=np.asarray(y)
    if probabilities.shape!=(len(y),len(classes)):
        raise ValueError("Probability shape does not match labels")
    if not np.isfinite(probabilities).all() or (probabilities<0).any() or (probabilities>1).any():
        raise ValueError("Invalid probabilities")
    if not np.allclose(probabilities.sum(axis=1),1,atol=1e-6,rtol=0):
        raise ValueError("Probability rows must sum to one")
    # Normalize only already-valid rows to remove float32 summation roundoff.
    probabilities=probabilities/probabilities.sum(axis=1,keepdims=True)
    if not set(y)<=set(classes):
        raise ValueError("Validation contains a label absent from training")
    predicted=classes[probabilities.argmax(axis=1)]
    class_list=classes.tolist()
    log_order=np.argsort(classes)
    result={
        "partition":"dev","records":len(y),"classes":class_list,
        "probability_metric_policy":"Validate row sums within 1e-6, then normalize in float64 for metric calculations",
        "accuracy":float(accuracy_score(y,predicted)),
        "macro_f1":float(f1_score(y,predicted,labels=classes,average="macro",zero_division=0)),
        "weighted_f1":float(f1_score(y,predicted,average="weighted",zero_division=0)),
        "log_loss":float(log_loss(y,probabilities[:,log_order],labels=classes[log_order])),
        "classification_report":classification_report(y,predicted,labels=classes,
                    target_names=[str(v) for v in classes],output_dict=True,zero_division=0),
        "confusion_matrix":confusion_matrix(y,predicted,labels=classes).tolist(),
    }
    if positive_label is not None and len(classes)==2:
        if positive_label not in class_list:
            raise ValueError("Positive label missing from trained classes")
        actual=(y==positive_label).astype(int)
        positive=probabilities[:,class_list.index(positive_label)]
        if len(np.unique(actual))!=2:
            raise ValueError("Binary validation requires both classes")
        observed,estimated=calibration_curve(actual,positive,n_bins=10,strategy="quantile")
        fpr,tpr,roc_thresholds=roc_curve(actual,positive)
        precision,recall,pr_thresholds=precision_recall_curve(actual,positive)
        # Curves can contain thousands of points. Preserve a deterministic bounded sample.
        def sampled(arrays,maximum=201):
            size=len(arrays[0])
            indexes=np.unique(np.linspace(0,size-1,min(size,maximum),dtype=int))
            return [np.asarray(array)[indexes].tolist() for array in arrays]
        roc_values=sampled((fpr,tpr))
        pr_values=sampled((precision,recall))
        result.update({
            "positive_label":positive_label,"roc_auc":float(roc_auc_score(actual,positive)),
            "average_precision":float(average_precision_score(actual,positive)),
            "pr_auc_definition":"average precision (step-weighted precision-recall area)",
            "brier_score":float(brier_score_loss(actual,positive)),
            "calibration_curve":{"observed_fraction":observed.tolist(),"mean_probability":estimated.tolist()},
            "roc_curve":{"fpr":roc_values[0],"tpr":roc_values[1]},
            "precision_recall_curve":{"precision":pr_values[0],"recall":pr_values[1]},
        })
    return result


def train_validate(model,X_train,y_train,X_dev,y_dev,positive_label=None,latency_samples=20):
    started=perf_counter()
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always",ConvergenceWarning)
        model.fit(X_train,y_train)
    fit_seconds=perf_counter()-started
    started=perf_counter()
    probabilities=model.predict_proba(X_dev)
    validation_seconds=perf_counter()-started
    metrics=evaluate_predictions(y_dev,probabilities,model.classes_,positive_label)
    timings=[]
    for index in range(min(latency_samples,len(y_dev))):
        sample=X_dev.iloc[[index]] if hasattr(X_dev,"iloc") else [X_dev[index]]
        started=perf_counter()
        model.predict_proba(sample)
        timings.append((perf_counter()-started)*1000)
    metrics.update({
        "fit_seconds":fit_seconds,"validation_batch_seconds":validation_seconds,
        "training_records":len(y_train),
        "single_record_latency_ms":{"samples":len(timings),
            "median":float(np.median(timings)) if timings else None,
            "p95":float(np.percentile(timings,95)) if timings else None,
            "policy":"Sequential warm measurements on first validation records; not a load test"},
        "training_warnings":sorted({str(w.message) for w in captured}),
        "test_evaluated":False,
    })
    return metrics,probabilities


def build_risk_models(config):
    spec=config["ml"]
    return {
        "majority":DummyClassifier(strategy="prior"),
        "shipping_mode":ShippingModeClassifier(smoothing=spec["shipping_mode_smoothing"]),
        "logistic_regression":Pipeline([("features",preprocessor(spec)),
            ("classifier",LogisticRegression(random_state=config["seed"],**spec["logistic"]))]),
        "xgboost":Pipeline([("features",preprocessor(spec)),
            ("classifier",XGBClassifier(random_state=config["seed"],n_jobs=config["threads"],
                                        **spec["xgboost"]))]),
    }


def save_artifact(directory,model,metadata,metrics,record_ids,y,probabilities,X_dev):
    """Persist only self-trained model artifacts; never load untrusted pickle files."""
    if directory.exists():
        raise FileExistsError("Refusing to overwrite model artifact: "+str(directory))
    directory.mkdir(parents=True)
    path=directory/"model.joblib"
    joblib.dump(model,path,compress=3)
    # Confirm a genuine saved-model round trip against the entire validation batch.
    reloaded=joblib.load(path)
    if not np.allclose(reloaded.predict_proba(X_dev),probabilities,rtol=1e-10,atol=1e-12):
        raise ValueError("Reloaded model predictions differ")
    metrics["saved_model_reload_verified"]=True
    classes=model.classes_.tolist()
    with (directory/"dev_predictions.csv").open("x",encoding="utf-8",newline="") as handle:
        writer=csv.writer(handle)
        writer.writerow(["record_id","partition","actual_label","predicted_label"]+
                        ["probability:"+str(label) for label in classes])
        for identifier,label,probs in zip(record_ids,y,probabilities):
            writer.writerow([identifier,"dev",label,classes[int(np.argmax(probs))]]+probs.tolist())
    metadata.update({
        "artifact_sha256":sha256(path),
        "libraries":{name:importlib.metadata.version(name)
                     for name in ("numpy","pandas","scikit-learn","xgboost","joblib")},
        "prediction_files":{"dev_predictions.csv":sha256(directory/"dev_predictions.csv")},
        "trusted_artifact_policy":"Load only these locally trained files after hash verification.",
    })
    for filename,data in (("metadata.json",metadata),("metrics.json",metrics)):
        with (directory/filename).open("x",encoding="utf-8") as handle:
            json.dump(data,handle,indent=2,allow_nan=False)
            handle.write("\n")
    return {"artifact":directory.as_posix(),"metrics":metrics,"metadata":metadata}
