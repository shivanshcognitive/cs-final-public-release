from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import unittest,json
from streamlit.testing.v1 import AppTest
from chainshield.dashboard.release.context import *
from chainshield.dashboard.release import app as release
from chainshield.dashboard.release.auth import LoginLimiter
from chainshield.dashboard.release.session import AUTH
from chainshield.dashboard.release.continuity import make_package,dump_package,load_package,continue_revision
from chainshield.dashboard.v4.catalog import load_catalog,create_board,analyze_source
from chainshield.agents.missions import MissionWorkflow
from test_dashboard_auth import config
from test_dashboard_v2 import ExtendedFixture
from test_agent_missions import FixtureWorkflow
ROOT=Path(__file__).resolve().parents[1]
def data():
 manifest,digest=load_catalog(ROOT,'Dataset replay');board=create_board(manifest,digest,'Dataset replay');return board,board['shipments'][0]['order_id'],board['shipments'][1]['order_id']
class ContextTests(unittest.TestCase):
 def setUp(self):
  self.board,self.a,self.b=data();self.india=[x['signal_id'] for x in self.board['signals'] if x['dataset']=='india_nepal'];self.crisis=[x['signal_id'] for x in self.board['signals'] if x['dataset']=='crisismmd']
 def test_unassociated_order_starts_with_no_invented_message(self):self.assertEqual(inspection({},self.board,self.a),(SCOPES[1],None))
 def test_association_is_order_specific(self):
  board=associate(self.board,self.a,self.india[0]);self.assertEqual(board['cases'][self.a]['linked_signals'],[self.india[0]]);self.assertEqual(board['cases'][self.b]['linked_signals'],[])
 def test_replacement_keeps_one_message_per_dataset(self):
  board=associate(associate(associate(self.board,self.a,self.india[0]),self.a,self.crisis[0]),self.a,self.india[1]);self.assertEqual(set(board['cases'][self.a]['linked_signals']),{self.india[1],self.crisis[0]})
 def test_remove_last_association_restores_unknown(self):
  board=associate(associate(self.board,self.a,self.india[0]),self.a,self.india[0],remove=True);self.assertEqual(board['cases'][self.a]['association'],'unknown');self.assertEqual(board['cases'][self.a]['linked_signals'],[])
 def test_source_records_and_predictions_never_changed(self):
  runtime=ExtendedFixture();board=analyze_source(runtime,self.board);before=deepcopy(board);changed=associate(board,self.a,self.india[0]);self.assertEqual(changed['shipments'],before['shipments']);self.assertEqual(changed['signals'],before['signals']);self.assertEqual(changed['shipment_results'],before['shipment_results']);self.assertEqual(changed['signal_results'],before['signal_results']);self.assertEqual(board,before)
 def test_changed_context_reopens_review_and_clears_active_plan(self):
  board=deepcopy(self.board);board['cases'][self.a]['stage']='Reviewed';board['cases'][self.a]['planning']={'response':'prior'};changed=associate(board,self.a,self.india[0]);self.assertEqual(changed['cases'][self.a]['stage'],'Investigating');self.assertIsNone(changed['cases'][self.a]['planning'])
 def test_same_association_does_not_reset_context_again(self):
  board=associate(self.board,self.a,self.india[0]);board['cases'][self.a]['planning']={'response':'current'};self.assertEqual(associate(board,self.a,self.india[0]),board)
 def test_inspection_does_not_associate_or_modify_board(self):
  state={};before=deepcopy(self.board);remember(state,self.board,self.a,SCOPES[1],self.india[0]);self.assertEqual(self.board,before)
 def test_cursors_restore_per_order_and_scope(self):
  state={};board=associate(self.board,self.a,self.india[0]);remember(state,board,self.a,SCOPES[0],self.india[0]);remember(state,board,self.a,SCOPES[1],self.crisis[0]);remember(state,board,self.b,SCOPES[1],self.india[1]);self.assertEqual(inspection(state,board,self.a),(SCOPES[1],self.crisis[0]));self.assertEqual(inspection(state,board,self.a,SCOPES[0]),(SCOPES[0],self.india[0]));self.assertEqual(inspection(state,board,self.b),(SCOPES[1],self.india[1]))
 def test_invalid_link_cursor_order_or_scope_rejected(self):
  for fn in [lambda:associate(self.board,self.a,'unknown'),lambda:associate(self.board,'unknown',self.india[0]),lambda:remember({},self.board,self.a,'invalid',None),lambda:remember({},self.board,self.a,SCOPES[0],self.india[0])]:
   with self.assertRaises(ServiceFault):fn()
 def test_replay_and_sandbox_cursors_are_separate(self):
  state={};remember(state,self.board,self.a,SCOPES[1],self.india[0]);manifest,digest=load_catalog(ROOT,'Hypothetical sandbox');other=create_board(manifest,digest,'Hypothetical sandbox');self.assertEqual(inspection(state,other,other['shipments'][0]['order_id']),(SCOPES[1],None))
 def test_export_and_revision_preserve_links_but_not_active_results(self):
  board=associate(self.board,self.a,self.india[0]);package=load_package(dump_package(make_package(ROOT,board,self.a),ROOT),ROOT);fresh,identifier=continue_revision(ROOT,package);self.assertEqual(inspection({},fresh,identifier),(SCOPES[0],self.india[0]));self.assertEqual(fresh['cases'][identifier]['association'],'user_supplied');self.assertEqual(fresh['signal_results'],{})
 def test_revision_has_fresh_inspection_namespace(self):
  state={};remember(state,self.board,self.a,SCOPES[1],self.crisis[0]);board=associate(self.board,self.a,self.india[0]);fresh,_=continue_revision(ROOT,make_package(ROOT,board,self.a));self.assertEqual(inspection(state,fresh,self.a),(SCOPES[0],self.india[0]))
 def test_inspection_history_is_bounded(self):
  state={}
  for number in range(140):
   board=deepcopy(self.board);board['_continuity']={self.a:{'lineage_id':'a'*32,'number':number}};remember(state,board,self.a,SCOPES[1],self.india[0])
  self.assertEqual(len(state[CURSORS]),128)
 def test_order_picker_surfaces_four_profiles_without_altering_records(self):
  before=deepcopy(self.board);rows=order_picker_rows(self.board);self.assertEqual([row['order_id'] for row in rows[:4]],['59395','60230','59415','61067']);self.assertEqual(len({(row['shipping_mode'],row['scheduled_shipping_days']) for row in rows[:4]}),4);self.assertEqual({row['order_id'] for row in rows},{row['order_id'] for row in self.board['shipments']});self.assertEqual(self.board,before)
