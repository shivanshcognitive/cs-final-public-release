from pathlib import Path
from copy import deepcopy
import json,unittest,httpx
from chainshield.dashboard.release.session import *
from chainshield.dashboard.release.auth import LoginLimiter
from test_dashboard_auth import config
from test_luna_service import Knowledge,outer
ROOT=Path(__file__).resolve().parents[1]
class SessionTests(unittest.TestCase):
 def state(self,role='operations_supervisor'):return {AUTH:LoginLimiter().authenticate(config(role),'operations_supervisor_01','Test-only password 123',now=100)}
 def setup_provider(self,state,handler=None):
  calls=[]
  def mock(request):
   calls.append(request)
   if handler:return handler(request)
   return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.49,'limit_reset':None}} if request.method=='GET' else outer())
  configure_key(state,config(),ROOT,'PRIVATE_TEST_KEY_123456',Knowledge(),transport=httpx.MockTransport(mock),now=101);return calls
 def test_configuration_does_not_call_network(self):self.assertEqual(self.setup_provider(self.state()),[])
 def test_consent_required_before_attempt(self):
  state=self.state();calls=self.setup_provider(state)
  with self.assertRaises(ServiceFault):guidance(state,config(),ROOT,'q',Knowledge(),generate=True,now=102)
  self.assertEqual(calls,[]);self.assertNotIn(COUNT,state)
 def test_mock_generation_validates_and_never_sends_case_fields(self):
  state=self.state();calls=self.setup_provider(state);state['_cs4_boards']={'private_case':'DO_NOT_SEND'}
  response=guidance(state,config(),ROOT,'q',Knowledge(),generate=True,confirmed=True,now=102)
  self.assertEqual(response['result']['generation']['state'],'draft_requires_review');self.assertEqual(state[COUNT],1);self.assertEqual(len(calls),2);self.assertNotIn('DO_NOT_SEND',calls[-1].content.decode())
 def test_two_sessions_have_different_providers(self):
  a=self.state();b=self.state();ca=self.setup_provider(a);cb=self.setup_provider(b);guidance(a,config(),ROOT,'q',Knowledge(),generate=True,confirmed=True,now=102);self.assertEqual(cb,[]);self.assertNotIn(COUNT,b);self.assertIsNot(a[VAULT],b[VAULT])
 def test_replacing_key_does_not_reset_allowance(self):
  state=self.state();self.setup_provider(state);state[COUNT]=12;calls=self.setup_provider(state)
  with self.assertRaises(ServiceFault):guidance(state,config(),ROOT,'q',Knowledge(),generate=True,confirmed=True,now=102)
  self.assertEqual(calls,[]);self.assertEqual(state[COUNT],12)
 def test_clear_key_closes_provider_and_removes_entry(self):
  state=self.state();self.setup_provider(state);provider=state[VAULT];state['_release_key_entry']='PRIVATE';clear_key(state);self.assertNotIn(VAULT,state);self.assertNotIn('_release_key_entry',state);self.assertTrue(provider._provider._closed)
 def test_logout_clears_investigation_and_credentials(self):
  state=self.state();self.setup_provider(state);state['_cs4_boards']={'x':'case'};logout(state);self.assertEqual(state,{})
 def test_expiry_clears_key_and_case_state(self):
  state=self.state();self.setup_provider(state);state['_cs4_boards']={}
  with self.assertRaises(ServiceFault):require(state,config(),'read',now=1901)
  self.assertEqual(state,{})
 def test_revocation_clears_session(self):
  state=self.state();self.setup_provider(state);c=config();c['accounts']['operations_supervisor_01']['enabled']=False
  with self.assertRaises(ServiceFault):require(state,c,'read',now=102)
  self.assertEqual(state,{})
 def test_reviewer_cannot_configure_provider(self):
  with self.assertRaises(ServiceFault):configure_key(self.state('academic_reviewer'),config('academic_reviewer'),ROOT,'PRIVATE_TEST_KEY_123456',Knowledge(),now=101)
 def test_retrieval_works_without_provider(self):
  state=self.state();response=guidance(state,config(),ROOT,'q',Knowledge(),now=101);self.assertEqual(response['result']['generation']['state'],'unavailable');self.assertNotIn(COUNT,state)
 def test_provider_error_is_explicit_and_consumes_attempt(self):
  state=self.state();self.setup_provider(state,lambda request:httpx.Response(402,json={'error':{'code':402,'message':'payment'}}));response=guidance(state,config(),ROOT,'q',Knowledge(),generate=True,confirmed=True,now=102);self.assertEqual(response['result']['generation']['state'],'provider_failed');self.assertEqual(state[COUNT],1)
 def test_invalid_key_never_stored(self):
  state=self.state()
  with self.assertRaises(ServiceFault):configure_key(state,config(),ROOT,'bad key',Knowledge(),now=101)
  self.assertNotIn(VAULT,state)
 def test_key_repr_is_redacted(self):
  state=self.state();self.setup_provider(state);self.assertNotIn('PRIVATE_TEST_KEY',repr(state[VAULT]._provider))
