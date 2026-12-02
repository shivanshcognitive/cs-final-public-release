"""Reusable prediction interfaces for verified, locally trained baseline artifacts."""
from __future__ import annotations
import json
from pathlib import Path
import joblib
import numpy as np
from .features import feature_frame
from .train import sha256


def load_verified(directory):
    directory=Path(directory)
    metadata=json.loads((directory/"metadata.json").read_text(encoding="utf-8"))
    path=directory/"model.joblib"
    if sha256(path)!=metadata["artifact_sha256"]:
        raise ValueError("Model checksum mismatch; refuse to deserialize")
    # A checksum verifies local consistency, not safety of an untrusted pickle.
    # Only application-owned, locally trained directories may be supplied.
    return joblib.load(path),metadata


def predict_order(record,directory):
    model,metadata=load_verified(directory)
    if metadata["dataset"]!="dataco":
        raise ValueError("Expected a shipment-risk artifact")
    frame=feature_frame([record],metadata["feature_spec"])
    probabilities=model.predict_proba(frame)[0]
    classes=model.classes_.tolist()
    if 1 not in classes:
        raise ValueError("Shipment risk model has no positive target")
    probability=float(probabilities[classes.index(1)])
    return {"order_id":str(record.get("order_id","")),
            "probability":probability,
            "predicted_label":int(probability>=metadata["threshold"]),
            "target":"Late_delivery_risk","model_version":metadata["model_version"],
            "prediction_cutoff":"order_creation",
            "interpretation":"Historical recorded late-risk estimate; no verified disaster exposure"}


def predict_text(text,directory,*,domain_eligible=False,min_confidence=0.6):
    if not isinstance(text,str) or not text.strip():
        raise ValueError("Nonempty text is required")
    if not isinstance(domain_eligible,bool) or not 0<=min_confidence<=1:
        raise ValueError("Invalid domain or confidence setting")
    model,metadata=load_verified(directory)
    if metadata["dataset"] not in {"india_nepal","crisismmd"}:
        raise ValueError("Expected a text-classification artifact")
    probabilities=model.predict_proba([text])[0]
    index=int(np.argmax(probabilities))
    label=str(model.classes_[index])
    score=float(probabilities[index])
    accepted=domain_eligible and score>=min_confidence
    return {
        "task":metadata["task"],"model_version":metadata["model_version"],
        "label":label if accepted else None,"candidate_label":label,"score":score,
        "status":"predicted" if accepted else "review_required",
        "reason":"" if accepted else "Domain eligibility not established" if not domain_eligible
                 else "Confidence below review threshold",
        "score_interpretation":"Uncalibrated classifier probability, not factual verification",
        "supported_labels":metadata["classes"],
        "verification_status":"unverified_report","shipment_exposure":"unknown",
    }
