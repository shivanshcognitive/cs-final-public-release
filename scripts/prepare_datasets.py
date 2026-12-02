"""Prepare approved datasets without modifying raw inputs or using the network."""
from __future__ import annotations
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.data import dataco, india_nepal, crisismmd

OUTPUTS = ("canonical.csv","split_manifest.csv","quality.json","label_map.json")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda:handle.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_bundle(dataset, bundle):
    """Enforce invariants before writing any prepared output."""
    identity = "order_id" if dataset=="dataco" else "tweet_id" if dataset=="crisismmd" else "record_id"
    canonical = bundle["canonical"]
    if not canonical or len({r[identity] for r in canonical})!=len(canonical):
        raise ValueError("Canonical records must be nonempty and uniquely identified")
    groups = {}
    for row in bundle["split_manifest"]:
        if not row["eligible"]:
            continue
        if row["split"] not in {"train","dev","test"} or not row["label"]:
            raise ValueError("Eligible records require a valid split and label")
        view = row.get("view","shared")
        # Original per-task benchmarks may intentionally differ between tasks.
        key = (view,row["task"] if view=="original_task" else "all_tasks",row["group_id"])
        previous = groups.setdefault(key,row["split"])
        if previous!=row["split"]:
            raise ValueError("Eligible group crosses split boundaries")
    if dataset=="dataco":
        dates = {s:[r["order_date"] for r in canonical if r["eligible"] and r["split"]==s]
                 for s in ("train","dev","test")}
        if any(not values for values in dates.values()):
            raise ValueError("All chronological partitions must be nonempty")
        if not max(dates["train"])<min(dates["dev"]) or not max(dates["dev"])<min(dates["test"]):
            raise ValueError("DataCo chronological separation failed")
        forbidden = set(bundle["quality"]["excluded_predictors"])
        if forbidden.intersection(bundle["quality"]["feature_columns"]):
            raise ValueError("Disallowed model feature")
    return {"canonical_identity_unique":True,"eligible_group_split_independence":True,
            "chronology_checked":dataset=="dataco"}


def write_csv(path, rows):
    if not rows:
        raise ValueError("Refusing an empty CSV without an explicit schema")
    fields = list(rows[0])
    if any(set(row)!=set(fields) for row in rows):
        raise ValueError("Inconsistent output schema")
    with path.open("x",encoding="utf-8",newline="") as handle:
        writer = csv.DictWriter(handle,fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k:int(v) if isinstance(v,bool) else v for k,v in row.items()})


