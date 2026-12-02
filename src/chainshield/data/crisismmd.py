"""Reconcile CrisisMMD text-specific annotations and preserve split provenance."""
from __future__ import annotations
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
from .india_nepal import clean_text, text_key

SPLITS = ("train","dev","test")


def resolve_votes(values, allowed):
    votes = Counter(str(v).strip() for v in values
                    if v is not None and str(v).strip().casefold() not in {"","none","nan","null","n/a"})
    if not votes:
        return "", "missing", votes
    if any(v not in allowed for v in votes):
        return "", "invalid", votes
    if len(votes) != 1:
        return "", "conflict", votes
    return next(iter(votes)), "unanimous", votes


def shared_split(splits):
    known = [s for s in splits if s in SPLITS]
    return max(known, key=SPLITS.index) if known else ""


def apply_text_policy(canonical, task, view):
    groups = defaultdict(list)
    result = []
    for row in canonical:
        split = row[task+"_split"] if view == "original_task" else row["shared_split"]
        reasons = []
        if split not in SPLITS:
            reasons.append("missing_or_conflicting_task_split")
        # Shared assignment never makes an absent original task split eligible.
        if row[task+"_split"] not in SPLITS:
            reasons.append("missing_or_conflicting_original_task_split")
        if row["text_status"] not in {"unanimous","normalized_agreement"}:
            reasons.append("text_"+row["text_status"])
        if not row["text_normalized"]:
            reasons.append("empty_text")
        if row[task+"_status"] != "unanimous":
            reasons.append("tsv_label_"+row[task+"_status"])
        if row["event_count"] != 1:
            reasons.append("ambiguous_event")
        entry = {
            "record_id":row["tweet_id"],"task":task,"view":view,
            "group_id":row["text_key"] or "empty:"+row["tweet_id"],
            "text_key":row["text_key"],"label":row[task+"_label"],
            "split":split,"_reasons":reasons,
        }
        result.append(entry)
        groups[entry["group_id"]].append(entry)
    for group in groups.values():
        splits = {r["split"] for r in group if r["split"] in SPLITS}
        labels = {r["label"] for r in group if r["label"]}
        candidates = sorted((r for r in group if not r["_reasons"]),
                            key=lambda r:r["record_id"])
        representative = candidates[0]["record_id"] if candidates else None
        for row in group:
            if len(splits)>1:
                row["_reasons"].append("cross_split_exact_text")
            if len(labels)>1:
                row["_reasons"].append("same_text_conflicting_labels")
            if (not row["_reasons"] and row["record_id"] != representative):
                row["_reasons"].append("redundant_same_split_text")
            row["eligible"] = not row["_reasons"]
            row["exclusion_reasons"] = "|".join(sorted(set(row.pop("_reasons"))))
    return result


