"""Task-separated incident analysis; screening never destroys a report."""
from uuid import uuid4
import numpy as np
from .types import ServiceResponse,ServiceFault,Prediction,failed
from .validation import eligibility,normalize_text,type_scope,request_identifier
from .calibration import decision,linear_explanation

TEXT_TASKS={
 "india_nepal_relevance":("india_nepal","disaster_relevance"),
 "india_nepal_type":("india_nepal","disaster_type"),
 "india_nepal_humanitarian":("india_nepal","humanitarian_information"),
 "crisismmd_screening":("crisismmd","informative"),
 "crisismmd_humanitarian":("crisismmd","humanitarian"),
}
STREAMS={"india_nepal":("india_nepal_relevance","india_nepal_type","india_nepal_humanitarian"),"crisismmd":("crisismmd_screening","crisismmd_humanitarian")}

class TextClassificationService:
    def __init__(self,registry):self.registry=registry
    def _predict(self,text,model_id,domain_eligible,type_eligible=False,disaster_type_hint=None):
        if not isinstance(model_id,str) or model_id not in TEXT_TASKS:raise ServiceFault("INPUT_INVALID","Unknown text task model",("model_id",))
        eligibility(domain_eligible);clean=normalize_text(text);dataset,task=TEXT_TASKS[model_id]
        if model_id=="india_nepal_type":
            status,reasons,hint=type_scope(clean,type_eligible,disaster_type_hint)
            if status is not None:
                return Prediction(model_id,dataset,task,status,None,None,None,classes=("earthquake","flood"),reason_codes=reasons,warnings=("No flood/earthquake prediction was forced. Hazard-word guarding is conservative and does not verify an event.",),provenance={"freeze_sha256":self.registry.freeze_sha256,"domain_eligibility":"user_supplied" if domain_eligible else "unknown","type_eligibility":"unconfirmed_or_unsupported"},details={"disaster_type_hint":hint,"model_executed":False})
        bundle=self.registry._get(model_id)
        if bundle.entry["dataset"]!=dataset or bundle.entry["task"]!=task:raise ServiceFault("MODEL_INTEGRITY_ERROR","Task routing and saved artifact disagree")
        vectorizer=bundle.model.named_steps["tfidf"];matrix=vectorizer.transform([clean]);reasons=[];warnings=[]
        if matrix.nnz==0:reasons.append("NO_KNOWN_TERMS")
        raw=bundle.model.predict_proba([clean])[0];index=int(np.argmax(raw));explanation=linear_explanation(bundle,[clean],index)
        if model_id=="india_nepal_type" and disaster_type_hint and bundle.classes[index]!=disaster_type_hint.strip().lower():reasons.append("DECLARED_TYPE_DISAGREEMENT")
        return decision(bundle,raw,domain_eligible,self.registry.review_policy,reasons,warnings,explanation,{"known_feature_count":int(matrix.nnz),"text_characters":len(clean),"input_normalization":"HTML unescape, NFC and whitespace; frozen control representation","model_executed":True,"verification_status":"unverified_report","shipment_exposure":"unknown"})

    def predict(self,text,model_id,*,domain_eligible=False,type_eligible=False,disaster_type_hint=None,request_id=None):
        supplied_id=request_id;request_id=str(uuid4())
        try:
            request_id=request_identifier(supplied_id)
            result=self._predict(text,model_id,domain_eligible,type_eligible,disaster_type_hint)
            return ServiceResponse("text_classification",request_id,"ok" if result.status=="predicted" else "review_required",result.to_dict())
        except ServiceFault as e:return failed("text_classification",request_id,e)
        except Exception:return failed("text_classification",request_id,ServiceFault("PREDICTION_FAILED","Text inference failed; no result was accepted"))

class IncidentAnalysisService:
    def __init__(self,registry):
        self.registry=registry;self.classifier=TextClassificationService(registry)
    def analyze(self,text,dataset,*,domain_eligible=False,type_eligible=False,disaster_type_hint=None,incident_id=None,request_id=None):
        supplied_id=request_id;request_id=str(uuid4())
        try:
            request_id=request_identifier(supplied_id)
            incident_id=request_id if incident_id is None else incident_id
            eligibility(type_eligible,"type_eligible")
            eligibility(domain_eligible);normalize_text(text)
            if not isinstance(dataset,str) or dataset not in STREAMS:raise ServiceFault("INPUT_INVALID","Choose india_nepal or crisismmd; taxonomies are never merged",("dataset",))
            if not isinstance(incident_id,str) or not incident_id.strip():raise ServiceFault("INPUT_INVALID","incident_id must be a nonempty string",("incident_id",))
            predictions={};errors=[];trace=[]
            for model_id in STREAMS[dataset]:
                response=self.classifier.predict(text,model_id,domain_eligible=domain_eligible,type_eligible=type_eligible,disaster_type_hint=disaster_type_hint,request_id=request_id)
                trace.append({"model_id":model_id,"status":response.status,"model_executed":response.result.get("details",{}).get("model_executed",False) if response.result else False})
                if response.result is not None:predictions[model_id]=response.result
                else:errors.append({"model_id":model_id,"code":response.error.code,"message":response.error.message})
            conflicts=[]
            if dataset=="crisismmd" and len(predictions)==2:
                screening=predictions["crisismmd_screening"]["raw_label"];human=predictions["crisismmd_humanitarian"]["raw_label"]
                if (screening=="not_informative")!=(human=="not_humanitarian"):conflicts.append("SCREENING_HUMANITARIAN_DISAGREEMENT")
            if dataset=="india_nepal":
                relevant=predictions.get("india_nepal_relevance")
                if relevant and relevant["raw_label"]=="non_disaster":conflicts.append("DISASTER_RELEVANCE_NOT_ESTABLISHED")
            if errors:conflicts.append("DEPENDENT_TASK_UNAVAILABLE")
            if conflicts:
                for item in predictions.values():
                    if item["raw_label"] is not None:
                        item["status"]="review_required";item["label"]=None;item["reason_codes"]=tuple(dict.fromkeys(tuple(item["reason_codes"])+tuple(conflicts)))
            review=bool(errors or conflicts or any(x["status"]!="predicted" for x in predictions.values()))
            result={"incident_id":incident_id,"dataset":dataset,"tasks":predictions,"task_errors":errors,"review_needed":review,"screening_suppressed":False,"retained":True,"verification_status":"unverified_report","shipment_exposure":"unknown","conflicts":conflicts,"execution_trace":trace,"interpretation":"Task classifications and caller eligibility do not verify incident truth or shipment exposure"}
            return ServiceResponse("incident_analysis",request_id,"review_required" if review else "ok",result)
        except ServiceFault as e:return failed("incident_analysis",request_id,e)
        except Exception:return failed("incident_analysis",request_id,ServiceFault("PREDICTION_FAILED","Incident analysis failed; no combined result was accepted"))
