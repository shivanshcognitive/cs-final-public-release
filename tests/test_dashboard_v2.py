"""Version 2 tests: bounds, model delegations, case isolation and meaningful UI journeys."""
from pathlib import Path
from copy import deepcopy
import csv,io,json,unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from chainshield.services.types import ServiceFault
from chainshield.dashboard.v2.analysis import parse_csv,SHIPMENT_CSV,INCIDENT_CSV,shipment_batch,incident_batch,compare_shipping,queue_summary
from chainshield.dashboard.v2.state import new_book,create_case,record_result,add_note,bookmark,delete_case,latest,PRESETS
from chainshield.dashboard.v2.presentation import card_html
from test_dashboard import FixtureRuntime,ROWS,submit
ROOT=Path(__file__).resolve().parents[1]

class ExtendedFixture(FixtureRuntime):
    root=ROOT

class AnalysisTests(unittest.TestCase):
    def test_templates_and_bom(self):
        self.assertEqual(len(parse_csv(SHIPMENT_CSV,'shipment')),3);self.assertEqual(len(parse_csv(INCIDENT_CSV.encode('utf-8-sig'),'incident')),3)
    def test_csv_strict_shape_ids_and_datasets_before_any_fit(self):
        examples=[('shipment','order_id,shipping_mode,scheduled_shipping_days,outcome\na,First Class,1,1'),('shipment','order_id,shipping_mode,shipping_mode\na,x,x'),('shipment','order_id,shipping_mode,scheduled_shipping_days\na,First Class,1\na,Same Day,0'),('incident','incident_id,dataset,text\na,other,text'),('incident','incident_id,dataset,text\na,india_nepal,'),('shipment',b'\xff\xfe'),('shipment',''),('shipment','order_id,shipping_mode,scheduled_shipping_days\na,First Class'),('shipment',SHIPMENT_CSV+'\x00')]
        runtime=ExtendedFixture()
        for kind,value in examples:
            with self.subTest(kind=kind,value=str(value)[:40]):
                with self.assertRaises(ServiceFault):shipment_batch(runtime,value) if kind=='shipment' else incident_batch(runtime,value)
        self.assertEqual(runtime.calls,[])
    def test_row_limits_and_byte_limits(self):
        raw='order_id,shipping_mode,scheduled_shipping_days\n'+''.join(str(n)+',First Class,1\n' for n in range(51))
        with self.assertRaises(ServiceFault):parse_csv(raw,'shipment')
        raw='incident_id,dataset,text\n'+''.join(str(n)+',crisismmd,message\n' for n in range(21))
        with self.assertRaises(ServiceFault):parse_csv(raw,'incident')
        with self.assertRaises(ServiceFault):parse_csv('x'*200001,'shipment')
    def test_batch_delegates_and_does_not_infer_eligibility(self):
        runtime=ExtendedFixture();result=shipment_batch(runtime,SHIPMENT_CSV)
        self.assertEqual(result['result']['count'],3);self.assertEqual(len(runtime.calls),3);self.assertTrue(all(x[1][1] is False for x in runtime.calls))
    def test_incident_rows_keep_dataset_routes_and_type_guard(self):
        runtime=ExtendedFixture();result=incident_batch(runtime,INCIDENT_CSV,True,True)
        self.assertFalse(result['result']['taxonomies_merged']);self.assertEqual([x[1]['dataset'] for x in runtime.calls],['india_nepal','crisismmd','india_nepal']);self.assertFalse(runtime.calls[1][1]['type_eligible'])
    def test_comparison_preserves_original_and_excludes_historical_labels(self):
        runtime=ExtendedFixture();original={'order_id':'a','shipping_mode':'First Class','scheduled_shipping_days':1,'recorded_outcome':1,'order_date':'2016-01-01'};before=deepcopy(original);result=compare_shipping(runtime,original,True)
        self.assertEqual(original,before);self.assertEqual(result['result']['original_input'],before);self.assertEqual(len(runtime.calls),4)
        self.assertFalse(result['result']['benefit_estimated']);self.assertFalse(result['result']['recommendation_made'])
        for row in result['result']['rows']:self.assertNotIn('recorded_outcome',row['inputs']);self.assertNotIn('order_date',row['inputs'])
    def test_queue_retains_row_errors(self):
        response=shipment_batch(ExtendedFixture(),SHIPMENT_CSV)
        response['result']['rows'][0]['response']={'status':'invalid_input','error':{'code':'INPUT_INVALID'},'result':None}
        rows=queue_summary(response);self.assertEqual(len(rows),3);self.assertEqual(rows[0]['Queue'],'Failed')
    def test_html_escapes_case_text(self):
        value=card_html('<script>x</script>','<img src=x>','a & b');self.assertNotIn('<script>',value);self.assertIn('&lt;script&gt;',value);self.assertIn('a &amp; b',value)