def prepare(raw_root: Path, config):
    spec = config["crisismmd"]
    annotations, json_rows = defaultdict(list), defaultdict(list)
    for path in sorted((raw_root/"files_individual_events").glob("*_final_data.tsv")):
        with path.open(encoding="utf-8-sig",newline="") as handle:
            reader = csv.DictReader(handle,delimiter="\t")
            required = {"tweet_id","tweet_text",*spec["annotation_fields"].values()}
            if not required.issubset(reader.fieldnames or []):
                raise ValueError(f"Missing TSV fields: {path.name}")
            for row in reader:
                if None in row:
                    raise ValueError(f"Malformed annotation row: {path.name}")
                row = dict(row,source_file=path.relative_to(raw_root).as_posix(),
                           event_name=path.stem.removesuffix("_final_data"))
                annotations[str(row["tweet_id"])].append(row)
    if not annotations:
        raise ValueError("No CrisisMMD text annotations found")
    for task in spec["labels"]:
        for split in SPLITS:
            path = raw_root/task/(split+".json")
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data,list):
                raise ValueError("Expected JSON record arrays")
            for row in data:
                if not {"tweet_id","tweet_text","label","event_name"}.issubset(row):
                    raise ValueError("Missing JSON fields")
                enriched = dict(row,task=task,split=split,
                                source_file=path.relative_to(raw_root).as_posix())
                json_rows[str(row["tweet_id"])].append(enriched)
    canonical, provenance = [], []
    for tid in sorted(set(json_rows)|set(annotations)):
        js, ann = json_rows[tid], annotations[tid]
        variants = [clean_text(r.get("tweet_text")) for r in js+ann if clean_text(r.get("tweet_text"))]
        normalized_keys = {text_key(s) for s in variants}
        status = ("missing" if not variants else "conflict" if len(normalized_keys)>1
                  else "unanimous" if len(set(variants))==1 else "normalized_agreement")
        text = variants[0] if variants else ""
        events = sorted({r["event_name"] for r in js+ann if r.get("event_name")})
        row = {
            "tweet_id":tid,"event_name":"|".join(events),"event_count":len(events),
            "text_original":next((r.get("tweet_text","") for r in js+ann
                                  if r.get("tweet_text")),""),
            "text_normalized":text,"text_key":text_key(text),"text_status":status,
            "json_annotation_rows":len(js),"tsv_annotation_rows":len(ann),
        }
        audit = {
            "tweet_id":tid,"json_source_files":"|".join(sorted({r["source_file"] for r in js})),
            "tsv_source_files":"|".join(sorted({r["source_file"] for r in ann})),
            "text_status":status,"normalized_text_variants":len(normalized_keys),
        }
        for task, allowed in spec["labels"].items():
            original_splits = sorted({r["split"] for r in js if r["task"]==task})
            label, state, votes = resolve_votes(
                [r.get(spec["annotation_fields"][task]) for r in ann], allowed)
            json_votes = Counter(str(r["label"]) for r in js if r["task"]==task)
            row.update({
                task+"_label":label,task+"_status":state,
                task+"_split":original_splits[0] if len(original_splits)==1 else "",
                task+"_json_disagreement":bool(label and any(v!=label for v in json_votes)),
            })
            audit.update({
                task+"_original_splits":"|".join(original_splits),
                task+"_tsv_votes":json.dumps(dict(votes),sort_keys=True),
                task+"_json_votes":json.dumps(dict(json_votes),sort_keys=True),
            })
        row["shared_split"] = shared_split([r["split"] for r in js])
        canonical.append(row)
        provenance.append(audit)
    manifest = []
    for task in spec["labels"]:
        for view in spec["views"]:
            entries = apply_text_policy(canonical,task,view)
            for row,entry in zip(canonical,entries):
                row[f"{task}_{view}_eligible"] = entry["eligible"]
                row[f"{task}_{view}_exclusion_reasons"] = entry["exclusion_reasons"]
            manifest.extend(entries)
    quality = {
        "canonical_tweets":len(canonical),"unique_json_tweets":len(json_rows),
        "tsv_only_tweets":len(set(annotations)-set(json_rows)),
        "json_annotation_rows":sum(map(len,json_rows.values())),
        "tsv_annotation_rows":sum(map(len,annotations.values())),
        "cross_task_split_differences":sum(r["informative_split"]!=r["humanitarian_split"]
                                           for r in canonical),
        "text_status_counts":dict(Counter(r["text_status"] for r in canonical)),
        "shared_base_split_counts":dict(Counter(r["shared_split"] for r in canonical)),
        "tasks":{},
        "limitations":[
            "TSV precedence is an explicit annotation policy, not proof of superiority to JSON labels.",
            "Eligibility is task-specific; an unresolved second task does not discard a valid first task.",
            "Original-task and shared views are separate experiments, not interchangeable benchmarks.",
            "Use shared views for cascaded evaluation and select all models using that view consistently.",
            "Near-duplicate and event-held-out evaluation remain pending.",
            "Damage severity and factual verification are unsupported text-only targets.",
            "Some minority classes may be too small for reliable performance claims.",
        ],
    }
    for task in spec["labels"]:
        task_report = {
            "text_label_counts":dict(Counter(r[task+"_label"] or "UNRESOLVED" for r in canonical)),
            "annotation_status_counts":dict(Counter(r[task+"_status"] for r in canonical)),
            "json_disagreement_tweets":sum(r[task+"_json_disagreement"] for r in canonical),
            "views":{},
        }
        for view in spec["views"]:
            entries = [r for r in manifest if r["task"]==task and r["view"]==view]
            eligible = [r for r in entries if r["eligible"]]
            task_report["views"][view] = {
                "eligible_rows":len(eligible),
                "split_counts":dict(Counter(r["split"] for r in eligible)),
                "split_label_counts":{s:dict(Counter(r["label"] for r in eligible if r["split"]==s))
                                      for s in SPLITS},
                "exclusion_reason_counts":dict(Counter(reason for r in entries
                    for reason in r["exclusion_reasons"].split("|") if reason)),
            }
        quality["tasks"][task] = task_report
    return {"canonical":canonical,"split_manifest":manifest,"provenance":provenance,
            "quality":quality,"label_map":spec["labels"]}
