"""Offline report assembly; numerical/service results cannot be rewritten by a selector."""
from __future__ import annotations
from copy import deepcopy
import hashlib,json
from uuid import uuid4
from .types import ServiceResponse,ServiceFault,failed
from chainshield.knowledge.generation import finite_copy,selector_packet,validate_selection

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()).hexdigest()

class GroundedReportService:
    """Assemble typed service responses. Trusted application wiring must authenticate their origin."""
    def __init__(self,*,selector=None,synthesizer=None):
        if selector is not None and synthesizer is not None:raise ValueError("Choose one generation mode")
        if synthesizer is not None and not callable(getattr(synthesizer,"generate",None)):raise ValueError("Invalid synthesizer")
        self.synthesizer=synthesizer
        if selector is not None and not callable(getattr(selector,"select",None)):
            raise ValueError("selector must implement select(packet)")
        self.selector=selector

    @staticmethod
    def _response(value,name,allowed):
        if value is None:return None
        if not isinstance(value,ServiceResponse) or value.service not in allowed:
            raise ServiceFault("INPUT_SERVICE",name+" requires the matching ServiceResponse")
        snapshot=finite_copy(value.to_dict())
        if snapshot["status"] not in {"review_required","ok","success","invalid_input","error"}:
            raise ServiceFault("INPUT_SERVICE","Unsupported upstream status")
        return snapshot

    def build(self,question,*,knowledge=None,shipment=None,incidents=None,scenario=None,request_id=None):
        rid=str(uuid4()) if request_id is None else request_id
        try:
            if not isinstance(rid,str) or not rid.strip() or len(rid)>200:
                raise ServiceFault("INPUT_REQUEST_ID","Invalid request ID")
            if not isinstance(question,str) or not question.strip() or len(question)>2000:
                raise ServiceFault("INPUT_QUESTION","Question must be nonempty and at most 2000 characters")
            sources={
                "shipment":self._response(shipment,"shipment",{"shipment_risk"}),
                "incidents":self._response(incidents,"incidents",{"incident_analysis","text_classification"}),
                "scenario":self._response(scenario,"scenario",{"scenario_evaluation"}),
                "knowledge":self._response(knowledge,"knowledge",{"knowledge_retrieval"})}
            snapshots=deepcopy(sources)
            unresolved=["RESEARCH_REVIEW_REQUIRED","INPUT_ORIGIN_REQUIRES_TRUSTED_APPLICATION_WIRING"]
            for name,value in sources.items():
                if value is None:unresolved.append(name.upper()+"_NOT_SUPPLIED")
                elif value["error"] is not None or value["result"] is None or value["status"] in {"error","invalid_input"}:
                    unresolved.append(name.upper()+"_UPSTREAM_FAILED")
            k=sources["knowledge"];evidence=[]
            if k and k["error"] is None and k["status"] not in {"error","invalid_input"} and k["result"] is not None:
                evidence=k["result"].get("evidence",[])
                if not isinstance(evidence,list) or len(evidence)>10:
                    raise ServiceFault("INPUT_EVIDENCE","Expected at most ten retrieved excerpts")
                ids=set()
                for e in evidence:
                    if not isinstance(e,dict) or not isinstance(e.get("citation_id"),str) or not e["citation_id"] or not isinstance(e.get("text"),str) or not e["text"].strip() or e["citation_id"] in ids:
                        raise ServiceFault("INPUT_EVIDENCE","Evidence needs unique citation IDs and nonempty text")
                    ids.add(e["citation_id"])
            guidance=[];generation="unavailable";failure=None;synthesis=None;provider_metadata=None;provider_diagnostics=None
            mode="cited_synthesis" if self.synthesizer is not None else "constrained_extractive_selection"
            if not evidence:
                generation="no_evidence";unresolved.append("NO_RETRIEVED_EVIDENCE")
            elif self.synthesizer is not None:
                from chainshield.knowledge.synthesis import packet,validate_synthesis
                try:
                    envelope=self.synthesizer.generate(packet(question,evidence))
                except ServiceFault as error:
                    generation="provider_failed";failure=error.code if error.code.startswith("PROVIDER_") else "GENERATION_PROVIDER_FAILED"
                    from chainshield.knowledge.providers import ProviderFailure,safe_diagnostics
                    if isinstance(error,ProviderFailure):provider_diagnostics=safe_diagnostics(error.diagnostics)
                except Exception:
                    generation="provider_failed";failure="GENERATION_PROVIDER_FAILED"
                else:
                    try:
                        envelope=finite_copy(envelope)
                        if not isinstance(envelope,dict) or set(envelope)!={"candidate","metadata"}:raise ServiceFault("SYNTHESIS_SCHEMA","Invalid synthesis envelope")
                        synthesis=validate_synthesis(envelope["candidate"],evidence)
                        provider_metadata=envelope["metadata"]
                        guidance=synthesis["selected_excerpts"]
                        generation="abstained" if synthesis["abstained"] else "draft_requires_review"
                    except ServiceFault as error:
                        generation="rejected";failure=error.code
            elif self.selector is None:
                unresolved.append("GENERATION_NOT_CONFIGURED")
            else:
                try:
                    proposal=self.selector.select(selector_packet(question,evidence))
                except Exception:
                    generation="provider_failed";failure="GENERATION_PROVIDER_FAILED"
                else:
                    try:
                        guidance=validate_selection(finite_copy(proposal),evidence)
                        generation="validated_excerpts" if guidance else "abstained"
                    except ServiceFault as error:
                        generation="rejected";failure=error.code
                if failure:unresolved.append(failure)
                if generation=="abstained":unresolved.append("NO_GUIDANCE_SELECTED")
            if failure and failure not in unresolved:unresolved.append(failure)
            if mode=="cited_synthesis":unresolved.append("GENERATED_PROSE_SEMANTIC_SUPPORT_UNVERIFIED")
            unresolved += ["SOURCE_FRESHNESS_AND_JURISDICTION_NOT_VERIFIED","EXCERPT_RELEVANCE_REQUIRES_REVIEW","NO_CAUSAL_SHIPMENT_EXPOSURE_INFERENCE"]
            if any(e.get("planned_design") for e in evidence):unresolved.append("PLANNED_DESIGN_IS_NOT_RUNTIME_CAPABILITY")
            # Selector receives only an isolated evidence packet; authoritative snapshots never enter its output schema.
            if sources!=snapshots:raise ServiceFault("REPORT_MUTATION","Authoritative snapshots changed")
            result={
                "question":question,"model_predictions":{"shipment":sources["shipment"],"incidents":sources["incidents"]},
                "scenario_assumptions_and_constraints":sources["scenario"],
                "retrieved_guidance":{"evidence":evidence,"selected_excerpts":guidance,"retrieval_response":k},
                "generation":{"state":generation,"mode":mode,"provider_configured":self.selector is not None or self.synthesizer is not None,
                              "failure_code":failure,"free_form_answer":synthesis["draft_answer"] if synthesis else None,"synthesis":synthesis,"provider_metadata":provider_metadata,"provider_diagnostics":provider_diagnostics,"live_provider_evaluated":False},
                "validation":{"numerical_snapshots_unchanged":True,"input_sha256":{n:digest(v) for n,v in sources.items() if v is not None},
                              "structural_citations_valid":bool(guidance),"verbatim_source_match":bool(guidance),
                              "semantic_support_verified":False,"input_origin_authenticated":False,
                              "exposure_verified_by_report":False,"actions_executed":False},
                "unresolved_questions":list(dict.fromkeys(unresolved)),
                "review_required":True}
            return ServiceResponse("grounded_report",rid,"review_required",result=deepcopy(result))
        except ServiceFault as error:return failed("grounded_report",rid,error)
        except Exception:return failed("grounded_report",rid,ServiceFault("REPORT_FAILED","Report assembly could not complete consistently"))
