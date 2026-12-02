"""Task-specific TF-IDF baselines using prepared training/development manifests."""
from __future__ import annotations
import csv
import json
from pathlib import Path
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from chainshield.ml.train import verify_processed


def load_text_partitions(directory: Path,dataset,task,view=None):
    verify_processed(directory)
    requested={}
    with (directory/"split_manifest.csv").open(encoding="utf-8",newline="") as handle:
        for row in csv.DictReader(handle):
            if row["task"]!=task or row["eligible"]!="1" or row["split"] not in {"train","dev"}:
                continue
            if dataset=="crisismmd" and row.get("view")!=view:
                continue
            identifier=row["record_id"]
            if identifier in requested:
                raise ValueError("Duplicate task record in selected evaluation view")
            requested[identifier]=row
    result={split:{"ids":[],"texts":[],"labels":[],"groups":[]} for split in ("train","dev")}
    id_field="tweet_id" if dataset=="crisismmd" else "record_id"
    text_field="text_normalized" if dataset=="crisismmd" else "text"
    with (directory/"canonical.csv").open(encoding="utf-8",newline="") as handle:
        for row in csv.DictReader(handle):
            selected=requested.get(row[id_field])
            if selected is None:
                continue
            partition=result[selected["split"]]
            partition["ids"].append(selected["record_id"])
            partition["texts"].append(row[text_field])
            partition["labels"].append(selected["label"])
            partition["groups"].append(selected["group_id"])
    if any(not r["texts"] for r in result.values()):
        raise ValueError("Training and validation texts are required")
    if set(result["train"]["ids"]) & set(result["dev"]["ids"]):
        raise ValueError("Train/development identity overlap")
    if set(result["train"]["groups"]) & set(result["dev"]["groups"]):
        raise ValueError("Train/development duplicate-group overlap")
    if sum(len(r["ids"]) for r in result.values())!=len(requested):
        raise ValueError("Some selected manifest records are missing from canonical data")
    return result


def build_text_baseline(config):
    vectorizer=dict(config["nlp"]["tfidf"])
    vectorizer["ngram_range"]=tuple(vectorizer["ngram_range"])
    return Pipeline([
        ("tfidf",TfidfVectorizer(**vectorizer)),
        ("classifier",LogisticRegression(random_state=config["seed"],**config["nlp"]["logistic"])),
    ])
