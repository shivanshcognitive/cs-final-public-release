"""Offline research closeout. Test scoring is a separate action gated by an immutable freeze."""
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
import argparse,csv,hashlib,io,json,os,sys,zipfile,copy
import numpy as np
import joblib
from sklearn.base import clone
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss,accuracy_score,f1_score,classification_report,confusion_matrix,roc_auc_score,brier_score_loss
from threadpoolctl import threadpool_limits

def sha(p):
 h=hashlib.sha256()
 with Path(p).open("rb") as f:
  for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
 return h.hexdigest()
def rows(p):
 with Path(p).open(encoding="utf-8",newline="") as f:return list(csv.DictReader(f))
def read(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def write(p,value):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 text=json.dumps(value,indent=2,allow_nan=False)+"\n"
 if p.exists():
  if read(p)!=value:raise ValueError("Refusing to change committed evidence: "+str(p))
  return
 with p.open("x",encoding="utf-8") as f:f.write(text)
def digest_rows(values):return hashlib.sha256(json.dumps(values,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def metrics(y,p,classes,positive=None,predicted=None):
 y=np.asarray(y);p=np.asarray(p,dtype=float)
 if p.shape!=(len(y),len(classes)) or not np.isfinite(p).all() or np.any(p<0) or not np.allclose(p.sum(axis=1),1,atol=1e-6):raise ValueError("Invalid prediction probabilities")
 p=p/p.sum(axis=1,keepdims=True);pred=np.asarray(classes)[p.argmax(axis=1)] if predicted is None else np.asarray(predicted)
 result={"records":len(y),"classes":list(classes),"accuracy":float(accuracy_score(y,pred)),"macro_f1":float(f1_score(y,pred,labels=classes,average="macro",zero_division=0)),"log_loss":float(log_loss(y,p,labels=classes)),"multiclass_brier":float(np.mean(np.sum((np.eye(len(classes))[[list(classes).index(v) for v in y]]-p)**2,axis=1))),"classification_report":classification_report(y,pred,labels=classes,output_dict=True,zero_division=0),"confusion_matrix":confusion_matrix(y,pred,labels=classes).tolist()}
 if positive is not None and len(classes)==2 and len(set(y))==2:
  yb=(y==positive).astype(int);score=p[:,list(classes).index(positive)]
  result.update(roc_auc=float(roc_auc_score(yb,score)),brier=float(brier_score_loss(yb,score)))
 return result
def sigmoid_fit(p,y,classes):
 p=np.clip(p,1e-7,1-1e-7);parameters=[]
 indexes=[1] if len(classes)==2 else range(len(classes))
 for i in indexes:
  target=(np.asarray(y)==classes[i]).astype(int)
  if len(set(target))!=2:raise ValueError("Calibration fitting requires both binary outcomes")
  x=np.log(p[:,i]/(1-p[:,i])).reshape(-1,1)
  fit=LogisticRegression(C=1e6,max_iter=2000,random_state=42).fit(x,target)
  if fit.n_iter_.max()>=2000:raise ValueError("Calibration did not converge")
  parameters.append({"index":i,"coefficient":float(fit.coef_[0,0]),"intercept":float(fit.intercept_[0])})
 return {"method":"sigmoid_ovr","parameters":parameters}
def apply_calibration(p,spec):
 p=np.asarray(p,dtype=float)
 if spec["method"]=="identity":return p
 clipped=np.clip(p,1e-7,1-1e-7);out=np.zeros_like(p)
 for a in spec["parameters"]:
  i=a["index"];z=a["coefficient"]*np.log(clipped[:,i]/(1-clipped[:,i]))+a["intercept"]
  out[:,i]=1/(1+np.exp(-np.clip(z,-700,700)))
 if p.shape[1]==2:out[:,0]=1-out[:,1]
 return out/out.sum(axis=1,keepdims=True)
class Closeout:
 def __init__(self,project,source,output):
  self.root=Path(project).resolve();self.source=Path(source).resolve();self.out=Path(output).resolve()
  self.protocol=read(self.out/"protocol.json")
  sys.path.insert(0,str(self.source/"src"))
  from chainshield.ml.train import verify_processed
  self.verify_processed=verify_processed
 def directory(self,item):return self.source/"data/processed/research-v2/paired_v2/control"/item["dataset"]
 def artifact(self,item):return self.source/item["artifact"]
 def load(self,item,partitions=("train","dev")):
  if "test" in partitions:
   self.verify_freeze()
  d=self.directory(item);self.verify_processed(d)
  manifest=[r for r in rows(d/"split_manifest.csv") if r["task"]==item["task"] and r["eligible"]=="1" and r["split"] in partitions and (item["dataset"]!="crisismmd" or r.get("view")=="shared")]
  lookup={r["record_id"]:r for r in manifest}
  if len(lookup)!=len(manifest):raise ValueError("Duplicate identities")
  identity="order_id" if item["dataset"]=="dataco" else "tweet_id" if item["dataset"]=="crisismmd" else "record_id"
  canonical={r[identity]:r for r in rows(d/"canonical.csv") if r[identity] in lookup}
  if set(canonical)!=set(lookup):raise ValueError("Missing canonical records")
  result={}
  for partition in partitions:
   selected=[m for m in manifest if m["split"]==partition];records=[canonical[m["record_id"]] for m in selected]
   if item["dataset"]=="dataco":
    from chainshield.ml.features import feature_frame
    X=feature_frame(records,read(self.artifact(item)/"metadata.json")["feature_spec"])
    y=np.array([int(m["label"]) for m in selected]);groups=[r["order_date"][:10] for r in records]
   else:
    field="text_normalized" if item["dataset"]=="crisismmd" else "text"
    X=[r[field] for r in records];y=np.array([m["label"] for m in selected]);groups=[m["group_id"] for m in selected]
   result[partition]={"X":X,"y":y,"groups":np.array(groups),"ids":[m["record_id"] for m in selected],"records":records}
  if len(result)>1:
   sets=[set(a["groups"]) for a in result.values()]
   for i,a in enumerate(sets):
    for b in sets[i+1:]:
     if a&b:raise ValueError("Partition group overlap")
  return result
 def audit(self):
  checks=[];models=0
  for path in (self.source/"artifacts").rglob("completion.json"):
   d=read(path)
   for name,expected in d.get("file_sha256",{}).items():
    target=path.parent/name
    if sha(target)!=expected:raise ValueError("Artifact changed: "+str(target))
    checks.append(str(target.relative_to(self.source)))
   if (path.parent/"model.joblib").exists() or (path.parent/"model.safetensors").exists():models+=1
  if models!=54:raise ValueError("Expected 54 completed trained models")
  from chainshield.data.india_nepal import clean_text
  # Read only training/development records for semantic audit.
  canonical=[r for r in rows(self.source/"data/processed/research-v2/paired_v2/control/india_nepal/canonical.csv") if r["split"] in ("train","dev")]
  config=read(self.source/"configs/preprocessing.json")["india_nepal"]
  source_specs={s["path"]:s for s in config["files"]};by_source={}
  for r in canonical:by_source.setdefault(r["source_file"],{})[int(r["source_row"])]=r
  matches=0;examples=[];counts=Counter()
  with zipfile.ZipFile(self.root/"data/raw/india_nepal/dataset.zip") as archive:
   for name,selected in by_source.items():
    spec=source_specs[name];field=spec.get("label_field","Target")
    mapping=config["help_labels"] if field=="Help" else spec["labels"]
    for line,raw in enumerate(csv.DictReader(io.StringIO(archive.read(name).decode(config["encoding"]))),2):
     if line not in selected:continue
     record=selected[line];original=str(raw.get(field) or "").strip()
     if original!=record["raw_label"] or mapping.get(original,"")!=record["label"] or clean_text(raw.get("Tweet_text"))!=record["text"]:raise ValueError("Source/preparation mismatch")
     matches+=1
     if record["eligible"]=="1" and record["raw_label"]=="Food and Medicine":
      counts[record["collection"]]+=1
      text=record["text"].lower()
      if any(token in text for token in ("killed","death toll","dead","injured")) and len(examples)<12:
       examples.append({"record_id":record["record_id"],"source_file":name,"source_row":line,"original_label":original,"text_excerpt":record["text"][:300]})
  label_audit={"compared_train_dev_rows":matches,"mapping_or_text_mismatches":0,"food_medicine_eligible_counts":dict(counts),"source_annotation_concern_examples":examples,"conclusion":"Prepared labels/text match original source. Semantic noise is present in source annotations; labels remain unchanged. Food/medicine output is a source-dataset category requiring review, not a validated operational assessment."}
  for item in self.protocol["models"]:
   parts=self.load(item)
   predictions=rows(self.artifact(item)/"dev_predictions.csv")
   expected=dict(zip(parts["dev"]["ids"],parts["dev"]["y"].astype(str)))
   if len(predictions)!=len(expected) or {r["record_id"]:r["actual_label"] for r in predictions}!=expected or any(r["partition"]!="dev" for r in predictions):raise ValueError("Prediction coverage/label mismatch")
   classes=read(self.artifact(item)/"metadata.json")["classes"]
   if set(parts["train"]["y"])!=set(classes):raise ValueError("Training class mismatch")
  write(self.out/"audit.json",{"status":"passed","completed_models":models,"artifact_files_verified":len(checks),"verified_files":checks,"selected_development_coverage":"exact","label_audit":label_audit,"test_scored":False})
  print("AUDIT passed:",models,"models;",matches,"source label/text matches",flush=True)
 def fit(self):
  if read(self.out/"audit.json")["status"]!="passed":raise ValueError("Audit required")
  from chainshield.nlp.generalization import load_pool,construct_fold,aggregate_predictions
  for item in self.protocol["models"]:
   destination=self.out/"models"/item["id"]
   if (destination/"completion.json").exists():
    for f,h in read(destination/"completion.json")["file_sha256"].items():
     if sha(destination/f)!=h:raise ValueError("Closeout model evidence changed")
    continue
   destination.mkdir(parents=True,exist_ok=True);parts=self.load(item);train=parts["train"];dev=parts["dev"]
   model=joblib.load(self.artifact(item)/"model.joblib");classes=model.classes_.tolist()
   X,y,g=train["X"],train["y"],train["groups"]
   def subset(values,indices):return values.iloc[indices] if hasattr(values,"iloc") else [values[i] for i in indices]
   if item["dataset"]=="dataco":
    dates=sorted(set(g));head=max(1,int(.4*len(dates)));chunks=np.array_split(np.array(dates[head:]),3);folds=[]
    for chunk in chunks:
     fit=np.flatnonzero(g<chunk[0]);valid=np.flatnonzero(np.isin(g,chunk));folds.append((fit,valid))
   else:folds=list(StratifiedGroupKFold(n_splits=3,shuffle=True,random_state=42).split(np.zeros(len(y)),y,g))
   predictions=[];indexes=[];fold_summary=[]
   for number,(fit,valid) in enumerate(folds,1):
    if set(g[fit])&set(g[valid]) or set(y[fit])!=set(classes):raise ValueError("Calibration fold isolation/coverage failed")
    estimator=clone(model)
    print("CALIBRATION",item["id"],"fold",number,"train",len(fit),"validation",len(valid),flush=True)
    with threadpool_limits(limits=2):estimator.fit(subset(X,fit),y[fit])
    if estimator.classes_.tolist()!=classes:raise ValueError("Class order changed")
    predictions.append(estimator.predict_proba(subset(X,valid)));indexes.extend(valid.tolist())
    fold_summary.append({"fold":number,"training":len(fit),"heldout":len(valid),"training_ids_sha256":digest_rows([train["ids"][i] for i in fit]),"heldout_ids_sha256":digest_rows([train["ids"][i] for i in valid])})
   idx=np.array(indexes);p=np.vstack(predictions);yy=y[idx];gg=g[idx]
   if len(idx)!=len(set(idx)):raise ValueError("Repeated calibration identity")
   if item["dataset"]=="dataco":
    dates=sorted(set(gg));held=set(dates[-max(1,int(.2*len(dates))):]);validation=np.array([v in held for v in gg])
   else:validation=np.array([int(hashlib.sha256(("calibration:"+v).encode()).hexdigest()[:8],16)%100<20 for v in gg])
   fit=~validation
   raw_score=metrics(yy[validation],p[validation],classes,item.get("positive_label"))
   proposed=sigmoid_fit(p[fit],yy[fit],classes)
   proposed_score=metrics(yy[validation],apply_calibration(p[validation],proposed),classes,item.get("positive_label"))
   accept=proposed_score["log_loss"]<raw_score["log_loss"]-1e-4 and proposed_score["multiclass_brier"]<=raw_score["multiclass_brier"]+.005
   calibration=sigmoid_fit(p,yy,classes) if accept else {"method":"identity","reason":"Sigmoid did not pass predeclared training-side heldout gate"}
   calibration.update(classes=classes,fit_partition="training_out_of_fold_only",oof_records=len(idx),training_records=len(y),folds=fold_summary,gate={"accepted":accept,"raw":raw_score,"proposed":proposed_score,"interpretation":"Training-side calibration diagnostic, not final performance; cross-fitted prediction dependencies remain"})
   write(destination/"calibration.json",calibration)
   raw=model.predict_proba(dev["X"]);calibrated=apply_calibration(raw,calibration)
   write(destination/"development.json",{"raw":metrics(dev["y"],raw,classes,item.get("positive_label")),"calibrated":metrics(dev["y"],calibrated,classes,item.get("positive_label")),"selection_used_dev":True,"final_test_scored":False})
   # Cascade diagnostic: report useful humanitarian messages rejected by screening, never delete them.
   if item["id"]=="crisismmd_screening":
    human=self.load(next(m for m in self.protocol["models"] if m["id"]=="crisismmd_humanitarian"))["dev"]
    useful={i for i,label in zip(human["ids"],human["y"]) if label!="not_humanitarian"}
    screening={i:label for i,label in zip(dev["ids"],np.asarray(classes)[calibrated.argmax(axis=1)])}
    write(destination/"cascade.json",{"useful_humanitarian_dev":len(useful),"useful_predicted_not_informative":sum(screening[i]=="not_informative" for i in useful),"policy":"No hard screening suppression; retain reports and route low-confidence or conflicting outputs to review."})
   if item.get("additional_domain_check"):
    pool=load_pool(self.directory(item),item["dataset"],item["task"],"shared");fold_outputs=[];results=[]
    for domain in sorted({r["domain"] for r in pool}):
     fold=construct_fold(pool,sorted({r["domain"] for r in pool}-{domain}),domain,classes)
     estimator=clone(model)
     with threadpool_limits(limits=2):estimator.fit([r["text"] for r in fold["training"]],[r["label"] for r in fold["training"]])
     pred=estimator.predict_proba([r["text"] for r in fold["heldout"]])
     ids=[r["record_id"] for r in fold["heldout"]];labels=[r["label"] for r in fold["heldout"]]
     fold_outputs.append({"ids":ids,"labels":labels,"classes":classes,"probabilities":pred})
     results.append({"domain":domain,"metrics":metrics(labels,pred,classes),"train":len(fold["training"]),"purged":fold["purged_training_rows"]})
     print("DOMAIN",item["id"],domain,flush=True)
    agg=aggregate_predictions(fold_outputs,[r["record_id"] for r in pool],classes)
    write(destination/"domain.json",{"kind":"fixed_selected_settings_raw_probability_domain_stress","results":results,"aggregate":agg,"calibration_applied":False,"reason":"Calibration trained on mixed training pool must not leak held-out event labels into domain stress scores","test_scored":False})
   files=[p for p in destination.iterdir() if p.is_file() and p.name!="completion.json"]
   write(destination/"completion.json",{"file_sha256":{p.name:sha(p) for p in files}})
   print("CLOSEOUT FIT",item["id"],calibration["method"],flush=True)

 def freeze(self):
  if (self.out/"freeze.json").exists():
   self.verify_freeze();print("Reused verified freeze");return
  audit=read(self.out/"audit.json");tests=read(self.out/"verification.json")
  if audit["status"]!="passed" or audit["label_audit"]["mapping_or_text_mismatches"] or tests["status"]!="passed":raise ValueError("Freeze gates not satisfied")
  bound={str((self.out/"protocol.json").relative_to(self.root)):sha(self.out/"protocol.json"),str(Path(__file__).resolve().relative_to(self.root)):sha(Path(__file__))}
  entries=[]
  for item in self.protocol["models"]:
   destination=self.out/"models"/item["id"];marker=read(destination/"completion.json")
   for name,digest in marker["file_sha256"].items():
    if sha(destination/name)!=digest:raise ValueError("Closeout evidence changed")
    bound[str((destination/name).relative_to(self.root))]=digest
   for name in ("model.joblib","metadata.json","metrics.json","dev_predictions.csv"):
    p=self.artifact(item)/name;bound[str(p.relative_to(self.root))]=sha(p)
   quality=self.directory(item)/"quality.json"
   bound[str(quality.relative_to(self.root))]=sha(quality)
   entries.append(item|{"model_path":str((self.artifact(item)/"model.joblib").relative_to(self.root)),"calibration_path":str((destination/"calibration.json").relative_to(self.root))})
  frozen={"schema_version":1,"frozen_at_utc":datetime.now(timezone.utc).isoformat(),"protocol_id":self.protocol["protocol_id"],"models":entries,"file_sha256":bound,"review_policy":self.protocol["review_policy"],"selection_notes":self.protocol["selection_notes"],"approval":"User approved research closeout including targeted fits, freeze and sealed final evaluation","test_results_seen_before_freeze":False,"change_policy":"No tuning, calibration changes, relabeling or replacement based on final-test outcomes"}
  write(self.out/"freeze.json",frozen);print("FROZEN",self.out/"freeze.json",flush=True)
 def verify_freeze(self):
  p=self.out/"freeze.json"
  if not p.exists():raise PermissionError("Final tests are sealed until freeze.json exists and verifies")
  frozen=read(p)
  if frozen.get("test_results_seen_before_freeze") is not False:raise ValueError("Invalid freeze provenance")
  for rel,digest in frozen["file_sha256"].items():
   target=(self.root/rel).resolve();target.relative_to(self.root)
   if sha(target)!=digest:raise ValueError("Frozen input/code changed: "+rel)
  return frozen
 def evaluate(self):
  frozen=self.verify_freeze()
  if (self.out/"final-test-summary.json").exists():
   result=read(self.out/"final-test-summary.json")
   if result["freeze_sha256"]!=sha(self.out/"freeze.json"):raise ValueError("Final test binding changed")
   for rel,digest in result["evidence_sha256"].items():
    if sha(self.out/rel)!=digest:raise ValueError("Final-test evidence changed")
   print("Final test already committed; no repeated scoring");return
  results=[];evidence={}
  for item in frozen["models"]:
   dest=self.out/"final-test"/item["id"];dest.mkdir(parents=True,exist_ok=True)
   if (dest/"metrics.json").exists():
    result=read(dest/"metrics.json")
    if result["freeze_sha256"]!=sha(self.out/"freeze.json"):raise ValueError("Partial final-test binding changed")
   else:
    data=self.load(item,("test",))["test"]
    # Explicit identity/group disjointness against training and development.
    previous=self.load(item)
    if set(data["ids"])&set(previous["train"]["ids"]+previous["dev"]["ids"]):raise ValueError("Final identity overlap")
    if set(data["groups"])&set(previous["train"]["groups"]) or set(data["groups"])&set(previous["dev"]["groups"]):raise ValueError("Final group overlap")
    model=joblib.load(self.artifact(item)/"model.joblib");classes=model.classes_.tolist()
    calibration=read(self.out/"models"/item["id"]/"calibration.json")
    raw=model.predict_proba(data["X"]);p=apply_calibration(raw,calibration)
    raw_pred=np.asarray(classes)[raw.argmax(axis=1)]
    m=metrics(data["y"],p,classes,item.get("positive_label"),predicted=raw_pred);raw_metrics=metrics(data["y"],raw,classes,item.get("positive_label"))
    predicted=raw_pred;confidence=p[np.arange(len(p)),raw.argmax(axis=1)]
    disagreement=(raw.argmax(axis=1)!=p.argmax(axis=1))
    review=np.array([(float(c)<self.protocol["review_policy"]["confidence_threshold"] or str(label) in item.get("always_review_labels",[])) for c,label in zip(confidence,predicted)]) | disagreement
    m.update(decision_policy="Raw-model class decisions; calibrated probabilities for confidence/review; calibration disagreement requires review",calibrated_argmax_disagreements=int(disagreement.sum()),partition="final_test",test_evaluated=True,model_id=item["id"],calibration_method=calibration["method"],raw_model_metrics=raw_metrics,freeze_sha256=sha(self.out/"freeze.json"),coverage_under_benchmark_domain_assumption=float((~review).mean()),review_fraction=float(review.mean()),accepted_accuracy=float((predicted[~review]==data["y"][~review]).mean()) if (~review).any() else None,operational_domain_policy="Unknown/unconfirmed domain eligibility always requires review; benchmark coverage assumes dataset-domain eligibility only.",test_ids_labels_sha256=digest_rows(list(zip(data["ids"],data["y"].astype(str)))))
    n=len(data["y"]);a=m["accuracy"];z=1.959963984540054;center=(a+z*z/(2*n))/(1+z*z/n);radius=z*np.sqrt(a*(1-a)/n+z*z/(4*n*n))/(1+z*z/n)
    m["accuracy_wilson_95"]=[float(center-radius),float(center+radius)]
    pred_path=dest/"predictions.csv"
    if pred_path.exists():raise ValueError("Uncommitted final predictions require inspection; do not overwrite")
    with pred_path.open("x",encoding="utf-8",newline="") as f:
     w=csv.writer(f);w.writerow(["record_id","partition","actual_label","predicted_label","confidence","review_required"]+["probability:"+str(c) for c in classes])
     for i in range(n):w.writerow([data["ids"][i],"final_test",data["y"][i],predicted[i],confidence[i],bool(review[i])]+p[i].tolist())
    write(dest/"metrics.json",m);result=m
   for p in (dest/"metrics.json",dest/"predictions.csv"):evidence[str(p.relative_to(self.out))]=sha(p)
   results.append(result);print("FINAL TEST",item["id"],"macro-F1",round(result["macro_f1"],4),"records",result["records"],flush=True)
  write(self.out/"final-test-summary.json",{"schema_version":1,"freeze_sha256":sha(self.out/"freeze.json"),"results":results,"evidence_sha256":evidence,"test_evaluated":True,"policy":"Final results are reported once; no changes selected using final scores"})
 def report(self):
  final=read(self.out/"final-test-summary.json");self.verify_freeze()
  text=["# ChainShield research closeout","", "The research closeout is complete locally. Hosted Colab/Drive reproduction remains unverified. This report does not establish production readiness or disaster/shipment causality.","","## Frozen application candidates","", "| Task | Calibration | Test records | Final macro-F1 | Final accuracy | Review fraction |","|---|---|---:|---:|---:|---:|"]
  for m in final["results"]:text.append(f'| {m["model_id"]} | {m["calibration_method"]} | {m["records"]} | {m["macro_f1"]:.4f} | {m["accuracy"]:.4f} | {m["review_fraction"]:.1%} |')
  text+=["","Review fraction uses a dataset-domain benchmark assumption. Operational inputs default to review until domain eligibility is established. Accuracy intervals and per-class results are retained in final-test metrics; no final-score-driven tuning is permitted.","","## Audits and research decisions","",read(self.out/"audit.json")["label_audit"]["conclusion"],"","Raw-model class decisions are retained; calibrated probabilities support confidence/review and probability metrics. Calibration disagreements require review. The six frozen models are application candidates with review controls, not automatic operational approval. Neural models remain available for inspection/research comparison. Screening never hard-drops humanitarian reports. Rare missing/found and vehicle-damage classifications always require review. Food/medicine labels retain original annotation semantics and require review.","","## Remaining system work","","Application services; evaluated knowledge ingestion/retrieval and grounded generation; LangGraph workflow; deterministic constraints and scenario provenance; Streamlit; end-to-end and failure-case tests; final academic handover.","","## Reproduction status","","Local engine and evidence are finalized. Updated Colab must run equivalent closeout from its own data/models and persist its own freeze and results. It must not import local result values as its own execution evidence."]
  report=self.out/"Closeout_Report.md"
  content="\n".join(text)+"\n"
  if report.exists():
   if report.read_text(encoding="utf-8")!=content:raise ValueError("Report changed")
  else:report.write_text(content,encoding="utf-8")
  print("REPORT",report)
def main():
 p=argparse.ArgumentParser();p.add_argument("action",choices=("audit","fit","freeze","evaluate","report"));p.add_argument("--project-root",required=True);p.add_argument("--source-root",required=True);p.add_argument("--output-root",required=True);a=p.parse_args()
 worker=Closeout(a.project_root,a.source_root,a.output_root)
 with threadpool_limits(limits=2):getattr(worker,a.action)()
if __name__=="__main__":main()
