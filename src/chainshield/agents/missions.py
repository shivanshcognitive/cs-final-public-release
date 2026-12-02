"""Bounded mission coordinator with actual LangGraph steps and explicit plan approval."""
from copy import deepcopy
from typing import TypedDict
from time import perf_counter
from uuid import uuid4
import json,hashlib
from langgraph.graph import StateGraph,START,END
from langsmith import tracing_context
from chainshield.services.types import ServiceResponse,ServiceFault,ServiceError
from chainshield.knowledge.generation import finite_copy
from chainshield.agents.schemas import validate_request
from chainshield.services.incidents import STREAMS
MISSIONS=('Shipment investigation','Signal triage','Response feasibility','Prediction audit')
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def prepare_plan(mission,request,source_context):
    if mission not in MISSIONS:raise ServiceFault('MISSION_SCOPE','Choose a supported bounded mission')
    value=validate_request(deepcopy(request));context=finite_copy(source_context,maximum=10000)
    value['generate']=False;value['public_synthetic_input_confirmed']=False
    if value['shipment']:
        value['shipment']['record']={k:v for k,v in value['shipment']['record'].items() if k in {'order_id','shipping_mode','scheduled_shipping_days'}}
    if value.get('scenario'):
        value['scenario'].get('original',{}).pop('recorded_outcome',None)
    if mission=='Signal triage':value['shipment']=None;value['scenario']=None
    elif mission=='Response feasibility':value['shipment']=None;value['incidents']=[]
    elif mission=='Prediction audit':value['question']=None;value['scenario']=None
    if mission=='Shipment investigation' and not value['shipment']:raise ServiceFault('MISSION_INPUT','Shipment investigation requires an order')
    if mission=='Signal triage' and not value['incidents']:raise ServiceFault('MISSION_INPUT','Signal triage requires selected messages')
    if mission=='Response feasibility' and not value['scenario']:raise ServiceFault('MISSION_INPUT','Response feasibility requires a hypothetical action set')
    if mission=='Prediction audit' and not value['shipment'] and not value['incidents']:raise ServiceFault('MISSION_INPUT','Prediction audit requires model inputs')
    tools=[]
    if value['shipment']:tools.append({'tool':'ShipmentRiskService','model_tasks':['dataco_risk'],'purpose':'Historical shipment estimate; no recorded outcome input'})
    for row in value['incidents']:tools.append({'tool':'IncidentAnalysisService','dataset':row['dataset'],'model_tasks':list(STREAMS[row['dataset']]),'purpose':'Separate task classifications; guards may leave unsupported tasks unexecuted'})
    if value['question']:tools.append({'tool':'KnowledgeService','purpose':'Pinned public guidance retrieval; no generation'})
    if value['scenario']:tools.append({'tool':'ScenarioService','purpose':'Exact hypothetical budget and prerequisite checks'})
    tools.append({'tool':'GroundedReportService / integrity checks','purpose':'Preserve numerical/service snapshots; expose review requirements'})
    plan={'mission':mission,'planner':'bounded rule-based LangGraph coordinator','source_context':context,'execution_request':value,'tools':tools,'recorded_labels_supplied_to_tools':False,'external_actions':False,'paid_generation':False}
    return {**plan,'plan_sha256':digest(plan)}

def compare_references(execution,refs):
    rows=[];value=execution.get('result') or {};intel=value.get('intelligence',{})
    ship=(intel.get('shipment') or {}).get('result') or {}
    if 'dataco_risk' in refs.get('shipment',{}) and ship.get('raw_label') is not None:
        observed=refs['shipment']['dataco_risk'];rows.append({'task':'dataco_risk','source_record':'selected order','recorded_label':observed,'raw_prediction':ship['raw_label'],'match':str(observed)==str(ship['raw_label']),'model_review_state':ship.get('status'),'scope':'selected development example, not a new accuracy estimate'})
    for response in intel.get('incidents',[]):
        item=response.get('result') or {};reference=refs.get('incidents',{}).get(item.get('incident_id'))
        if not reference:continue
        if item.get('dataset')!=reference['dataset']:raise ServiceFault('MISSION_REFERENCE','Reference dataset does not match prediction')
        for model,observed in reference['labels'].items():
            prediction=item.get('tasks',{}).get(model,{})
            if observed is not None and prediction.get('raw_label') is not None:rows.append({'task':model,'source_record':item['incident_id'],'recorded_label':observed,'raw_prediction':prediction['raw_label'],'match':str(observed)==str(prediction['raw_label']),'model_review_state':prediction.get('status'),'scope':'source annotation, not verified event truth'})
    return rows

class MissionState(TypedDict,total=False):
    plan:dict
    approved_hash:str
    references:dict
    trace:list
    execution:dict
    comparisons:list
    briefing:list
    next_actions:list
    fault:dict|None