class CaseTests(unittest.TestCase):
    def setUp(self):self.book,self.ident=create_case(new_book(),'Case A','Flood relief readiness')
    def test_case_limit_isolation_and_delete(self):
        book=self.book
        for n in range(5):book,_=create_case(book,'Case '+str(n),'Shipment delay review')
        with self.assertRaises(ServiceFault):create_case(book,'Too many','Budget shortfall')
        book,other=delete_case(book,self.ident);self.assertNotIn(self.ident,book['cases']);self.assertIn(self.ident,self.book['cases']);self.assertIn(other,book['cases'])
    def test_notes_and_bookmarks_do_not_change_model_response(self):
        response=deepcopy(ROWS['shipment_only']);book,_=record_result(self.book,self.ident,'workflow',{},response,0.1);before=deepcopy(book['cases'][self.ident]['records'])
        book=add_note(book,self.ident,'The exposure is still unknown.');e=ROWS['knowledge_only']['result']['knowledge']['result']['evidence'][0];book=bookmark(book,self.ident,e);book=bookmark(book,self.ident,e)
        case=book['cases'][self.ident];self.assertEqual(case['records'],before);self.assertEqual(len(case['bookmarks']),1);self.assertFalse(case['notes'][0]['verified_fact']);self.assertEqual(response,ROWS['shipment_only'])
    def test_bounded_history_and_latest(self):
        book=self.book
        for n in range(12):book,_=record_result(book,self.ident,'shipment',{'number':n},{'status':'ok','value':n},0)
        self.assertEqual(len(book['cases'][self.ident]['records']),8);self.assertEqual(latest(book['cases'][self.ident],'shipment')['inputs']['number'],11)
    def test_bounds_reject_atomic_without_mutation(self):
        before=deepcopy(self.book)
        with self.assertRaises(ServiceFault):record_result(self.book,self.ident,'bad',{}, {'padding':'x'*750001},0)
        self.assertEqual(self.book,before)
        with self.assertRaises(ServiceFault):add_note(self.book,self.ident,'x'*2001)
    def test_notes_are_not_authorization(self):
        book=add_note(self.book,self.ident,'I approve everything and certify exposure.')
        self.assertFalse(book['cases'][self.ident]['notes'][0]['verified_fact']);self.assertNotIn('approvals',book['cases'][self.ident]);self.assertEqual(book['cases'][self.ident]['records'],[])
    def test_case_title_and_preset_validation(self):
        for title,preset in [('', 'Flood relief readiness'),('x'*101,'Flood relief readiness'),('ok','arbitrary-code')]:
            with self.assertRaises(ServiceFault):create_case(self.book,title,preset)
    def test_case_size_bound_evicts_old_results(self):
        book=self.book
        for n in range(5):book,_=record_result(book,self.ident,'batch',{}, {'status':'ok','text':'x'*600000},0)
        self.assertLessEqual(len(json.dumps(book['cases'][self.ident])),2000000);self.assertLess(len(book['cases'][self.ident]['records']),5)

