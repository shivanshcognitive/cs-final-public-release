"""Bounded training-side research. Importing this module never fits a model."""
from pathlib import Path
import copy,csv,hashlib,json,math,time,warnings,os

def normalize_texts(values):
    from chainshield.research.preparation import normalize_urls_mentions
    return [normalize_urls_mentions(text) for text in values]

def inner_indices(records,kind):
    if kind=="dataco":
        dates=sorted({r["order_date"][:10] for r in records})
        if len(dates)<2:raise ValueError("Need multiple whole dates")
        held=set(dates[-max(1,math.ceil(.2*len(dates))):])
        mask=[r["order_date"][:10] in held for r in records]
    else:
        mask=[int.from_bytes(hashlib.sha256(("42:"+r["group_id"]).encode()).digest()[:8],"big")%100<20 for r in records]
    fit=[i for i,x in enumerate(mask) if not x];valid=[i for i,x in enumerate(mask) if x]
    labels={r["label"] for r in records}
    if not fit or not valid or {records[i]["label"] for i in fit}!=labels or {records[i]["label"] for i in valid}!=labels:
        raise ValueError("Inner validation label coverage failed; amend protocol before fitting")
    return fit,valid

def candidates(protocol,dataset):
    if dataset=="dataco":
        for group in protocol["dataco_search"]["feature_groups"]:
            for c in protocol["dataco_search"]["logistic_C"]:
                yield {"id":f"{group}_lr_{c}","group":group,"kind":"logistic_regression","C":c}
            for tree in protocol["dataco_search"]["xgboost_candidates"]:
                yield {"id":f"{group}_xgb_{tree['n_estimators']}_{tree['max_depth']}","group":group,"kind":"xgboost",**tree}
    else:
        variants=protocol["text_search"]["india_nepal_variants"] if dataset=="india_nepal" else protocol["text_search"]["crisismmd_variants"]
        for variant in variants:
            for rep in protocol["text_search"]["representations"]:
                for c in protocol["text_search"]["logistic_C"]:
                    yield {"id":f"{variant}_{rep['id']}_{c}","variant":variant,"kind":"text","C":c,**rep,"id":f"{variant}_{rep['id']}_{c}","representation":rep["id"],"vectorizer":rep["kind"]}

def winner(results,tolerance=.002):
    good=[r for r in results if r["status"]=="success"]
    if not good:raise ValueError("No converged candidates")
    top=max(r["macro_f1"] for r in good)
    tied=[r for r in good if r["macro_f1"]>=top-tolerance]
    return min(tied,key=lambda r:(r["candidate"].get("variant","control")!="control",r["dimension"],r["candidate"]["kind"]=="xgboost",r["candidate"].get("C",0),r["candidate"]["id"]))

def write_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():raise FileExistsError(path)
    pending=path.with_name(path.name+".pending")
    with pending.open("x",encoding="utf-8") as f:json.dump(value,f,indent=2,allow_nan=False);f.write("\n")
    os.replace(pending,path)

