"""No real requests: exact app payload, phase reporting, bounded calls and secret redaction."""
from pathlib import Path
import sys,json,unittest,importlib.util
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import httpx
spec=importlib.util.spec_from_file_location('route_diagnostic',ROOT/'scripts/value_release/diagnose_provider_route.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
from chainshield.agents.reviewer.provider import FUNCTION_TOOL,FUNCTION_NAME,SYSTEM
from test_reviewer_core import decision
KEY='private-test-placeholder'
class RouteDiagnostic(unittest.TestCase):
 def run_mock(self,status=404,error=None,budget=None,key_status=200,finish='tool_calls',native=True):
  requests=[]
  def handler(request):
   requests.append(request)
   if request.method=='GET':return httpx.Response(key_status,json=budget if budget is not None else {'data':{'limit':.5,'limit_remaining':.4,'limit_reset':None}})
   if status!=200:return httpx.Response(status,json=error if error is not None else {'error':{'code':404,'message':'No endpoints support parallel_tool_calls'}})
   message={'content':None,'tool_calls':[{'id':'call_test','type':'function','function':{'name':FUNCTION_NAME,'arguments':json.dumps(decision('shipment',order_ids=['43813']))}}]} if native else {'content':json.dumps(decision('shipment',order_ids=['43813']))}
   return httpx.Response(200,json={'model':module.MODEL,'choices':[{'finish_reason':finish,'message':message}],'usage':{'prompt_tokens':700,'completion_tokens':80,'total_tokens':780,'cost':.0001}})
  result=module.diagnose(ROOT,KEY,approve_live=True,transport=httpx.MockTransport(handler));return result,requests
 def test_no_approval_no_client_or_request(self):
  with patch.object(module.httpx,'Client',side_effect=AssertionError('No client allowed')):result=module.diagnose(ROOT,KEY)
  self.assertEqual(result['state'],'not_approved_no_requests');self.assertEqual(result['inference_requests'],0)
 def test_cli_without_flag_does_not_prompt(self):
  with patch.object(module.getpass,'getpass',side_effect=AssertionError('No key prompt')),patch('builtins.print'):self.assertEqual(module.main([]),2)
 def test_invalid_key_no_request(self):
  with patch.object(module.httpx,'Client',side_effect=AssertionError('No client allowed')):result=module.diagnose(ROOT,'short',approve_live=True)
  self.assertEqual(result['state'],'invalid_key_no_requests')
 def test_captures_exact_installed_adapter_payload(self):
  packet=module.request_packet(ROOT);payload=module.capture_app_payload(packet)
  self.assertEqual(payload['tools'],[FUNCTION_TOOL]);self.assertEqual(payload['messages'][0]['content'],SYSTEM);self.assertEqual(json.loads(payload['messages'][1]['content']),packet);self.assertNotIn('parallel_tool_calls',payload);self.assertTrue(payload['provider']['require_parameters']);self.assertEqual(payload['tool_choice']['function']['name'],FUNCTION_NAME);self.assertEqual(packet['selected_orders'],['43813']);self.assertEqual(len(packet['selected_incidents']),2)
 def test_404_reports_phase_reason_and_no_retry(self):
  result,requests=self.run_mock();self.assertEqual(result['http_status'],404);self.assertEqual(result['request_stage'],'chat_completion');self.assertEqual(result['category'],'no_compatible_endpoint');self.assertIn('parallel_tool_calls',result['error_message']);self.assertEqual([r.method for r in requests],['GET','POST']);self.assertEqual(result['inference_requests'],1);self.assertFalse(result['files_written']);self.assertFalse(result['key_saved'])
 def test_key_preflight_failure_no_post(self):
  result,requests=self.run_mock(key_status=404,budget={'error':{'code':404,'message':'Key endpoint not found'}});self.assertEqual(result['request_stage'],'key_preflight');self.assertEqual(result['inference_requests'],0);self.assertEqual(len(requests),1)
 def test_account_spending_metadata_does_not_block_diagnostic(self):
  for data in [{'limit':None,'limit_remaining':.5,'limit_reset':None},{'limit':.5,'limit_remaining':.001,'limit_reset':None},{'limit':.5,'limit_remaining':.4,'limit_reset':'daily'}]:
   with self.subTest(data=data):
    result,requests=self.run_mock(status=200,budget={'data':data});self.assertEqual(result['state'],'native_function_decision_received');self.assertEqual(result['inference_requests'],1);self.assertEqual(len(requests),2)
 def test_safe_error_redacts_key_headers_and_nested_error(self):
  body={'error':{'code':404,'message':'No endpoints '+KEY+' sk-or-v1-'+('x'*32),'metadata':{'provider_name':'Test','raw':json.dumps({'error':{'message':'Bearer '+KEY}}),'authorization':KEY},'api_key':KEY}}
  result,requests=self.run_mock(error=body);rendered=json.dumps(result);self.assertNotIn(KEY,rendered);self.assertNotIn('sk-or-v1-',rendered);self.assertNotIn('authorization',rendered);self.assertIn('[REDACTED]',rendered);self.assertEqual(result['upstream_provider'],'Test')
 def test_valid_native_decision_no_tools_executed(self):
  result,requests=self.run_mock(status=200);self.assertEqual(result['state'],'native_function_decision_received');self.assertEqual(result['selected_action'],'shipment');self.assertFalse(result['tools_executed']);self.assertEqual(len(requests),2)
 def test_plain_text_response_still_not_executable(self):
  result,requests=self.run_mock(status=200,native=False,finish='stop');self.assertEqual(result['state'],'decision_rejected');self.assertEqual(result['provider_diagnostics']['decision_parse_category'],'missing_function_call');self.assertEqual(len(requests),2)
 def test_timeout_no_retry(self):
  methods=[]
  def handler(request):
   methods.append(request.method)
   if request.method=='GET':return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.4,'limit_reset':None}})
   raise httpx.ReadTimeout('private internal message '+KEY)
  result=module.diagnose(ROOT,KEY,approve_live=True,transport=httpx.MockTransport(handler));self.assertEqual(result['state'],'timeout');self.assertEqual(methods,['GET','POST']);self.assertNotIn(KEY,json.dumps(result))
 def test_non_json_and_oversized_response(self):
  for content,expected in [(b'not JSON','malformed_response'),(b'x'*131073,'response_limit')]:
   with self.subTest(expected=expected):
    def handler(request):
     if request.method=='GET':return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.4,'limit_reset':None}})
     return httpx.Response(200,content=content)
    result=module.diagnose(ROOT,KEY,approve_live=True,transport=httpx.MockTransport(handler));self.assertEqual(result['state'],expected);self.assertEqual(result['inference_requests'],1)
 def test_error_text_bounded(self):
  result,requests=self.run_mock(error={'error':{'code':404,'message':'x'*10000+KEY}});self.assertLessEqual(len(result['error_message']),2520);self.assertNotIn(KEY,json.dumps(result))
if __name__=='__main__':unittest.main()