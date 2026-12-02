"""Conditional LangGraph supervisor with bounded LLM/tool feedback."""
from copy import deepcopy
from uuid import uuid4
import json,re,hashlib
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP
from typing import TypedDict
from langgraph.graph import StateGraph,START,END
from langsmith import tracing_context
from chainshield.services.types import ServiceFault
from chainshield.knowledge.generation import finite_copy
from chainshield.knowledge.reviewer.research import retrieve
from .provider import TOOLS,SCHEMA,DecisionResponseFailure,ProviderFailure,validate_decision


def tool_summary(tool,result):
 if tool=='shipment':
  rows=[]
  for item in result:
   value=item['response'].get('result') or {};rows.append({'order_id':item['id'],'late_risk_probability':value.get('details',{}).get('late_risk_probability'),'suggested_class':value.get('raw_label'),'accepted_class':value.get('label'),'review_state':value.get('status'),'review_reasons':value.get('reason_codes',[]),'exposure':'unknown'})
  return rows
 if tool=='incident':
  return [{'incident_id':item['id'],'dataset':item['dataset'],'tasks':{key:{'suggested_class':p.get('raw_label'),'accepted_class':p.get('label'),'confidence':p.get('confidence'),'status':p.get('status')} for key,p in (item['response'].get('result') or {}).get('tasks',{}).items()},'event_verified':False,'shipment_exposure':'unknown'} for item in result]
 if tool=='knowledge':
  evidence=(result['response'].get('result') or {}).get('evidence',[])
  return {'coverage':result['coverage'],'excerpts':[{'citation_id':x.get('citation_id'),'text':x.get('text','')[:1000]} for x in evidence[:3]],'semantic_support_verified':False}
 if tool=='scenario':
  value=result.get('result') or {}
  feasible=value.get('feasible_bundles',[]);rejected=value.get('rejected_bundles',[])
  return {'status':result.get('status'),'budget_inr':value.get('budget_inr'),'requested_bundle':value.get('requested_bundle'),'feasible_bundles':feasible[:16],'rejected_bundles':rejected[:16],'feasible_bundle_count':len(feasible),'rejected_bundle_count':len(rejected),'alternatives_truncated':len(feasible)>16 or len(rejected)>16,'no_action_option_available':value.get('no_action_option_available'),'interpretation':'Hypothetical feasibility only; no action authorized or executed. No-action availability is a review option, not a predicted benefit.'}
 return result

class FindingsFault(ServiceFault):
 def __init__(self,code,message,reason,index,evidence_ids=(),number=None):
  super().__init__(code,message)
  self.validation={'reason':reason,'field':'findings['+str(index)+'].text','finding_index':index,'evidence_ids':[x for x in evidence_ids if isinstance(x,str) and re.fullmatch(r'T[0-9]{2,}',x)]}
  if isinstance(number,str):self.validation['numeric_token']=number[:80]

def incident_options(incidents):
 """LLM-facing task scope; internal type_eligible never means message invalidity."""
 result=[]
 for item in incidents:
  dataset=item['dataset'];typed=dataset=='india_nepal' and item.get('type_eligible') is True
  tasks=['india_nepal_relevance','india_nepal_humanitarian'] if dataset=='india_nepal' else ['crisismmd_screening','crisismmd_humanitarian'] if dataset=='crisismmd' else []
  if typed:tasks.append('india_nepal_type')
  result.append({'id':item['id'],'dataset':dataset,'supported_tasks':tasks,'flood_earthquake_type_enabled':typed,'scope_note':'The type flag controls only India-Nepal flood/earthquake typing; it does not reject a message or disable CrisisMMD tasks.'})
 return result

PROTECTED_CLAIMS=re.compile(r'\b(exposure (?:is )?confirmed|verified shipment exposure|guaranteed|action executed|delay prevented|savings achieved)\b',re.IGNORECASE)
DENIAL_PREFIX=re.compile(
 r'(?:this|that|it) (?:is|was) not'
 r'|(?:(?:the|this|that|a) )?(?:outcome|result|benefit|delivery|response) (?:is|was) not'
 r'|(?:we|the application|the evidence|these findings) (?:do|does|did) not (?:claim|certify|establish|confirm|prove|constitute|demonstrate)(?: that)?'
 r'|(?:we|the application) cannot (?:claim|certify|establish|confirm|prove)(?: that)?'
 r'|cannot (?:claim|certify|establish|confirm|prove)(?: that)?'
 r'|(?:it|this) is not true that'
 r'|there (?:is|was) no|we have no'
 r'|(?:there is )?no (?:independent )?(?:evidence|confirmation) (?:of|for|that)'
 r'|not|no',re.IGNORECASE)
