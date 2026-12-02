"""One retrieval/reporting path for the dashboard and agent tools; no persistence."""
from copy import deepcopy
from uuid import uuid4
from .types import ServiceResponse,ServiceFault,failed
from .reporting import GroundedReportService
from chainshield.knowledge.synthesis import GroundedSynthesizer
from chainshield.knowledge.generation import finite_copy

class GuidanceService:
    def __init__(self,root,*,knowledge=None,provider=None):
        if knowledge is None:
            from chainshield.knowledge.service import KnowledgeService
            knowledge=KnowledgeService.for_guidance(root)
        self._knowledge=knowledge;self._provider=provider
    @classmethod
    def with_luna(cls,root,api_key,*,enable_live=False,knowledge=None,transport=None):
        from chainshield.knowledge.luna_provider import load_policy,LunaProvider
        if type(enable_live) is not bool:raise ValueError("enable_live must be boolean")
        policy=load_policy(root)
        # Explicit session-only opt-in; the disabled file is never rewritten.
        policy["live_enabled"]=enable_live
        return cls(root,knowledge=knowledge,provider=LunaProvider(policy,api_key,allow_live=enable_live,transport=transport))
    def close(self):
        if self._provider is not None and callable(getattr(self._provider,"close",None)):self._provider.close()
    def answer(self,question,*,generate=False,source_scope="operational_guidance",public_synthetic_input_confirmed=False,shipment=None,incidents=None,scenario=None,request_id=None):
        rid=str(uuid4()) if request_id is None else request_id
        try:
            if not isinstance(rid,str) or not rid.strip() or len(rid)>200:raise ServiceFault("INPUT_REQUEST_ID","Invalid request identifier")
            if not isinstance(question,str) or not question.strip() or len(question)>2000:raise ServiceFault("INPUT_QUESTION","A question of at most 2000 characters is required")
            if type(generate) is not bool or type(public_synthetic_input_confirmed) is not bool:raise ServiceFault("INPUT_FLAGS","Generation/confirmation flags must be booleans")
            if source_scope not in {"auto","operational_guidance","project_policy","mixed"}:raise ServiceFault("INPUT_SCOPE","Unsupported source scope")
            knowledge=self._knowledge.retrieve_guidance(question,source_scope=source_scope,request_id=rid)
            capture={};provider=self._provider
            class RequestProvider:
                def generate(self,value,schema):
                    if not public_synthetic_input_confirmed or source_scope!="operational_guidance":
                        raise ServiceFault("PROVIDER_PUBLIC_INPUT_REQUIRED","Confirm public/synthetic input and public guidance scope before generation")
                    if provider is None:raise ServiceFault("PROVIDER_DISABLED","No session provider configured")
                    result=provider.generate(value,schema)
                    capture["envelope"]=finite_copy(result)
                    return result
            synth=GroundedSynthesizer(RequestProvider()) if generate else None
            response=GroundedReportService(synthesizer=synth).build(question,knowledge=knowledge,shipment=shipment,incidents=incidents,scenario=scenario,request_id=rid)
            if response.result is None:return response
            result=deepcopy(response.result)
            # Per-call capture retains audit even if the unchanged validator rejects output.
            result["generation_audit"]=capture.get("envelope")
            result["guidance_service"]={"version":"luna-service-v1","retrieval_owned_by_service":True,"source_scope":source_scope,"public_synthetic_input_confirmed":public_synthetic_input_confirmed,"upstream_origin_authenticated":False,"persistent_storage":False}
            return ServiceResponse(response.service,response.request_id,response.status,result=result,error=response.error,schema_version=response.schema_version)
        except ServiceFault as error:return failed("grounded_report",rid,error)
        except Exception:return failed("grounded_report",rid,ServiceFault("GUIDANCE_FAILED","Guidance request failed safely"))
