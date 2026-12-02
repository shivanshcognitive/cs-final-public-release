"""Trusted application service tools; no tool name/code/key is accepted from request JSON."""
from copy import deepcopy
from threading import RLock
from chainshield.services.types import ServiceResponse,ServiceFault
from chainshield.services.guidance import GuidanceService
from chainshield.knowledge.generation import finite_copy

class _RetrievedSnapshot:
    """Per-invocation snapshot produced by this workflow's knowledge tool, never user input."""
    def __init__(self,question,scope,response):self.question=question;self.scope=scope;self.response=deepcopy(response)
    def retrieve_guidance(self,question,*,source_scope,request_id):
        if question!=self.question or source_scope!=self.scope:raise ServiceFault("WORKFLOW_EVIDENCE_BINDING","Retrieval question or scope changed")
        return deepcopy(self.response)

class WorkflowTools:
    def __init__(self,root,*,registry=None,knowledge=None,provider=None,shipment_service=None,incident_service=None,scenario_service=None):
        self.root=root;self._registry=registry;self._knowledge=knowledge;self._provider=provider
        self._shipment=shipment_service;self._incidents=incident_service;self._scenario=scenario_service;self._lock=RLock()
    @classmethod
    def with_luna(cls,root,api_key,*,enable_live=False,transport=None,**kwargs):
        from chainshield.knowledge.luna_provider import load_policy,LunaProvider
        if type(enable_live) is not bool:raise ValueError("enable_live must be boolean")
        policy=load_policy(root);policy["live_enabled"]=enable_live
        return cls(root,provider=LunaProvider(policy,api_key,allow_live=enable_live,transport=transport),**kwargs)
    def close(self):
        if self._provider is not None and callable(getattr(self._provider,"close",None)):self._provider.close()
    def _models(self):
        with self._lock:
            if self._registry is None:
                from chainshield.services import ModelRegistry
                self._registry=ModelRegistry(self.root)
            return self._registry
    @staticmethod
    def checked(response,service):
        if not isinstance(response,ServiceResponse) or response.service!=service:raise ServiceFault("WORKFLOW_TOOL_RESPONSE","Unexpected service response")
        finite_copy(response.to_dict())
        if response.status not in {"ok","success","review_required","invalid_input","error"}:raise ServiceFault("WORKFLOW_TOOL_RESPONSE","Unexpected service status")
        return deepcopy(response)
    def shipment(self,value,rid):
        with self._lock:
            if self._shipment is None:
                from chainshield.services import ShipmentRiskService
                self._shipment=ShipmentRiskService(self._models())
            service=self._shipment
        return self.checked(service.predict(deepcopy(value["record"]),domain_eligible=value["domain_eligible"],request_id=rid),"shipment_risk")
    def incident(self,value,rid):
        with self._lock:
            if self._incidents is None:
                from chainshield.services import IncidentAnalysisService
                self._incidents=IncidentAnalysisService(self._models())
            service=self._incidents
        return self.checked(service.analyze(value["text"],value["dataset"],domain_eligible=value["domain_eligible"],type_eligible=value["type_eligible"],disaster_type_hint=value.get("disaster_type_hint"),incident_id=value.get("incident_id"),request_id=rid),"incident_analysis")
    def knowledge(self,question,scope,rid):
        with self._lock:
            if self._knowledge is None:
                from chainshield.knowledge.service import KnowledgeService
                self._knowledge=KnowledgeService.for_guidance(self.root)
            service=self._knowledge
        return self.checked(service.retrieve_guidance(question,source_scope=scope,request_id=rid),"knowledge_retrieval")
    def scenario(self,value,rid):
        with self._lock:
            if self._scenario is None:
                from chainshield.services import ScenarioService
                self._scenario=ScenarioService(self.root)
            service=self._scenario
        return self.checked(service.evaluate(deepcopy(value),request_id=rid),"scenario_evaluation")
    def report(self,request,rid,*,knowledge,shipment,incidents,scenario,blocked):
        question=request["question"] or "Review supplied local analyses; no external guidance was requested."
        if knowledge is None:knowledge=ServiceResponse("knowledge_retrieval",rid,"review_required",{"evidence":[],"provenance":{"query_requested":False}})
        # Reuse owned retrieval exactly once. The shared guidance service still enforces
        # public-input consent, provider policy, quote checks and raw rejection audits.
        snapshot=_RetrievedSnapshot(question,request["source_scope"],knowledge)
        service=GuidanceService(self.root,knowledge=snapshot,provider=self._provider)
        if len(incidents)==1:incident=incidents[0]
        elif incidents:
            incident=ServiceResponse("incident_analysis",rid,"review_required",{"dataset_reports":[finite_copy(x.to_dict()) for x in incidents],"taxonomies_merged":False,"joint_model":False,"shipment_exposure":"unknown","interpretation":"Separate task results; no common event or causal shipment linkage established"})
        else:incident=None
        return self.checked(service.answer(question,generate=request["generate"] and not blocked,source_scope=request["source_scope"],public_synthetic_input_confirmed=request["public_synthetic_input_confirmed"],shipment=shipment,incidents=incident,scenario=scenario,request_id=rid),"grounded_report")
