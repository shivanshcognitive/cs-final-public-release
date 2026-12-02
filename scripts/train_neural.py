"""Train primary and frozen-protocol neural models without final-test evaluation."""
from __future__ import annotations
import argparse
import csv
from datetime import datetime,timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
os.environ["TEMP"]=str(ROOT/".tmp")
os.environ["TMP"]=str(ROOT/".tmp")
os.environ["HF_HOME"]=str(ROOT/"artifacts/neural/cache")
os.environ["HF_HUB_DISABLE_TELEMETRY"]="1"
os.environ["TOKENIZERS_PARALLELISM"]="false"
os.environ["CUBLAS_WORKSPACE_CONFIG"]=":4096:8"
tempfile.tempdir=str(ROOT/".tmp")
import numpy as np
import torch
from chainshield.ml.train import sha256
from chainshield.nlp.baseline import load_text_partitions
from chainshield.nlp.generalization import load_pool,construct_fold,manifest_bytes,aggregate_predictions,holdout_metrics
from chainshield.nlp.neural_train import (
    seed_everything,make_components,train_network,probabilities,save_final_model,load_final_model,
)
from chainshield.nlp.transformer import ensure_pretrained


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def plans(config,protocol):
    jobs=[]
    pools={}
    for task in config["tasks"]:
        dataset,name=task["dataset"],task["task"]
        directory=ROOT/"data/processed"/dataset
        label_map=json.loads((directory/"label_map.json").read_text(encoding="utf-8"))
        classes=sorted(label_map[name] if dataset=="crisismmd" else set(label_map[name].values()))
        parts=load_text_partitions(directory,dataset,name,task.get("view"))
        main_manifest=[]
        for split,role in (("train","training"),("dev","heldout_development")):
            part=parts[split]
            for identifier,label,group in zip(part["ids"],part["labels"],part["groups"]):
                main_manifest.append({"record_id":identifier,"label":label,"group_id":group,
                                      "original_partition":split,"role":role})
        jobs.append({"id":task["id"],"model":task["model"],"dataset":dataset,"task":name,
            "classes":classes,"positive_label":task.get("positive_label"),"kind":"main",
            "name":"main","train":parts["train"],"evaluation":parts["dev"],
            "manifest":main_manifest})
        pool=load_pool(directory,dataset,name,task.get("view"))
        pools[task["id"]]={"rows":pool,"classes":classes,"positive_label":task.get("positive_label"),
                          "dataset":dataset,"task":name,"model":task["model"]}
        if dataset=="india_nepal":
            section=protocol["source_transfer"]
            specifications=[(entry["training_domains"],entry["heldout_domain"],
                "train_"+"_".join(entry["training_domains"])+"__holdout_"+entry["heldout_domain"])
                for entry in section["directions"]]
        else:
            events=protocol["event_holdout"]["events"]
            if set(r["domain"] for r in pool)!=set(events):
                raise ValueError("Events differ from frozen baseline protocol")
            specifications=[([event for event in events if event!=held],held,"heldout_"+held) for held in events]
        for training,held,name_fold in specifications:
            fold=construct_fold(pool,training,held,classes)
            def part(rows):
                return {"ids":[r["record_id"] for r in rows],"texts":[r["text"] for r in rows],
                        "labels":[r["label"] for r in rows],"groups":[r["group_id"] for r in rows]}
            jobs.append({"id":task["id"],"model":task["model"],"dataset":dataset,"task":name,
                "classes":classes,"positive_label":task.get("positive_label"),"kind":"generalization",
                "name":name_fold,"train":part(fold["training"]),"evaluation":part(fold["heldout"]),
                "manifest":fold["manifest"],"heldout_domain":held,"training_domains":training,
                "purged_training_rows":fold["purged_training_rows"]})
    main=[job for job in jobs if job["kind"]=="main"]
    general=[job for job in jobs if job["kind"]=="generalization"]
    if len(main)!=config["expected_main_models"] or len(general)!=config["expected_generalization_models"]:
        raise ValueError("Declared neural job count differs")
    return main+general,pools


