"""Explicit request contract; runtime state cannot be supplied through request JSON."""
from typing import TypedDict,Any
from chainshield.services.types import ServiceFault
from chainshield.knowledge.generation import finite_copy
from chainshield.services.validation import normalize_text

class WorkflowState(TypedDict,total=False):
    request:Any
    request_id:str
    request_hash:str
    trace:list[dict]
    fault:dict|None
    shipment:Any
    incidents:list
    knowledge:Any
    scenario:Any
    report:Any
    errors:list[dict]
    checks:dict
    generation_blocked:bool

def validate_request(value):
    if not isinstance(value,dict):raise ServiceFault("INPUT_WORKFLOW","Workflow request must be an object")
    allowed={"schema_version","question","shipment","incidents","scenario","generate","public_synthetic_input_confirmed","source_scope"}
    if set(value)-allowed:raise ServiceFault("INPUT_WORKFLOW","Unsupported workflow fields; keys, prior responses, roles and execution state are not accepted")
    value=finite_copy(value,maximum=100000)
    if value.get("schema_version","1.0")!="1.0":raise ServiceFault("INPUT_VERSION","Unsupported request schema")
    value["schema_version"]="1.0"
    question=value.get("question")
    if question is not None and (not isinstance(question,str) or not question.strip() or len(question)>2000):raise ServiceFault("INPUT_QUESTION","Question must be nonempty and at most 2000 characters")
    value["question"]=question
    for k in ("generate","public_synthetic_input_confirmed"):
        if type(value.get(k,False)) is not bool:raise ServiceFault("INPUT_FLAGS","Workflow flags must be booleans")
        value[k]=value.get(k,False)
    scope=value.get("source_scope","operational_guidance")
    if not isinstance(scope,str) or scope not in {"operational_guidance","auto","project_policy","mixed"}:raise ServiceFault("INPUT_SCOPE","Unsupported source scope")
    value["source_scope"]=scope
    if value["generate"] and (question is None or not value["public_synthetic_input_confirmed"] or scope!="operational_guidance"):
        raise ServiceFault("INPUT_GENERATION_CONSENT","Generation requires a question, public/synthetic confirmation and operational guidance scope")
    shipment=value.get("shipment")
    if shipment is not None:
        if not isinstance(shipment,dict) or set(shipment)-{"record","domain_eligible"} or not isinstance(shipment.get("record"),dict):raise ServiceFault("INPUT_SHIPMENT","Shipment requires record and optional domain_eligible")
        if type(shipment.get("domain_eligible",False)) is not bool:raise ServiceFault("INPUT_ELIGIBILITY","Shipment eligibility must be boolean")
        shipment["domain_eligible"]=shipment.get("domain_eligible",False)
    value["shipment"]=shipment
    incidents=value.get("incidents",[])
    if not isinstance(incidents,list) or len(incidents)>2:raise ServiceFault("INPUT_INCIDENTS","At most one incident per dataset (two total) is supported")
    seen=set()
    for item in incidents:
        allowed={"dataset","text","domain_eligible","type_eligible","disaster_type_hint","incident_id"}
        if not isinstance(item,dict) or set(item)-allowed:raise ServiceFault("INPUT_INCIDENTS","Invalid incident fields")
        dataset=item.get("dataset")
        if not isinstance(dataset,str) or dataset not in {"india_nepal","crisismmd"} or dataset in seen:raise ServiceFault("INPUT_DATASET","Incident datasets must be distinct india_nepal/crisismmd values")
        seen.add(dataset);normalize_text(item.get("text"))
        for k in ("domain_eligible","type_eligible"):
            if type(item.get(k,False)) is not bool:raise ServiceFault("INPUT_ELIGIBILITY","Incident eligibility must be boolean")
            item[k]=item.get(k,False)
        hint=item.get("disaster_type_hint")
        if hint is not None and (not isinstance(hint,str) or not hint.strip() or len(hint)>200):raise ServiceFault("INPUT_TYPE_HINT","Invalid hazard hint")
        identifier=item.get("incident_id")
        if identifier is not None and (not isinstance(identifier,str) or not identifier.strip() or len(identifier)>200):raise ServiceFault("INPUT_INCIDENT_ID","Invalid incident identifier")
    value["incidents"]=incidents
    if value.get("scenario") is not None and not isinstance(value["scenario"],dict):raise ServiceFault("INPUT_SCENARIO","Scenario must be an object")
    value["scenario"]=value.get("scenario")
    if question is None and shipment is None and not incidents and value["scenario"] is None:raise ServiceFault("INPUT_EMPTY","Provide a question, shipment, incident or hypothetical scenario")
    return value
