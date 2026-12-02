"""Acyclic LangGraph intelligence/knowledge/planning workflow with bounded service tools."""
from copy import deepcopy
from pathlib import Path
from importlib.metadata import version
from time import perf_counter
from uuid import uuid4
import hashlib,json
from langgraph.graph import StateGraph,START,END
from langsmith import tracing_context
from chainshield.services.types import ServiceResponse,ServiceFault,ServiceError,failed
from chainshield.services.validation import request_identifier
from chainshield.knowledge.generation import finite_copy
from .schemas import WorkflowState,validate_request
from .tools import WorkflowTools
CONFIG="configs/agents/workflow.v1.json"
EXPECTED={"schema_version":1,"workflow_version":"bounded-agents-v1","engine":"langgraph","langgraph_version":"1.2.24","max_graph_steps":10,"max_incidents":2,"max_request_characters":100000,"automatic_retries":0,"checkpointer_enabled":False,"external_tracing_enabled":False,"action_execution_enabled":False,"generation_default":False}

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()).hexdigest()
def snapshot(value):return finite_copy(value.to_dict()) if value is not None else None

class ChainShieldWorkflow:
    """Trusted wiring only. No caller-supplied state, callbacks, provider or resume token.

    These are bounded role-based agents; the language model may draft guidance,
    never select arbitrary tools, edit predictions, verify exposure or execute actions.
    """
    def __init__(self,root,*,tools=None):
        self.root=Path(root).resolve()
        try:
            raw=(self.root/CONFIG).read_bytes();config=json.loads(raw)
            if config!=EXPECTED or any(type(config[k]) is not type(v) for k,v in EXPECTED.items()):raise ValueError("policy")
            if version("langgraph")!=config["langgraph_version"]:raise ValueError("dependency")
        except Exception:raise ServiceFault("WORKFLOW_CONFIG","Pinned workflow configuration/dependency unavailable or changed") from None
        self.config=config;self.config_sha256=hashlib.sha256(raw).hexdigest();self.tools=tools if tools is not None else WorkflowTools(self.root)
        graph=StateGraph(WorkflowState)
        for name,agent,fn in [("validate_input","governance",self._validate),("intelligence","intelligence",self._intelligence),("knowledge","knowledge",self._knowledge),("planning","planning",self._planning),("report","reporting",self._report),("validate_output","governance",self._validate_output)]:
            graph.add_node(name,self._node(name,agent,fn))
        graph.add_edge(START,"validate_input")
        sequence=["validate_input","intelligence","knowledge","planning","report","validate_output"]
        for current,next_node in zip(sequence,sequence[1:]):graph.add_conditional_edges(current,lambda state:"stop" if state.get("fault") else "continue",{"stop":END,"continue":next_node})
        graph.add_edge("validate_output",END)
        self._graph=graph.compile(checkpointer=None,cache=None,store=None,name="chainshield-bounded-v1")
    def close(self):self.tools.close()
    def _node(self,name,agent,fn):
        def execute(state):
            started=perf_counter();status="ok";updates={};code=None
            try:updates=fn(state);status=updates.pop("_step_status","ok")
            except ServiceFault as error:
                code=error.code;status="error";updates={"fault":{"code":error.code,"message":error.message}}
            except Exception:
                code="WORKFLOW_NODE_FAILED";status="error";updates={"fault":{"code":code,"message":"Workflow step failed safely; no automatic retry"}}
            event={"step":len(state.get("trace",[]))+1,"node":name,"agent":agent,"status":status,"failure_code":code,"milliseconds":round((perf_counter()-started)*1000,3),"automatic_retries":0}
            updates["trace"]=state.get("trace",[])+[event]
            return updates
        return execute
    def _validate(self,state):
        value=validate_request(state["request"])
        return {"request":value,"request_hash":digest(value)}
    @staticmethod
    def _errors(response,stage):
        if response is None:return []
        if response.error:return [{"stage":stage,"service":response.service,"code":response.error.code}]
        if response.status in {"invalid_input","error"} or response.result is None:return [{"stage":stage,"service":response.service,"code":"UPSTREAM_UNAVAILABLE"}]
        if response.service=="incident_analysis" and response.result.get("task_errors"):
            return [{"stage":stage,"service":response.service,"code":"DEPENDENT_TASK_UNAVAILABLE"}]
        return []
    def _intelligence(self,state):
        request=state["request"];rid=state["request_id"];errors=list(state["errors"])
        shipment=None;incidents=[]
        if request["shipment"] is not None:shipment=self.tools.shipment(request["shipment"],rid);errors+=self._errors(shipment,"intelligence")
        for item in request["incidents"]:
            value=self.tools.incident(item,rid);incidents.append(value);errors+=self._errors(value,"intelligence")
        return {"shipment":shipment,"incidents":incidents,"errors":errors,"_step_status":"partial" if errors else "ok" if shipment or incidents else "skipped"}
    def _knowledge(self,state):
        request=state["request"]
        if request["question"] is None:return {"knowledge":None,"_step_status":"skipped"}
        value=self.tools.knowledge(request["question"],request["source_scope"],state["request_id"])
        errors=state["errors"]+self._errors(value,"knowledge")
        return {"knowledge":value,"errors":errors,"_step_status":"partial" if self._errors(value,"knowledge") else "ok"}
    def _planning(self,state):
        if state["request"]["scenario"] is None:return {"scenario":None,"_step_status":"skipped"}
        value=self.tools.scenario(state["request"]["scenario"],state["request_id"]);errors=state["errors"]+self._errors(value,"planning")
        return {"scenario":value,"errors":errors,"_step_status":"partial" if self._errors(value,"planning") else "ok"}
    def _report(self,state):
        blocked=bool(state["errors"])
        response=self.tools.report(state["request"],state["request_id"],knowledge=state["knowledge"],shipment=state["shipment"],incidents=state["incidents"],scenario=state["scenario"],blocked=blocked)
        errors=state["errors"]+self._errors(response,"report")
        generation=(response.result or {}).get("generation",{})
        if generation.get("state") in {"provider_failed","rejected"}:errors.append({"stage":"report","service":"generation","code":generation.get("failure_code") or "GENERATION_UNAVAILABLE"})
        return {"report":response,"errors":errors,"generation_blocked":bool(blocked and state["request"]["generate"]),"_step_status":"partial" if errors else "review_required"}
    def _validate_output(self,state):
        report=state["report"]
        if report.error or report.result is None:raise ServiceFault("WORKFLOW_REPORT_UNAVAILABLE","No valid report available")
        value=report.result;models=value.get("model_predictions",{});incident=state["incidents"]
        if len(incident)==1:expected=snapshot(incident[0])
        elif incident:expected=snapshot(ServiceResponse("incident_analysis",state["request_id"],"review_required",{"dataset_reports":[snapshot(x) for x in incident],"taxonomies_merged":False,"joint_model":False,"shipment_exposure":"unknown","interpretation":"Separate task results; no common event or causal shipment linkage established"}))
        else:expected=None
        evidence=(state["knowledge"].result or {}).get("evidence",[]) if state["knowledge"] is not None and not state["knowledge"].error and state["knowledge"].status not in {"error","invalid_input"} else []
        checks={"request_unchanged":digest(state["request"])==state["request_hash"],"shipment_snapshot_unchanged":models.get("shipment")==snapshot(state["shipment"]),"incident_snapshots_unchanged":models.get("incidents")==expected,"scenario_snapshot_unchanged":value.get("scenario_assumptions_and_constraints")==snapshot(state["scenario"]),"retrieval_snapshot_unchanged":value.get("retrieved_guidance",{}).get("evidence")==finite_copy(evidence),"no_actions_executed":value.get("validation",{}).get("actions_executed") is False,"no_exposure_verification_claim":value.get("validation",{}).get("exposure_verified_by_report") is False}
        if not all(checks.values()):raise ServiceFault("WORKFLOW_INTEGRITY","Workflow output did not preserve its service evidence and numerical boundaries")
        return {"checks":checks,"_step_status":"review_required"}
    def invoke(self,request,*,request_id=None):
        rid=str(uuid4())
        try:
            rid=request_identifier(request_id)
            seed={"request":deepcopy(request),"request_id":rid,"trace":[],"fault":None,"shipment":None,"incidents":[],"knowledge":None,"scenario":None,"report":None,"errors":[],"checks":{},"generation_blocked":False}
            # Explicitly disable external tracing even if process tracing variables are set.
            with tracing_context(enabled=False,parent=False):
                state=self._graph.invoke(seed,config={"recursion_limit":10,"callbacks":[]})
            fault=state.get("fault")
            result={"workflow_version":self.config["workflow_version"],"engine":"langgraph","langgraph_version":self.config["langgraph_version"],"policy_sha256":self.config_sha256,"status":"stopped" if fault else "partial" if state["errors"] else "completed_requires_review","trace":state["trace"],"errors":state["errors"],"intelligence":{"shipment":snapshot(state["shipment"]),"incidents":[snapshot(x) for x in state["incidents"]]},"knowledge":snapshot(state["knowledge"]),"scenario":snapshot(state["scenario"]),"report":snapshot(state["report"]),"validation":state["checks"],"generation_blocked_by_upstream_failure":state["generation_blocked"],"provenance":{"request_sha256":state.get("request_hash"),"external_tracing":False,"automatic_retries":0,"checkpoint_persistence":False,"action_execution":False,"human_review_completed":False,"causal_shipment_link_established":False}}
            if fault:
                status="invalid_input" if fault["code"].startswith("INPUT_") else "error"
                return ServiceResponse("agent_workflow",rid,status,result=finite_copy(result),error=ServiceError(fault["code"],fault["message"]))
            return ServiceResponse("agent_workflow",rid,"review_required",result=finite_copy(result))
        except ServiceFault as error:return failed("agent_workflow",rid,error)
        except Exception:return failed("agent_workflow",rid,ServiceFault("WORKFLOW_FAILED","Workflow could not complete safely; no automatic retry"))