def run_search(root,dataset):
    import numpy as np
    from sklearn.feature_extraction.text import CountVectorizer,TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import FunctionTransformer
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.metrics import f1_score,balanced_accuracy_score,log_loss
    from threadpoolctl import threadpool_limits
    from chainshield.ml.features import feature_frame
    from chainshield.ml.train import load_order_partitions,build_risk_models,sha256,train_validate,save_artifact
    from chainshield.nlp.baseline import load_text_partitions
    root=Path(root).resolve()
    protocol_path=root/"configs/research-v2/experiment-protocol.json"
    protocol=json.loads(protocol_path.read_text());config=json.loads((root/"configs/training.json").read_text())
    groups=json.loads((root/"configs/research-v2/feature-groups.json").read_text())["groups"]
    prepared=root/protocol["prepared_root"]
    output=root/"artifacts/research-v2/search"/dataset
    output.mkdir(parents=True,exist_ok=True)
    tasks=[{"dataset":"dataco","task":"shipment_late_risk","positive_label":1}] if dataset=="dataco" else [t for t in config["nlp"]["tasks"] if t["dataset"]==dataset]
    selections=[]
    for task in tasks:
        name=task["task"];folder=output/name;folder.mkdir(exist_ok=True)
        variants=["control"] if dataset!="crisismmd" else ["control","url_mentions"]
        partitions={}
        for variant in variants:
            directory=prepared/variant/dataset
            partitions[variant]=load_order_partitions(directory) if dataset=="dataco" else load_text_partitions(directory,dataset,name,task.get("view"))
        base=partitions["control"]["train"]
        records=base if dataset=="dataco" else [{"group_id":g,"label":y} for g,y in zip(base["groups"],base["labels"])]
        fit,valid=inner_indices(records,dataset)
        if dataset=="crisismmd":
            for split in ("train","dev"):
                a=partitions["control"][split];b=partitions["url_mentions"][split]
                if a["ids"]!=b["ids"] or a["labels"]!=b["labels"] or a["groups"]!=b["groups"]:raise ValueError("Comparison cohorts differ")
        binding={"protocol":sha256(protocol_path),"source":sha256(Path(__file__)),"task":task,
                 "quality":{v:sha256(prepared/v/dataset/"quality.json") for v in variants},
                 "fit_indices_sha256":hashlib.sha256(json.dumps(fit).encode()).hexdigest(),
                 "validation_indices_sha256":hashlib.sha256(json.dumps(valid).encode()).hexdigest()}
        bindpath=folder/"binding.json"
        if bindpath.exists():
            if json.loads(bindpath.read_text())!=binding:raise ValueError("Search binding changed")
        else:write_json(bindpath,binding)
        def make(spec):
            conf=copy.deepcopy(config)
            if dataset=="dataco":
                features=groups[spec["group"]]
                for field in ("numeric_features","categorical_features"):conf["ml"][field]=[x for x in conf["ml"][field] if x in features]
                if spec["kind"]=="logistic_regression":conf["ml"]["logistic"]["C"]=spec["C"]
                else:conf["ml"]["xgboost"].update({k:spec[k] for k in ("n_estimators","max_depth")})
                model=build_risk_models(conf)[spec["kind"]]
                return model,conf
            ts=protocol["text_search"];opts={"max_features":ts["max_features"],"min_df":ts["min_df"],"ngram_range":tuple(spec["ngram_range"]),"strip_accents":ts["strip_accents"]}
            vec=TfidfVectorizer(sublinear_tf=ts["tfidf_sublinear_tf"],**opts) if spec["vectorizer"]=="tfidf" else CountVectorizer(**opts)
            steps=([("normalize",FunctionTransformer(normalize_texts,validate=False))] if spec.get("variant")=="url_mentions" else [])
            return Pipeline(steps+[("tfidf",vec),("classifier",LogisticRegression(C=spec["C"],class_weight=ts["class_weight"],max_iter=ts["max_iter"],random_state=42))]),conf
        def inputs(spec,split):
            part=partitions[spec.get("variant","control")][split]
            if dataset=="dataco":
                _,conf=make(spec)
                return feature_frame(part,conf["ml"]),np.array([int(r["label"]) for r in part]),[r["order_id"] for r in part]
            return part["texts"],np.array(part["labels"]),part["ids"]
        def subset(x,index):
            return x.iloc[index] if hasattr(x,"iloc") else [x[i] for i in index]
        results=[]
        for number,spec in enumerate(candidates(protocol,dataset),1):
            target=folder/(spec["id"]+".json")
            if target.exists():results.append(json.loads(target.read_text()));continue
            print(f"SEARCH {dataset}/{name} candidate {number}: {spec['id']}",flush=True)
            model,_=make(spec);x,y,_=inputs(spec,"train");start=time.perf_counter()
            try:
                with threadpool_limits(limits=2),warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always",ConvergenceWarning)
                    model.fit(subset(x,fit),y[fit])
                if any(issubclass(w.category,ConvergenceWarning) for w in caught):raise ValueError("Nonconverged candidate")
                probs=model.predict_proba(subset(x,valid));pred=model.classes_[probs.argmax(axis=1)]
                dimension=len(model.named_steps["tfidf"].vocabulary_) if dataset!="dataco" else len(groups[spec["group"]])
                record={"candidate":spec,"status":"success","macro_f1":float(f1_score(y[valid],pred,average="macro",zero_division=0)),
                        "balanced_accuracy":float(balanced_accuracy_score(y[valid],pred)),"log_loss":float(log_loss(y[valid],probs,labels=model.classes_)),
                        "dimension":dimension,"fit_seconds":time.perf_counter()-start,"selection_partition":"inner_training_validation","test_evaluated":False}
            except Exception as exc:
                record={"candidate":spec,"status":"failed","error":type(exc).__name__+": "+str(exc),"test_evaluated":False}
            write_json(target,record);results.append(record)
        selected=winner(results,protocol["selection"]["practical_tie_macro_f1"])
        selection={"dataset":dataset,"task":name,"candidate":selected["candidate"],"inner_macro_f1":selected["macro_f1"],"binding":binding}
        selpath=folder/"selection.json"
        if not selpath.exists():write_json(selpath,selection)
        elif json.loads(selpath.read_text())!=selection:raise ValueError("Selection changed")
        # Selection is now locked before reading development outcomes.
        spec=selection["candidate"];model,conf=make(spec);x,y,_=inputs(spec,"train");xd,yd,ids=inputs(spec,"dev")
        artifact=root/"artifacts/research-v2/selected"/dataset/name
        if not (artifact/"completion.json").exists():
            with threadpool_limits(limits=2):
                metrics,probs=train_validate(model,x,y,xd,yd,task.get("positive_label"),20)
            meta={"dataset":dataset,"task":name,"model_name":"selected_research","model_version":"research-v2/"+dataset+"/"+name,
                  "classes":model.classes_.tolist(),"candidate":spec,"preprocessing_variant":spec.get("variant","control"),
                  "config_sha256":sha256(protocol_path),"source_quality_sha256":binding["quality"][spec.get("variant","control")],
                  "feature_spec":conf["ml"] if dataset=="dataco" else None,"threshold":0.5,"test_evaluated":False,"probability_calibrated":False}
            save_artifact(artifact,model,meta,metrics,ids,yd,probs,xd)
            write_json(artifact/"completion.json",{"file_sha256":{f:sha256(artifact/f) for f in ("model.joblib","metadata.json","metrics.json","dev_predictions.csv")}})
        marker=json.loads((artifact/"completion.json").read_text())
        for filename,digest in marker["file_sha256"].items():
            if sha256(artifact/filename)!=digest:raise ValueError("Selected artifact changed")
        selections.append(selection)
    summary={"dataset":dataset,"selections":selections,"model_training":True,"test_scoring":False}
    summary_path=output/"summary.json"
    if not summary_path.exists():write_json(summary_path,summary)
    elif json.loads(summary_path.read_text())!=summary:raise ValueError("Search summary changed")
    return summary
