"""Historical shipment-risk service using the frozen two-feature model."""
from uuid import uuid4
import numpy as np
from chainshield.ml.features import feature_frame
from .types import ServiceResponse,ServiceFault,failed
from .validation import eligibility,shipment_record,request_identifier
from .calibration import decision,linear_explanation

# Observed support, not a rule that all future shipping services must obey.
OBSERVED_SCHEDULE={"Standard Class":4.0,"Second Class":2.0,"First Class":1.0,"Same Day":0.0}

class ShipmentRiskService:
    def __init__(self,registry):self.registry=registry
    def predict(self,record,*,domain_eligible=False,request_id=None):
        supplied_id=request_id;request_id=str(uuid4())
        try:
            request_id=request_identifier(supplied_id)
            eligibility(domain_eligible);bundle=self.registry._get("dataco_risk")
            clean,order_id,ignored=shipment_record(record,bundle.metadata["feature_spec"])
            frame=feature_frame([clean],bundle.metadata["feature_spec"])
            model=bundle.model;raw=model.predict_proba(frame)[0];reasons=[];warnings=[]
            encoder=model.named_steps["features"].named_transformers_["categorical"].named_steps["encode"]
            categories=set(str(v) for v in encoder.categories_[0])
            if clean["shipping_mode"] not in categories:reasons.append("UNSEEN_SHIPPING_MODE")
            elif OBSERVED_SCHEDULE.get(clean["shipping_mode"])!=clean["scheduled_shipping_days"]:reasons.append("SHIPMENT_SCHEDULE_OUTSIDE_OBSERVED_SUPPORT")
            if ignored:warnings.append("Additional input fields were excluded from model features")
            positive=bundle.classes.index(bundle.entry["positive_label"])
            explanation=linear_explanation(bundle,frame,positive)
            result=decision(bundle,raw,domain_eligible,self.registry.review_policy,reasons,warnings,explanation,{
                "order_id":order_id,"target":"Late_delivery_risk","prediction_cutoff":"order_creation","model_inputs":clean,"ignored_input_fields":list(ignored),
                "meaning":"Historical recorded shipment-delay risk; not a verified disaster-exposure or intervention-benefit estimate",
                "verification_status":"unverified_report","shipment_exposure":"unknown",
            }).to_dict()
            result["details"]["late_risk_probability"]=result["calibrated_probabilities"][str(bundle.entry["positive_label"])]
            return ServiceResponse("shipment_risk",request_id,"ok" if result["status"]=="predicted" else "review_required",result)
        except ServiceFault as e:return failed("shipment_risk",request_id,e)
        except Exception:return failed("shipment_risk",request_id,ServiceFault("PREDICTION_FAILED","Shipment-risk inference failed; no result was accepted"))