DENIAL_SUFFIX=re.compile(r'(?:(?:is|was) not|has not been) (?:established|confirmed|verified|demonstrated)',re.IGNORECASE)
CLAUSE_BREAK=r'[.!?;:]|\b(?:but|however|yet)\b'

def unsupported_operational_claim(text):
 """Conservative explicit English denials; never waive a whole finding for 'not'."""
 normalized=' '.join(text.split())
 for match in PROTECTED_CLAIMS.finditer(normalized):
  prefix=re.split(CLAUSE_BREAK,normalized[:match.start()],flags=re.IGNORECASE)[-1].strip()
  tail=re.split(CLAUSE_BREAK,normalized[match.end():],flags=re.IGNORECASE)[0].strip()
  if DENIAL_PREFIX.fullmatch(prefix) and not re.match(r'(?:only|except|unless)\b',tail,re.IGNORECASE):continue
  if not prefix and DENIAL_SUFFIX.fullmatch(tail):continue
  return match.group(0).lower()
 return None

def checked_findings(decision,evidence):
 lookup={x['id']:x for x in evidence};out=[]
 # Identity references are checked against established tool records, not numeric facts.
 established_orders=set()
 for entry in evidence:
  summary=entry.get('summary')
  if entry.get('tool')=='shipment' and isinstance(summary,list):established_orders.update(str(row['order_id']) for row in summary if isinstance(row,dict) and row.get('order_id') is not None)
  elif entry.get('tool')=='search_orders' and isinstance(summary,dict):established_orders.update(str(row['id']) for row in summary.get('returned',[]) if isinstance(row,dict) and row.get('id') is not None)
 order_reference=re.compile(r'\b(?:order|shipment)(?:\s+(?:id|number|no\.?))?\s*(?:[:#]\s*)?(?P<identifier>(?=[A-Za-z0-9_.-]*[0-9])(?:[A-Za-z0-9][A-Za-z0-9_.-]*[A-Za-z0-9]|[A-Za-z0-9]))',re.IGNORECASE)
 money_keys={'order_total','gross_sales','total_discount','assumed_total_cost_inr','assumed_cost_inr','budget_inr'}
 money_context=re.compile(r'\b(?P<label>order[ _-]+total|gross[ _-]+sales|total[ _-]+discount|(?:assumed[ _-]+)?total[ _-]+cost|(?:assumed[ _-]+)?cost|budget|INR)\s*(?:(?:is|of|was|equals|:|=)\s*)?(?:INR\s*)?(?P<amount>[0-9]+(?:,[0-9]{3})*\.[0-9]{2})(?![0-9]|\.[0-9])',re.IGNORECASE)
 def normal(value):
  try:return Decimal(str(value).replace(',','')).normalize()
  except InvalidOperation:return None
 def facts(value,key=''):
  numbers=set();probabilities=set()
  if key in {'id','order_id','incident_id','citation_id'}:return numbers,probabilities
  if isinstance(value,dict):
   for k,v in value.items():
    n,p=facts(v,k);numbers.update(n);probabilities.update(p)
  elif isinstance(value,list):
   for v in value:
    n,p=facts(v,key);numbers.update(n);probabilities.update(p)
  elif type(value) in (int,float):
   numbers.add(normal(value))
   if 'probability' in key or 'confidence' in key:probabilities.add(normal(value))
  elif isinstance(value,str):
   numbers.update(normal(x) for x in re.findall(r'(?<![A-Za-z])\d+(?:\.\d+)?',value))
  return numbers,probabilities
 def monetary_facts(value,key=''):
  result={}
  if isinstance(value,dict):
   for k,v in value.items():
    for name,amounts in monetary_facts(v,k).items():result.setdefault(name,set()).update(amounts)
  elif isinstance(value,list):
   for v in value:
    for name,amounts in monetary_facts(v,key).items():result.setdefault(name,set()).update(amounts)
  elif key in money_keys and type(value) in (str,int,float):
   amount=normal(value)
   if amount is not None and amount.is_finite():
    try:result[key]={amount.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)}
    except InvalidOperation:pass
  return result
 for finding_index,item in enumerate(decision['findings']):
  if any(key not in lookup for key in item['evidence_ids']):raise FindingsFault('AGENT_CITATION','A finding cites unavailable tool evidence','unavailable_evidence',finding_index,item['evidence_ids'])
  text=item['text'];numbers,probabilities=facts([lookup[key]['summary'] for key in item['evidence_ids']])
  inline=set(re.findall(r'(?<![A-Za-z0-9_])T[0-9]{2,}(?![A-Za-z0-9_])',text))
  if not inline<=set(item['evidence_ids']):raise FindingsFault('AGENT_CITATION','An inline evidence reference is not cited by this finding','uncited_inline_evidence',finding_index,item['evidence_ids'])
  numeric_text=text
  for citation in inline:numeric_text=re.sub(r'(?<![A-Za-z0-9_])'+re.escape(citation)+r'(?![A-Za-z0-9_])',' ',numeric_text)
  # Mask only the identifier token after validating an explicit order/shipment reference.
  def mask_order(match):
   identifier=match.group('identifier')
   if identifier not in established_orders:raise FindingsFault('AGENT_NUMBER','A finding references an unestablished order','unknown_order_reference',finding_index,item['evidence_ids'],identifier)
   start=match.start('identifier')-match.start();return match.group(0)[:start]+' '*len(identifier)
  numeric_text=order_reference.sub(mask_order,numeric_text)
  cited_money=monetary_facts([lookup[key]['summary'] for key in item['evidence_ids']]);rounded_spans=set()
  for match in money_context.finditer(numeric_text):
   label=re.sub(r'[ _-]+',' ',match.group('label').lower())
   keys={'order total':{'order_total'},'gross sales':{'gross_sales'},'total discount':{'total_discount'},'budget':{'budget_inr'}}.get(label,{'assumed_total_cost_inr','assumed_cost_inr','budget_inr'} if label=='inr' else {'assumed_total_cost_inr','assumed_cost_inr'})
   if any(normal(match.group('amount')) in cited_money.get(key,set()) for key in keys):rounded_spans.add(match.span('amount'))
  for numeric_match in re.finditer(r'(?<![A-Za-z])([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)(%)?',numeric_text):
   token,percent=numeric_match.groups()
   value=normal(token)
   if percent:
    if not any(abs(value/100-p)<=Decimal('0.0005') for p in probabilities):raise FindingsFault('AGENT_NUMBER','A finding introduces an unsupported percentage','unsupported_percentage',finding_index,item['evidence_ids'],token)
   elif value not in numbers and numeric_match.span(1) not in rounded_spans:raise FindingsFault('AGENT_NUMBER','A finding introduces an unsupported number; tool results retained','unsupported_number',finding_index,item['evidence_ids'],token)
  claim=unsupported_operational_claim(text)
  if claim:
   error=FindingsFault('AGENT_CLAIM','Unsupported operational claim rejected','unsupported_operational_claim',finding_index,item['evidence_ids'])
   error.validation['claim_pattern']=claim
   raise error
  out.append(item)
 return out

