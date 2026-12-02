"""Deterministic hypothetical action eligibility; no prediction, optimization or external execution."""
from __future__ import annotations
from copy import deepcopy
from decimal import Decimal
import hashlib,itertools,json,re
from pathlib import Path
from uuid import uuid4
from .types import ServiceResponse,ServiceFault,failed
CATALOG="configs/scenarios/action-catalog.v1.json"
def money(value,name):
    if isinstance(value,bool) or not isinstance(value,(str,int,float,Decimal)):raise ServiceFault("INPUT_MONEY",name+" must be a finite nonnegative amount with at most two decimals")
    text=str(value)
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?",text):raise ServiceFault("INPUT_MONEY",name+" must be nonnegative, at most12 integer digits and two decimals")
    amount=Decimal(text)
    if not amount.is_finite():raise ServiceFault("INPUT_MONEY",name+" must be finite")
    return amount.quantize(Decimal("0.01"))
def members(value,name,allowed):
    if not isinstance(value,list) or any(not isinstance(x,str) or x not in allowed for x in value) or len(value)!=len(set(value)):raise ServiceFault("INPUT_VALUES",name+" must contain unique supported strings")
    return value
def json_copy(value,name,max_chars=100000):
    if not isinstance(value,dict):raise ServiceFault("INPUT_OBJECT",name+" must be an object")
    def check(x):
        if isinstance(x,dict):
            if any(not isinstance(k,str) for k in x):raise ValueError("Non-string key")
            for v in x.values():check(v)
        elif isinstance(x,list):
            for v in x:check(v)
        elif x is not None and not isinstance(x,(str,bool,int,float)):raise ValueError("Unsupported JSON value")
    try:
        check(value);text=json.dumps(value,allow_nan=False)
        if len(text)>max_chars:raise ValueError("Too large")
    except (TypeError,ValueError,RecursionError):raise ServiceFault("INPUT_OBJECT",name+" must be bounded finite JSON")
    return deepcopy(value)
