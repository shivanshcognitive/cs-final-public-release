"""Actual dataset provenance and source-mode UI tests; UI runtime outputs are fixtures."""
from pathlib import Path
from copy import deepcopy
import csv,json,hashlib,unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from chainshield.dashboard.v4.catalog import load_catalog,create_board,analyze_source,build_request,reference_rows,save_mission
from chainshield.agents.missions import MissionWorkflow
from chainshield.services.types import ServiceFault
from test_dashboard_v2 import ExtendedFixture
from test_agent_missions import FixtureWorkflow
from test_dashboard import submit
ROOT=Path(__file__).resolve().parents[1]

class CatalogTests(unittest.TestCase):
    def test_actual_and_synthetic_modes_are_distinct(self):
        real,sha=load_catalog(ROOT,'Dataset replay');fake,other=load_catalog(ROOT,'Hypothetical sandbox');self.assertFalse(real['synthetic']);self.assertTrue(fake['synthetic']);self.assertEqual(len(real['shipments']),24);self.assertEqual(len(real['signals']),12);self.assertEqual(len(fake['signals']),8);self.assertNotEqual(sha,other)
    def test_actual_values_texts_dates_and_labels_match_source_records(self):
        bundle,_=load_catalog(ROOT,'Dataset replay')
        for dataset,meta in bundle['source_files'].items():
            p=ROOT/meta['path'];self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),meta['sha256']);needed={x['provenance']['prepared_row']:x for x in bundle['shipments']+bundle['signals'] if x['provenance']['dataset']==dataset}
            with p.open(encoding='utf-8-sig',newline='') as stream:
                for index,row in enumerate(csv.DictReader(stream),2):
                    if index not in needed:continue
                    item=needed.pop(index)
                    if dataset=='dataco':self.assertEqual(item['original_order_date'],row['order_date']);self.assertEqual(str(item['recorded_outcome']),row['label']);self.assertEqual(item['shipping_mode'],row['shipping_mode'])
                    else:self.assertEqual(item['text'],row['text_original'] if dataset=='crisismmd' else row['text'])
            self.assertEqual(needed,{})
    def test_development_only_selection_and_attribution(self):
        bundle,_=load_catalog(ROOT,'Dataset replay');self.assertTrue(all(x['provenance']['partition']=='dev' for x in bundle['shipments']+bundle['signals']));self.assertEqual(len(bundle['attributions']),3);self.assertIn('CC BY-NC-SA 4.0',[x['published_license'] for x in bundle['attributions']]);self.assertTrue(all('@' not in x['text'] for x in bundle['signals']))
    def test_analysis_calls_exclude_targets_dates_and_label_derived_hints(self):
        bundle,sha=load_catalog(ROOT,'Dataset replay');runtime=ExtendedFixture();board=analyze_source(runtime,create_board(bundle,sha,'Dataset replay'))
        self.assertEqual(len(runtime.calls),37)
        for kind,value in runtime.calls:
            if kind=='shipment':self.assertEqual(set(value[0]),{'order_id','shipping_mode','scheduled_shipping_days'})
            if kind=='incident':self.assertIsNone(value['disaster_type_hint'])
        self.assertEqual(board['shipments'][0]['original_values'],bundle['shipments'][0]['original_values'])
    def test_catalog_plan_keeps_references_outside_execution(self):
        bundle,sha=load_catalog(ROOT,'Dataset replay');board=create_board(bundle,sha,'Dataset replay');ids=[next(x['signal_id'] for x in board['signals'] if x['dataset']==ds) for ds in ['india_nepal','crisismmd']];request,refs,source=build_request(board,board['shipments'][0]['order_id'],ids,'q')
        self.assertTrue(refs['shipment']);self.assertNotIn('reference',request);self.assertNotIn('label',request['shipment']['record']);self.assertEqual(source['partition'],'dev')
    def test_mission_from_other_source_mode_cannot_be_saved(self):
        bundle,sha=load_catalog(ROOT,'Dataset replay');board=create_board(bundle,sha,'Dataset replay');identifier=board['shipments'][0]['order_id']
        response={'status':'review_required','result':{'plan':{'source_context':{'source_mode':'Hypothetical sandbox','source_manifest_sha256':sha,'order_id':identifier}}}}
        with self.assertRaises(ServiceFault):save_mission(board,identifier,response)
    def test_synthetic_has_no_fabricated_reference_diagnostics(self):
        bundle,sha=load_catalog(ROOT,'Hypothetical sandbox');board=analyze_source(ExtendedFixture(),create_board(bundle,sha,'Hypothetical sandbox'));self.assertEqual(reference_rows(board),[])
    def test_source_boards_and_mission_history_do_not_mutate_catalog(self):
        bundle,sha=load_catalog(ROOT,'Dataset replay');before=deepcopy(bundle);a=create_board(bundle,sha,'Dataset replay');b=create_board(bundle,sha,'Dataset replay')
        for n in range(5):a=save_mission(a,a['shipments'][0]['order_id'],{'service':'agent_mission','request_id':str(n),'status':'review_required','result':{}})
        self.assertEqual(len(a['mission_records'][a['shipments'][0]['order_id']]),3);self.assertEqual(b['mission_records'],{});self.assertEqual(bundle,before)

