"""Streamlit interaction tests use labelled saved fixtures; controller checks remain separate."""
from pathlib import Path
from copy import deepcopy
import json,unittest,math
from unittest.mock import patch,Mock
from streamlit.testing.v1 import AppTest
from chainshield.dashboard.controller import DashboardRuntime,local_review_allowed,safe_source_url,probability_rows,scenario_request
from chainshield.services.types import ServiceFault
ROOT=Path(__file__).resolve().parents[1]
ROWS={x['case']:x['response'] for x in json.loads((ROOT/'artifacts/agents/langgraph-v1/examples/examples.json').read_text(encoding='utf-8'))}

class FixtureRuntime:
    def __init__(self):self.calls=[];self.fail=False
    def overview(self):return DashboardRuntime(ROOT).overview()
    def shipment(self,*a):
        self.calls.append(('shipment',a))
        if self.fail:raise RuntimeError('PRIVATE_EXCEPTION_DETAIL')
        return deepcopy(ROWS['shipment_only']['result']['intelligence']['shipment'])
    def incident(self,**kw):
        self.calls.append(('incident',kw));name='india_nepal_only' if kw['dataset']=='india_nepal' else 'crisismmd_only'
        return deepcopy(ROWS[name]['result']['intelligence']['incidents'][0])
    def knowledge(self,*a):self.calls.append(('knowledge',a));return deepcopy(ROWS['knowledge_only']['result']['knowledge'])
    def scenario(self,*a):self.calls.append(('scenario',a));return deepcopy(ROWS['combined_all_datasets']['result']['scenario'])
    def combined(self,*a):self.calls.append(('combined',a));return deepcopy(ROWS['combined_all_datasets'])

def submit(app,label):return next(b for b in app.button if b.label==label).click().run()

class ControllerTests(unittest.TestCase):
    def test_loopback_and_explicit_optin_both_required(self):
        self.assertTrue(local_review_allowed(['app.py','--local-review'],'127.0.0.1'))
        for argv,address in ((['app.py'],'127.0.0.1'),(['--local-review'],'0.0.0.0'),(['--local-review'],None),(['--local-review'],'example.com'),(['--local-review=false'],'127.0.0.1')):
            self.assertFalse(local_review_allowed(argv,address))
    def test_unsafe_source_links_rejected(self):
        for value in ('javascript:alert(1)','file:///C:/private','https://user:secret@example.com','https://example.com/\nx',None,'//example.com'):
            self.assertIsNone(safe_source_url(value))
        self.assertEqual(safe_source_url('https://log.logcluster.org/en/logistics-assessment'),'https://log.logcluster.org/en/logistics-assessment')
    def test_probabilities_remain_separate_and_finite(self):
        rows=probability_rows({'raw_probabilities':{'flood':0.7},'calibrated_probabilities':{'flood':0.9}})
        self.assertEqual([x['Probability'] for x in rows],[0.7,0.9]);self.assertNotEqual(rows[0]['Representation'],rows[1]['Representation'])
        for value in (float('nan'),float('inf'),-0.1,1.1,True):
            with self.assertRaises(ServiceFault):probability_rows({'raw_probabilities':{'x':value}})
    def test_original_and_hypothetical_values_separate(self):
        value=scenario_request(budget='500',actions=['MONITOR'],contacts=[],operations=False,order_id='demo',original_date='2016-01-01',original_outcome='1',scenario_date='2020-01-01',exposure='hypothetical')
        self.assertEqual(value['original']['order_date'],'2016-01-01');self.assertEqual(value['overrides']['scenario_order_date'],'2020-01-01');self.assertEqual(value['original']['recorded_outcome'],1)
    def test_generation_cannot_be_enabled_by_ui_request(self):
        runtime=DashboardRuntime(ROOT)
        with self.assertRaises(ServiceFault):runtime.combined({'question':'q','generate':True})
        self.assertIsNone(runtime.tools._provider)
    def test_overview_reads_frozen_final_evidence(self):
        value=DashboardRuntime(ROOT).overview();self.assertEqual(len(value['metrics']),6)
        row=next(x for x in value['metrics'] if x['Dataset / task'].startswith('DataCo'))
        self.assertAlmostEqual(row['Final macro-F1'],0.6887612269967335)
    def test_controller_delegates_no_eligibility_inference(self):
        runtime=DashboardRuntime(ROOT);runtime.tools=Mock()
        from chainshield.services.types import ServiceResponse
        runtime.tools.shipment.return_value=ServiceResponse('shipment_risk','fixture','review_required',{})
        runtime.shipment({'shipping_mode':'First Class'},False)
        args=runtime.tools.shipment.call_args.args;self.assertFalse(args[0]['domain_eligible'])
    def test_combined_input_is_not_mutated(self):
        runtime=DashboardRuntime(ROOT);runtime.workflow=Mock();runtime.workflow.invoke.return_value=__import__('chainshield.services.types',fromlist=['ServiceResponse']).ServiceResponse('agent_workflow','fixture','review_required',{})
        value={'question':'q'};runtime.combined(value);self.assertEqual(value,{'question':'q'});self.assertFalse(runtime.workflow.invoke.call_args.args[0]['generate'])

