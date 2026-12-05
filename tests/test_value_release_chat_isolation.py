"""Admin access, independent state/provider lifecycle and current UI coexistence."""
from pathlib import Path
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import sys,json,unittest
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from chainshield.chat import page
from chainshield.chat.llm import Luna
from chainshield.dashboard.release.auth import LoginLimiter,password_hash
from chainshield.dashboard.release.session import AUTH,logout
from chainshield.services.types import ServiceFault
from test_reviewer_core import FakeRuntime
ENCODED=password_hash('Unit-test password 123')

def setup(account='app_admin_01',role='app_admin'):
 config={'accounts':{account:{'password_hash':ENCODED,'role':role,'enabled':True}}}
 identity=LoginLimiter().authenticate(config,account,'Unit-test password 123')
 state={AUTH:identity,'_reviewer_case':{'orders':['43813'],'missions':[{'id':'old-run'}]},'_reviewer_ledger':{'attempts':87,'reported_cost_usd':1.2}}
 return state,config

class AdminChat(unittest.TestCase):
 def test_only_exact_account_and_role(self):
  for account,role in [('operations_supervisor_01','operations_supervisor'),('operations_supervisor_01','app_admin'),('app_admin_01','academic_reviewer')]:
   state,config=setup(account,role)
   with self.assertRaises(ServiceFault) as e:page.authorize(state,config)
   self.assertEqual(e.exception.code,'AUTH_FORBIDDEN');self.assertNotIn(page.STATE,state)
 def test_chat_selections_and_clear_do_not_mutate_main(self):
  state,config=setup();snapshot=deepcopy(state['_reviewer_case']);runtime=FakeRuntime()
  result=page.answer(state,config,runtime,ROOT,'add order 1006 and SIG-01')
  self.assertEqual(state[page.STATE]['selection'],['CS-DEMO-1006']);self.assertEqual(state[page.STATE]['messages'],['SIG-01'])
  self.assertEqual(state['_reviewer_case'],snapshot);self.assertIn('case',result.text.lower())
  page.clear_chat(state);self.assertEqual(state['_reviewer_case'],snapshot);self.assertEqual(state[page.HISTORY],[])
 def test_own_key_model_and_no_network_on_connect(self):
  state,config=setup();old=SimpleNamespace(closed=False);state['_reviewer_provider']=old
  calls=[]
  def handler(r):calls.append(r);raise AssertionError('network not expected')
  page.connect(state,config,'private-chat-unit-key','vendor/another-model',httpx.MockTransport(handler))
  self.assertEqual(calls,[]);self.assertEqual(state[page.PROVIDER].model,'vendor/another-model');self.assertIs(state['_reviewer_provider'],old)
  self.assertNotIn('private-chat-unit-key',json.dumps(state[page.STATE]));page.disconnect(state)
  self.assertIs(state['_reviewer_provider'],old);self.assertNotIn(page.PROVIDER,state)
 def test_clear_retains_chat_provider_and_usage(self):
  state,config=setup();page.connect(state,config,'private-chat-unit-key','test/model');p=state[page.PROVIDER];p.calls=105;p.cost=5.0
  page.clear_chat(state);self.assertIs(state[page.PROVIDER],p);self.assertEqual(p.calls,105)
 def test_logout_closes_both_provider_objects(self):
  state,config=setup();page.connect(state,config,'private-chat-unit-key','test/model');chat=state[page.PROVIDER]
  other=Luna('private-investigation-key');state['_reviewer_provider']=other
  logout(state);self.assertTrue(chat.closed);self.assertTrue(other.closed);self.assertEqual(state,{})
 def test_consent_required_and_no_secret_saved(self):
  state,config=setup();page.connect(state,config,'private-chat-unit-key','test/model')
  with self.assertRaises(ServiceFault):page.answer(state,config,FakeRuntime(),ROOT,'hello',use_ai=True,confirmed=False)
  with self.assertRaises(ServiceFault):page.answer(state,config,FakeRuntime(),ROOT,'my key sk-or-v1-'+('x'*30))
  self.assertEqual(state[page.HISTORY],[]);self.assertEqual(state[page.PROVIDER].calls,0)
 def test_unlimited_provider_totals_without_price_filter(self):
  calls=[]
  def handler(r):
   calls.append(r)
   if r.method=='GET':return httpx.Response(200,json={'data':{'limit':None,'limit_remaining':100,'limit_reset':'daily'}})
   payload=json.loads(r.content);self.assertEqual(payload['model'],'vendor/any-model');self.assertNotIn('max_price',payload['provider']);self.assertNotIn('reasoning',payload)
   return httpx.Response(200,json={'usage':{'cost':.05},'choices':[{'finish_reason':'stop','message':{'content':'Hello'}}]})
  provider=Luna('private-chat-unit-key',transport=httpx.MockTransport(handler),model='vendor/any-model',calls=100,cost=10)
  self.assertEqual(provider.chat([{'role':'user','content':'hello'}],[])['content'],'Hello');self.assertEqual(provider.calls,101);self.assertAlmostEqual(provider.cost,10.05)
 def test_provider_failure_no_retry(self):
  calls=[]
  def handler(r):
   calls.append(r.method)
   return httpx.Response(200,json={'data':{'limit':None}}) if r.method=='GET' else httpx.Response(429,json={'error':{'code':429}})
  p=Luna('private-chat-unit-key',transport=httpx.MockTransport(handler))
  with self.assertRaises(ServiceFault):p.chat([{'role':'user','content':'hello'}],[])
  self.assertEqual(calls,['GET','POST']);self.assertEqual(p.calls,1)

