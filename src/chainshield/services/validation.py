"""Input guards are explicit; no silent truncation or eligibility inference."""
from collections.abc import Mapping
from math import isfinite
import html,re,unicodedata
from uuid import uuid4
from .types import ServiceFault

MAX_TEXT_CHARACTERS=20_000
UNSUPPORTED_HAZARD=re.compile(r"\b(?:hurricanes?|wildfires?|cyclones?|tornado(?:es|s)?|tsunamis?|landslides?|typhoons?|droughts?|volcan(?:o(?:es|s)?|ic))\b",re.IGNORECASE)
SUPPORTED_TYPES={"flood","earthquake"}

def eligibility(value,name="domain_eligible"):
    if type(value) is not bool:raise ServiceFault("INPUT_INVALID",name+" must be a boolean",(name,))
    return value

def normalize_text(text):
    if not isinstance(text,str) or not text.strip():raise ServiceFault("INPUT_INVALID","A nonempty text string is required",("text",))
    if len(text)>MAX_TEXT_CHARACTERS:raise ServiceFault("INPUT_TOO_LONG",f"Text must not exceed {MAX_TEXT_CHARACTERS} characters; no automatic truncation is applied",("text",))
    if any(ord(c)<32 and c not in "\r\n\t" for c in text):raise ServiceFault("INPUT_INVALID","Text contains unsupported control characters",("text",))
    return " ".join(unicodedata.normalize("NFC",html.unescape(text)).split())

def shipment_record(record,spec):
    if not isinstance(record,Mapping):raise ServiceFault("INPUT_INVALID","Shipment input must be an object")
    required=spec["numeric_features"]+spec["categorical_features"];missing=[k for k in required if k not in record or record[k] is None]
    if missing:raise ServiceFault("INPUT_MISSING_FEATURES","Required model fields are missing",missing)
    clean={}
    for name in spec["numeric_features"]:
        value=record[name]
        if isinstance(value,bool) or not isinstance(value,(int,float,str)):raise ServiceFault("INPUT_INVALID","Shipment numeric field has an invalid type",(name,))
        try:value=float(value)
        except (TypeError,ValueError) as e:raise ServiceFault("INPUT_INVALID","Shipment numeric field must be finite and numeric",(name,)) from e
        if not isfinite(value) or value<0:raise ServiceFault("INPUT_INVALID","Shipment numeric field must be finite and nonnegative",(name,))
        clean[name]=value
    for name in spec["categorical_features"]:
        value=record[name]
        if not isinstance(value,str) or not value.strip() or len(value)>200:raise ServiceFault("INPUT_INVALID","Shipment categorical field must be a nonempty string of at most 200 characters",(name,))
        clean[name]=value.strip()
    identifier=record.get("order_id","")
    if isinstance(identifier,bool) or not isinstance(identifier,(int,str)):raise ServiceFault("INPUT_INVALID","order_id must be a string or integer",("order_id",))
    return clean,str(identifier),tuple(sorted(str(k) for k in record if k not in required and k!="order_id"))

def type_scope(text,type_eligible,hint):
    if type(type_eligible) is not bool:raise ServiceFault("INPUT_INVALID","type_eligible must be a boolean",("type_eligible",))
    if hint is not None and (not isinstance(hint,str) or not hint.strip()):raise ServiceFault("INPUT_INVALID","disaster_type_hint must be a nonempty string or null",("disaster_type_hint",))
    hint=hint.strip().lower() if hint is not None else None
    if hint is not None and hint not in SUPPORTED_TYPES:return "unsupported",("TYPE_UNSUPPORTED",),hint
    if UNSUPPORTED_HAZARD.search(text):return "review_required",("TYPE_SCOPE_REQUIRES_REVIEW",),hint
    if not type_eligible and hint is None:return "review_required",("TYPE_ELIGIBILITY_UNKNOWN",),hint
    return None,(),hint

def request_identifier(value):
    if value is None:return str(uuid4())
    if not isinstance(value,str) or not value.strip() or len(value)>200:raise ServiceFault("INPUT_INVALID","request_id must be a nonempty string of at most 200 characters",("request_id",))
    return value.strip()
