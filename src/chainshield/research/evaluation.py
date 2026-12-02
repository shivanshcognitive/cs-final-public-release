"""Paired grouped development uncertainty and fixed-model inspection; never refit."""
from pathlib import Path
import csv,json,itertools
def read_rows(path):
    with Path(path).open(encoding="utf-8",newline="") as f:return list(csv.DictReader(f))
def bootstrap_pair(actual,left,right,groups,classes,repetitions=1000,seed=42):
    import numpy as np
    if not (len(actual)==len(left)==len(right)==len(groups)) or not actual:raise ValueError("Mismatched paired inputs")
    labels={str(label):i for i,label in enumerate(classes)};unique=sorted(set(groups));index={g:i for i,g in enumerate(unique)}
    k=len(labels);a=np.zeros((len(unique),k*k),dtype=np.int64);b=a.copy()
    for y,p,q,g in zip(actual,left,right,groups):
        a[index[g],labels[str(y)]*k+labels[str(p)]]+=1
        b[index[g],labels[str(y)]*k+labels[str(q)]]+=1
    def score(counts):
        matrix=counts.reshape(-1,k,k);tp=np.diagonal(matrix,axis1=1,axis2=2);den=matrix.sum(axis=1)+matrix.sum(axis=2)
        return np.divide(2*tp,den,out=np.zeros_like(tp,dtype=float),where=den!=0).mean(axis=1)
    rng=np.random.default_rng(seed);deltas=[]
    for start in range(0,repetitions,64):
        weights=rng.multinomial(len(unique),np.full(len(unique),1/len(unique)),size=min(64,repetitions-start))
        deltas.extend((score(weights@a)-score(weights@b)).tolist())
    return {"left_minus_right_macro_f1":float(score(a.sum(axis=0))[0]-score(b.sum(axis=0))[0]),
            "percentile_95_interval":np.quantile(deltas,[.025,.975]).tolist(),"resamples":repetitions,"groups":len(unique),
            "interpretation":"Paired group bootstrap of development predictions; descriptive after model selection, not independent confirmatory evidence"}

def analyze(root,metric_paths):
    import numpy as np
    import joblib
    from chainshield.ml.train import sha256
    root=Path(root);prepared=root/"data/processed/research-v2/paired_v2/control"
    grouped={};explanations=[]
    for path in metric_paths:
        meta=json.loads((path.parent/"metadata.json").read_text());dataset,task=meta["dataset"],meta["task"]
        records=read_rows(path.parent/"dev_predictions.csv")
        if any(r["partition"]!="dev" for r in records):raise ValueError("Expected development predictions")
        if len({r["record_id"] for r in records})!=len(records):raise ValueError("Repeated prediction identities")
        grouped.setdefault((dataset,task),[]).append((path.parent.relative_to(root).as_posix(),records,meta))
        artifact=path.parent/"model.joblib"
        if not artifact.exists():continue
        if sha256(artifact)!=meta["artifact_sha256"]:raise ValueError("Model changed")
        model=joblib.load(artifact)
        if not hasattr(model,"named_steps") or "classifier" not in model.named_steps:continue
        classifier=model.named_steps["classifier"]
        representation=model.named_steps.get("tfidf",model.named_steps.get("features"))
        names=representation.get_feature_names_out()
        if hasattr(classifier,"coef_"):
            for i,values in enumerate(classifier.coef_):
                order=np.argsort(values);label=str(model.classes_[1] if len(model.classes_)==2 else model.classes_[i])
                explanations.append({"artifact":path.parent.relative_to(root).as_posix(),"class":label,
                  "positive":[[str(names[j]),float(values[j])] for j in order[-12:][::-1]],
                  "negative":[[str(names[j]),float(values[j])] for j in order[:12]],
                  "interpretation":"Signed fitted linear coefficients conditional on this representation; neither causal effects nor incident verification"})
        elif hasattr(classifier,"feature_importances_"):
            values=classifier.feature_importances_;order=np.argsort(values)[-20:][::-1]
            explanations.append({"artifact":path.parent.relative_to(root).as_posix(),"importance":[[str(names[j]),float(values[j])] for j in order],
                                 "interpretation":"Tree split-based feature importance; can favor high-cardinality features and is not a causal contribution"})
    pairs=[]
    for (dataset,task),models in grouped.items():
        if dataset=="dataco":
            group_map={r["order_id"]:r["order_date"][:10] for r in read_rows(prepared/dataset/"canonical.csv") if r["split"]=="dev" and r["eligible"] in ("1","true","True")}
        else:
            group_map={r["record_id"]:r["group_id"] for r in read_rows(prepared/dataset/"split_manifest.csv")
                       if r["task"]==task and r["split"]=="dev" and r["eligible"] in ("1","true","True") and (dataset!="crisismmd" or r["view"]=="shared")}
        for left,right in itertools.combinations(models,2):
            ln,lr,lm=left;rn,rr,rm=right;a={r["record_id"]:r for r in lr};b={r["record_id"]:r for r in rr}
            if set(a)!=set(b):raise ValueError("Unmatched comparison cohorts: "+ln+" / "+rn)
            ids=sorted(a)
            if any(a[i]["actual_label"]!=b[i]["actual_label"] for i in ids):raise ValueError("Mismatched comparison labels")
            classes=sorted(set(str(c) for c in lm["classes"]))
            if classes!=sorted(str(c) for c in rm["classes"]):raise ValueError("Different class taxonomies")
            pairs.append({"dataset":dataset,"task":task,"left":ln,"right":rn,**bootstrap_pair([a[i]["actual_label"] for i in ids],[a[i]["predicted_label"] for i in ids],[b[i]["predicted_label"] for i in ids],[group_map[i] for i in ids],classes)})
    return {"paired_comparisons":pairs,"fixed_model_explanations":explanations,"test_evaluated":False}