class State(TypedDict,total=False):
 objective:str
 decision:dict
 evidence:list
 trace:list
 steps:int
 status:str
 error:dict
 findings:list
 next_steps:list
 question:str
 context:dict

class Investigation:
 def __init__(self,runtime,catalog,provider,authorize=lambda action:None,on_progress=None):
  self.runtime=runtime;self.catalog=catalog;self.provider=provider;self.authorize=authorize;self.progress=on_progress or (lambda message:None)
 def allowed_tools(self,context):
  tools=['ask_user','finish']
  for action,names in [('shipment',['search_orders','shipment']),('triage',['search_incidents','incident']),('retrieve',['knowledge']),('planning',['scenario'])]:
   try:
    self.authorize(action)
    if action!='planning' or context.get('scenario'):tools.extend(names)
   except ServiceFault:pass
  return tools
 def run(self,objective,context,*,confirmed=False,prior=None):
  if not isinstance(objective,str) or not objective.strip() or len(objective)>2000:raise ServiceFault('AGENT_OBJECTIVE','Describe an objective of at most 2000 characters')
  if confirmed is not True:raise ServiceFault('PROVIDER_CONSENT','Confirm public/synthetic input before agent execution')
  context=finite_copy(context)
  if set(context)-{'order_ids','incidents','scenario','prior_brief','associations','user_input_domain_confirmed','source_bindings'}:raise ServiceFault('AGENT_CONTEXT','Unsupported investigation context')
  if len(context.get('order_ids',[]))>20 or len(context.get('incidents',[]))>4:raise ServiceFault('AGENT_CONTEXT','Narrow to twenty orders and four incidents')
  self.authorize('generate')
  context_sha=hashlib.sha256(json.dumps({k:v for k,v in context.items() if k!='prior_brief'},sort_keys=True).encode()).hexdigest()
  previous=deepcopy(prior.get('evidence',[])) if isinstance(prior,dict) and prior.get('context_sha256')==context_sha else []
  def decide(state):
   if state['steps']>=6:return {'status':'step_limit','next_steps':['Review retained findings; narrow the objective or continue explicitly.']}
   decision=None;diagnostics={}
   try:
    self.authorize('generate');self.progress('Agent is choosing the next investigation step')
    packet={'objective':state['objective'],'selected_orders':context.get('order_ids',[]),'selected_incidents':incident_options(context.get('incidents',[])),'user_proposed_associations':context.get('associations',{}),'scenario_available':bool(context.get('scenario')),'prior_brief':context.get('prior_brief','')[:2000],'tools_available':self.allowed_tools(context),'evidence':[{'id':x['id'],'tool':x['tool'],'summary':x['summary']} for x in state['evidence']],'steps_remaining':6-state['steps']}
    decision,diagnostics=self.provider.decide(packet,confirmed=True);decision=validate_decision(decision)
    if decision['tool'] not in packet['tools_available']:raise ServiceFault('AGENT_PERMISSION','Tool is not permitted for this role or context')
    discarded=diagnostics.get('discarded_proposed_decisions',0)
    activity=decision['reason']+(f' (Discarded {discarded} later proposal(s); next decision waits for actual tool feedback.)' if discarded else '')
    trace=state['trace']+[{'step':state['steps']+1,'activity':activity,'tool':decision['tool'],'provider':diagnostics}]
    if decision['tool']=='finish':return {'decision':decision,'trace':trace,'steps':state['steps']+1,'status':'draft_requires_review','findings':checked_findings(decision,state['evidence']),'next_steps':decision['next_steps']}
    if decision['tool']=='ask_user':
     if not decision['query'].strip():raise ServiceFault('AGENT_QUESTION','Clarification question is empty')
     return {'decision':decision,'trace':trace,'steps':state['steps']+1,'status':'awaiting_user','question':decision['query']}
    return {'decision':decision,'trace':trace,'steps':state['steps']+1,'status':'running'}
   except (DecisionResponseFailure,ProviderFailure) as error:
    failure={'code':error.code,'message':error.message,'provider_diagnostics':error.diagnostics}
    trace=state['trace']+[{'step':state['steps']+1,'activity':'Provider decision rejected; completed tool findings retained','tool':'decision_response','status':'failed','provider':error.diagnostics}]
    return {'status':'review_required','error':failure,'trace':trace,'steps':state['steps']+1}
   except ServiceFault as error:
    failure={'code':error.code,'message':error.message}
    validation=getattr(error,'validation',None)
    if isinstance(validation,dict):failure['validation']=validation
    if isinstance(decision,dict):
     capture=getattr(self.provider,'capture_validation_rejection',None)
     if callable(capture):capture(decision)
     trace=state['trace']+[{'step':state['steps']+1,'activity':'Decision rejected by '+error.code+'; completed tool findings retained','tool':decision.get('tool','decision_validation'),'status':'rejected','provider':diagnostics,'validation':validation or {}}]
     return {'status':'review_required','error':failure,'trace':trace,'steps':state['steps']+1}
    return {'status':'review_required','error':failure}
   except Exception:return {'status':'review_required','error':{'code':'AGENT_DECISION_FAILED','message':'Provider decision could not be accepted; existing tool findings retained'}}
  def execute(state):
   decision=state['decision'];tool=decision['tool'];self.progress('Running '+tool.replace('_',' '))
   try:
    result=self.execute(tool,decision,context,state['evidence']);summary=tool_summary(tool,result)
    entry={'id':'T%02d'%(len(state['evidence'])+1),'tool':tool,'summary':summary,'result':result,'request':decision}
    return {'evidence':state['evidence']+[entry]}
   except ServiceFault as error:return {'status':'review_required','error':{'code':error.code,'message':error.message}}
   except Exception:return {'status':'review_required','error':{'code':'AGENT_TOOL_FAILED','message':'Tool failed; previous findings retained'}}
  graph=StateGraph(State);graph.add_node('decide',decide);graph.add_node('execute',execute);graph.add_edge(START,'decide')
  graph.add_conditional_edges('decide',lambda s:'execute' if s['status']=='running' else END,{'execute':'execute',END:END})
  graph.add_conditional_edges('execute',lambda s:'decide' if s['status']=='running' else END,{'decide':'decide',END:END})
  initial={'objective':objective,'context':context,'evidence':previous,'trace':[],'steps':0,'status':'running','findings':[],'next_steps':[]}
  with tracing_context(enabled=False):result=graph.compile().invoke(initial,config={'recursion_limit':16})
  result['id']=str(uuid4());result['semantic_support_verified']=False;result['actions_executed']=False;result['model']=self.provider.model;result['context_sha256']=context_sha;result['reused_tool_findings']=len(previous)
  return finite_copy(result)
 def execute(self,tool,decision,context,evidence):
  action={'search_orders':'shipment','shipment':'shipment','search_incidents':'triage','incident':'triage','knowledge':'retrieve','scenario':'planning'}[tool];self.authorize(action)
  signature=lambda d:json.dumps({k:v for k,v in d.items() if k not in {'reason','findings','next_steps'}},sort_keys=True)
  if any(signature(x['request'])==signature(decision) for x in evidence):raise ServiceFault('AGENT_REPEAT','Duplicate request stopped; review prior findings')
  if tool in {'search_orders','search_incidents'}:
   ds='dataco' if tool=='search_orders' else decision['dataset']
   if ds not in (('dataco',) if tool=='search_orders' else ('india_nepal','crisismmd')):raise ServiceFault('AGENT_SCOPE','Choose the correct dataset')
   filters={k:decision[k] for k in ('partition','country','shipping_mode') if decision[k]}
   found=self.catalog.search(ds,filters,decision['query'],limit=10)
   rows=[{k:v for k,v in row.items() if k not in {'reference_labels','task_partitions','source_rows'}} for row in found['rows']]
   for row in rows:
    if 'text' in row:row['text']=row['text'][:500]
   return {'dataset':ds,'total_matching':found['total'],'returned':rows,'coverage':'First ten matching historical records, not verified exposure'}
  if tool=='shipment':
   ids=decision['order_ids'];allowed=set(context.get('order_ids',[]))
   for entry in evidence:
    if entry['tool']=='search_orders':allowed.update(row['id'] for row in entry['result']['returned'])
   if not ids or not set(ids)<=allowed:raise ServiceFault('AGENT_SELECTION','Orders must be selected or discovered')
   rows=[]
   for identifier in ids:
    item=self.catalog.get('dataco',identifier);record={'order_id':identifier,'shipping_mode':item['shipping_mode'],'scheduled_shipping_days':item['scheduled_shipping_days']}
    rows.append({'id':identifier,'response':self.runtime.shipment(record,domain_eligible=item.get('partition')!='user_supplied' or context.get('user_input_domain_confirmed') is True)})
   return rows
  if tool=='incident':
   selected={x['id']:x for x in context.get('incidents',[])}
   for entry in evidence:
    if entry['tool']=='search_incidents':selected.update({x['id']:{'id':x['id'],'dataset':entry['result']['dataset'],'type_eligible':False} for x in entry['result']['returned']})
   if not decision['incident_ids'] or not set(decision['incident_ids'])<=set(selected):raise ServiceFault('AGENT_SELECTION','Incidents must be selected or discovered')
   rows=[]
   for identifier in decision['incident_ids']:
    choice=selected[identifier];item=self.catalog.get(choice['dataset'],identifier)
    rows.append({'id':identifier,'dataset':choice['dataset'],'response':self.runtime.incident(dataset=choice['dataset'],text=item['text'],domain_eligible=item.get('partition')!='user_supplied' or context.get('user_input_domain_confirmed') is True,type_eligible=choice.get('type_eligible') is True)})
   return rows
  if tool=='knowledge':
   if not decision['query'].strip() or len(decision['query'])>2000:raise ServiceFault('AGENT_QUERY','A focused guidance question is required')
   if sum(x['tool']=='knowledge' for x in evidence)>=2:raise ServiceFault('AGENT_SEARCH_LIMIT','Two searches used; review coverage or continue explicitly')
   return retrieve(self.runtime,decision['query'])
  return self.runtime.scenario(context['scenario'])