class V4UITests(unittest.TestCase):
    def setUp(self):
        self.runtime=ExtendedFixture();self.core=FixtureWorkflow();self.agent=MissionWorkflow(self.core)
        self.rp=patch('chainshield.dashboard.v4.app.get_runtime',return_value=self.runtime);self.rp.start();self.addCleanup(self.rp.stop);self.mp=patch('chainshield.dashboard.v4.app.get_missions',return_value=self.agent);self.mp.start();self.addCleanup(self.mp.stop);self.gp=patch('chainshield.dashboard.v4.app.local_review_allowed',return_value=True);self.gp.start();self.addCleanup(self.gp.stop);self.app=AppTest.from_file(ROOT/'app_v4.py',default_timeout=120).run()
    def clean(self):self.assertFalse(self.app.exception,[str(x) for x in self.app.exception]);self.assertFalse(self.app.error,[x.value for x in self.app.error])
    def page(self,label):self.app.sidebar.radio[1].set_value(label).run();return self.app
    def analyze(self):self.app.checkbox(key='v4_ack_replay').check().run();submit(self.app,'Analyze this source mode');self.clean()
    def current(self):return self.app.session_state['_cs4_boards'][self.app.session_state['v4_mode']]
    def test_replay_is_default_and_never_prefills_predictions(self):
        self.clean();self.assertEqual(self.app.session_state['v4_mode'],'Dataset replay');self.assertFalse(self.current()['synthetic']);self.assertEqual(self.current()['shipment_results'],{});self.assertEqual(self.runtime.calls,[])
    def test_modes_preserve_isolated_state(self):
        self.analyze();self.app.sidebar.radio[0].set_value('Hypothetical sandbox').run();self.clean();self.assertFalse(self.current()['analyzed']);self.assertTrue(self.current()['synthetic']);self.app.sidebar.radio[0].set_value('Dataset replay').run();self.clean();self.assertTrue(self.current()['analyzed'])
    def test_all_pages_load_without_new_tool_calls(self):
        for page in ['Source portfolio','Agent workspace','Evidence & provenance','Research & audit']:self.page(page);self.clean()
        self.assertEqual(self.runtime.calls,[])
    def test_source_analysis_and_reference_charts(self):
        self.analyze();self.page('Source portfolio');self.clean();self.assertEqual(len(self.runtime.calls),37);self.assertGreaterEqual(len(self.app.get('plotly_chart')),3)
    def test_plan_requires_approval_and_executes_actual_agent_steps(self):
        self.analyze();self.page('Agent workspace');self.clean();button=next(x for x in self.app.button if x.label=='Run approved agent mission');self.assertTrue(button.disabled)
        approval=next(x for x in self.app.checkbox if x.label=='Approve this exact agent plan');approval.check().run();submit(self.app,'Run approved agent mission');self.clean();self.assertEqual(len(self.core.calls),1)
        history=self.current()['mission_records'];record=next(iter(history.values()))[-1];self.assertEqual(len(record['result']['agent_trace']),5)
    def test_plan_changes_reset_approval(self):
        self.analyze();self.page('Agent workspace');next(x for x in self.app.checkbox if x.label=='Approve this exact agent plan').check().run();self.app.text_input(key=next(x.key for x in self.app.text_input if x.label=='Guidance question')).set_value('What logistics assessment is needed?').run();self.clean();self.assertFalse(next(x for x in self.app.checkbox if x.label=='Approve this exact agent plan').value);self.assertEqual(self.core.calls,[])
    def test_goal_without_messages_requires_explicit_selection(self):
        self.analyze();self.page('Agent workspace');self.app.selectbox(key='v4_goal_replay').set_value('Signal triage').run();self.clean();self.assertTrue(any('requires selected messages' in x.value for x in self.app.warning));self.assertEqual(self.core.calls,[])
    def test_mission_selection_restores_after_evidence_navigation(self):
        self.analyze();self.page('Agent workspace');signals=self.current()['signals'];selected=next(x['signal_id'] for x in signals if x['dataset']=='india_nepal');next(x for x in self.app.selectbox if x.label=='India-Nepal record (optional)').set_value(selected).run();next(x for x in self.app.checkbox if x.label=='Approve this exact agent plan').check().run();submit(self.app,'Run approved agent mission');self.clean();self.page('Evidence & provenance');self.page('Agent workspace');self.clean();self.assertEqual(next(x for x in self.app.selectbox if x.label=='India-Nepal record (optional)').value,selected)
    def test_gate_blocks_source_board_creation(self):
        with patch('chainshield.dashboard.v4.app.local_review_allowed',return_value=False):
            other=AppTest.from_file(ROOT/'app_v4.py',default_timeout=60).run();self.assertTrue(other.error);self.assertNotIn('_cs4_boards',other.session_state)
if __name__=='__main__':unittest.main()