def read_complete(directory,binding,job):
    marker=json.loads((directory/"completion.json").read_text(encoding="utf-8"))
    if marker["job_binding_sha256"]!=canonical_hash(binding):
        raise ValueError("Completed neural job differs from frozen inputs")
    for filename,digest in marker["file_sha256"].items():
        if sha256(directory/filename)!=digest:
            raise ValueError("Neural artifact integrity mismatch: "+filename)
    meta=json.loads((directory/"metadata.json").read_text(encoding="utf-8"))
    metrics=json.loads((directory/"metrics.json").read_text(encoding="utf-8"))
    with (directory/"dev_predictions.csv").open(encoding="utf-8",newline="") as handle:
        rows=list(csv.DictReader(handle))
    expected=dict(zip(job["evaluation"]["ids"],job["evaluation"]["labels"]))
    if len(rows)!=len(expected) or {r["record_id"] for r in rows}!=set(expected):
        raise ValueError("Completed neural prediction coverage differs")
    if any(r["partition"]!="dev" or r["actual_label"]!=expected[r["record_id"]] for r in rows):
        raise ValueError("Completed predictions are not held-out development records")
    return {"artifact":directory.as_posix(),"metadata":meta,"metrics":metrics,
            "completion_sha256":sha256(directory/"completion.json")},{
        "ids":[r["record_id"] for r in rows],"labels":[r["actual_label"] for r in rows],
        "classes":meta["classes"],"probabilities":[[float(r["probability:"+label])
             for label in meta["classes"]] for r in rows]}