class ScenarioService:
    """Caller declarations remain hypothetical. Optional verifier is trusted application code, never request data."""
    def __init__(self,root,*,exposure_verifier=None):
        self.root=Path(root).resolve();self.path=(self.root/CATALOG).resolve()
        if self.root not in self.path.parents:raise ServiceFault("SCENARIO_PATH","Catalog outside project")
        raw=self.path.read_bytes();self._hash=hashlib.sha256(raw).hexdigest()
        self.catalog=json.loads(raw.decode("utf-8"))
        c=self.catalog
        if c.get("schema_version")!=1 or c.get("catalog_id")!="academic-actions-v1" or c.get("hypothetical") is not True or c.get("currency")!="INR":raise ServiceFault("SCENARIO_CATALOG","Unexpected hypothetical catalog")
        expected={"MONITOR":("0.00",[],[]),"CARRIER_CONFIRMATION":("250.00",[],["carrier"]),"EXPEDITED_REVIEW":("500.00",["operations"],[]),"ALTERNATIVE_QUOTE":("1000.00",[],["provider"])}
        actions=c.get("actions",[])
        if len(actions)!=4 or len({a.get("id") for a in actions})!=4 or {a.get("id") for a in actions}!=set(expected):raise ServiceFault("SCENARIO_CATALOG","Expected four approved illustrative actions")
        for a in actions:
            if (a["assumed_cost_inr"],a["required_approvals"],a["required_contacts"])!=expected[a["id"]]:raise ServiceFault("SCENARIO_CATALOG","Illustrative policy changed; new revision required")
            money(a["assumed_cost_inr"],"catalog cost")
        source=(self.root/c["source"]).resolve()
        if self.root not in source.parents or hashlib.sha256(source.read_bytes()).hexdigest()!=c["source_sha256"]:raise ServiceFault("SCENARIO_SOURCE","Proposal source binding differs")
        self._catalog=deepcopy(c);self._actions={a["id"]:deepcopy(a) for a in actions}
        self._verifier=exposure_verifier
        if exposure_verifier is not None and not callable(exposure_verifier):raise ValueError("exposure_verifier must be application callable")
    def _unchanged(self):
        try:actual=hashlib.sha256(self.path.read_bytes()).hexdigest()
        except OSError:raise ServiceFault("SCENARIO_CATALOG_MISSING","Pinned catalog missing")
        if actual!=self._hash:raise ServiceFault("SCENARIO_CATALOG_CHANGED","Catalog changed; construct a separately reviewed service revision")
    def _decision(self,ids,budget,approvals,contacts):
        cost=sum((money(self._actions[i]["assumed_cost_inr"],"cost") for i in ids),Decimal("0.00"))
        reasons=[]
        if cost>budget:reasons.append("BUDGET_EXCEEDED")
        for i in ids:
            a=self._actions[i]
            reasons += ["APPROVAL_REQUIRED:"+i+":"+x for x in a["required_approvals"] if x not in approvals]
            reasons += ["CONTACT_REQUIRED:"+i+":"+x for x in a["required_contacts"] if x not in contacts]
        return {"action_ids":list(ids),"assumed_total_cost_inr":format(cost,".2f"),"permitted":not reasons,"reasons":reasons or ["WITHIN_HYPOTHETICAL_RULES"],"permission_scope":"hypothetical_eligibility_only"}
    def _exposure(self,value):
        if value is None:value={"status":"unknown"}
        if not isinstance(value,dict) or set(value)-{"status","evidence_refs","note"}:raise ServiceFault("INPUT_EXPOSURE","Unsupported exposure fields")
        status=value.get("status","unknown")
        if status not in {"unknown","user_supplied","hypothetical","independently_supported"}:raise ServiceFault("INPUT_EXPOSURE","Unknown exposure state")
        refs=value.get("evidence_refs",[])
        if not isinstance(refs,list) or len(refs)>20 or len(set(refs))!=len(refs) or any(not isinstance(x,str) or not x.strip() or len(x)>500 for x in refs):raise ServiceFault("INPUT_EXPOSURE","Evidence references must be unique bounded strings")
        note=value.get("note","")
        if not isinstance(note,str) or len(note)>2000:raise ServiceFault("INPUT_EXPOSURE","Exposure note too long/invalid")
        effective=status;verified=False;reasons=[]
        if status=="independently_supported":
            if not refs or self._verifier is None:
                effective="unknown";reasons.append("INDEPENDENT_EXPOSURE_NOT_VERIFIED")
            else:
                try:verified=self._verifier(deepcopy(value)) is True
                except Exception:reasons.append("EXPOSURE_VERIFIER_FAILED")
                if not verified:
                    effective="unknown";reasons.append("INDEPENDENT_EXPOSURE_NOT_VERIFIED")
        return {"declared_status":status,"effective_status":effective,"evidence_refs":deepcopy(refs),"note":note,
                "application_verifier_confirmed":verified,"verification_basis":"application_supplied_verifier" if verified else "not_independently_verified",
                "review_reasons":reasons,"causal_delay_proven":False}
    def evaluate(self,request,*,request_id=None):
        rid=str(uuid4()) if request_id is None else request_id
        try:
            if not isinstance(rid,str) or not rid.strip() or len(rid)>200:raise ServiceFault("INPUT_REQUEST_ID","Invalid request ID")
            self._unchanged()
            allowed={"budget_inr","currency","hypothetical","approvals","available_contacts","requested_actions","exposure","original","overrides"}
            if not isinstance(request,dict) or set(request)-allowed:raise ServiceFault("INPUT_FIELDS","Unsupported scenario request fields")
            if request.get("hypothetical") is not True:raise ServiceFault("INPUT_HYPOTHETICAL","Explicit hypothetical=true required")
            if request.get("currency","INR")!="INR":raise ServiceFault("INPUT_CURRENCY","Only INR synthetic costs supported")
            budget=money(request.get("budget_inr"),"budget_inr")
            approvals=members(request.get("approvals",[]),"approvals",{"operations"})
            contacts=members(request.get("available_contacts",[]),"available_contacts",{"carrier","provider"})
            ids=members(request.get("requested_actions",list(self._actions)),"requested_actions",set(self._actions))
            original=json_copy(request.get("original",{}),"original")
            if set(original)-{"order_id","order_date","recorded_outcome","prediction"}:raise ServiceFault("INPUT_ORIGINAL","Only order locator/date/outcome/prediction snapshots accepted")
            overrides=json_copy(request.get("overrides",{}),"overrides",10000)
            if set(overrides)-{"scenario_order_date","scenario_location","scenario_notes"} or any(not isinstance(v,str) or len(v)>2000 for v in overrides.values()):raise ServiceFault("INPUT_OVERRIDES","Only bounded scenario date/location/notes overrides accepted")
            exposure=self._exposure(request.get("exposure"))
            actions=[]
            for i in ids:
                a=self._actions[i];decision=self._decision([i],budget,approvals,contacts)
                actions.append({"action_id":i,"label":a["label"],"assumed_cost_inr":a["assumed_cost_inr"],**{k:v for k,v in decision.items() if k not in {"action_ids","assumed_total_cost_inr"}}})
            bundles=[self._decision(combo,budget,approvals,contacts) for n in range(1,len(ids)+1) for combo in itertools.combinations(ids,n)]
            requested_bundle=self._decision(ids,budget,approvals,contacts) if "requested_actions" in request else None
            result={"schema_version":"1.0","hypothetical":True,"currency":"INR","budget_inr":format(budget,".2f"),
                    "assumptions":{"approvals":deepcopy(approvals),"available_contacts":deepcopy(contacts),"source":"caller_supplied_scenario_declarations","real_authorization_verified":False},
                    "original":original,"overrides":overrides,"exposure":exposure,
                    "action_decisions":actions,"requested_bundle":requested_bundle,
                    "feasible_bundles":[b for b in bundles if b["permitted"]],"rejected_bundles":[b for b in bundles if not b["permitted"]],
                    "no_action_option_available":True,"external_actions_executed":False,"prediction_provenance_verified":False,
                    "mitigation_effect_estimated":False,"optimization_claimed":False,"generated_answer":None,
                    "review_reasons":["HYPOTHETICAL_POLICY_ONLY","ORIGINAL_PREDICTION_SNAPSHOT_NOT_AUTHENTICATED"]+exposure["review_reasons"],
                    "provenance":{"catalog_id":self._catalog["catalog_id"],"catalog_sha256":self._hash,"cost_basis":self._catalog["cost_basis"],"proposal_source":self._catalog["source"],"proposal_pdf_page":39}}
            return ServiceResponse("scenario_evaluation",rid,"review_required",result=result)
        except ServiceFault as error:return failed("scenario_evaluation",rid,error)
        except (TypeError,ValueError,KeyError,OverflowError,RecursionError):return failed("scenario_evaluation",rid,ServiceFault("INPUT_SCENARIO","Malformed scenario values"))
    def health(self):
        try:self._unchanged();return {"status":"ready_hypothetical_only","catalog_id":self._catalog["catalog_id"],"catalog_sha256":self._hash,"external_execution":False}
        except ServiceFault as error:return {"status":"error","code":error.code}
