"""Owner-run exact-request route diagnostic. Terminal output only; no app/model writes."""
from pathlib import Path
import sys,json,re,math,argparse,getpass
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
import httpx
from chainshield.agents.reviewer.provider import SessionProvider,function_decision
from chainshield.knowledge.providers import ENDPOINT,strict_json,response_diagnostics,error_category
from chainshield.knowledge.luna_provider import KEY_ENDPOINT,key_budget
from chainshield.services.types import ServiceFault
MODEL='openai/gpt-6-luna'
OBJECTIVE='Assess the selected shipment and both incident messages. Retrieve applicable logistics guidance, check the declared response constraints, and identify missing information before a response is chosen. Treat the message associations as hypothetical.'

class PayloadCaptured(Exception):pass
class ResponseLimit(Exception):pass

def request_packet(root):
 cases=json.loads((Path(root)/'data/value-release/walkthroughs.json').read_text(encoding='utf-8'))['cases'];case=next(c for c in cases if c['id']=='CASE-02')
 incidents=[{k:m[k] for k in ['id','dataset','type_eligible']} for m in case['messages']]
 from chainshield.agents.reviewer.engine import incident_options
 return {'objective':OBJECTIVE,'selected_orders':[case['order_id']],'selected_incidents':incident_options(incidents),'user_proposed_associations':{case['order_id']:[m['id'] for m in incidents]},'scenario_available':True,'prior_brief':'','tools_available':['ask_user','finish','search_orders','shipment','search_incidents','incident','knowledge','scenario'],'evidence':[],'steps_remaining':6}

def capture_app_payload(packet):
 """Capture the installed adapter's actual payload using in-process MockTransport."""
 captured={}
 def handler(request):
  if request.method=='GET' and str(request.url)==KEY_ENDPOINT:return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.5,'limit_reset':None}})
  if request.method=='POST' and str(request.url)==ENDPOINT:captured.update(json.loads(request.content));raise PayloadCaptured()
  raise ValueError('Unexpected application endpoint')
 provider=SessionProvider('diagnostic-local-placeholder',MODEL,{'attempts':0},transport=httpx.MockTransport(handler))
 try:provider.decide(packet,confirmed=True)
 except PayloadCaptured:pass
 finally:provider.close()
 if not captured:raise RuntimeError('Application did not create a request')
 return captured

def redacted_text(value,key,maximum=2500):
 if not isinstance(value,str):return None
 if key:value=value.replace(key,'[REDACTED]')
 value=re.sub(r'(?:sk-or-v1-[A-Za-z0-9_-]{12,}|sk-[A-Za-z0-9_-]{24,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})','[REDACTED]',value)
 value=re.sub(r'(?i)\bBearer\s+[^\s"\x27]+','Bearer [REDACTED]',value)
 value=''.join(c if ord(c)>=32 or c in '\n\r\t' else '?' for c in value)
 return value[:maximum]+(' [truncated]' if len(value)>maximum else '')

def safe_error(data,status,key):
 out={'category':error_category(data,status)}
 error=data.get('error') if isinstance(data,dict) else None
 if not isinstance(error,dict):return out
 code=error.get('code')
 if type(code) is int:out['error_code']=code
 elif isinstance(code,str):out['error_code']=redacted_text(code,key,120)
 message=redacted_text(error.get('message'),key)
 if message is not None:out['error_message']=message
 metadata=error.get('metadata')
 if isinstance(metadata,dict):
  provider=redacted_text(metadata.get('provider_name'),key,120)
  if provider is not None:out['upstream_provider']=provider
  raw=metadata.get('raw')
  if isinstance(raw,str):
   try:
    parsed=strict_json(raw);nested=parsed.get('error',{}) if isinstance(parsed,dict) else {};raw=nested.get('message') if isinstance(nested,dict) else None
   except (ValueError,TypeError,RecursionError):pass
   upstream=redacted_text(raw,key)
   if upstream is not None:out['upstream_error_message']=upstream
 return out

def read_response(client,method,url,**kwargs):
 with client.stream(method,url,**kwargs) as response:
  content=bytearray()
  for block in response.iter_bytes():
   content.extend(block)
   if len(content)>131072:raise ResponseLimit()
  try:data=strict_json(content.decode('utf-8'));parsed=True
  except (ValueError,UnicodeError,TypeError,RecursionError):data={};parsed=False
  return response.status_code,data,parsed

