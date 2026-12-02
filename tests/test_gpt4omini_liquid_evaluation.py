import json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
import evaluate_gpt4omini_liquid as e
from chainshield.knowledge.providers import OpenRouterProvider,load_config,validate_config
from chainshield.knowledge.synthesis import SCHEMA
from chainshield.services.types import ServiceFault
class EvaluationTests(unittest.TestCase):
    def settings(self,model):return {**load_config(ROOT),'live_enabled':True,'model':model,'max_output_tokens':8192 if model.endswith(':free') else 2048,'timeout_seconds':60 if model.endswith(':free') else 30}
    def policy(self,data,retention):return {'schema_version':2,'public_synthetic_only':True,'allow_data_collection':retention,'packet_sha256s':[data['cases'][0]['packet_sha256']]}
    def test_default_limit_not_loosened(self):
        with self.assertRaises(ServiceFault):validate_config(self.settings(e.MODELS[1]))
    def test_particle_excluded(self):
        d=e.inputs()
        with self.assertRaises(ServiceFault):OpenRouterProvider(self.settings('particle-ai/particle-1:free'),evaluation_policy=self.policy(d,False))
    def test_scoped_budgets_prices_and_privacy(self):
        d=e.inputs();case=d['cases'][0]
        for m in e.MODELS:
            def handler(request):
                p=json.loads(request.content);self.assertEqual(p['max_tokens'],8192 if m.endswith(':free') else 2048)
                self.assertEqual(p['provider']['allow_fallbacks'],False)
                self.assertEqual(p['provider']['max_price'],{'prompt':0,'completion':0,'request':0} if m.endswith(':free') else {'prompt':0.15,'completion':0.6,'request':0})
                self.assertEqual(p['provider']['data_collection'],'allow' if m.endswith(':free') else 'deny')
                return httpx.Response(200,json={'model':m,'choices':[{'finish_reason':'stop','message':{'content':'{"abstained":true,"paragraphs":[]}'}}],'usage':{'cost':0 if m.endswith(':free') else 0.0001}})
            p=OpenRouterProvider(self.settings(m),'FAKE',transport=httpx.MockTransport(handler),evaluation_policy=self.policy(d,m.endswith(':free')))
            self.assertTrue(p.generate(case['packet'],SCHEMA)['candidate']['abstained'])
    def test_changed_packet_blocked_before_transport(self):
        d=e.inputs();p=OpenRouterProvider(self.settings(e.MODELS[0]),'FAKE',transport=httpx.MockTransport(lambda r:self.fail('network called')),evaluation_policy=self.policy(d,False))
        with self.assertRaises(ServiceFault):p.generate({'question':'changed','evidence':[]},SCHEMA)
    def test_key_budget_gate(self):
        self.assertEqual(e.key_gate({'limit':0.1,'limit_remaining':0.1})['key_limit_usd'],0.1)
        for d in [{'limit':None,'limit_remaining':1},{'limit':1,'limit_remaining':1},{'limit':True,'limit_remaining':1},{'limit':0.1,'limit_remaining':0.01},{'limit':0.1,'limit_remaining':0.1,'limit_reset':'daily'},{'limit':float('nan'),'limit_remaining':1}]:
            with self.subTest(d=d),self.assertRaises(RuntimeError):e.key_gate(d)
    def test_interruption_stops_model(self):
        d=e.inputs();c=d['cases'][0];row={'event':'reserved','model':e.MODELS[0],'case_id':c['id'],'packet_sha256':c['packet_sha256'],'epoch':0}
        self.assertIn(e.MODELS[0],e.check_rows([row],d)[2])
        with self.assertRaises(RuntimeError):e.check_rows([row,row],d)
    def test_failfast_survives_restart(self):
        folder=ROOT/e.OUTPUT;folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            out=Path(tmp);e.prepare(out)
            with patch.object(OpenRouterProvider,'generate',side_effect=ServiceFault('PROVIDER_HTTP','synthetic failure')) as call:
                e.run(out,mock=True);self.assertEqual(call.call_count,2)
                e.run(out,mock=True);self.assertEqual(call.call_count,2)
            rows=e.base.journal(out/'mock-journal.jsonl');self.assertEqual(len(rows),4)
    def test_unapproved_retention_rejected(self):
        d=e.inputs()
        for m in e.MODELS:
            with self.assertRaises(ServiceFault):OpenRouterProvider(self.settings(m),evaluation_policy=self.policy(d,not m.endswith(':free')))
    def test_liquid_only_makes_no_gpt_calls_and_skips_paid_preflight(self):
        folder=ROOT/e.OUTPUT;folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            out=Path(tmp);e.prepare(out)
            def fake_generate(provider,value,schema):
                self.assertEqual(provider._config['model'],e.MODELS[1])
                return {'candidate':{'abstained':True,'paragraphs':[]},'metadata':{'transport':'mock','usage':{'reported_cost_usd':0}}}
            with patch.dict(e.os.environ,{'OPENROUTER_API_KEY':'FAKE_NOT_LIVE'}),patch.object(e,'preflight',side_effect=AssertionError('Paid preflight called')),patch.object(e.time,'sleep'),patch.object(OpenRouterProvider,'generate',autospec=True,side_effect=fake_generate) as calls:
                e.run(out,mock=False,selection='liquid');self.assertEqual(calls.call_count,12)
                e.run(out,mock=False,selection='liquid');self.assertEqual(calls.call_count,12)
            rows=e.base.journal(out/'live-journal.jsonl')
            self.assertEqual({x['model'] for x in rows},{e.MODELS[1]})
            self.assertEqual(len(rows),24)
    def test_gpt_selection_still_requires_budget_gate(self):
        folder=ROOT/e.OUTPUT
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            out=Path(tmp);e.prepare(out)
            with patch.dict(e.os.environ,{'OPENROUTER_API_KEY':'FAKE_NOT_LIVE'}),patch.object(e,'preflight',side_effect=RuntimeError('Budget blocked')) as gate,patch.object(OpenRouterProvider,'generate') as calls:
                with self.assertRaises(RuntimeError):e.run(out,mock=False,selection='gpt4omini')
                gate.assert_called_once();calls.assert_not_called()
    def test_invalid_selection_rejected(self):
        with self.assertRaises(RuntimeError):e.selected_models('particle')
if __name__=='__main__':unittest.main()
