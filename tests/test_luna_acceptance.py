import contextlib,io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
import validate_luna_acceptance as e
from chainshield.knowledge.providers import ProviderFailure
from chainshield.knowledge.synthesis import SCHEMA
class LunaAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):(ROOT/e.OUTPUT).mkdir(parents=True,exist_ok=True)
    def good_endpoint(self):return {'status':0,'supported_parameters':['max_tokens','reasoning','response_format','structured_outputs'],'provider_name':'OpenAI','pricing':{'prompt':'0.0000001','completion':'0.0000005'}}
    def response(self,**kwargs):return {'model':e.MODEL,'choices':[{'finish_reason':'stop','message':{'content':'{"abstained":true,"paragraphs":[]}'}}],'usage':{'cost':0},**kwargs}
    def test_active_free_capable_endpoint_required(self):
        good=self.good_endpoint();self.assertTrue(e.endpoint_ok(good))
        for patch_value in [{'status':-2},{'status':True},{'supported_parameters':['max_tokens']},{'pricing':{'prompt':'0.01','completion':'0'}},{'pricing':{'prompt':'0','completion':'0','request':'0.01'}}]:
            self.assertFalse(e.endpoint_ok({**good,**patch_value}))
    def test_request_free_reasoning_off_schema_and_fixed_model(self):
        data=e.inputs();calls=[]
        def handler(request):
            p=json.loads(request.content);calls.append(p);self.assertEqual(p['model'],e.MODEL);self.assertEqual(p['reasoning'],{'effort':'none'});self.assertEqual(p['provider']['data_collection'],'deny');self.assertEqual(p['provider']['max_price'],{'prompt':0.1,'completion':0.5,'request':0});self.assertEqual(p['provider']['only'],['openai']);self.assertFalse(p['provider']['allow_fallbacks']);self.assertTrue(p['response_format']['json_schema']['strict']);return httpx.Response(200,json=self.response())
        p=e.EvaluationProvider(data,'FAKE_SECRET',httpx.MockTransport(handler));result=p.generate(data['cases'][0]['packet'],SCHEMA);self.assertTrue(result['candidate']['abstained']);self.assertEqual(len(calls),1);self.assertNotIn('FAKE_SECRET',repr(p)+json.dumps(result))
    def test_altered_packet_blocked_before_transport(self):
        p=e.EvaluationProvider(e.inputs(),'FAKE',httpx.MockTransport(lambda r:self.fail('Transport called')))
        with self.assertRaises(RuntimeError):p.generate({'question':'changed','evidence':[]},SCHEMA)
    def test_mismatch_cost_incomplete_and_http_errors(self):
        data=e.inputs()
        bad=[(self.response(model='other/model'),200,'PROVIDER_MODEL_MISMATCH'),(self.response(usage={'cost':0.02}),200,'PROVIDER_COST_LIMIT'),(self.response(choices=[{'finish_reason':'length','message':{'content':''}}]),200,'PROVIDER_INCOMPLETE'),({'error':{'message':'FAKE_SECRET'}},429,'PROVIDER_HTTP')]
        for outer,status,code in bad:
            with self.subTest(code=code):
                p=e.EvaluationProvider(data,'FAKE_SECRET',httpx.MockTransport(lambda r:httpx.Response(status,json=outer)))
                with self.assertRaises(ProviderFailure) as err:p.generate(data['cases'][0]['packet'],SCHEMA)
                self.assertEqual(err.exception.code,code);self.assertNotIn('FAKE_SECRET',json.dumps(err.exception.diagnostics))
    def test_inactive_preflight_no_key_no_reservation_no_inference(self):
        with tempfile.TemporaryDirectory(dir=ROOT/e.OUTPUT) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);e.prepare(out)
            with patch.object(e,'preflight',return_value={'compatible_active_endpoint':False,'endpoint_statuses':[-2]}),patch.object(e.EvaluationProvider,'generate') as call:
                e.run(out);call.assert_not_called()
            self.assertFalse((out/'live-journal.jsonl').exists())
    def test_failfast_and_restart_no_repeat(self):
        with tempfile.TemporaryDirectory(dir=ROOT/e.OUTPUT) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);e.prepare(out)
            with patch.object(e.EvaluationProvider,'generate',side_effect=ProviderFailure('PROVIDER_HTTP','fixture',{'http_status':503})) as call:
                e.run(out,mock=True);e.run(out,mock=True);self.assertEqual(call.call_count,1)
            self.assertEqual(len(e.base.journal(out/'mock-journal.jsonl')),2)
    def test_local_citation_validation_rejects_unknown_support(self):
        with tempfile.TemporaryDirectory(dir=ROOT/e.OUTPUT) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);e.prepare(out)
            bad={'candidate':{'abstained':False,'paragraphs':[{'text':'Guidance','supports':[{'citation_id':'invented','quote':'invented'}]}]},'metadata':{}}
            with patch.object(e.EvaluationProvider,'generate',return_value=bad) as call:e.run(out,mock=True);self.assertEqual(call.call_count,15)
            rows=e.base.journal(out/'mock-journal.jsonl');self.assertEqual(rows[-1]['response']['result']['generation']['state'],'rejected')
    def test_twelve_consumed_no_retries(self):
        with tempfile.TemporaryDirectory(dir=ROOT/e.OUTPUT) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);e.prepare(out);e.run(out,mock=True);e.run(out,mock=True)
            self.assertEqual(len(e.base.journal(out/'mock-journal.jsonl')),30)
    def test_interrupted_reservation_stops_without_preflight(self):
        with tempfile.TemporaryDirectory(dir=ROOT/e.OUTPUT) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);e.prepare(out);case=e.inputs()['cases'][0]
            e.base.append(out/'live-journal.jsonl',{'event':'reserved','model':e.MODEL,'case_id':case['id'],'packet_sha256':case['packet_sha256'],'epoch':0,'budget_reserved_usd':0.01})
            with patch.object(e,'preflight') as pre:e.run(out);pre.assert_not_called()
    def test_frozen_source_and_case_count(self):
        data=e.inputs();self.assertEqual(len(data['cases']),15);self.assertEqual(data['cases'][0]['id'],'R03')
        self.assertEqual(e.base.digest(data['cases'][0]['packet']),data['cases'][0]['packet_sha256'])
    def test_key_cap_reset_and_remaining_limits(self):
        self.assertEqual(e.key_budget({'limit':0.5,'limit_remaining':0.49})['key_limit_usd'],0.5)
        for value in [{'limit':None,'limit_remaining':1},{'limit':0.51,'limit_remaining':1},{'limit':True,'limit_remaining':1},{'limit':0.5,'limit_remaining':0.001},{'limit':0.5,'limit_remaining':0.5,'limit_reset':'daily'},{'limit':float('nan'),'limit_remaining':1}]:
            with self.subTest(value=value),self.assertRaises(RuntimeError):e.key_budget(value)
    def test_budget_failure_before_reservation(self):
        with tempfile.TemporaryDirectory(dir=ROOT/e.OUTPUT) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);e.prepare(out)
            with patch.dict(e.os.environ,{'OPENROUTER_API_KEY':'FAKE'}),patch.object(e,'preflight',return_value={'compatible_active_endpoint':True}),patch.object(e,'budget_preflight',side_effect=RuntimeError('Budget blocked')),patch.object(e.EvaluationProvider,'generate') as generate:
                with self.assertRaises(RuntimeError):e.run(out)
                generate.assert_not_called()
            self.assertFalse((out/'live-journal.jsonl').exists())
    def test_budget_checked_before_each_live_call(self):
        with tempfile.TemporaryDirectory(dir=ROOT/e.OUTPUT) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);e.prepare(out)
            answer={'candidate':{'abstained':True,'paragraphs':[]},'metadata':{'usage':{'reported_cost_usd':0.0001}}}
            with patch.dict(e.os.environ,{'OPENROUTER_API_KEY':'FAKE'}),patch.object(e,'preflight',return_value={'compatible_active_endpoint':True}),patch.object(e,'budget_preflight',return_value={'key_limit_usd':0.5,'key_remaining_usd':0.4,'limit_reset':None}) as budget,patch.object(e.EvaluationProvider,'generate',return_value=answer),patch.object(e.time,'sleep'):
                e.run(out);self.assertEqual(budget.call_count,15)
            rows=e.base.journal(out/'live-journal.jsonl');self.assertEqual(len(rows),30)
            summary=e.strict_json((out/'live-summary.json').read_text(encoding='utf-8'));self.assertAlmostEqual(summary['reported_cost_usd_sum'],0.0015);self.assertAlmostEqual(summary['conservative_reserved_usd'],0.15)
    def test_rejected_quote_audit_retained(self):
        data=e.inputs();cid=data['cases'][0]['evidence_records'][0]['citation_id']
        value={'paragraphs':[{'supports':[{'citation_id':cid,'quote':'INVENTED_QUOTE'}]}]}
        checks=e.audit_quotes(value,data['cases'][0]['evidence_records']);self.assertFalse(checks[0]['exact_quote_valid']);self.assertEqual(checks[0]['quote'],'INVENTED_QUOTE')
    def test_three_regressions_preserve_original_packets(self):
        import evaluate_luna_v2 as v2
        originals={x['id']:x for x in v2.inputs()['cases']};data=e.inputs()
        self.assertEqual(sum(x['group']=='regression' for x in data['cases']),3)
        for case in data['cases'][:3]:
            old=originals[case['source_case_id']]
            for k in ('question','packet','packet_sha256','evidence_records','retrieval_provenance'):self.assertEqual(case[k],old[k])
    def test_twelve_new_questions_and_public_retrieval(self):
        import evaluate_luna_v2 as v2
        old={c['question'].casefold().strip() for c in v2.inputs()['cases']};new=e.inputs()['cases'][3:]
        self.assertEqual(len(new),12);self.assertEqual(sum(c['expected']=='answer' for c in new),8);self.assertEqual(sum(c['expected']=='abstain' for c in new),4)
        for case in new:
            self.assertNotIn(case['question'].casefold().strip(),old)
            self.assertTrue(case['retrieval_provenance']['release_sha256'])
            self.assertTrue(all(r['source_kind']=='public_operational_guidance' for r in case['evidence_records']))
            self.assertEqual(set(case['packet']),{'question','evidence'})
    def test_only_content_instructions_added_for_regression_request(self):
        import evaluate_luna_v2 as v2
        data=e.inputs();case=data['cases'][0];requests=[]
        def handler(request):requests.append(json.loads(request.content));return httpx.Response(200,json=self.response())
        v2.EvaluationProvider(v2.inputs(),'FAKE',httpx.MockTransport(handler)).generate(case['packet'],SCHEMA)
        e.EvaluationProvider(data,'FAKE',httpx.MockTransport(handler)).generate(case['packet'],SCHEMA)
        before,after=requests;self.assertEqual(after['messages'][0]['content'],before['messages'][0]['content']+e.CONTENT_INSTRUCTIONS)
        self.assertIn('uncertainty and exceptions',e.CONTENT_INSTRUCTIONS);self.assertIn('same paragraphs own quotations',e.CONTENT_INSTRUCTIONS)
        after['messages'][0]['content']=before['messages'][0]['content'];self.assertEqual(after,before)
        self.assertNotIn('expected',json.loads(after['messages'][1]['content']))
    def test_shared_validators_and_prior_runs_preserved(self):
        for rel,value in e.protocol()['preserved_v1_sha256'].items():self.assertEqual(e.base.sha(ROOT/rel),value)
    def test_no_automatic_acceptance_from_expected_states(self):
        with tempfile.TemporaryDirectory(dir=ROOT/e.OUTPUT) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);e.prepare(out);e.run(out,mock=True)
            summary=e.strict_json((out/'mock-summary.json').read_text(encoding='utf-8'))
            self.assertEqual(summary['expected_case_total'],15);self.assertFalse(summary['acceptance_granted']);self.assertFalse(summary['semantic_quality_established'])
            self.assertEqual(summary['new_question_case_total'],12);self.assertEqual(summary['regression_case_total'],3)
if __name__=='__main__':unittest.main()
