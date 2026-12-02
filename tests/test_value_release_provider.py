"""Native one-function decision transport, strict validation and session-only inspection."""
from pathlib import Path
import sys,json,unittest,math
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import httpx
from chainshield.agents.reviewer.provider import SessionProvider,DecisionResponseFailure,FUNCTION_NAME,SCHEMA
from chainshield.agents.reviewer.engine import Investigation
from chainshield.dashboard.value_release.catalog import Catalog
from chainshield.dashboard.value_release.workspace import fresh,archive,canonical,load_archive
from chainshield.dashboard.value_release.reports import build
from test_reviewer_core import decision,FakeRuntime

def call(arguments,name=FUNCTION_NAME):return {'id':'call_test','type':'function','function':{'name':name,'arguments':arguments}}
def native(candidate):return {'content':None,'tool_calls':[call(json.dumps(candidate))]}

class NativeFunctionTests(unittest.TestCase):
 def provider(self,messages,finish='tool_calls'):
  calls=[];packets=[];remaining=iter(messages);ledger={'attempts':0,'reported_cost_usd':0.0}
  def handler(request):
   calls.append(request.method)
   if request.method=='GET':return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.5,'limit_reset':None}})
   payload=json.loads(request.content);packets.append(payload)
   return httpx.Response(200,json={'model':'test/model','choices':[{'finish_reason':finish,'message':next(remaining)}],'usage':{'prompt_tokens':100,'completion_tokens':25,'total_tokens':125,'cost':.0002}})
  provider=SessionProvider('private-test-placeholder','test/model',ledger,transport=httpx.MockTransport(handler));return provider,calls,packets
 def rejected(self,message,category,finish='tool_calls'):
  provider,calls,packets=self.provider([message],finish)
  with self.assertRaises(DecisionResponseFailure) as caught:provider.decide({},confirmed=True)
  self.assertEqual(caught.exception.diagnostics['decision_parse_category'],category);self.assertEqual(caught.exception.diagnostics['decision_transport'],'named_function_v1');self.assertEqual(calls,['GET','POST']);self.assertEqual(provider.ledger['attempts'],1);self.assertAlmostEqual(provider.ledger['reported_cost_usd'],.0002)
  return caught.exception
 def test_forced_named_function_payload_and_single_call(self):
  candidate=decision('ask_user',query='Which route?');provider,calls,packets=self.provider([native(candidate)]);value,info=provider.decide({'objective':'Investigate'},confirmed=True)
  self.assertEqual(value,candidate);payload=packets[0];self.assertEqual(payload['tool_choice'],{'type':'function','function':{'name':FUNCTION_NAME}});self.assertNotIn('parallel_tool_calls',payload);self.assertEqual(len(payload['tools']),1);self.assertEqual(payload['tools'][0]['function']['parameters'],SCHEMA);self.assertTrue(payload['tools'][0]['function']['strict']);self.assertNotIn('response_format',payload);self.assertFalse(payload['provider']['allow_fallbacks']);self.assertEqual(payload['max_tokens'],1200);self.assertEqual(info['decision_transport'],'named_function_v1');self.assertEqual(info['tool_calls_received'],1)
 def test_explanatory_content_not_used_as_instruction(self):
  candidate=decision('ask_user',query='Confirm carrier status.');message=native(candidate);message['content']='Annotations? Must output valid JSON no prose. '+json.dumps(decision('shipment',order_ids=['43813']));provider,_,_=self.provider([message]);value,_=provider.decide({},confirmed=True);self.assertEqual(value,candidate)
 def test_plain_json_content_not_executable(self):self.rejected({'content':json.dumps(decision('shipment',order_ids=['43813']))},'missing_function_call',finish='stop')
 def test_reported_three_object_plain_response_not_executable(self):
  text='\n'.join(json.dumps(decision(tool)) for tool in ['shipment','incident','knowledge']);self.rejected({'content':text},'missing_function_call',finish='stop')
 def test_reported_commentary_between_objects_not_executable(self):
  text=json.dumps(decision('incident'))+' Annotations? Must output valid JSON no prose.\n'+json.dumps(decision('incident'));self.rejected({'content':text},'missing_function_call',finish='stop')
 def test_missing_empty_and_nonlist_calls(self):
  for calls in [None,[],{}]:
   with self.subTest(calls_type=type(calls).__name__):self.rejected({'tool_calls':calls},'missing_function_call')
 def test_parallel_calls_rejected_not_first_selected(self):self.rejected({'tool_calls':[call(json.dumps(decision('shipment'))),call(json.dumps(decision('incident')))]},'multiple_function_calls')
 def test_wrong_function_name_rejected(self):self.rejected({'tool_calls':[call(json.dumps(decision('finish')),name='execute_payment')]},'invalid_function_name')
 def test_invalid_envelopes(self):
  for value in [None,{'type':'function','function':{}},{'id':'x','type':'other','function':{}},{'id':'x'*201,'type':'function','function':{}}]:
   with self.subTest(value_type=type(value).__name__):self.rejected({'tool_calls':[value]},'invalid_function_envelope')
 def test_missing_and_empty_arguments(self):
  for arguments,category in [(None,'missing_content'),('','empty_content'),({},'unsupported_content_type')]:
   with self.subTest(category=category):self.rejected({'tool_calls':[call(arguments)]},category)
 def test_strict_arguments_reject_wrappers_and_multiple_objects(self):
  candidate=json.dumps(decision('finish'))
  for text in ['```json\n'+candidate+'\n```','\ufeff'+candidate,candidate+'\n'+candidate,candidate+' commentary']:
   with self.subTest(length=len(text)):self.rejected({'tool_calls':[call(text)]},'invalid_json_syntax')
 def test_duplicate_and_nonfinite_arguments(self):
  for text,category in [('{"tool":"finish","tool":"shipment"}','duplicate_json_fields'),('{"a":NaN}','nonfinite_json_value')]:
   with self.subTest(category=category):self.rejected({'tool_calls':[call(text)]},category)
 def test_invalid_schema_or_nonobject(self):
  for text,category in [('{}','invalid_function_arguments'),('[]','nonobject_json'),(json.dumps(decision('not_a_tool')),'invalid_function_arguments')]:
   with self.subTest(category=category):self.rejected({'tool_calls':[call(text)]},category)
 def test_exact_syntax_reasons(self):
  cases=[('{"a":1 "b":2}','expected_comma'),('{"a" 1}','expected_colon'),('{a:1}','expected_property_name'),('{"a":}','expected_value'),('{} {}','extra_data'),('{"a":"open}','unterminated_string'),('{"a":"'+chr(92)+'q"}','invalid_escape'),('{"a":"'+chr(92)+'uQQQQ"}','invalid_unicode_escape'),('{"a":"line'+chr(10)+'break"}','invalid_control_character')]
  for text,reason in cases:
   with self.subTest(reason=reason):
    error=self.rejected({'tool_calls':[call(text)]},'invalid_json_syntax');self.assertEqual(error.diagnostics['decision_syntax_reason'],reason);self.assertEqual(error.diagnostics['decision_response_format'],'function_arguments')
 def test_stop_with_exact_native_call_accepted(self):
  provider,_,_=self.provider([native(decision('finish'))],finish='stop');value,_=provider.decide({},confirmed=True);self.assertEqual(value['tool'],'finish')
 def test_preview_optin_redacted_and_not_exported(self):
  text='{"private-preview-marker":1 "echo":"private-test-placeholder sk-or-v1-'+('x'*32)+'"}';provider,_,_=self.provider([{'tool_calls':[call(text)]}]);provider.set_debug(True)
  result=Investigation(FakeRuntime(),Catalog(ROOT),provider).run('Investigate',{},confirmed=True);preview=provider.rejected_preview()['text'];self.assertIn('private-preview-marker',preview);self.assertNotIn('private-test-placeholder',preview);self.assertNotIn('sk-or-v1-',preview);self.assertNotIn('private-preview-marker',json.dumps(result))
  case=fresh();case['missions']=[result];package=archive(case,Catalog(ROOT).manifest['database_sha256']);self.assertNotIn('private-preview-marker',canonical(package).decode());reports=build(case);self.assertNotIn(b'private-preview-marker',reports['html'])
 def test_preview_disabled_by_default(self):
  provider,_,_=self.provider([{'tool_calls':[call('{broken}')]}])
  with self.assertRaises(DecisionResponseFailure):provider.decide({},confirmed=True)
  self.assertIsNone(provider.rejected_preview());self.assertIsNone(provider._rejected_preview)
 def test_plain_text_rejection_remains_inspectable(self):
  provider,_,_=self.provider([{'content':'Annotations? '+json.dumps(decision('incident'))}],finish='stop');provider.set_debug(True)
  with self.assertRaises(DecisionResponseFailure):provider.decide({},confirmed=True)
  self.assertIn('Annotations?',provider.rejected_preview()['text'])
 def test_preview_bounded_and_cleared_on_next_decision(self):
  text='{"field":"'+('x'*15000)+'" "second":1}';provider,_,_=self.provider([{'tool_calls':[call(text)]},native(decision('finish'))]);provider.set_debug(True)
  with self.assertRaises(DecisionResponseFailure):provider.decide({},confirmed=True)
  self.assertLessEqual(len(provider.rejected_preview()['text']),12000);self.assertTrue(provider.rejected_preview()['truncated']);provider.decide({},confirmed=True);self.assertIsNone(provider.rejected_preview())
 def test_disable_clear_close_and_session_isolation(self):
  provider,_,_=self.provider([]);other,_,_=self.provider([]);provider.set_debug(True);provider._capture_rejection({'content':'{broken}'},{})
  self.assertIsNotNone(provider.rejected_preview());self.assertIsNone(other.rejected_preview());provider.clear_preview();self.assertIsNone(provider.rejected_preview());provider._capture_rejection({'content':'{broken}'},{});provider.set_debug(False);self.assertIsNone(provider._rejected_preview);provider.close();self.assertTrue(provider.closed)
 def test_native_failure_retains_prior_tool_findings_no_retry(self):
  provider,calls,_=self.provider([native(decision('shipment',order_ids=['43813'])),{'tool_calls':[call('{broken}')]}]);result=Investigation(FakeRuntime(),Catalog(ROOT),provider).run('Investigate',{'order_ids':['43813']},confirmed=True)
  self.assertEqual(len(result['evidence']),1);self.assertEqual(result['evidence'][0]['tool'],'shipment');self.assertEqual(result['trace'][-1]['status'],'failed');self.assertEqual(result['error']['provider_diagnostics']['decision_transport'],'named_function_v1');self.assertEqual(calls,['GET','POST']*2);self.assertEqual(provider.ledger['attempts'],2)
 def test_unauthorized_native_action_not_executed(self):
  provider,calls,_=self.provider([native(decision('scenario'))]);runtime=FakeRuntime()
  def authorize(action):
   from chainshield.services.types import ServiceFault
   if action=='planning':raise ServiceFault('AUTH_FORBIDDEN','Not permitted')
  result=Investigation(runtime,Catalog(ROOT),provider,authorize=authorize).run('Investigate',{'scenario':{'hypothetical':True}},confirmed=True);self.assertFalse(result['evidence']);self.assertEqual(result['error']['code'],'AGENT_PERMISSION')
 def test_source_selection_guard_preserved(self):
  provider,calls,_=self.provider([native(decision('shipment',order_ids=['not-selected']))]);runtime=FakeRuntime();result=Investigation(runtime,Catalog(ROOT),provider).run('Investigate',{'order_ids':['43813']},confirmed=True);self.assertEqual(result['error']['code'],'AGENT_SELECTION');self.assertFalse(runtime.inputs)
 def test_full_native_function_journey_sees_actual_feedback(self):
  catalog=Catalog(ROOT);india=catalog.search('india_nepal',limit=1)['rows'][0];crisis=catalog.search('crisismmd',limit=1)['rows'][0];seen=[]
  class Runtime(FakeRuntime):
   def knowledge(self,*args):return {'status':'review_required','result':{'evidence':[{'citation_id':'PUBLIC-01','text':'Assess access and confirm operational needs.'}]}}
  def handler(request):
   if request.method=='GET':return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.5,'limit_reset':None}})
   payload=json.loads(request.content);self.assertEqual(payload['tool_choice']['function']['name'],FUNCTION_NAME);self.assertNotIn('parallel_tool_calls',payload);packet=json.loads(payload['messages'][1]['content']);done=[x['tool'] for x in packet['evidence']];seen.append(done)
   if not done:value=decision('shipment',order_ids=['43813'])
   elif done==['shipment']:value=decision('incident',incident_ids=[india['id'],crisis['id']])
   elif done==['shipment','incident']:value=decision('knowledge',query='What should logistics assessment investigate?')
   elif done==['shipment','incident','knowledge']:value=decision('scenario')
   else:value=decision('finish',findings=[{'text':'Review the shipment, messages, guidance and declared response constraints before deciding.','evidence_ids':['T01','T02','T03','T04']}])
   return httpx.Response(200,json={'model':'test/model','choices':[{'finish_reason':'tool_calls','message':native(value)}],'usage':{'prompt_tokens':100,'completion_tokens':25,'total_tokens':125,'cost':.0002}})
  provider=SessionProvider('private-test-placeholder','test/model',{'attempts':0},transport=httpx.MockTransport(handler));result=Investigation(Runtime(),catalog,provider).run('Investigate selected order and messages',{'order_ids':['43813'],'incidents':[{'id':r['id'],'dataset':ds,'type_eligible':False} for r,ds in [(india,'india_nepal'),(crisis,'crisismmd')]],'scenario':{'hypothetical':True}},confirmed=True)
  self.assertEqual(result['status'],'draft_requires_review');self.assertEqual([x['tool'] for x in result['evidence']],['shipment','incident','knowledge','scenario']);self.assertEqual(seen,[[],['shipment'],['shipment','incident'],['shipment','incident','knowledge'],['shipment','incident','knowledge','scenario']]);self.assertEqual(provider.ledger['attempts'],5);self.assertTrue(all(x['provider']['decision_transport']=='named_function_v1' for x in result['trace']))
 def test_endpoint_function_incompatibility_is_visible_without_retry(self):
  calls=[]
  def handler(request):
   calls.append(request.method)
   if request.method=='GET':return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.5,'limit_reset':None}})
   return httpx.Response(404,json={'error':{'message':'No endpoints support tool use','code':404}})
  provider=SessionProvider('private-test-placeholder','test/model',{'attempts':0},transport=httpx.MockTransport(handler));result=Investigation(FakeRuntime(),Catalog(ROOT),provider).run('Investigate',{},confirmed=True)
  self.assertEqual(result['error']['code'],'PROVIDER_HTTP');self.assertEqual(result['error']['provider_diagnostics']['http_status'],404);self.assertEqual(calls,['GET','POST']);self.assertFalse(result['evidence']);self.assertEqual(result['trace'][-1]['status'],'failed')

if __name__=='__main__':unittest.main()