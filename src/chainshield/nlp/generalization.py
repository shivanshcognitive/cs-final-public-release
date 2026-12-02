"""Source/event holdout helpers with explicit development-only isolation."""
from __future__ import annotations
from collections import Counter
import csv
import hashlib
import io
from pathlib import Path
import numpy as np
from sklearn.metrics import f1_score
from chainshield.data.india_nepal import text_key
from chainshield.nlp.baseline import load_text_partitions
from chainshield.ml.train import evaluate_predictions


def validate_pool(pool):
    if not pool or len({r["record_id"] for r in pool})!=len(pool):
        raise ValueError("Expected a nonempty pool with unique record IDs")
    for row in pool:
        if row["original_partition"] not in {"train","dev"}:
            raise ValueError("Final-test or unknown partition forbidden")
        if any(not row.get(key) for key in ("text","text_key","group_id","label","domain")):
            raise ValueError("Incomplete development record")


def load_pool(directory:Path,dataset,task,view=None):
    partitions=load_text_partitions(directory,dataset,task,view)
    selected={}
    for split,part in partitions.items():
        for identifier,text,label,group in zip(part["ids"],part["texts"],part["labels"],part["groups"]):
            if identifier in selected:
                raise ValueError("Duplicate pooled identity")
            selected[identifier]={"record_id":identifier,"text":text,"text_key":text_key(text),
                "label":label,"group_id":group,"original_partition":split}
    identity="tweet_id" if dataset=="crisismmd" else "record_id"
    domain="event_name" if dataset=="crisismmd" else "collection"
    with (directory/"canonical.csv").open(encoding="utf-8",newline="") as handle:
        for row in csv.DictReader(handle):
            if row[identity] in selected:
                selected[row[identity]]["domain"]=row[domain]
    pool=sorted(selected.values(),key=lambda row:row["record_id"])
    validate_pool(pool)
    return pool


def construct_fold(pool,training_domains,heldout_domain,classes):
    validate_pool(pool)
    if not training_domains or heldout_domain in training_domains:
        raise ValueError("Training/held-out domains must be disjoint")
    heldout=[r for r in pool if r["domain"]==heldout_domain]
    if not heldout:
        raise ValueError("Empty held-out domain")
    groups={r["group_id"] for r in heldout}
    texts={r["text_key"] for r in heldout}
    candidates=[r for r in pool if r["domain"] in training_domains]
    train=[r for r in candidates if r["group_id"] not in groups and r["text_key"] not in texts]
    kept={r["record_id"] for r in train}
    purged=[r for r in candidates if r["record_id"] not in kept]
    if not train or set(r["label"] for r in train)!=set(classes):
        raise ValueError("Training fold lacks exactly the declared task labels")
    if not {r["label"] for r in heldout}<=set(classes):
        raise ValueError("Unsupported held-out label")
    roles={r["record_id"]:"training" for r in train}
    roles.update({r["record_id"]:"heldout_development" for r in heldout})
    roles.update({r["record_id"]:"purged_training_overlap" for r in purged})
    manifest=[{key:r[key] for key in ("record_id","original_partition","domain",
                                    "group_id","text_key","label")}
              | {"role":roles.get(r["record_id"],"outside_fold")} for r in pool]
    return {"training":train,"heldout":heldout,"manifest":manifest,
        "training_domains":list(training_domains),"heldout_domain":heldout_domain,
        "purged_training_rows":len(purged),
        "training_label_counts":dict(Counter(r["label"] for r in train)),
        "heldout_label_counts":dict(Counter(r["label"] for r in heldout)),
        "invariants":{"final_test_excluded":True,"domains_disjoint":True,
                      "exact_text_disjoint":True,"connected_groups_disjoint":True}}


def manifest_bytes(rows):
    if not rows:
        raise ValueError("Empty fold manifest")
    handle=io.StringIO(newline="")
    writer=csv.DictWriter(handle,fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return handle.getvalue().encode("utf-8")


def manifest_digest(rows):
    return hashlib.sha256(manifest_bytes(rows)).hexdigest()


def holdout_metrics(labels,probabilities,classes,positive_label=None):
    metrics=evaluate_predictions(labels,probabilities,classes,positive_label)
    predicted=np.asarray(classes)[np.asarray(probabilities).argmax(axis=1)]
    metrics["macro_f1_supported_classes"]=float(f1_score(labels,predicted,
        labels=sorted(set(labels)),average="macro",zero_division=0))
    metrics["evaluation_design"]="held-out source/event within original train/development pool"
    metrics["test_evaluated"]=False
    return metrics


def aggregate_predictions(folds,expected_ids,classes,positive_label=None):
    ids=[identifier for fold in folds for identifier in fold["ids"]]
    if len(ids)!=len(set(ids)) or set(ids)!=set(expected_ids):
        raise ValueError("Holdout predictions must cover every pooled record exactly once")
    if any(list(fold["classes"])!=list(classes) for fold in folds):
        raise ValueError("Inconsistent probability column order")
    labels=[label for fold in folds for label in fold["labels"]]
    probabilities=np.vstack([fold["probabilities"] for fold in folds])
    metrics=holdout_metrics(labels,probabilities,classes,positive_label)
    metrics["fold_count"]=len(folds)
    metrics["coverage_policy"]="Each eligible original train/development record held out once"
    metrics["interpretation"]="Pooled out-of-domain development predictions, not final-test scores"
    return metrics