def diagnose(root,key,*,approve_live=False,transport=None,progress=lambda message:None):
 report={'model':MODEL,'inference_requests':0,'requests':[],'retries':0,'key_saved':False,'files_written':False,'application_changed':False}
 if approve_live is not True:return {**report,'state':'not_approved_no_requests'}
 if transport is not None and not isinstance(transport,httpx.MockTransport):raise ValueError('Only MockTransport may be injected')
 if not isinstance(key,str) or not 16<=len(key)<=512 or any(ord(c)<33 or ord(c)>126 for c in key):return {**report,'state':'invalid_key_no_requests'}
 payload=capture_app_payload(request_packet(root))
 report['request_contract']={'function':payload.get('tool_choice',{}).get('function',{}).get('name'),'parallel_tool_calls':payload.get('parallel_tool_calls'),'require_parameters':payload.get('provider',{}).get('require_parameters'),'data_collection':payload.get('provider',{}).get('data_collection'),'allow_fallbacks':payload.get('provider',{}).get('allow_fallbacks'),'max_tokens':payload.get('max_tokens'),'reasoning':payload.get('reasoning'),'max_price':payload.get('provider',{}).get('max_price')}
 stage='key_preflight'
 try:
  with httpx.Client(headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},timeout=60,transport=transport,trust_env=False,follow_redirects=False) as client:
   progress('Checking key limit; no inference yet.');report['requests'].append({'stage':stage,'method':'GET'})
   status,data,parsed=read_response(client,'GET',KEY_ENDPOINT)
   if status!=200:return {**report,'state':'http_failed','request_stage':stage,'http_status':status,**safe_error(data,status,key)}
   if not parsed:return {**report,'state':'malformed_response','request_stage':stage,'http_status':status}
   try:report['key_budget']=key_budget(data.get('data'))
   except ServiceFault as error:return {**report,'state':'budget_rejected','request_stage':stage,'failure_code':error.code,'message':error.message}
   stage='chat_completion';report['requests'].append({'stage':stage,'method':'POST'});report['inference_requests']=1
   progress('Sending ONE exact application request; timeout 60 seconds; no retry.')
   status,data,parsed=read_response(client,'POST',ENDPOINT,json=payload)
   if status!=200:return {**report,'state':'http_failed','request_stage':stage,'http_status':status,**safe_error(data,status,key)}
   if not parsed:return {**report,'state':'malformed_response','request_stage':stage,'http_status':status}
   diagnostics=response_diagnostics(data,status);report['provider_diagnostics']=diagnostics
   cost=diagnostics.get('reported_cost_usd')
   if type(cost) not in (int,float) or not math.isfinite(cost) or cost<0 or cost>.01:return {**report,'state':'usage_or_cost_review_required','request_stage':stage}
   choices=data.get('choices');returned=data.get('model','')
   if not isinstance(returned,str) or not (returned==MODEL or returned.startswith(MODEL+'-')):return {**report,'state':'model_mismatch','request_stage':stage}
   if not isinstance(choices,list) or len(choices)!=1 or not isinstance(choices[0],dict):return {**report,'state':'invalid_completion','request_stage':stage}
   choice=choices[0];message=choice.get('message')
   if choice.get('finish_reason') not in {'stop','tool_calls'} or choice.get('error') or not isinstance(message,dict) or message.get('refusal'):return {**report,'state':'incomplete_completion','request_stage':stage}
   try:decision=function_decision(message,diagnostics)
   except ServiceFault as error:return {**report,'state':'decision_rejected','request_stage':stage,'failure_code':error.code,'provider_diagnostics':getattr(error,'diagnostics',diagnostics)}
   return {**report,'state':'native_function_decision_received','request_stage':stage,'selected_action':decision['tool'],'tools_executed':False}
 except httpx.TimeoutException:return {**report,'state':'timeout','request_stage':stage}
 except httpx.HTTPError:return {**report,'state':'network_failed','request_stage':stage}
 except ResponseLimit:return {**report,'state':'response_limit','request_stage':stage}
 finally:key=''

def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--approve-live',action='store_true',help='Explicitly authorize key preflight and at most one paid inference request');args=parser.parse_args(argv)
 if not args.approve_live:
  print('No network requests made. Use --approve-live only when ready for one capped diagnostic request.');return 2
 print('Local route diagnostic: no deployment or file changes; one key preflight and at most ONE inference request. Dedicated key must have a non-resetting cap at most USD 0.50 and at least USD 0.01 remaining. Enter the key once; input is hidden.')
 key=getpass.getpass('OpenRouter key (hidden): ')
 try:report=diagnose(ROOT,key,approve_live=True,progress=lambda text:print(text,flush=True))
 finally:key=''
 print(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False));return 0
if __name__=='__main__':raise SystemExit(main())