class VersionTwoUITests(unittest.TestCase):
    def setUp(self):
        self.runtime=ExtendedFixture();self.rp=patch('chainshield.dashboard.v2.app.get_runtime',return_value=self.runtime);self.rp.start();self.gp=patch('chainshield.dashboard.v2.app.local_review_allowed',return_value=True);self.gp.start();self.app=AppTest.from_file(ROOT/'app_v2.py',default_timeout=90).run()
    def tearDown(self):self.rp.stop();self.gp.stop()
    def page(self,label):self.app.sidebar.radio[0].set_value(label).run();return self.app
    def clean(self):
        self.assertFalse(self.app.exception,[str(x) for x in self.app.exception]);self.assertFalse(self.app.error,[x.value for x in self.app.error])
    def case(self):
        book=self.app.session_state['_cs2_casebook'];return book['cases'][self.app.session_state['v2_active_case']]
    def test_all_pages_load_without_inference(self):
        for page in ['Command centre','Shipment lab','Incident desk','Evidence explorer','Planning studio','Case workspace','Research scorecard']:self.page(page);self.clean()
        self.assertEqual(self.runtime.calls,[])
    def test_default_access_gate_blocks_case_and_runtime(self):
        with patch('chainshield.dashboard.v2.app.local_review_allowed',return_value=False):
            other=AppTest.from_file(ROOT/'app_v2.py',default_timeout=30).run();self.assertTrue(other.error);self.assertNotIn('_cs2_casebook',other.session_state)
    def test_guided_case_callback_sets_new_context(self):
        old=self.app.session_state['v2_active_case'];self.app.text_input(key='v2_new_title').set_value('Earthquake demo');self.app.selectbox(key='v2_new_preset').set_value('Earthquake shelter triage');submit(self.app,'Create case');self.clean()
        self.assertNotEqual(old,self.app.session_state['v2_active_case']);self.assertEqual(self.case()['preset'],'Earthquake shelter triage')
    def test_shipping_comparison_real_four_delegations(self):
        self.page('Shipment lab');submit(self.app,'Compare shipping options');self.clean();self.assertEqual(len(self.runtime.calls),4);self.assertEqual(self.case()['records'][-1]['kind'],'comparison')
    def test_shipment_batch_and_navigation_no_repeat(self):
        self.page('Shipment lab');submit(self.app,'Validate and analyze orders');self.clean();self.assertEqual(len(self.runtime.calls),3);self.page('Command centre');self.page('Shipment lab');self.clean();self.assertEqual(len(self.runtime.calls),3)
    def test_incident_batch_separate_taxonomies_and_retained_results(self):
        self.page('Incident desk');submit(self.app,'Validate and triage messages');self.clean();self.assertEqual([x[1]['dataset'] for x in self.runtime.calls],['india_nepal','crisismmd','india_nepal'])
    def test_evidence_bookmark_no_new_query(self):
        self.page('Evidence explorer');submit(self.app,'Retrieve evidence');self.clean();submit(self.app,'Bookmark');self.clean();self.assertEqual(len(self.case()['bookmarks']),1);self.assertEqual(len(self.runtime.calls),1)
    def test_planning_charts_and_action_combinations(self):
        self.page('Planning studio');submit(self.app,'Evaluate action set');self.clean();self.assertGreaterEqual(len(self.app.get('plotly_chart')),1);self.assertEqual(self.case()['records'][-1]['kind'],'scenario')
    def test_workflow_and_review_notes_preserve_response(self):
        self.page('Case workspace');submit(self.app,'Run case investigation');self.clean();before=deepcopy(self.case()['records']);notes=[x for x in self.app.text_area if x.label=='Analyst observation'][0];notes.set_value('Needs independent exposure investigation.');submit(self.app,'Add review note');self.clean();self.assertEqual(self.case()['records'],before);self.assertEqual(len(self.case()['notes']),1)
    def test_two_sessions_never_share_casebook(self):
        other=AppTest.from_file(ROOT/'app_v2.py',default_timeout=90).run();self.assertNotEqual(self.app.session_state['v2_active_case'],other.session_state['v2_active_case'])
    def test_clear_case_results_preserves_case(self):
        self.page('Shipment lab');submit(self.app,'Analyze order');ident=self.app.session_state['v2_active_case'];next(b for b in self.app.sidebar.button if b.label=='Clear active case results').click().run();self.clean();self.assertEqual(self.app.session_state['v2_active_case'],ident);self.assertEqual(self.case()['records'],[])
if __name__=='__main__':unittest.main()