class MissionWorkflow:
    def __init__(self,workflow):
        self.workflow=workflow;graph=StateGraph(MissionState)
        for name,role,fn in [('confirm_plan','Coordinator',self._confirm),('execute_tools','Investigation agents',self._execute),('validate_and_compare','Evidence reviewer',self._review),('brief_operator','Briefing agent',self._brief),('next_review_actions','Review coordinator',self._next)]:graph.add_node(name,self._node(name,role,fn))
        graph.add_edge(START,'confirm_plan');seq=['confirm_plan','execute_tools','validate_and_compare','brief_operator','next_review_actions']
        for a,b in zip(seq,seq[1:]):graph.add_conditional_edges(a,lambda state:'stop' if state.get('fault') else 'continue',{'stop':END,'continue':b})
        graph.add_edge(seq[-1],END);self.graph=graph.compile(checkpointer=None,store=None,cache=None)
    def _node(self,name,role,fn):
        def run(state):
            start=perf_counter();status='completed';code=None
            try:update=fn(state)
            except ServiceFault as error:update={'fault':{'code':error.code,'message':error.message}};status='stopped';code=error.code
            except Exception:update={'fault':{'code':'MISSION_STEP_FAILED','message':'Agent step could not complete safely'}};status='stopped';code='MISSION_STEP_FAILED'
            update['trace']=state['trace']+[{'node':name,'agent':role,'status':status,'failure_code':code,'milliseconds':round((perf_counter()-start)*1000,3)}];return update
        return run
    def _confirm(self,state):
        plan=state['plan'];expected=prepare_plan(plan['mission'],plan['execution_request'],plan['source_context'])
        if expected!=plan or state['approved_hash']!=plan['plan_sha256']:raise ServiceFault('MISSION_APPROVAL','The current plan must be explicitly approved; changed inputs require new approval')
        return {}
    def _execute(self,state):return {'execution':self.workflow.invoke(deepcopy(state['plan']['execution_request'])).to_dict()}
    def _review(self,state):
        execution=state['execution']
        if execution.get('error'):return {'comparisons':[]}
        checks=(execution.get('result') or {}).get('validation',{})
        if not checks or not all(checks.values()):raise ServiceFault('MISSION_INTEGRITY','Underlying workflow integrity checks did not pass')
        return {'comparisons':compare_references(execution,state['references'])}
    def _brief(self,state):
        value=state['execution'].get('result') or {};intel=value.get('intelligence',{});ship=(intel.get('shipment') or {}).get('result') or {};risk=ship.get('details',{}).get('late_risk_probability');rows=[]
        if risk is not None:rows.append({'finding':f'Historical late-risk estimate: {risk:.1%}','source':'ShipmentRiskService / frozen model','boundary':'No incident-based adjustment or causal benefit claim'})
        for response in intel.get('incidents',[]):
            result=response.get('result') or {};rows.append({'finding':str(result.get('dataset'))+': '+str(len(result.get('tasks',{})))+' task outputs retained','source':'IncidentAnalysisService','boundary':'Source annotations and model confidence do not verify an event'})
        evidence=((value.get('knowledge') or {}).get('result') or {}).get('evidence',[])
        if evidence:rows.append({'finding':str(len(evidence))+' guidance excerpts retrieved','source':'Pinned KnowledgeService','boundary':'Applicability and source completeness require review'})
        scenario=(value.get('scenario') or {}).get('result')
        if scenario:rows.append({'finding':'Requested hypothetical action set '+('meets' if scenario['requested_bundle']['permitted'] else 'does not meet')+' constraints','source':'ScenarioService / exact-decimal checks','boundary':'No real approval or action execution'})
        if not rows:rows.append({'finding':'No accepted findings available; inspect the retained errors','source':'Workflow response','boundary':'No substitute answer fabricated'})
        return {'briefing':rows}
    def _next(self,state):
        actions=['Review the model and source limitations before operational use','Corroborate any shipment-to-incident association independently']
        result=state['execution'].get('result') or {};scenario=(result.get('scenario') or {}).get('result')
        if scenario and not scenario['requested_bundle']['permitted']:actions.append('Resolve the recorded hypothetical budget/prerequisite failures before comparing eligible options')
        if state.get('comparisons'):actions.append('Inspect reference mismatches as selected-example diagnostics; do not tune on final tests')
        if state['execution'].get('error') or result.get('errors'):actions.insert(0,'Resolve failed tool results; valid independent findings remain separate')
        return {'next_actions':actions}
    def invoke(self,plan,approved_hash,*,references=None,observer=None):
        seed={'plan':finite_copy(plan),'approved_hash':approved_hash,'references':finite_copy(references or {},maximum=50000),'trace':[],'execution':{},'comparisons':[],'briefing':[],'next_actions':[],'fault':None};state=deepcopy(seed)
        try:
            with tracing_context(enabled=False,parent=False):
                for update in self.graph.stream(seed,config={'recursion_limit':10,'callbacks':[]},stream_mode='updates'):
                    for name,value in update.items():state.update(value)
                    if observer:observer(name,deepcopy(state['trace']))
            fault=state.get('fault');execution=state['execution'];partial=bool(execution.get('error') or (execution.get('result') or {}).get('errors'))
            result={'mission':plan['mission'],'plan':plan,'agent_trace':state['trace'],'execution':execution,'reference_comparisons':state['comparisons'],'briefing':state['briefing'],'next_review_actions':state['next_actions'],'status':'stopped' if fault else 'partial' if partial else 'completed_requires_review','provenance':{'plan_sha256':plan['plan_sha256'],'planner':'bounded rule-based, not unrestricted LLM autonomy','reference_comparison_after_inference':True,'reference_labels_in_tool_inputs':False,'actions_executed':False,'external_tracing':False,'human_semantic_review_completed':False}}
            return ServiceResponse('agent_mission',str(uuid4()),'error' if fault else 'review_required',result=finite_copy(result,maximum=900000),error=ServiceError(fault['code'],fault['message']) if fault else None)
        except Exception:return ServiceResponse('agent_mission',str(uuid4()),'error',error=ServiceError('MISSION_FAILED','Mission could not complete safely; no automatic retry'))
