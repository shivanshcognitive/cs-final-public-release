from pathlib import Path
from unittest.mock import patch
import unittest,time,httpx
from test_luna_service import Knowledge,outer
from chainshield.services.guidance import GuidanceService
from chainshield.dashboard.release.session import VAULT,COUNT
from streamlit.testing.v1 import AppTest
from chainshield.dashboard.release import app as release
from chainshield.dashboard.release.auth import LoginLimiter
from chainshield.dashboard.release.session import AUTH
from test_dashboard_auth import config
from test_dashboard_v2 import ExtendedFixture
from test_agent_missions import FixtureWorkflow
from chainshield.agents.missions import MissionWorkflow
ROOT=Path(__file__).resolve().parents[1]
class ReleaseTests(unittest.TestCase):
 def setUp(self):
  self.config=config();self.runtime=ExtendedFixture();self.knowledge=Knowledge();self.runtime.tools=type('Tools',(),{'knowledge':lambda _,question,scope,rid:self.knowledge.retrieve_guidance(question,source_scope=scope,request_id=rid)})();self.agent=MissionWorkflow(FixtureWorkflow())
  for target,value in [('trusted_config',lambda:self.config),('get_runtime',lambda root:self.runtime),('get_missions',lambda root:self.agent)]:
   p=patch.object(release,target,value);p.start();self.addCleanup(p.stop)
 def app(self,role='operations_supervisor'):
  self.config=config(role);app=AppTest.from_file(ROOT/'app_release.py',default_timeout=90);app.session_state[AUTH]=LoginLimiter().authenticate(self.config,'operations_supervisor_01','Test-only password 123');return app.run()
 def clean(self,app):self.assertFalse(app.exception,[str(x) for x in app.exception]);self.assertFalse(app.error,[x.value for x in app.error])
 def test_unauthenticated_does_not_load_models_or_board(self):
  app=AppTest.from_file(ROOT/'app_release.py').run();self.clean(app);self.assertNotIn('_cs4_boards',app.session_state);self.assertEqual(self.runtime.calls,[])
 def test_missing_configuration_fails_closed(self):
  with patch.object(release,'trusted_config',side_effect=release.ServiceFault('AUTH_CONFIGURATION','missing')):
   app=AppTest.from_file(ROOT/'app_release.py').run();self.assertTrue(app.error);self.assertNotIn('_cs4_boards',app.session_state)
 def test_authenticated_pages_load(self):
  app=self.app();self.clean(app)
  for page in release.PAGES+('Live guidance',):app.sidebar.radio[1].set_value(page).run();self.clean(app)
 def test_logout_removes_board_and_returns_login(self):
  app=self.app();next(x for x in app.button if x.label=='Sign out').click().run();self.assertNotIn(AUTH,app.session_state);self.assertNotIn('_cs4_boards',app.session_state);self.assertTrue(any(x.label=='Sign in' for x in app.button))
 def test_reviewer_cannot_analyze_even_forged_widget_submit(self):
  app=self.app('academic_reviewer');app.checkbox(key='v4_ack_replay').check().run();next(x for x in app.button if x.label=='Analyze this source mode').click().run();self.assertEqual(self.runtime.calls,[]);self.assertTrue(any('AUTH_FORBIDDEN' in x.value for x in app.error))
 def test_role_revocation_is_checked_on_rerun(self):
  app=self.app();self.config['accounts']['operations_supervisor_01']['enabled']=False;app.run();self.assertNotIn(AUTH,app.session_state);self.assertNotIn('_cs4_boards',app.session_state)
 def test_reviewer_has_no_key_entry(self):
  app=self.app('academic_reviewer');app.sidebar.radio[1].set_value('Live guidance').run();self.clean(app);self.assertFalse(any(x.label=='OpenRouter API key' for x in app.text_input));self.assertTrue(next(x for x in app.button if x.label=='Request one Luna draft').disabled)
 def test_direct_mission_permission_checks_all_tool_categories(self):
  with patch.object(release,'permission') as check:
   release.check_plan({'mission':'Shipment investigation','execution_request':{'shipment':{'x':1},'incidents':[1],'scenario':{'x':1},'question':'q'}})
   self.assertEqual([x.args[0] for x in check.call_args_list],['shipment','shipment','triage','planning','retrieve'])

 def test_login_form_authenticates_and_clears_password_widget(self):
  app=AppTest.from_file(ROOT/'app_release.py',default_timeout=90).run();next(x for x in app.text_input if x.label=='Account ID').set_value('operations_supervisor_01');next(x for x in app.text_input if x.label=='Password').set_value('Test-only password 123');next(x for x in app.button if x.label=='Sign in').click().run();self.clean(app);self.assertIn(AUTH,app.session_state);self.assertFalse(any(x.label=='Password' for x in app.text_input))
 def test_key_widget_to_mock_generation_and_clear(self):
  app=self.app();app.sidebar.radio[1].set_value('Live guidance').run();calls=[];original=GuidanceService.with_luna
  def handler(request):
   calls.append(request)
   return httpx.Response(200,json={'data':{'limit':.5,'limit_remaining':.49,'limit_reset':None}} if request.method=='GET' else outer())
  def factory(root,key,**kwargs):
   kwargs['transport']=httpx.MockTransport(handler);return original(root,key,**kwargs)
  with patch.object(GuidanceService,'with_luna',side_effect=factory):
   app.text_input(key='_release_key_entry').set_value('PRIVATE_UI_KEY_123456789');next(x for x in app.button if x.label=='Use key in this session').click().run();self.clean(app)
  self.assertIn(VAULT,app.session_state);self.assertEqual(app.text_input(key='_release_key_entry').value,'');self.assertEqual(calls,[])
  app.checkbox(key='_release_public_consent').check().run();next(x for x in app.button if x.label=='Request one Luna draft').click().run();self.clean(app);self.assertEqual(app.session_state[COUNT],1);self.assertEqual(app.session_state['_release_guidance_result']['result']['generation']['state'],'draft_requires_review');self.assertEqual(len(calls),2)
  self.assertFalse(any('PRIVATE_UI_KEY' in x.value for x in app.markdown));next(x for x in app.button if x.label=='Clear session key').click().run();self.clean(app);self.assertNotIn(VAULT,app.session_state);self.assertEqual(app.session_state[COUNT],1)

 def test_continuity_page_prepares_package_and_all_report_downloads(self):
  app=self.app();app.sidebar.radio[1].set_value('Continuity & reports').run();self.clean(app);next(x for x in app.button if x.label=='Prepare investigation package').click().run();self.clean(app);self.assertIn('_release_export',app.session_state);next(x for x in app.button if x.label=='Build HTML, PDF and Word reports').click().run();self.clean(app);self.assertEqual(set(app.session_state['_release_report_buffers']['files']),{'html','pdf','docx'});self.assertGreaterEqual(len(app.get('download_button')),4)
 def test_upload_then_continue_requires_confirmation_and_clears_approvals(self):
  from test_dashboard_continuity import investigation
  from chainshield.dashboard.release.continuity import make_package,dump_package
  board,identifier=investigation();raw=dump_package(make_package(ROOT,board,identifier),ROOT)
  upload=type('Upload',(),{'size':len(raw),'getvalue':lambda _:raw})()
  app=self.app();app.session_state['_release_guidance_attempts']=7
  with patch.object(release.st,'file_uploader',return_value=upload):
   app.sidebar.radio[1].set_value('Continuity & reports').run();next(x for x in app.button if x.label=='Validate and retain uploaded package').click().run();self.clean(app);self.assertEqual(len(app.session_state['_release_imports']),1);self.assertTrue(next(x for x in app.button if x.label=='Continue as a fresh revision').disabled);app.checkbox(key='_release_continue_confirm').check().run();next(x for x in app.button if x.label=='Continue as a fresh revision').click().run();self.clean(app)
  current=app.session_state['_cs4_boards']['Dataset replay'];self.assertFalse(current['analyzed']);self.assertEqual(current['cases'][identifier]['stage'],'New');self.assertEqual(current['shipment_results'],{});self.assertEqual(app.session_state['_release_guidance_attempts'],7);self.assertEqual(app.session_state['v4_page'],'Mission control');self.assertEqual(len(app.session_state['_release_imports']),1)
 def test_reviewer_can_export_but_cannot_continue_uploaded_history(self):
  from test_dashboard_continuity import investigation
  from chainshield.dashboard.release.continuity import make_package
  board,identifier=investigation();app=self.app('academic_reviewer');app.session_state['_release_imports']=[make_package(ROOT,board,identifier)];app.sidebar.radio[1].set_value('Continuity & reports').run();self.clean(app);next(x for x in app.button if x.label=='Prepare investigation package').click().run();self.clean(app);app.checkbox(key='_release_continue_confirm').check().run();self.assertTrue(next(x for x in app.button if x.label=='Continue as a fresh revision').disabled)

 def test_removing_history_keeps_active_board_and_generation_allowance(self):
  from test_dashboard_continuity import investigation
  from chainshield.dashboard.release.continuity import make_package
  from copy import deepcopy
  board,identifier=investigation();app=self.app();app.session_state['_release_imports']=[make_package(ROOT,board,identifier)];app.session_state['_release_guidance_attempts']=7;before=deepcopy(app.session_state['_cs4_boards']);app.sidebar.radio[1].set_value('Continuity & reports').run();next(x for x in app.button if x.label=='Remove selected archive from this session').click().run();self.clean(app);self.assertEqual(app.session_state['_release_imports'],[]);self.assertEqual(app.session_state['_cs4_boards'],before);self.assertEqual(app.session_state['_release_guidance_attempts'],7)

 def test_connected_message_context_binds_stale_actions_to_original_order(self):
  app=self.app();app.checkbox(key='v4_ack_replay').check().run();next(x for x in app.button if x.label=='Analyze this source mode').click().run();app.sidebar.radio[1].set_value('Source portfolio').run();self.clean(app);board=app.session_state['_cs4_boards']['Dataset replay'];first=board['shipments'][0]['order_id'];second=board['shipments'][1]['order_id'];sid=board['signals'][0]['signal_id'];next(x for x in app.selectbox if x.label=='Inspect source message').set_value(sid).run();button=next(x for x in app.button if x.label=='Use this message for this order assessment');app.sidebar.selectbox[0].set_value(second);button.click().run();self.clean(app);self.assertEqual(app.session_state['_cs4_boards']['Dataset replay']['cases'][second]['linked_signals'],[])