def report(results,aggregate,device):
    lines=["# Neural model experiments","",
        "Primary development comparisons and fixed-protocol source/event-held-out stress experiments.",
        "Final test partitions were not fitted, scored, tuned, or exported.",
        "Runtime device: "+str(device)+".","","## Primary models","",
        "| Task | Model | Train | Dev | Macro-F1 | Selected epoch |",
        "|---|---|---:|---:|---:|---:|"]
    for result in results:
        m,meta=result["metrics"],result["metadata"]
        if meta["kind"]=="main":
            lines.append(f"| {meta['dataset']} / {meta['task']} | {meta['model']} | "
                f"{m['training_records']} | {m['records']} | {m['macro_f1']:.4f} | {m['selected_epoch']} |")
    lines+=["","## Source/event-held-out neural results","",
        "| Task | Model | Held-out domain | Records | Macro-F1 |",
        "|---|---|---|---:|---:|"]
    for result in results:
        m,meta=result["metrics"],result["metadata"]
        if meta["kind"]=="generalization":
            lines.append(f"| {meta['task']} | {meta['model']} | {meta['heldout_domain']} | "
                         f"{m['records']} | {m['macro_f1']:.4f} |")
    lines+=["","## Pooled out-of-domain development predictions","",
        "| Task | Model | Folds | Records | Macro-F1 |",
        "|---|---|---:|---:|---:|"]
    for item in aggregate:
        m=item["metrics"]
        lines.append(f"| {item['task']} | {item['model']} | {m['fold_count']} | "
                     f"{m['records']} | {m['macro_f1']:.4f} |")
    lines+=["","## Controls and limitations","",
        "- BiLSTM vocabulary and class weights are fitted on the current training fold only.",
        "- DistilBERT uses a pinned official checkpoint with local-only loading and no remote code.",
        "- All DistilBERT parameters are fine-tuned; these are not random or frozen-feature substitutes.",
        "- Primary models select the best epoch on development macro-F1 among fixed configured epochs.",
        "- Domain-held-out models use the fixed last epoch and never select epochs using held-out scores.",
        "- Exact connected-group and normalized-text isolation follows the frozen baseline protocol.",
        "- Epoch/batch checkpoints preserve optimizer, scheduler, scaler and random-number state.",
        "- Final models use safetensors; local training checkpoints use restricted weights-only deserialization.",
        "- Every final model is reloaded and its evaluation probabilities compared with the original.",
        "- Text probabilities are uncalibrated; unknown domain eligibility defaults to manual review.",
        "- Templates, rare classes, source artifacts and differing cohort composition still constrain conclusions.",
        "- Neural methods need not beat TF-IDF. Actual results guide later model selection and application routing.",
        "- No final-test performance, verified incident truth, shipment exposure or operational benefit is established.",""]
    return "\n".join(lines)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task",default="all",choices=("all","screening","disaster_type","humanitarian"))
    parser.add_argument("--phase",default="all",choices=("all","main","generalization"))
    args=parser.parse_args()
    if Path(sys.prefix).resolve()!=(ROOT/".venv").resolve():
        raise ValueError("Use the approved local environment")
    config_path=ROOT/"configs/neural.json"
    config=json.loads(config_path.read_text(encoding="utf-8"))
    protocol_path=ROOT/config["generalization_protocol"]
    if sha256(protocol_path)!=config["generalization_protocol_sha256"]:
        raise ValueError("Frozen generalization protocol changed")
    protocol=json.loads(protocol_path.read_text(encoding="utf-8"))
    if set(config["partitions"])!={"train","dev"}:
        raise ValueError("Final-test inclusion forbidden")
    torch.set_num_threads(config["threads"])
    device=torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if device.type=="cuda":
        sample=torch.ones(4,device=device)
        if float((sample*sample).sum().cpu())!=4:
            raise ValueError("CUDA tensor check failed")
    pretrained=ROOT/config["pretrained"]["directory"]
    manifest=ensure_pretrained(pretrained)
    if manifest["revision"]!=config["pretrained"]["revision"]:
        raise ValueError("Pretrained revision differs")
    jobs,pools=plans(config,protocol)
    versions={name:importlib.metadata.version(name) for name in
              ("torch","transformers","numpy","pandas","scikit-learn","safetensors")}
    code={name:sha256(ROOT/name) for name in (
        "src/chainshield/nlp/bilstm.py","src/chainshield/nlp/transformer.py",
        "src/chainshield/nlp/neural_train.py","scripts/train_neural.py",
        "src/chainshield/nlp/generalization.py","src/chainshield/ml/train.py")}
    protected={}
    for filename in ("artifacts/baselines/baseline_summary.json","artifacts/generalization/summary.json"):
        protected[filename]=sha256(ROOT/filename)
    for dataset in ("india_nepal","crisismmd"):
        directory=ROOT/"data/processed"/dataset
        quality=json.loads((directory/"quality.json").read_text(encoding="utf-8"))
        protected[(directory/"quality.json").relative_to(ROOT).as_posix()]=sha256(directory/"quality.json")
        for filename,digest in quality["output_sha256"].items():
            protected[(directory/filename).relative_to(ROOT).as_posix()]=digest
    binding={"config_sha256":sha256(config_path),"protocol_sha256":sha256(protocol_path),
             "pretrained_manifest_sha256":sha256(pretrained/"manifest.json"),"code_sha256":code,
             "libraries":versions,"device_type":device.type,"protected_files_sha256":protected}
    base=ROOT/"artifacts/neural"
    snapshot=base/"run-binding.json"
    if snapshot.exists():
        if json.loads(snapshot.read_text(encoding="utf-8"))!=binding:
            raise ValueError("Neural run binding changed; preserve existing training artifacts")
    else:
        with snapshot.open("x",encoding="utf-8") as handle:
            json.dump(binding,handle,indent=2)
            handle.write("\n")
    selected=[job for job in jobs if (args.task=="all" or job["id"]==args.task) and
              (args.phase=="all" or job["kind"]==args.phase)]
    print(f"Neural device: {device}; selected {len(selected)} of {len(jobs)} declared jobs",flush=True)
    for number,job in enumerate(selected,1):
        directory=base/job["kind"]/job["id"]/job["name"]
        job_binding={"run_binding_sha256":canonical_hash(binding),
                     "split_manifest_sha256":hashlib.sha256(manifest_bytes(job["manifest"])).hexdigest(),
                     "id":job["id"],"model":job["model"],"kind":job["kind"],
                     "name":job["name"],"classes":job["classes"]}
        if (directory/"completion.json").exists():
            read_complete(directory,job_binding,job)
            print(f"[{number}/{len(selected)}] Reused verified {job['id']}/{job['name']}",flush=True)
            continue
        if any((directory/name).exists() for name in ("model.safetensors","metadata.json","metrics.json")):
            raise ValueError("Partial final artifact requires inspection: "+str(directory))
        directory.mkdir(parents=True,exist_ok=True)
        plan_path=directory/"job.json"
        if plan_path.exists():
            if json.loads(plan_path.read_text(encoding="utf-8"))!=job_binding:
                raise ValueError("Neural job inputs changed")
        else:
            with plan_path.open("x",encoding="utf-8") as handle:
                json.dump(job_binding,handle,indent=2)
        seed_everything(config["seed"])
        model,vocabulary,encode=make_components(job["model"],job["train"]["texts"],
            job["classes"],config,pretrained)
        train_encoded=encode(job["train"]["texts"])
        evaluation_encoded=encode(job["evaluation"]["texts"])
        spec=config[job["model"]]
        validation={"encoded":evaluation_encoded,"labels":job["evaluation"]["labels"]} if job["kind"]=="main" else None
        print(f"[{number}/{len(selected)}] Training {job['id']}/{job['name']}: "
              f"train={len(job['train']['ids'])}, evaluation={len(job['evaluation']['ids'])}",flush=True)
        trained=train_network(model,train_encoded,job["train"]["labels"],job["classes"],
            config,spec,directory,job_binding,device,validation=validation,
            positive_label=job["positive_label"])
        if not trained["completed"]:
            raise ValueError("Training did not complete")
        scores=probabilities(model,evaluation_encoded,device,spec["batch_size"])
        metrics=holdout_metrics(job["evaluation"]["labels"],scores,job["classes"],job["positive_label"])
        metrics.update({key:value for key,value in trained.items() if key not in ("history","completed")})
        metrics["evaluation_design"]="original mixed-source development partition" if job["kind"]=="main" else metrics["evaluation_design"]
        metrics["training_records"]=len(job["train"]["ids"])
        metrics["device_type"]=device.type
        timings=[]
        for index in range(min(20,len(job["evaluation"]["ids"]))):
            one={name:value[index:index+1] for name,value in evaluation_encoded.items()}
            started=perf_counter()
            probabilities(model,one,device,1)
            if device.type=="cuda":torch.cuda.synchronize()
            timings.append((perf_counter()-started)*1000)
        metrics["single_record_latency_ms"]={"samples":len(timings),
            "median":float(np.median(timings)),"p95":float(np.percentile(timings,95))}
        metadata={key:job[key] for key in ("id","model","dataset","task","classes","kind","name")}
        metadata.update({"model_version":config["experiment_id"]+"/"+job["id"]+"/"+job["kind"]+"/"+job["name"],
            "job_binding_sha256":canonical_hash(job_binding),"config":config,
            "pretrained_directory":str(pretrained),"pretrained_manifest_sha256":sha256(pretrained/"manifest.json"),
            "test_evaluated":False,"positive_label":job["positive_label"]})
        if "heldout_domain" in job:
            metadata.update({key:job[key] for key in ("heldout_domain","training_domains","purged_training_rows")})
        save_final_model(model,directory,metadata,vocabulary)
        reloaded,reloaded_meta,_=load_final_model(directory,device=device)
        roundtrip=probabilities(reloaded,evaluation_encoded,device,spec["batch_size"])
        if not np.allclose(scores,roundtrip,rtol=1e-5,atol=1e-6):
            raise ValueError("Neural model reload changed probabilities")
        metrics["saved_model_reload_verified"]=True
        with (directory/"dev_predictions.csv").open("x",encoding="utf-8",newline="") as handle:
            writer=csv.writer(handle)
            writer.writerow(["record_id","partition","actual_label","predicted_label"]+
                            ["probability:"+label for label in job["classes"]])
            for identifier,label,probs in zip(job["evaluation"]["ids"],job["evaluation"]["labels"],scores):
                writer.writerow([identifier,"dev",label,job["classes"][int(np.argmax(probs))]]+probs.tolist())
        for filename,value in (("metrics.json",metrics),("history.json",trained["history"])):
            with (directory/filename).open("x",encoding="utf-8") as handle:
                json.dump(value,handle,indent=2,allow_nan=False)
                handle.write("\n")
        with (directory/"split_manifest.csv").open("xb") as handle:
            handle.write(manifest_bytes(job["manifest"]))
        files=["job.json","model.safetensors","metadata.json","dev_predictions.csv","metrics.json",
               "history.json","split_manifest.csv"]+(["vocabulary.json"] if vocabulary is not None else [])
        with (directory/"completion.json").open("x",encoding="utf-8") as handle:
            json.dump({"job_binding_sha256":canonical_hash(job_binding),
                "file_sha256":{filename:sha256(directory/filename) for filename in files},
                "completed_at_utc":datetime.now(timezone.utc).isoformat()},handle,indent=2)
            handle.write("\n")
        print(f"  Completed {job['id']}/{job['name']}: macro-F1={metrics['macro_f1']:.4f}",flush=True)
        del model,reloaded,train_encoded,evaluation_encoded
        if device.type=="cuda":torch.cuda.empty_cache()
    results=[]
    grouped={key:[] for key in pools}
    for job in jobs:
        directory=base/job["kind"]/job["id"]/job["name"]
        if not (directory/"completion.json").exists():
            continue
        job_binding={"run_binding_sha256":canonical_hash(binding),
                     "split_manifest_sha256":hashlib.sha256(manifest_bytes(job["manifest"])).hexdigest(),
                     "id":job["id"],"model":job["model"],"kind":job["kind"],
                     "name":job["name"],"classes":job["classes"]}
        result,predictions=read_complete(directory,job_binding,job)
        results.append(result)
        if job["kind"]=="generalization":grouped[job["id"]].append(predictions)
    aggregate=[]
    for key,pool in pools.items():
        expected=sum(job["id"]==key and job["kind"]=="generalization" for job in jobs)
        if len(grouped[key])==expected:
            metrics=aggregate_predictions(grouped[key],[r["record_id"] for r in pool["rows"]],
                                          pool["classes"],pool["positive_label"])
            aggregate.append({"id":key,"dataset":pool["dataset"],"task":pool["task"],
                              "model":pool["model"],"metrics":metrics})
    for filename,digest in protected.items():
        if sha256(ROOT/filename)!=digest:
            raise ValueError("Existing evidence changed: "+filename)
    summary={"schema_version":1,"completed_jobs":len(results),"declared_jobs":len(jobs),
        "complete":len(results)==len(jobs),"test_evaluated":False,"results":results,"aggregate":aggregate,
        "run_binding_sha256":canonical_hash(binding)}
    from chainshield.nlp.neural_train import atomic_json
    atomic_json(base/"summary.json",summary)
    report_path=ROOT/"docs/neural-experiments.md"
    text=report(results,aggregate,device)
    if not summary["complete"]:
        text="**STATUS: PARTIAL NEURAL RUN - "+str(len(results))+" of "+str(len(jobs))+" jobs complete.**\n\n"+text
    with report_path.open("w",encoding="utf-8") as handle:handle.write(text)
    print(f"Neural evidence saved: {len(results)}/{len(jobs)} jobs complete; final test untouched.",flush=True)


if __name__=="__main__":
    main()