def readiness_markdown(bundles):
    lines = [
        "# Dataset readiness audit", "",
        "Generated from the approved local source snapshots. No model training has run.",
        "Canonical files retain quarantined rows; train only records marked eligible in the appropriate split manifest.",
        "", "## Processing rules", "",
        "- DataCo: order-level allowlisted features and chronological calendar-date blocks.",
        "- India-Nepal: separate tasks with deterministic connected-group splits; raw IDs remain strings.",
        "- CrisisMMD: unanimous text-specific annotations; original-task and shared evaluation views.",
        "- Raw files and the India-Nepal archive are unchanged. No ZIP members were extracted.",
        "- Exact-duplicate independence is checked; semantic near-duplicate independence is not established.", "",
    ]
    for name,bundle in bundles.items():
        q=bundle["quality"]
        lines += ["## "+name,"","### Observed counts","","```json",
                  json.dumps(q,indent=2,ensure_ascii=False),"```",""]
    lines += ["## Interpretation and remaining gates","",
        "These outputs establish structural preparation, not predictive performance or deployment readiness.",
        "Scientific-notation IDs cannot be reliably reconstructed from rounded source strings.",
        "Inspect class support before model training; very rare categories require cautious interpretation.",
        "Review near-duplicate/template families and event-domain effects before final performance claims.",
        "DataCo feature availability is an order-creation assumption requiring continued review.",
        "No historic disaster-to-order linkage, factual incident verification, or mitigation benefit is established.",
        "Use separate task labels and shared-view partitions consistently for cascaded experiments.",
        "Model training must fit transformations only on training data; final test partitions stay sealed.",""]
    return "\n".join(lines)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset",required=True,choices=("all","dataco","india_nepal","crisismmd"))
    args=parser.parse_args()
    config_path=ROOT/"configs/preprocessing.json"
    config=json.loads(config_path.read_text(encoding="utf-8"))
    fractions=config["splits"]
    if set(fractions)!={"train","dev","test"} or any(not 0<v<1 for v in fractions.values()):
        raise ValueError("Invalid split fractions")
    if abs(sum(fractions.values())-1)>1e-10:
        raise ValueError("Split fractions must sum to one")
    names=["dataco","india_nepal","crisismmd"] if args.dataset=="all" else [args.dataset]
    report_path=ROOT/"docs/dataset-readiness.md"
    outputs=[report_path]
    for name in names:
        directory=ROOT/"data/processed"/name
        outputs += [directory/file for file in OUTPUTS]
        if name=="crisismmd":
            outputs.append(directory/"provenance.csv")
    for path in outputs:
        path.resolve().relative_to(ROOT.resolve())
        if path.exists():
            raise FileExistsError("Refusing to overwrite prepared output: "+str(path))
    manifests={}
    for name in names:
        path=ROOT/"data/manifests"/(name+".json")
        manifest=json.loads(path.read_text(encoding="utf-8"))
        for entry in manifest["files"]:
            source=(ROOT/entry["file"]).resolve(strict=True)
            source.relative_to((ROOT/"data/raw"/name).resolve())
            if source.stat().st_size!=entry["bytes"] or sha256(source)!=entry["sha256"]:
                raise ValueError("Raw source integrity check failed")
        manifests[name]={"source_revision":manifest["source_revision"],
                         "manifest_sha256":sha256(path),
                         "published_license":manifest["published_license"]}
        print("Raw integrity verified: "+name,flush=True)
    modules={"dataco":dataco,"india_nepal":india_nepal,"crisismmd":crisismmd}
    bundles={}
    for name in names:
        print("Preparing "+name,flush=True)
        bundle=modules[name].prepare(ROOT/"data/raw"/name,config)
        checks=validate_bundle(name,bundle)
        bundle["quality"].update({
            "pipeline_version":config["pipeline_version"],
            "preprocessing_config_sha256":sha256(config_path),
            "source":manifests[name],"invariants":checks,
            "prepared_at_utc":datetime.now(timezone.utc).isoformat(),
        })
        bundles[name]=bundle
        print(name+": "+str(len(bundle["canonical"]))+" canonical records; invariants passed",flush=True)
    # Complete computation and invariants before beginning output writes.
    for name,bundle in bundles.items():
        directory=ROOT/"data/processed"/name
        directory.mkdir(parents=True,exist_ok=True)
        write_csv(directory/"canonical.csv",bundle["canonical"])
        write_csv(directory/"split_manifest.csv",bundle["split_manifest"])
        if "provenance" in bundle:
            write_csv(directory/"provenance.csv",bundle["provenance"])
        output_hashes={file:sha256(directory/file) for file in
                      ("canonical.csv","split_manifest.csv")+
                      (("provenance.csv",) if "provenance" in bundle else ())}
        with (directory/"label_map.json").open("x",encoding="utf-8") as handle:
            json.dump(bundle["label_map"],handle,indent=2,ensure_ascii=False)
            handle.write("\n")
        output_hashes["label_map.json"]=sha256(directory/"label_map.json")
        bundle["quality"]["output_sha256"]=output_hashes
        with (directory/"quality.json").open("x",encoding="utf-8") as handle:
            json.dump(bundle["quality"],handle,indent=2,ensure_ascii=False)
            handle.write("\n")
        print("Saved approved outputs: "+name,flush=True)
    report_path.parent.mkdir(parents=True,exist_ok=True)
    with report_path.open("x",encoding="utf-8") as handle:
        handle.write(readiness_markdown(bundles))
    print("Preparation complete; raw inputs unchanged.",flush=True)


if __name__=="__main__":
    main()
