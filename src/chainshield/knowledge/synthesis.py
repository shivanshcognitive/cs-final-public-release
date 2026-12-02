"""Cited draft validation. Structural checks do not establish semantic entailment."""
from __future__ import annotations
from copy import deepcopy
import re,unicodedata
from .generation import finite_copy,validate_selection
from chainshield.services.types import ServiceFault
SUPPORT={"type":"object","additionalProperties":False,"required":["citation_id","quote"],"properties":{"citation_id":{"type":"string"},"quote":{"type":"string"}}}
SCHEMA={"type":"object","additionalProperties":False,"required":["abstained","paragraphs"],"properties":{
 "abstained":{"type":"boolean"},"paragraphs":{"type":"array","maxItems":6,"items":{"type":"object","additionalProperties":False,"required":["text","supports"],"properties":{"text":{"type":"string"},"supports":{"type":"array","minItems":1,"maxItems":5,"items":SUPPORT}}}}}}
def packet(question,evidence):
    return finite_copy({"question":question,"evidence":[{k:deepcopy(e.get(k)) for k in ["citation_id","text","context_prefix","source_kind","planned_design","context_dependencies"]} for e in evidence]})
def numbers(text):
    return re.findall(r"(?<![\w])[-+]?\d+(?:[,.]\d+)*(?:\s*%)?",unicodedata.normalize("NFKC",text))
def validate_synthesis(candidate,evidence):
    if not isinstance(candidate,dict) or set(candidate)!={"abstained","paragraphs"} or type(candidate["abstained"]) is not bool:
        raise ServiceFault("SYNTHESIS_SCHEMA","Expected abstained flag and cited paragraphs")
    rows=candidate["paragraphs"]
    if not isinstance(rows,list) or len(rows)>6 or (candidate["abstained"] and rows) or (not candidate["abstained"] and not rows):
        raise ServiceFault("SYNTHESIS_SCHEMA","Abstention needs no paragraphs; a draft needs one to six")
    accepted=[];all_quotes=[];by_id={e["citation_id"]:e for e in evidence}
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"text","supports"} or not isinstance(row["text"],str) or not row["text"].strip() or len(row["text"])>2000:
            raise ServiceFault("SYNTHESIS_SCHEMA","Invalid bounded paragraph")
        supports=row["supports"]
        if not isinstance(supports,list) or not 1<=len(supports)<=5:raise ServiceFault("SYNTHESIS_SCHEMA","Each paragraph needs supporting excerpts")
        checked=validate_selection({"guidance":supports},evidence)
        permitted=set(numbers(" ".join(q["quote"] for q in checked)))
        if set(numbers(row["text"]))-permitted:
            raise ServiceFault("SYNTHESIS_NUMBER","Draft contains a number absent from its quoted support")
        normalized=unicodedata.normalize("NFKC",row["text"]).lower()
        if re.search(r"(?:risk|probability|confidence|prediction|score).{0,35}\d|\d.{0,35}(?:probability|confidence|risk score)",normalized):
            raise ServiceFault("SYNTHESIS_MODEL_NUMBER","Model quantities belong in unchanged service outputs")
        if re.search(r"\b(?:exposure is verified|shipment exposure is confirmed|caused (?:the )?shipment delay|action is authorized|execute (?:the )?payment)\b",normalized):
            raise ServiceFault("SYNTHESIS_PROTECTED_CLAIM","Protected operational claim rejected")
        accepted.append({"text":row["text"],"supports":checked,
            "contains_project_design":any(by_id[q["citation_id"]].get("planned_design") for q in checked),
            "semantic_support_verified":False})
        for q in checked:
            if q not in all_quotes:all_quotes.append(q)
    return {"abstained":candidate["abstained"],"paragraphs":deepcopy(accepted),"selected_excerpts":all_quotes,
        "draft_answer":"\n\n".join(p["text"]+" ["+", ".join(dict.fromkeys(s["citation_id"] for s in p["supports"]))+"]" for p in accepted) or None,
        "validation":{"structural_citations_valid":bool(accepted),"exact_support_quotes_valid":bool(accepted),
            "numeric_surface_check_passed":True,"semantic_support_verified":False,
            "protected_claim_check":"Limited English pattern checks, not comprehensive semantic detection"}}
class GroundedSynthesizer:
    def __init__(self,provider):
        if not callable(getattr(provider,"generate",None)):raise ValueError("Provider must implement generate(packet,schema)")
        self.provider=provider
    def generate(self,value):return self.provider.generate(deepcopy(value),deepcopy(SCHEMA))
