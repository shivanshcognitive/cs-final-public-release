"""Task-aware India-Nepal preparation directly from the unmodified ZIP."""
from __future__ import annotations
from collections import Counter, defaultdict
import csv
import hashlib
import html
import io
from pathlib import Path
import re
import unicodedata
import zipfile


def clean_text(value):
    return " ".join(unicodedata.normalize("NFC", html.unescape(str(value or ""))).split())


def text_key(value):
    text = clean_text(value).casefold()
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text else ""


def reliable_id(value):
    return bool(re.fullmatch(r"[0-9]{15,22}", str(value).strip()))


def connected_groups(rows):
    """Connect exact text and reliable same-namespace IDs, including transitive links."""
    parent = list(range(len(rows)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[max(a,b)] = min(a,b)
    seen = {}
    for i, row in enumerate(rows):
        tokens = []
        if row["text_key"]:
            tokens.append("text:" + row["text_key"])
        if reliable_id(row["raw_tweet_id"]):
            tokens.append("id:" + row["collection"] + ":" + row["raw_tweet_id"])
        for token in tokens:
            if token in seen:
                union(i, seen[token])
            else:
                seen[token] = i
    members = defaultdict(list)
    for i, row in enumerate(rows):
        members[find(i)].append(row)
    for group in members.values():
        group_id = hashlib.sha256(min(r["record_id"] for r in group).encode()).hexdigest()
        for row in group:
            row["group_id"] = group_id


def seeded_group_split(group_id, seed, fractions):
    value = int(hashlib.sha256(f"{seed}:{group_id}".encode()).hexdigest(), 16) / (1 << 256)
    return "train" if value < fractions["train"] else (
        "dev" if value < fractions["train"] + fractions["dev"] else "test")


def apply_group_policy(rows, seed, fractions):
    connected_groups(rows)
    tasks = defaultdict(list)
    for row in rows:
        row["split"] = seeded_group_split(row["group_id"], seed, fractions)
        tasks[(row["task"], row["group_id"])].append(row)
    for group in tasks.values():
        labels = {r["label"] for r in group if r["label"]}
        conflict = len(labels) > 1
        eligible = sorted((r for r in group if not r["_reasons"]), key=lambda r: r["record_id"])
        representative = eligible[0]["record_id"] if eligible else None
        for row in group:
            if conflict:
                row["_reasons"].append("conflicting_labels_within_task_group")
            elif not row["_reasons"] and row["record_id"] != representative:
                row["_reasons"].append("redundant_task_group_member")
            row["eligible"] = not row["_reasons"]
            row["exclusion_reasons"] = "|".join(sorted(set(row.pop("_reasons"))))


def prepare(raw_root: Path, config):
    spec = config["india_nepal"]
    rows, source_summary = [], []
    with zipfile.ZipFile(raw_root / "dataset.zip") as archive:
        for source in spec["files"]:
            name = source["path"]
            payload = archive.read(name).decode(spec["encoding"])
            reader = csv.DictReader(io.StringIO(payload))
            required = {"Tweet_id", "Tweet_text", "Target"}
            if source.get("label_field"):
                required.add(source["label_field"])
            if not required.issubset(reader.fieldnames or []):
                raise ValueError(f"Missing source fields: {name}")
            source_ids, source_texts, target_counts = Counter(), Counter(), Counter()
            source_count = 0
            for line, raw in enumerate(reader, 2):
                if None in raw:
                    raise ValueError(f"Malformed CSV row in {name}, line {line}")
                source_count += 1
                tid = str(raw.get("Tweet_id") or "").strip()
                text = clean_text(raw.get("Tweet_text"))
                key = text_key(text)
                reasons = []
                label_field = source.get("label_field", "Target")
                original_label = str(raw.get(label_field) or "").strip()
                mapping = spec["help_labels"] if label_field == "Help" else source["labels"]
                label = mapping.get(original_label, "")
                if not label:
                    reasons.append("non_disaster_outside_type_task" if
                        source["task"] == "disaster_type" and
                        original_label in spec["out_of_scope_disaster_type_values"]
                        else "invalid_or_missing_label")
                if not text:
                    reasons.append("empty_text")
                source_ids[tid] += 1
                source_texts[key] += 1
                target_counts[original_label] += 1
                rows.append({
                    "record_id": f"{Path(name).name}:{line:08d}",
                    "source_file": name, "source_row": line,
                    "collection": source["collection"], "raw_tweet_id": tid,
                    "id_reliable": reliable_id(tid), "task": source["task"],
                    "raw_label": original_label, "label": label,
                    "text": text, "text_key": key, "_reasons": reasons,
                })
            source_summary.append({
                "file": name, "task": source["task"], "rows": source_count,
                "unique_raw_ids": len(source_ids),
                "reliable_id_rows": sum(n for tid,n in source_ids.items() if reliable_id(tid)),
                "scientific_notation_id_rows": sum(n for tid,n in source_ids.items()
                    if re.fullmatch(r"[0-9.]+[Ee][+-]?[0-9]+",tid)),
                "unique_normalized_texts": len(source_texts),
                "raw_label_counts": dict(target_counts),
            })
    apply_group_policy(rows, config["seed"], config["splits"])
    manifest = [{key: r[key] for key in
        ("record_id","task","group_id","text_key","split","label","eligible","exclusion_reasons")}
        for r in rows]
    labels = {
        "disaster_relevance": {"0":"non_disaster","1":"disaster"},
        "disaster_type": {"1":"flood","2":"earthquake"},
        "humanitarian_information": spec["help_labels"],
    }
    quality = {
        "source_rows": len(rows), "canonical_rows": len(rows),
        "sources": source_summary, "connected_groups": len({r["group_id"] for r in rows}),
        "split_policy": spec["split_policy"],
        "exclusion_reason_counts": dict(Counter(reason for r in rows
            for reason in r["exclusion_reasons"].split("|") if reason)),
        "tasks": {},
        "limitations": [
            "Scientific-notation and decimal-form IDs are not reconstructed or used as identity keys.",
            "Original-source IDs and India IDs use separate identity namespaces.",
            "Exact text grouping spans tasks and collections; unreliable IDs rely on text.",
            "Seeded group hashing is deterministic, not stratified; per-class support must be checked.",
            "Near-duplicate, template-family and event-held-out evaluation remain pending.",
            "Do not claim all India records are independently verified historical posts.",
            "Humanitarian labels here differ from CrisisMMD; tasks remain separate.",
        ],
    }
    for task in labels:
        selected = [r for r in rows if r["task"] == task]
        valid = [r for r in selected if r["eligible"]]
        quality["tasks"][task] = {
            "source_rows":len(selected), "eligible_rows":len(valid),
            "excluded_rows":len(selected)-len(valid),
            "eligible_labels":dict(Counter(r["label"] for r in valid)),
            "split_counts":dict(Counter(r["split"] for r in valid)),
            "split_label_counts":{s:dict(Counter(r["label"] for r in valid if r["split"]==s))
                                  for s in ("train","dev","test")},
        }
    return {"canonical":rows,"split_manifest":manifest,"quality":quality,"label_map":labels}
