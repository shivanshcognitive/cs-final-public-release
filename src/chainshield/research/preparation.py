"""Prospective preparation variants with fixed final-test membership; no model fitting."""
from __future__ import annotations
from pathlib import Path
from collections import defaultdict,Counter
from copy import deepcopy
from datetime import datetime,timezone
import csv,hashlib,io,json,re,html,unicodedata
from chainshield.data import dataco,india_nepal,crisismmd

def sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):h.update(block)
    return h.hexdigest()
def yes(value):return str(value).casefold() in {"1","true"}
def clean(text):return " ".join(unicodedata.normalize("NFC",html.unescape(str(text or ""))).split())
def normalize_urls_mentions(text):
    text=re.sub(r"https?://\S+"," urltoken ",clean(text),flags=re.IGNORECASE)
    return " ".join(re.sub(r"(?<!\w)@\w+"," usertoken ",text).split())
def key(text):return hashlib.sha256(clean(text).casefold().encode()).hexdigest()
def csv_rows(path):
    with Path(path).open(encoding="utf-8",newline="") as stream:return list(csv.DictReader(stream))
def canonical_scalar(value):
    if value is None:return ""
    return str(int(value)) if isinstance(value,bool) else str(value)
def records_digest(records,identity):
    columns=sorted(records[0])
    values=[[canonical_scalar(row[column]) for column in columns] for row in sorted(records,key=lambda r:canonical_scalar(r[identity]))]
    return hashlib.sha256(json.dumps({"columns":columns,"rows":values},separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
def manifest_key(row):return (row.get("view",""),row["task"],row["record_id"])
def frozen_test_digest(manifest):
    entries=sorted((manifest_key(r),r["label"]) for r in manifest if r["split"]=="test" and yes(r["eligible"]))
    return hashlib.sha256(json.dumps(entries,separators=(",",":")).encode()).hexdigest()
def exclude(row,reason):
    row["eligible"]=False
    row["exclusion_reasons"]="|".join(sorted(set(filter(None,row.get("exclusion_reasons","").split("|")))|{reason}))
def comparison_cohort(canonical,manifest):
    """Use normalized text only for structural isolation; inspect labels in training only."""
    by_id={r["tweet_id"]:r for r in canonical}
    result=deepcopy(manifest)
    groups=defaultdict(list)
    for row in result:
        normalized_key=key(normalize_urls_mentions(by_id[row["record_id"]]["text_normalized"]))
        row["comparison_text_key"]=normalized_key
        row["group_id"]=normalized_key
        view=row.get("view","")
        task_scope=row["task"] if view=="original_task" else "shared_tasks"
        groups[(view,task_scope,normalized_key)].append(row)
    priority={"train":0,"dev":1,"test":2}
    for members in groups.values():
        eligible=[r for r in members if yes(r["eligible"])]
        if not eligible:continue
        latest=max(priority[r["split"]] for r in eligible)
        for row in eligible:
            if priority[row["split"]]<latest:
                exclude(row,"research_normalization_cross_partition")
    train_groups=defaultdict(list)
    for row in result:
        if row["split"]=="train" and yes(row["eligible"]):
            train_groups[(row.get("view",""),row["task"],row["group_id"])].append(row)
    for group in train_groups.values():
        if len({r["label"] for r in group})>1:
            for row in group:exclude(row,"research_normalization_training_label_conflict")
        else:
            representative=min(r["record_id"] for r in group)
            for row in group:
                if row["record_id"]!=representative:exclude(row,"research_normalization_training_duplicate")
    if frozen_test_digest(result)!=frozen_test_digest(manifest):
        raise ValueError("Final-test identities or labels changed")
    return result

def validate_partition_groups(manifest):
    groups=defaultdict(set)
    for row in manifest:
        if yes(row["eligible"]):
            if row["split"] not in {"train","dev","test"} or not row["label"]:
                raise ValueError("Invalid eligible record")
            view=row.get("view","shared")
            task=row["task"] if view=="original_task" else "shared_tasks"
            groups[(view,task,row["group_id"])].add(row["split"])
    if any(len(values)>1 for values in groups.values()):raise ValueError("Eligible group crosses partitions")
    return True
def apply_variant(base,cohort,normalized):
    bundle=deepcopy(base)
    bundle["split_manifest"]=deepcopy(cohort)
    by_id={r["tweet_id"]:r for r in bundle["canonical"]}
    for row in bundle["canonical"]:
        original_key=row["text_key"]
        row["research_original_text_key"]=original_key
        row["research_normalization_policy"]="url_mentions" if normalized else "minimal_control"
        if normalized:
            row["text_normalized"]=normalize_urls_mentions(row["text_normalized"])
            row["text_key"]=key(row["text_normalized"])
    for row in bundle["split_manifest"]:
        canonical=by_id[row["record_id"]]
        row["text_key"]=canonical["text_key"]
        prefix=row["task"]+"_"+row["view"]
        canonical[prefix+"_eligible"]=yes(row["eligible"])
        canonical[prefix+"_exclusion_reasons"]=row["exclusion_reasons"]
    validate_partition_groups(bundle["split_manifest"])
    return bundle

def write_csv(path,items):
    if not items:raise ValueError("Empty output")
    columns=list(items[0])
    if any(set(row)!=set(columns) for row in items):raise ValueError("Inconsistent output fields")
    with path.open("x",encoding="utf-8",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=columns);writer.writeheader()
        for row in items:writer.writerow({k:canonical_scalar(v) for k,v in row.items()})
def prepare_research(root,output_root,expected_reference=None,datasets=None):
    root=Path(root).resolve();output_root=Path(output_root).resolve()
    output_root.relative_to((root/"data/processed/research-v2").resolve())
    if output_root.exists():raise FileExistsError("Preserve prior prepared evidence: "+str(output_root))
    config_path=root/"configs/preprocessing.json"
    config=json.loads(config_path.read_text())
    modules={"dataco":dataco,"india_nepal":india_nepal,"crisismmd":crisismmd}
    selected=tuple(datasets) if datasets is not None else tuple(modules)
    if not selected or len(set(selected))!=len(selected) or set(selected)-set(modules):raise ValueError("Invalid dataset selection")
    modules={name:modules[name] for name in selected}
    base={};references={};source={}
    identities={"dataco":"order_id","india_nepal":"record_id","crisismmd":"tweet_id"}
    for dataset,module in modules.items():
        acquisition_path=root/"data/manifests"/(dataset+".json")
        acquisition=json.loads(acquisition_path.read_text())
        if acquisition["status"]!="downloaded_and_integrity_verified":raise ValueError("Unverified raw inputs")
        for item in acquisition["files"]:
            path=(root/item["file"]).resolve();path.relative_to((root/"data/raw"/dataset).resolve())
            if path.stat().st_size!=item["bytes"] or sha(path)!=item["sha256"]:
                raise ValueError("Raw integrity mismatch")
        source[dataset]={"source_revision":acquisition["source_revision"],"manifest_sha256":sha(acquisition_path)}
        print("Fresh preparation from verified raw:",dataset,flush=True)
        bundle=module.prepare(root/"data/raw"/dataset,config)
        reference_directory=root/"data/processed"/dataset
        old_quality=json.loads((reference_directory/"quality.json").read_text())
        for filename,expected in old_quality["output_sha256"].items():
            if sha(reference_directory/filename)!=expected:raise ValueError("Reference bundle changed")
        reference=csv_rows(reference_directory/"canonical.csv")
        if records_digest(bundle["canonical"],identities[dataset])!=records_digest(reference,identities[dataset]):
            raise ValueError("Fresh base preparation differs from inherited canonical: "+dataset)
        old_manifest=csv_rows(reference_directory/"split_manifest.csv")
        if frozen_test_digest(bundle["split_manifest"])!=frozen_test_digest(old_manifest):
            raise ValueError("Fresh base preparation changed locked final-test membership")
        validate_partition_groups(bundle["split_manifest"])
        base[dataset]=bundle;references[dataset]={"canonical_semantic_sha256":records_digest(reference,identities[dataset]),
            "final_test_identity_label_sha256":frozen_test_digest(old_manifest),
            "split_manifest_sha256":sha(reference_directory/"split_manifest.csv")}
    if expected_reference is not None:
        for dataset,expected in expected_reference.items():
            if dataset not in references:continue
            for key,value in expected.items():
                if references[dataset].get(key)!=value:raise ValueError("Independent reproduction contract differs: "+dataset+"/"+key)
    cohort=comparison_cohort(base["crisismmd"]["canonical"],base["crisismmd"]["split_manifest"]) if "crisismmd" in base else None
    variants={}
    for name,normalized in (("control",False),("url_mentions",True)):
        variants[name]={dataset:deepcopy(bundle) for dataset,bundle in base.items() if dataset!="crisismmd"}
        if "crisismmd" in base:variants[name]["crisismmd"]=apply_variant(base["crisismmd"],cohort,normalized)
    # Both representations must use exactly the same eligible records and labels.
    def cohort_identity(bundle):
        return sorted((manifest_key(r),r["split"],r["label"],yes(r["eligible"])) for r in bundle["split_manifest"])
    if "crisismmd" in base and cohort_identity(variants["control"]["crisismmd"])!=cohort_identity(variants["url_mentions"]["crisismmd"]):
        raise ValueError("Representation candidates have different cohorts")
    # Validate every cohort before creating output directories.
    for variant,bundles in variants.items():
        for dataset,bundle in bundles.items():
            validate_partition_groups(bundle["split_manifest"])
            if frozen_test_digest(bundle["split_manifest"])!=references[dataset]["final_test_identity_label_sha256"]:
                raise ValueError("Preflight changed final-test identities")
            old_classes=defaultdict(set);new_classes=defaultdict(set)
            for row in base[dataset]["split_manifest"]:
                if row["split"]=="train" and yes(row["eligible"]):
                    old_classes[(row["task"],row.get("view",""))].add(row["label"])
            for row in bundle["split_manifest"]:
                if row["split"]=="train" and yes(row["eligible"]):
                    new_classes[(row["task"],row.get("view",""))].add(row["label"])
            if dict(old_classes)!=dict(new_classes):
                raise ValueError("Preparation would remove a training class")
    policy={"schema_version":1,"pipeline_version":"research-v2-preparation-2","control":"minimal inherited normalization",
            "candidate":"replace URL/mention spans with urltoken/usertoken; preserve negation, hashtag words and Unicode",
            "isolation":"latest existing partition retained; earlier overlapping rows excluded; never move held-out records into training",
            "training_duplicates":"one deterministic representative for identical training label; quarantine conflicting training labels",
            "evaluation_duplicates":"original held-out identities retained; report dependence/group support during evaluation",
            "base_preprocessing_config_sha256":sha(config_path),"reference":references,"sources":source,
            "model_training":False,"test_scoring":False}
    output_root.mkdir(parents=True)
    all_files={};summaries={}
    for variant,bundles in variants.items():
        summaries[variant]={}
        for dataset,bundle in bundles.items():
            directory=output_root/variant/dataset;directory.mkdir(parents=True)
            write_csv(directory/"canonical.csv",bundle["canonical"])
            write_csv(directory/"split_manifest.csv",bundle["split_manifest"])
            if "provenance" in bundle:write_csv(directory/"provenance.csv",bundle["provenance"])
            with (directory/"label_map.json").open("x",encoding="utf-8") as stream:
                json.dump(bundle["label_map"],stream,indent=2,ensure_ascii=False);stream.write("\n")
            if frozen_test_digest(bundle["split_manifest"])!=references[dataset]["final_test_identity_label_sha256"]:
                raise ValueError("Variant changed locked final-test identities")
            validate_partition_groups(bundle["split_manifest"])
            counts=defaultdict(Counter);train_labels=defaultdict(Counter);reasons=Counter()
            for row in bundle["split_manifest"]:
                task=row["task"]+"/"+row.get("view","default")
                if yes(row["eligible"]):
                    counts[task][row["split"]]+=1
                    if row["split"]=="train":train_labels[task][row["label"]]+=1
                else:reasons.update(filter(None,row.get("exclusion_reasons","").split("|")))
            # Every declared task must retain all labels previously present in its training cohort.
            original_classes=defaultdict(set)
            for row in base[dataset]["split_manifest"]:
                if row["split"]=="train" and yes(row["eligible"]):
                    original_classes[row["task"]+"/"+row.get("view","default")].add(row["label"])
            for task,labels in original_classes.items():
                if set(train_labels[task])!=labels:raise ValueError("Preparation lost a training class: "+task)
            quality={"schema_version":2,"pipeline_version":policy["pipeline_version"],"variant":variant,
                "canonical_records":len(bundle["canonical"]),"eligible_split_counts_by_task_view":{k:dict(v) for k,v in counts.items()},
                "eligible_training_label_counts":{k:dict(v) for k,v in train_labels.items()},
                "exclusion_reason_counts":dict(reasons),"source":source[dataset],
                "base_preprocessing_config_sha256":sha(config_path),"reference":references[dataset],
                "invariants":{"raw_integrity_verified":True,"fresh_base_matches_reference":True,
                    "final_test_identity_and_labels_preserved":True,"eligible_group_split_independence":True,
                    "training_classes_preserved":True,"candidate_cohorts_matched":True},
                "limitations":["Preparation does not establish model accuracy or operational benefit",
                    "Held-out labels are retained for integrity; no final-test metrics calculated",
                    "Normalized duplicate held-out identities remain to preserve the locked test cohort"],
                "prepared_at_utc":datetime.now(timezone.utc).isoformat()}
            for field in ("feature_columns","identifier_columns","excluded_predictors","prediction_cutoff"):
                if field in bundle["quality"]:quality[field]=bundle["quality"][field]
            quality["output_sha256"]={path.name:sha(path) for path in directory.iterdir() if path.is_file()}
            with (directory/"quality.json").open("x",encoding="utf-8") as stream:
                json.dump(quality,stream,indent=2);stream.write("\n")
            all_files.update({path.relative_to(output_root).as_posix():sha(path) for path in directory.iterdir() if path.is_file()})
            summaries[variant][dataset]={"eligible_counts":quality["eligible_split_counts_by_task_view"],
                "training_labels":quality["eligible_training_label_counts"],"exclusions":dict(reasons)}
    record={**policy,"created_at_utc":datetime.now(timezone.utc).isoformat(),"cohort_summaries":summaries,
            "file_sha256":all_files,
            "preparation_code_sha256":sha(root/"src/chainshield/research/preparation.py")}
    (output_root/"preparation-manifest.json").write_text(json.dumps(record,indent=2)+"\n",encoding="utf-8")
    (output_root/"completion.json").write_text(json.dumps({"manifest_sha256":sha(output_root/"preparation-manifest.json"),
          "model_training":False,"test_scoring":False},indent=2)+"\n",encoding="utf-8")
    return record
