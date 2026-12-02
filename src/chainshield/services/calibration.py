"""Frozen probability mapping, label decisions and additive linear inspection."""
from __future__ import annotations
from math import isfinite
import numpy as np
from .types import Prediction,ServiceFault

def validate_map(spec,classes):
    if spec.get("classes")!=list(classes):raise ServiceFault("MODEL_INTEGRITY_ERROR","Calibration class order differs from the saved model")
    method=spec.get("method")
    if method=="identity":return
    if method!="sigmoid_ovr":raise ServiceFault("MODEL_INTEGRITY_ERROR","Unknown frozen calibration method")
    parameters=spec.get("parameters")
    if not isinstance(parameters,list):raise ServiceFault("MODEL_INTEGRITY_ERROR","Invalid calibration parameters")
    expected=[1] if len(classes)==2 else list(range(len(classes)))
    if [p.get("index") for p in parameters]!=expected:raise ServiceFault("MODEL_INTEGRITY_ERROR","Incomplete calibration class mapping")
    for item in parameters:
        for key in ("coefficient","intercept"):
            value=item.get(key)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value):raise ServiceFault("MODEL_INTEGRITY_ERROR","Nonfinite calibration parameter")

def calibrate(probabilities,spec):
    p=np.asarray(probabilities,dtype=float)
    if p.ndim!=2 or p.shape[1]<2 or not np.isfinite(p).all() or (p<0).any() or (p>1).any() or not np.allclose(p.sum(axis=1),1,atol=1e-6,rtol=0):
        raise ServiceFault("PREDICTION_INVALID","Model returned invalid probabilities")
    if spec["method"]=="identity":return p.copy()
    clipped=np.clip(p,1e-7,1-1e-7);out=np.zeros_like(p)
    for item in spec["parameters"]:
        i=item["index"];z=item["coefficient"]*np.log(clipped[:,i]/(1-clipped[:,i]))+item["intercept"]
        out[:,i]=1/(1+np.exp(-np.clip(z,-700,700)))
    if p.shape[1]==2:out[:,0]=1-out[:,1]
    out=out/out.sum(axis=1,keepdims=True)
    if not np.isfinite(out).all():raise ServiceFault("PREDICTION_INVALID","Calibration returned invalid probabilities")
    return out

def decision(bundle,probabilities,domain_eligible,policy,extra_reasons=(),warnings=(),explanation=None,details=None):
    raw=np.asarray(probabilities,dtype=float)
    if raw.ndim==1:raw=raw.reshape(1,-1)
    if raw.shape!=(1,len(bundle.classes)):raise ServiceFault("PREDICTION_INVALID","Unexpected probability dimensions")
    adjusted=calibrate(raw,bundle.calibration)[0];raw=raw[0]
    index=int(raw.argmax());label=bundle.classes[index];confidence=float(adjusted[index])
    reasons=list(extra_reasons)
    if not domain_eligible:reasons.append("DOMAIN_UNCONFIRMED")
    if confidence<policy["confidence_threshold"]:reasons.append("LOW_CONFIDENCE")
    if index!=int(adjusted.argmax()):reasons.append("CALIBRATION_DISAGREEMENT")
    if label in bundle.entry.get("always_review_labels",[]):reasons.append("LABEL_REQUIRES_REVIEW")
    reasons=tuple(dict.fromkeys(reasons));status="review_required" if reasons else "predicted"
    provenance=dict(bundle.provenance)
    provenance.update(domain_eligibility="user_supplied" if domain_eligible else "unknown",eligibility_note="Caller eligibility declaration is not independent factual verification")
    return Prediction(bundle.entry["id"],bundle.entry["dataset"],bundle.entry["task"],status,label if not reasons else None,label,confidence,tuple(bundle.classes),{str(c):float(p) for c,p in zip(bundle.classes,raw)},{str(c):float(p) for c,p in zip(bundle.classes,adjusted)},bundle.calibration["method"],reasons,tuple(warnings),bundle.metadata["model_version"],provenance,explanation or {},details or {})

def linear_explanation(bundle,inputs,class_index,limit=10):
    """Exact fitted linear score; top terms are partial, never causal effects."""
    model=bundle.model
    if "classifier" not in model.named_steps:return {"available":False,"reason":"No fitted linear classifier"}
    classifier=model.named_steps["classifier"]
    if not hasattr(classifier,"coef_"):return {"available":False,"reason":"Model has no linear coefficients"}
    transform=model[:-1];matrix=transform.transform(inputs)
    values=matrix.toarray()[0] if hasattr(matrix,"toarray") else np.asarray(matrix)[0]
    names=transform.get_feature_names_out()
    if classifier.coef_.shape[0]==1:
        sign=1 if class_index==1 else -1;coef=classifier.coef_[0]*sign;intercept=float(classifier.intercept_[0]*sign);unit="log_odds"
    else:coef=classifier.coef_[class_index];intercept=float(classifier.intercept_[class_index]);unit="class_logit"
    contribution=values*coef
    if not np.isfinite(values).all() or not np.isfinite(coef).all() or not np.isfinite(contribution).all() or not isfinite(intercept) or not isfinite(float(contribution.sum())):raise ServiceFault("PREDICTION_INVALID","Linear explanation contains nonfinite values")
    active=np.flatnonzero(values);ranked=sorted(active,key=lambda i:(-abs(float(contribution[i])),str(names[i])))[:limit]
    selected=[{"feature":str(names[i]),"transformed_value":float(values[i]),"coefficient":float(coef[i]),"contribution":float(contribution[i])} for i in ranked]
    return {"available":True,"explained_class":bundle.classes[class_index],"unit":unit,"intercept":intercept,"linear_score":float(intercept+contribution.sum()),"terms":selected,"unshown_contribution":float(contribution.sum()-sum(t["contribution"] for t in selected)),"known_feature_count":int(len(active)),"interpretation":"Conditional fitted linear contributions, not causal effects or incident verification"}
