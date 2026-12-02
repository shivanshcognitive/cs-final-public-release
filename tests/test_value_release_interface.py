"""Streamlit operator flows and real-asset service integration without paid requests."""
import unittest,sys,socket,threading,json
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from streamlit.testing.v1 import AppTest
from chainshield.dashboard.value_release import app
from chainshield.dashboard.value_release.catalog import Catalog
from chainshield.dashboard.value_release.workspace import fresh,shipment_brief
from chainshield.dashboard.value_release.reports import build
from chainshield.dashboard.controller import DashboardRuntime
from chainshield.agents.reviewer.engine import Investigation
from test_reviewer_core import FakeRuntime,ScriptedProvider,decision

class Interface(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.catalog=Catalog(ROOT)
 def make_app(self):
  runtime=FakeRuntime();runtime.root=ROOT
  patches=[patch.object(app.legacy,'login_gate',lambda:None),patch.object(app,'watch',lambda:None),patch.object(app,'permission',lambda action:SimpleNamespace(account='operations_supervisor_01',role='operations_supervisor')),patch.object(app,'resources',lambda *args:(runtime,self.catalog))]
  for item in patches:item.start();self.addCleanup(item.stop)
  return AppTest.from_file(str(ROOT/'app_value_release.py'),default_timeout=30).run()
 def assert_clean(self,at):self.assertEqual([x.message for x in at.exception],[])
 def test_all_workspaces_render(self):
  at=self.make_app();self.assert_clean(at)
  for page in app.PAGES:
   at.sidebar.radio(key='_reviewer_page').set_value(page).run();self.assert_clean(at)
 def test_select_assess_and_inspect_order(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Shipment portfolio').run();self.assert_clean(at)
  ids=at.multiselect(key='_reviewer_order_pick').options;self.assertGreater(len(ids),1);selected=ids[0]
  at.multiselect(key='_reviewer_order_pick').set_value([selected]).run()
  next(x for x in at.button if x.label=='Add selected orders').click().run()
  next(x for x in at.button if x.label=='Assess selected shipments').click().run();self.assert_clean(at)
  self.assertIn(selected,at.session_state['_reviewer_case']['shipment_results'])
 def test_message_selection_and_classification(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Incident desk').run();self.assert_clean(at)
  next(x for x in at.button if x.label=='Add this message to the investigation').click().run()
  next(x for x in at.button if x.label=='Classify selected messages').click().run();self.assert_clean(at)
  self.assertEqual(len(at.session_state['_reviewer_case']['incident_results']),1)
  self.assertTrue(any('Operational meaning: use this message' in x.value for x in at.info))
 def test_no_unconfigured_agent_run(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Investigation room').run();self.assert_clean(at)
  self.assertTrue(next(x for x in at.button if x.label=='Start agent investigation').disabled)
 def test_manual_order_flow(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Shipment portfolio').run()
  next(x for x in at.text_input if x.label=='Order ID').set_value('CHECK-01')
  next(x for x in at.button if x.label=='Add manual order').click().run();self.assert_clean(at)
  self.assertEqual(at.session_state['_reviewer_case']['orders'],['USER-CHECK-01'])
 def test_planning_uses_shared_service(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Response planning').run()
  next(x for x in at.button if x.label=='Check response feasibility').click().run();self.assert_clean(at)
  self.assertIsNotNone(at.session_state['_reviewer_case']['scenario_result'])
 def test_agent_interface_uses_structured_provider(self):
  import httpx
  from chainshield.agents.reviewer.provider import SessionProvider
  at=self.make_app();at.session_state['_reviewer_case']['orders']=['59395'];ledger=at.session_state['_reviewer_ledger'];attempts=[]
  def handler(request):
   if request.method=='GET':return httpx.Response(200,json={'data':{'limit':0.5,'limit_remaining':0.5,'limit_reset':None}})
   attempts.append(request);packet=json.loads(json.loads(request.content)['messages'][1]['content'])
   candidate=decision('shipment',order_ids=['59395']) if not packet['evidence'] else decision('finish',findings=[{'text':'Historical late-risk estimate is 90.0%.','evidence_ids':['T01']}],next_steps=['Confirm carrier status before deciding.'])
   return httpx.Response(200,json={'model':'test/model','choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'id':'call_test','type':'function','function':{'name':'select_next_action','arguments':json.dumps(candidate)}}]}}],'usage':{'prompt_tokens':50,'completion_tokens':50,'total_tokens':100,'cost':0.0001}})
  at.session_state['_reviewer_provider']=SessionProvider('private-test-placeholder','test/model',ledger,transport=httpx.MockTransport(handler))
  at.sidebar.radio(key='_reviewer_page').set_value('Investigation room').run();at.checkbox(key='_reviewer_agent_consent').check().run();next(x for x in at.button if x.label=='Start agent investigation').click().run();self.assert_clean(at)
  self.assertEqual(len(attempts),2);self.assertEqual(at.session_state['_reviewer_case']['missions'][-1]['status'],'draft_requires_review');self.assertIn('59395',at.session_state['_reviewer_case']['shipment_results'])
 def test_replaced_user_input_invalidates_prediction(self):
  from chainshield.dashboard.value_release.workspace import public_order
  at=self.make_app();first=public_order({'order_id':'A','shipping_mode':'First Class','scheduled_shipping_days':1});second=public_order({'order_id':'A','shipping_mode':'Standard Class','scheduled_shipping_days':4})
  state={'_reviewer_case':fresh(),'_reviewer_orders':{first['id']:first},'_reviewer_agent_consent':True};state['_reviewer_case']['shipment_results'][first['id']]={'result':{}}
  with patch.object(app.st,'session_state',state):app.put_orders([second])
  self.assertFalse(state['_reviewer_case']['shipment_results']);self.assertFalse(state['_reviewer_agent_consent'])
 def test_logout_closes_session_provider(self):
  from chainshield.agents.reviewer.provider import SessionProvider
  provider=SessionProvider('private-test-placeholder','test/model',{});state={'_reviewer_provider':provider,'_reviewer_case':fresh()}
  with patch.object(app.st,'session_state',state):app.signout()
  self.assertTrue(provider.closed);self.assertEqual(state,{})
 def test_reports_formats_and_escaping(self):
  case=fresh();case['objective']='Investigate <script>alert(1)</script> & logistics';case['notes']=['Operator note'];files=build(case)
  self.assertTrue(files['pdf'].startswith(b'%PDF'));self.assertTrue(files['docx'].startswith(b'PK'));self.assertIn(b'&lt;script&gt;',files['html']);self.assertNotIn(b'<script>',files['html'])

 def test_rejected_response_inspection_is_optin_and_clearable(self):
  from chainshield.agents.reviewer.provider import SessionProvider
  at=self.make_app();provider=SessionProvider('private-test-placeholder','test/model',at.session_state['_reviewer_ledger']);at.session_state['_reviewer_provider']=provider
  at.sidebar.radio(key='_reviewer_page').set_value('Investigation room').run();self.assert_clean(at);self.assertFalse(provider._debug_enabled)
  at.checkbox(key='_value_response_debug').check().run();self.assertTrue(provider._debug_enabled)
  provider._capture_rejection({'content':'{broken-preview-marker}'},{'decision_parse_offset':1});at.run();self.assert_clean(at);self.assertTrue(any('broken-preview-marker' in item.value for item in at.code))
  next(x for x in at.button if x.label=='Clear rejected response preview').click().run();self.assertIsNone(provider.rejected_preview());self.assertFalse(any('broken-preview-marker' in item.value for item in at.code))
 def test_guided_case_loads_plan_and_records(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Value evidence & guided cases').run()
  at.checkbox(key='_value_replace_case').check().run();next(x for x in at.button if x.label=='Start this guided investigation').click().run();self.assert_clean(at)
  self.assertEqual(at.sidebar.radio(key='_reviewer_page').value,'Investigation room');self.assertEqual(len(at.session_state['_reviewer_case']['orders']),1);self.assertEqual(len(at.session_state['_reviewer_case']['incidents']),2)
  expected=float(at.session_state['_reviewer_case']['scenario']['budget_inr'])
  at.sidebar.radio(key='_reviewer_page').set_value('Response planning').run();self.assert_clean(at);self.assertEqual(at.number_input(key='_value_plan_budget').value,expected)
 def test_dataset_switch_displays_current_dataset(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Incident desk').run()
  next(x for x in at.button if x.label=='Add this message to the investigation').click().run()
  for dataset in ['crisismmd','india_nepal','crisismmd']:
   at.selectbox(key='_reviewer_inc_dataset').set_value(dataset).run();self.assert_clean(at)
   captions=[x.value for x in at.caption if x.value.startswith('Message ID:')]
   self.assertEqual(len(captions),1);self.assertIn('Dataset: '+dataset,captions[0])
  self.assertEqual(at.session_state['_reviewer_case']['incidents'][0]['dataset'],'india_nepal')
 def test_nested_research_reports_available(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Reports & research').run();self.assert_clean(at)
  self.assertTrue(any(x.label=='Illustrated research report' and len(x.options)>0 for x in at.selectbox))
 def test_earlier_navigation_button_changes_workspace(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Earlier preview capabilities').run()
  next(x for x in at.button if x.label=='Open agent workspace').click().run();self.assert_clean(at)
  self.assertEqual(at.selectbox(key='v4_page').value,'Agent workspace')
 def test_review_stage_updates_on_first_click(self):
  at=self.make_app();at.sidebar.radio(key='_reviewer_page').set_value('Reports & research').run()
  at.text_area(key='_reviewer_review_note').set_value('Carrier confirmation remains outstanding.')
  next(x for x in at.button if x.label=='Record operator review').click().run();self.assert_clean(at)
  self.assertTrue(any('Current stage: Awaiting information' in x.value for x in at.markdown))
 def test_order_association_is_saved_per_order(self):
  at=self.make_app();at.session_state['_reviewer_case']['orders']=['59395','60230']
  at.sidebar.radio(key='_reviewer_page').set_value('Incident desk').run()
  next(x for x in at.button if x.label=='Add this message to the investigation').click().run()
  message=at.session_state['_reviewer_case']['incidents'][0]['id']
  at.multiselect(key='_reviewer_link_59395').set_value([message]).run()
  next(x for x in at.button if x.label=='Save proposed association').click().run();self.assert_clean(at)
  self.assertEqual(at.session_state['_reviewer_case']['associations']['59395'],[message])
  next(x for x in at.selectbox if x.label=='Order to investigate').set_value('60230').run()
  self.assertEqual(at.multiselect(key='_reviewer_link_60230').value,[])

class ActualAssets(unittest.TestCase):
 def test_models_retrieval_and_agent_use_real_services(self):
  # Imports may use local socket pairs internally; every external connect is blocked.
  old_connect=socket.socket.connect;old_pair=socket.socketpair;local=threading.local()
  def connect(sock,address):
   if getattr(local,'pair',False) and isinstance(address,tuple) and address[0] in {'127.0.0.1','::1'}:return old_connect(sock,address)
   raise AssertionError('External network is forbidden during local tests')
  def pair(*args,**kwargs):
   local.pair=True
   try:return old_pair(*args,**kwargs)
   finally:local.pair=False
  with patch.object(socket.socket,'connect',connect),patch.object(socket,'socketpair',pair):
   runtime=DashboardRuntime(ROOT);catalog=Catalog(ROOT)
   scores=[]
   for identifier in ['59395','60230','59415','61067']:
    row=catalog.get('dataco',identifier);response=runtime.shipment({'order_id':identifier,'shipping_mode':row['shipping_mode'],'scheduled_shipping_days':row['scheduled_shipping_days']},True)
    self.assertIsNone(response.get('error'));scores.append(response['result']['details']['late_risk_probability'])
   self.assertEqual(len(set(scores)),4)
   for ds in ['india_nepal','crisismmd']:
    row=catalog.search(ds,limit=1)['rows'][0];response=runtime.incident(dataset=ds,text=row['text'],domain_eligible=True,type_eligible=False)
    self.assertIsNone(response.get('error'));self.assertTrue(response['result']['tasks'])
   question='What should a humanitarian logistics assessment investigate before a response is planned?'
   provider=ScriptedProvider(decision('knowledge',query=question),decision('finish',findings=[{'text':'Retrieved guidance requires review for the operational context.','evidence_ids':['T01']}]))
   result=Investigation(runtime,catalog,provider).run(question,{},confirmed=True)
   self.assertEqual(result['status'],'draft_requires_review');self.assertGreater(result['evidence'][0]['result']['evidence_count'],0)
   request={'hypothetical':True,'budget_inr':'750.00','requested_actions':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],'available_contacts':['carrier'],'approvals':['operations'],'original':{},'overrides':{},'exposure':{'status':'unknown'}}
   self.assertTrue(runtime.scenario(request)['result']['requested_bundle']['permitted'])
   request['budget_inr']='500.00';self.assertFalse(runtime.scenario(request)['result']['requested_bundle']['permitted'])
if __name__=='__main__':unittest.main()