class AdminChatUI(unittest.TestCase):
 def create(self,admin=True):
  from streamlit.testing.v1 import AppTest
  from chainshield.dashboard.value_release import app
  from chainshield.dashboard.value_release.catalog import Catalog
  state,config=setup() if admin else setup('operations_supervisor_01','operations_supervisor')
  runtime=FakeRuntime();runtime.root=ROOT
  patches=[patch.object(app.legacy,'trusted_config',return_value=config),patch.object(app.legacy,'login_gate',lambda:None),patch.object(app,'watch',lambda:None),patch.object(app,'resources',return_value=(runtime,Catalog(ROOT)))]
  for p in patches:p.start();self.addCleanup(p.stop)
  at=AppTest.from_file(str(ROOT/'app_value_release.py'),default_timeout=60);at.session_state[AUTH]=state[AUTH];return at.run()
 def clean(self,at):self.assertEqual([str(x.message) for x in at.exception],[]);self.assertEqual([x.value for x in at.error],[])
 def test_nonadmin_has_no_chat_menu_or_bubble(self):
  at=self.create(False);self.clean(at);self.assertNotIn('Ask ChainShield',at.sidebar.radio(key='_reviewer_page').options)
  self.assertEqual(len(at.chat_input),0)
 def test_admin_bubble_context_and_switching(self):
  at=self.create();self.clean(at);self.assertNotIn('Ask ChainShield',at.sidebar.radio(key='_reviewer_page').options)
  self.assertEqual(len(at.chat_input),1);self.assertGreaterEqual(len(at.get('popover')),1)
  main=deepcopy(at.session_state['_reviewer_case'])
  at.chat_input(key='_admin_chat_input').set_value('add order 1006 and SIG-01').run();self.clean(at)
  self.assertEqual(at.session_state[page.STATE]['selection'],['CS-DEMO-1006']);self.assertEqual(at.session_state['_reviewer_case'],main)
  at.sidebar.radio(key='_reviewer_page').set_value('Investigation room').run();self.clean(at)
  self.assertEqual(at.session_state[page.STATE]['selection'],['CS-DEMO-1006'])
  at.sidebar.radio(key='_reviewer_page').set_value('Operations overview').run();self.clean(at)
  next(x for x in at.button if x.label=='New chat').click().run();self.clean(at)
  self.assertEqual(at.session_state[page.STATE]['selection'],[]);self.assertEqual(at.session_state['_reviewer_case'],main)
 def test_configure_chat_key_does_not_configure_investigation(self):
  at=self.create();self.clean(at)
  at.button(key='_admin_chat_show_settings').click().run();self.clean(at)
  at.text_input(key='_admin_chat_model').set_value('test/another-model');at.text_input(key='_admin_chat_key_entry').set_value('private-chat-unit-key')
  next(x for x in at.button if x.label=='Use this model and key for chat only').click().run();self.clean(at)
  self.assertEqual(at.session_state[page.PROVIDER].model,'test/another-model');self.assertEqual(at.session_state[page.PROVIDER].calls,0)
  self.assertNotIn('_reviewer_provider',at.session_state);self.assertEqual(at.text_input(key='_admin_chat_key_entry').value,'')
  p=at.session_state[page.PROVIDER];next(x for x in at.sidebar.button if x.label=='Sign out').click().run()
  self.assertTrue(p.closed);self.assertNotIn(page.PROVIDER,at.session_state)
 def test_admin_bubble_on_every_existing_workspace(self):
  from chainshield.dashboard.value_release.app import PAGES
  at=self.create();self.clean(at)
  for name in PAGES:
   at.sidebar.radio(key='_reviewer_page').set_value(name).run();self.clean(at)
   self.assertEqual(len(at.chat_input),1);self.assertNotIn('Ask ChainShield',at.sidebar.radio(key='_reviewer_page').options)
 def test_opening_or_switching_does_not_call_chat_provider(self):
  at=self.create();self.clean(at)
  at.button(key='_admin_chat_show_settings').click().run();self.clean(at)
  at.text_input(key='_admin_chat_key_entry').set_value('private-chat-unit-key')
  next(x for x in at.button if x.label=='Use this model and key for chat only').click().run();self.clean(at)
  provider=at.session_state[page.PROVIDER]
  at.sidebar.radio(key='_reviewer_page').set_value('Knowledge library').run();self.clean(at)
  self.assertIs(at.session_state[page.PROVIDER],provider);self.assertEqual(provider.calls,0)
if __name__=='__main__':unittest.main()