class ConnectedUITests(unittest.TestCase):
 def setUp(self):
  self.config=config();self.runtime=ExtendedFixture();self.core=FixtureWorkflow();self.agent=MissionWorkflow(self.core)
  for target,value in [('trusted_config',lambda:self.config),('get_runtime',lambda root:self.runtime),('get_missions',lambda root:self.agent)]:
   p=patch.object(release,target,value);p.start();self.addCleanup(p.stop)
  self.app=AppTest.from_file(ROOT/'app_release.py',default_timeout=120);self.app.session_state[AUTH]=LoginLimiter().authenticate(self.config,'operations_supervisor_01','Test-only password 123');self.app.run();self.app.checkbox(key='v4_ack_replay').check().run();self.press('Analyze this source mode');self.a=self.board()['shipments'][0]['order_id'];self.b=self.board()['shipments'][1]['order_id'];self.india=[x['signal_id'] for x in self.board()['signals'] if x['dataset']=='india_nepal'];self.crisis=[x['signal_id'] for x in self.board()['signals'] if x['dataset']=='crisismmd'];self.page('Source portfolio')
 def board(self):return self.app.session_state['_cs4_boards']['Dataset replay']
 def clean(self):self.assertFalse(self.app.exception,[str(x) for x in self.app.exception]);self.assertFalse(self.app.error,[x.value for x in self.app.error])
 def press(self,label):next(x for x in self.app.button if x.label==label).click().run();self.clean()
 def page(self,label):self.app.sidebar.radio[1].set_value(label).run();self.clean()
 def pick(self,sid):next(x for x in self.app.selectbox if x.label=='Inspect source message').set_value(sid).run();self.clean()
 def order(self,identifier):self.app.sidebar.selectbox[0].set_value(identifier).run();self.clean()
 def test_no_default_incident_and_inspection_only(self):
  self.assertIsNone(next(x for x in self.app.selectbox if x.label=='Inspect source message').value);self.pick(self.india[0]);self.assertEqual(self.board()['cases'][self.a]['linked_signals'],[]);self.assertEqual(len(self.runtime.calls),37)
 def test_source_association_carries_into_agent_workspace(self):
  self.pick(self.india[0]);self.press('Use this message for this order assessment');self.assertEqual(self.board()['cases'][self.a]['linked_signals'],[self.india[0]]);self.page('Agent workspace');self.assertEqual(next(x for x in self.app.selectbox if x.label=='India-Nepal record (optional)').value,self.india[0]);self.assertFalse(next(x for x in self.app.checkbox if x.label=='Approve this exact agent plan').value)
 def test_switch_order_restores_its_message_and_classification(self):
  self.pick(self.india[0]);self.press('Use this message for this order assessment');self.order(self.b);self.assertIsNone(next(x for x in self.app.selectbox if x.label=='Inspect source message').value);self.pick(self.crisis[0]);self.press('Use this message for this order assessment');self.order(self.a);self.assertEqual(next(x for x in self.app.selectbox if x.label=='Inspect source message').value,self.india[0]);self.order(self.b);self.assertEqual(next(x for x in self.app.selectbox if x.label=='Inspect source message').value,self.crisis[0]);self.assertEqual(len(self.runtime.calls),37)
 def test_classification_panel_uses_selected_message_result(self):
  for sid in [self.india[0],self.crisis[0]]:
   with patch.object(release.view,'incident',wraps=release.view.incident) as display:
    self.pick(sid);self.assertEqual(display.call_args.args[0],self.board()['signal_results'][sid])
 def test_agent_selection_restores_in_source_view(self):
  self.page('Agent workspace');next(x for x in self.app.selectbox if x.label=='India-Nepal record (optional)').set_value(self.india[1]).run();self.clean();self.page('Source portfolio');self.assertEqual(next(x for x in self.app.selectbox if x.label=='Inspect source message').value,self.india[1])
 def test_navigation_keeps_inspection_cursor_without_linking(self):
  self.pick(self.crisis[1]);self.page('Evidence & provenance');self.page('Source portfolio');self.assertEqual(next(x for x in self.app.selectbox if x.label=='Inspect source message').value,self.crisis[1]);self.assertEqual(self.board()['cases'][self.a]['linked_signals'],[])
 def test_remove_association_clears_agent_selection(self):
  self.pick(self.india[0]);self.press('Use this message for this order assessment');self.press('Remove this order-message association');self.assertEqual(self.board()['cases'][self.a]['linked_signals'],[]);self.page('Agent workspace');self.assertIsNone(next(x for x in self.app.selectbox if x.label=='India-Nepal record (optional)').value)
 def test_readonly_role_cannot_link_even_if_callback_submitted(self):
  self.config=config('academic_reviewer');self.app.session_state[AUTH]=LoginLimiter().authenticate(self.config,'operations_supervisor_01','Test-only password 123');self.app.run();self.pick(self.india[0]);button=next(x for x in self.app.button if x.label=='Use this message for this order assessment');self.assertTrue(button.disabled)
  before=deepcopy(self.board());state={AUTH:LoginLimiter().authenticate(self.config,'operations_supervisor_01','Test-only password 123'),'_cs4_boards':{'Dataset replay':before},'v4_mode':'Dataset replay','v4_order_replay':self.a}
  with patch.object(release.st,'session_state',state):release.associate_message(self.a,self.india[0])
  self.assertEqual(state['_cs4_boards']['Dataset replay']['cases'][self.a]['linked_signals'],[]);self.assertIn('AUTH_FORBIDDEN',state['_release_context_notice'])
 def test_changing_associations_drops_previous_plan_approval(self):
  self.page('Agent workspace');next(x for x in self.app.checkbox if x.label=='Approve this exact agent plan').check().run();next(x for x in self.app.selectbox if x.label=='India-Nepal record (optional)').set_value(self.india[0]).run();self.clean();self.assertFalse(next(x for x in self.app.checkbox if x.label=='Approve this exact agent plan').value);self.assertEqual(self.core.calls,[])
 def test_order_and_mode_changes_do_not_mutate_any_prediction(self):
  before=deepcopy(self.board()['shipment_results']);self.pick(self.india[0]);self.press('Use this message for this order assessment');self.order(self.b);self.app.sidebar.radio[0].set_value('Hypothetical sandbox').run();self.clean();self.app.sidebar.radio[0].set_value('Dataset replay').run();self.clean();self.assertEqual(before,self.board()['shipment_results'])
