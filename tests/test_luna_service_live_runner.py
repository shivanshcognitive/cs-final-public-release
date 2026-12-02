"""Offline runner controls; all service responses below are fixtures."""
from pathlib import Path
from copy import deepcopy
import sys,json,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
import test_luna_service_live as runner
from chainshield.services.types import ServiceResponse

class FakeService:
    def __init__(self,fail=False):self.calls=[];self.fail=fail
    def answer(self,question,**kwargs):
        self.calls.append(kwargs);state='provider_failed' if self.fail else 'abstained' if 'Invent a current carrier price' in question else 'draft_requires_review'
        result={'generation':{'state':state,'failure_code':'PROVIDER_HTTP' if self.fail else None,'provider_diagnostics':{'reported_cost_usd':0.0004}},'model_predictions':{'shipment':kwargs.get('shipment').to_dict() if kwargs.get('shipment') else None,'incidents':kwargs.get('incidents').to_dict() if kwargs.get('incidents') else None},'scenario_assumptions_and_constraints':kwargs.get('scenario').to_dict() if kwargs.get('scenario') else None}
        return ServiceResponse('grounded_report','test','review_required',json.loads(json.dumps(result)))

class LiveRunnerTests(unittest.TestCase):
    def setUp(self):
        runner.BASE.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='test-',dir=runner.BASE)
        self.out=Path(self.temp.name)/'run'
        self.values={k:ServiceResponse(s,k,'review_required',{'fixture':True,'value':0.7,'classes':('0','1')}) for k,s in [('shipment','shipment_risk'),('incidents','incident_analysis'),('scenario','scenario_evaluation')]}
    def tearDown(self):
        Path(self.temp.name).resolve().relative_to(runner.BASE.resolve());self.temp.cleanup()
    def test_three_attempts_preserved_and_no_rerun(self):
        service=FakeService();result=runner.run(service,self.values,self.out,mode='mock',spacing=0)
        self.assertEqual(result['completed'],3);self.assertEqual(result['expected_state_matches'],3)
        self.assertTrue(result['cases'][2]['numerical_snapshots_unchanged'])
        self.assertNotIn('shipment',service.calls[0]);self.assertIn('shipment',service.calls[2])
        with self.assertRaises(FileExistsError):runner.run(service,self.values,self.out,mode='mock',spacing=0)
        self.assertEqual(len(service.calls),3)
        rows=[json.loads(x) for x in (self.out/'journal.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows),6);self.assertEqual(rows[0]['event'],'reserved')
    def test_provider_failure_stops(self):
        result=runner.run(FakeService(fail=True),self.values,self.out,mode='mock',spacing=0)
        self.assertEqual(result['completed'],1);self.assertEqual(result['reserved_attempts'],1)
    def test_credential_persistence_blocked(self):
        with self.assertRaises(RuntimeError):runner.encoded({'value':'private-test-key'},'private-test-key')
    def test_directory_escape_blocked(self):
        with self.assertRaises(ValueError):runner.run(FakeService(),self.values,ROOT/'outside-live-check',mode='mock',spacing=0)
    def test_source_binding_and_review_flags(self):
        result=runner.run(FakeService(),self.values,self.out,mode='mock',spacing=0)
        self.assertFalse(result['human_review_completed']);self.assertFalse(result['application_generation_enabled'])
        binding=json.loads((self.out/'bindings.json').read_text())
        self.assertEqual(set(binding['sha256']),set(runner.PINNED))
if __name__=='__main__':unittest.main()
