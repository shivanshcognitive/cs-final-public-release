"""Operations-oriented tests: computed queues, selected context and immutable AI findings."""
from pathlib import Path
from copy import deepcopy
import json,unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from chainshield.dashboard.v3.operations import load_demo,new_board,analyze_demo,portfolio_rows,signal_rows,set_links,workflow_request,planning_input,save_workflow,review_stage,save_plan,digest
from chainshield.services.types import ServiceFault
from test_dashboard_v2 import ExtendedFixture
from test_dashboard import submit,ROWS
ROOT=Path(__file__).resolve().parents[1]

def initial():
    manifest,sha=load_demo(ROOT);return new_board(manifest,sha)
class OpsFixture(ExtendedFixture):
    pass

class OperationsTests(unittest.TestCase):
    def test_preview_has_context_without_fabricated_scores(self):
        board=initial();self.assertEqual(len(portfolio_rows(board)),24);self.assertEqual(len(signal_rows(board)),8);self.assertTrue(all(x['Late-risk estimate'] is None for x in portfolio_rows(board)));self.assertFalse(board['analyzed'])
    def test_demo_calls_real_service_interfaces_once_per_row(self):
        runtime=OpsFixture();progress=[];board=analyze_demo(runtime,initial(),True,lambda *x:progress.append(x))
        self.assertEqual(len(runtime.calls),33);self.assertEqual(len(board['shipment_results']),24);self.assertEqual(len(board['signal_results']),8);self.assertEqual(progress[-1][1:],(33,33))
        for kind,args in runtime.calls:
            if kind=='shipment':self.assertEqual(set(args[0]),{'order_id','shipping_mode','scheduled_shipping_days'})
    def test_domain_declaration_not_inferred(self):
        runtime=OpsFixture();analyze_demo(runtime,initial(),False)
        self.assertTrue(all(x[1][1] is False for x in runtime.calls if x[0]=='shipment'));self.assertTrue(all(x[1]['domain_eligible'] is False for x in runtime.calls if x[0]=='incident'))
    def test_signal_links_do_not_adjust_risk(self):
        board=analyze_demo(OpsFixture(),initial(),True);before=digest(board['shipment_results']);result=set_links(board,'CS-DEMO-1001',['SIG-01','SIG-02'],'hypothetical')
        self.assertEqual(digest(result['shipment_results']),before);self.assertEqual(result['cases']['CS-DEMO-1001']['association'],'hypothetical');self.assertEqual(board['cases']['CS-DEMO-1001']['linked_signals'],[])
    def test_same_dataset_and_forged_exposure_links_rejected(self):
        board=initial()
        for ids,association in [(['SIG-01','SIG-03'],'hypothetical'),(['SIG-01'],'independently_supported'),(['missing'],'hypothetical'),([[]],'hypothetical')]:
            with self.assertRaises(ServiceFault):set_links(board,'CS-DEMO-1001',ids,association)
    def test_empty_context_save_is_idempotent(self):
        board=initial();result=set_links(board,'CS-DEMO-1001',[],'hypothetical');self.assertEqual(result['activity'],[]);self.assertEqual(result['cases']['CS-DEMO-1001']['context_revision'],0)
    def test_workflow_only_selected_model_inputs_and_saved_signals(self):
        board=analyze_demo(OpsFixture(),initial(),True);board=set_links(board,'CS-DEMO-1002',['SIG-03','SIG-04'],'user_supplied');request=workflow_request(board,'CS-DEMO-1002','q')
        self.assertEqual(request['shipment']['record']['order_id'],'CS-DEMO-1002');self.assertEqual([x['incident_id'] for x in request['incidents']],['SIG-03','SIG-04']);self.assertNotIn('customer',request['shipment']['record']);self.assertFalse(request['generate'])
    def test_no_workflow_before_analysis(self):
        with self.assertRaises(ServiceFault):workflow_request(initial(),'CS-DEMO-1001','q')
    def test_hypothetical_planning_preserves_original_and_date(self):
        board=initial();request=planning_input(board,'CS-DEMO-1001',budget='750',actions=['MONITOR'],contacts=[],operations=False,scenario_date='2026-11-27');self.assertNotIn('scenario_order_date',request['original']);self.assertEqual(request['overrides']['scenario_order_date'],'2026-11-27');self.assertEqual(request['exposure']['status'],'unknown')
        for value in ['not-date','20261127','2026-02-31',True]:
            with self.assertRaises(ServiceFault):planning_input(board,'CS-DEMO-1001',budget='0',actions=[],contacts=[],operations=False,scenario_date=value)
    def test_planning_builder_accepted_by_real_scenario_service(self):
        from chainshield.services import ScenarioService
        board=initial();service=ScenarioService(ROOT)
        request=planning_input(board,'CS-DEMO-1001',budget='500',actions=['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],contacts=['carrier'],operations=True)
        response=service.evaluate(request);self.assertIsNone(response.error,response.to_dict());self.assertFalse(response.result['requested_bundle']['permitted'])
        request['budget_inr']='750';response=service.evaluate(request);self.assertIsNone(response.error);self.assertTrue(response.result['requested_bundle']['permitted']);self.assertEqual(set(request['original']),{'order_id'})
    def test_workflow_record_rejects_wrong_order_and_bad_duration(self):
        board=analyze_demo(OpsFixture(),initial(),True);request=workflow_request(board,'CS-DEMO-1001','q')
        with self.assertRaises(ServiceFault):save_workflow(board,'CS-DEMO-1002',request,{},0.1)
        with self.assertRaises(ServiceFault):save_workflow(board,'CS-DEMO-1001',request,{},float('nan'))
    def test_review_annotations_do_not_certify_or_mutate_findings(self):
        board=analyze_demo(OpsFixture(),initial(),True);before=digest(board['shipment_results']);board=review_stage(board,'CS-DEMO-1001','Investigating','Start review');board=review_stage(board,'CS-DEMO-1001','Reviewed','Reviewed for demo; exposure remains unknown')
        self.assertEqual(digest(board['shipment_results']),before);note=board['cases']['CS-DEMO-1001']['notes'][-1];self.assertFalse(note['verified_fact']);self.assertFalse(note['operational_authorization'])
    def test_illegal_stage_skip_and_empty_note_rejected(self):
        for stage,note in [('Reviewed','skip'),('Investigating','')]:
            with self.assertRaises(ServiceFault):review_stage(initial(),'CS-DEMO-1001',stage,note)
    def test_history_bounded_and_planning_carried_forward(self):
        board=analyze_demo(OpsFixture(),initial(),True);plan=planning_input(board,'CS-DEMO-1001',budget='750',actions=['MONITOR'],contacts=[],operations=False);request=workflow_request(board,'CS-DEMO-1001','q',plan);response=deepcopy(ROWS['combined_all_datasets'])
        for _ in range(5):board=save_workflow(board,'CS-DEMO-1001',request,response,0.1)
        case=board['cases']['CS-DEMO-1001'];self.assertEqual(len(case['history']),3);self.assertEqual(case['planning']['request'],plan);self.assertEqual(case['planning_revision'],5)
    def test_returned_row_failure_does_not_discard_other_results(self):
        class Partial(OpsFixture):
            def shipment(self,record,*a):
                if record['order_id']=='CS-DEMO-1002':return {'service':'shipment_risk','status':'error','result':None,'error':{'code':'UNAVAILABLE'}}
                return super().shipment(record,*a)
        board=analyze_demo(Partial(),initial(),True);rows=portfolio_rows(board);self.assertEqual(rows[1]['Model state'],'Failed');self.assertIsNotNone(rows[0]['Late-risk estimate']);self.assertEqual(len(board['signal_results']),8)

class OperationsUITests(unittest.TestCase):
    def setUp(self):
        self.runtime=OpsFixture();self.rp=patch('chainshield.dashboard.v3.app.get_runtime',return_value=self.runtime);self.rp.start();self.addCleanup(self.rp.stop);self.gp=patch('chainshield.dashboard.v3.app.local_review_allowed',return_value=True);self.gp.start();self.addCleanup(self.gp.stop);self.app=AppTest.from_file(ROOT/'app_v3.py',default_timeout=120).run()
    def page(self,label):self.app.sidebar.radio[0].set_value(label).run();return self.app
    def clean(self):self.assertFalse(self.app.exception,[str(x) for x in self.app.exception]);self.assertFalse(self.app.error,[x.value for x in self.app.error])
    def analyze(self):self.app.checkbox(key='v3_demo_suitability').check().run();submit(self.app,'Analyze demonstration portfolio');self.clean()
    def board(self):return self.app.session_state['_cs3_board']
    def test_first_view_is_unscored_portfolio_not_empty_form(self):
        self.clean();self.assertGreater(len(self.app.dataframe),0);self.assertEqual(self.runtime.calls,[]);self.assertEqual(len(self.board()['shipments']),24)
    def test_all_screens_before_analysis_have_safe_context(self):
        for page in ['Shipment desk','Signal desk','Investigation','Response planning','Research & audit','Analysis lab']:self.page(page);self.clean()
        self.assertEqual(self.runtime.calls,[])
    def test_analyze_populates_queues_navigation_does_not_repeat(self):
        self.analyze();self.assertEqual(len(self.runtime.calls),33);self.page('Shipment desk');self.page('Signal desk');self.clean();self.assertEqual(len(self.runtime.calls),33)
    def test_selected_order_carries_across_views(self):
        self.analyze();self.app.sidebar.selectbox[0].set_value('CS-DEMO-1003').run();self.page('Shipment desk');self.clean();self.assertEqual(self.app.session_state['v3_order'],'CS-DEMO-1003');self.page('Response planning');self.clean();self.assertEqual(self.app.session_state['v3_order'],'CS-DEMO-1003')
    def test_attach_signal_then_investigate_uses_saved_context(self):
        self.analyze();before=digest(self.board()['shipment_results']);self.page('Signal desk');next(b for b in self.app.button if b.label.startswith('Attach hypothetical')).click().run();self.clean();self.page('Investigation');submit(self.app,'Run selected-order investigation');self.clean();self.assertEqual(self.board()['cases']['CS-DEMO-1001']['linked_signals'],['SIG-01']);request=self.runtime.calls[-1][1][0];self.assertEqual(request['incidents'][0]['incident_id'],'SIG-01');self.assertEqual(digest(self.board()['shipment_results']),before)
    def test_planning_and_review_stage_persist_per_order(self):
        self.analyze();self.page('Response planning');submit(self.app,'Evaluate selected-order response');self.clean();next(x for x in self.app.text_area if x.label=='Observation / unresolved question').set_value('Need carrier confirmation; no exposure verified.');submit(self.app,'Record review handover');self.clean();self.assertEqual(self.board()['cases']['CS-DEMO-1001']['stage'],'Investigating');self.assertIsNotNone(self.board()['cases']['CS-DEMO-1001']['planning'])
    def test_overview_inspect_order_callback_and_filters(self):
        self.analyze();self.app.selectbox(key='v3_queue_order').set_value('CS-DEMO-1004');submit(self.app,'Inspect order');self.clean();self.assertEqual(self.app.session_state['v3_order'],'CS-DEMO-1004');self.assertEqual(self.app.session_state['v3_page'],'Shipment desk')
    def test_independent_csv_lab_does_not_merge_into_portfolio(self):
        self.page('Analysis lab');submit(self.app,'Analyze independent batch');self.clean();self.assertEqual(len(self.board()['shipments']),24);self.assertFalse(self.board()['analyzed']);self.assertIn('Shipment orders',self.board()['lab_results'])
    def test_failed_batch_replaces_previous_display(self):
        self.page('Analysis lab');submit(self.app,'Analyze independent batch');self.clean();self.app.text_area(key='v3_lab_csv_Shipment orders').set_value('bad headers');submit(self.app,'Analyze independent batch')
        self.assertTrue(self.app.error);self.assertEqual(self.board()['lab_results']['Shipment orders']['status'],'invalid_input');self.assertIsNone(self.board()['lab_results']['Shipment orders']['result'])
    def test_session_isolation_and_gate(self):
        self.analyze();other=AppTest.from_file(ROOT/'app_v3.py',default_timeout=120).run();self.assertFalse(other.session_state['_cs3_board']['analyzed'])
        with patch('chainshield.dashboard.v3.app.local_review_allowed',return_value=False):
            blocked=AppTest.from_file(ROOT/'app_v3.py',default_timeout=60).run();self.assertTrue(blocked.error);self.assertNotIn('_cs3_board',blocked.session_state)
if __name__=='__main__':unittest.main()