class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.runtime=FixtureRuntime();self.runtime_patch=patch('chainshield.dashboard.app.get_runtime',return_value=self.runtime);self.runtime_patch.start()
        self.gate_patch=patch('chainshield.dashboard.app.local_review_allowed',return_value=True);self.gate_patch.start()
        self.app=AppTest.from_file(ROOT/'app.py',default_timeout=60).run()
    def tearDown(self):self.gate_patch.stop();self.runtime_patch.stop()
    def page(self,label):self.app.sidebar.radio[0].set_value(label).run();return self.app
    def assert_clean(self):self.assertEqual(len(self.app.exception),0,[str(x) for x in self.app.exception])
    def test_overview_loads_and_no_inference_on_navigation(self):
        self.assert_clean();self.assertEqual(len(self.app.dataframe),1);self.assertEqual(self.runtime.calls,[])
        for page in ['Shipment risk','Incident analysis','Knowledge search','Scenario planning','Combined workflow']:
            self.page(page);self.assert_clean()
        self.assertEqual(self.runtime.calls,[])
    def test_default_gate_blocks_resources(self):
        with patch('chainshield.dashboard.app.local_review_allowed',return_value=False):
            self.app.run();self.assert_clean();self.assertIn('Protected application',self.app.error[0].value)
    def test_shipment_submit_renders_probabilities_and_contributions(self):
        self.page('Shipment risk');submit(self.app,'Predict shipment risk');self.assert_clean()
        self.assertEqual(self.runtime.calls[0][0],'shipment');self.assertGreaterEqual(len(self.app.get('plotly_chart')),2)
        self.assertTrue(any(m.label=='Accepted label' for m in self.app.metric))
    def test_results_retained_without_repeating_inference(self):
        self.page('Shipment risk');submit(self.app,'Predict shipment risk');self.app.run();self.page('Overview');self.page('Shipment risk');self.assert_clean();self.assertEqual(len(self.runtime.calls),1)
    def test_eligibility_defaults_to_unconfirmed(self):
        self.page('Shipment risk');submit(self.app,'Predict shipment risk');self.assertFalse(self.runtime.calls[0][1][1])
    def test_india_nepal_submit_has_three_tasks(self):
        self.page('Incident analysis');submit(self.app,'Analyze incident');self.assert_clean()
        self.assertEqual(self.runtime.calls[0][1]['dataset'],'india_nepal');self.assertFalse(self.runtime.calls[0][1]['type_eligible'])
        self.assertEqual(sum(m.label=='Accepted label' for m in self.app.metric),3)
    def test_crisismmd_submit_has_two_tasks(self):
        self.page('Incident analysis');self.app.selectbox(key='incident_dataset').set_value('crisismmd').run();submit(self.app,'Analyze incident');self.assert_clean()
        self.assertEqual(self.runtime.calls[0][1]['dataset'],'crisismmd');self.assertEqual(sum(m.label=='Accepted label' for m in self.app.metric),2)
    def test_knowledge_has_sources_no_generation_controls(self):
        self.page('Knowledge search');submit(self.app,'Search guidance');self.assert_clean();self.assertEqual(self.runtime.calls[0][0],'knowledge')
        self.assertGreater(len(self.app.get('link_button')),0);self.assertFalse(any('key' in x.label.lower() for x in self.app.text_input))
    def test_scenario_over_budget_visible(self):
        self.page('Scenario planning');submit(self.app,'Check scenario constraints');self.assert_clean()
        self.assertTrue(any('does not meet' in x.value for x in self.app.warning));self.assertTrue(any(m.label=='Exposure status' for m in self.app.metric))
    def test_combined_all_dataset_controls_and_trace(self):
        self.page('Combined workflow');self.app.checkbox(key='combined_use_crisis').check().run();submit(self.app,'Run combined workflow');self.assert_clean()
        request=self.runtime.calls[0][1][0];self.assertEqual([x['dataset'] for x in request['incidents']],['india_nepal','crisismmd']);self.assertFalse(request['generate']);self.assertGreater(len(self.app.dataframe),1)
    def test_safe_failure_replaces_prior_result(self):
        self.page('Shipment risk');submit(self.app,'Predict shipment risk');self.runtime.fail=True;submit(self.app,'Predict shipment risk');self.assert_clean()
        self.assertTrue(any('DASHBOARD_ACTION_FAILED' in x.value for x in self.app.error));self.assertNotIn('PRIVATE_EXCEPTION_DETAIL',str(self.app));self.assertEqual(len(self.app.metric),0)
    def test_clear_results_and_session_isolation(self):
        self.page('Shipment risk');submit(self.app,'Predict shipment risk');self.assertIn('_result_shipment',self.app.session_state)
        other=AppTest.from_file(ROOT/'app.py',default_timeout=60).run();other.sidebar.radio[0].set_value('Shipment risk').run();self.assertNotIn('_result_shipment',other.session_state)
        self.app.sidebar.button[0].click().run();self.assertNotIn('_result_shipment',self.app.session_state);self.assert_clean()
if __name__=='__main__':unittest.main()
