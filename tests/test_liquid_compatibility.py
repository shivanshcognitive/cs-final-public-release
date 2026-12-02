import contextlib,io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts')]
import diagnose_liquid_compatibility as d
class CompatibilityTests(unittest.TestCase):
    def outer(self,content='READY',**kwargs):return {'model':d.MODEL,'choices':[{'finish_reason':'stop','message':{'content':content}}],'usage':{'cost':0},**kwargs}
    def test_exactly_two_free_only_distinct_probes(self):
        value=d.inputs();self.assertEqual(len(value['probes']),2)
        self.assertNotEqual(value['probes'][0]['request_sha256'],value['probes'][1]['request_sha256'])
        for p in value['probes']:
            r=p['request'];self.assertEqual(r['model'],d.MODEL);self.assertNotIn('response_format',r)
            self.assertEqual(r['max_tokens'],8192);self.assertFalse(r['provider']['allow_fallbacks'])
            self.assertEqual(r['provider']['max_price'],{'prompt':0,'completion':0,'request':0})
    def test_ready_exact_match_no_raw_arbitrary_text_saved(self):
        c=d.inputs()['case'];self.assertEqual(d.inspect_response(self.outer(),200,'READY',c)['state'],'ready_match')
        result=d.inspect_response(self.outer('FAKE_SECRET'),200,'READY',c)
        self.assertEqual(result['state'],'ready_mismatch');self.assertNotIn('FAKE_SECRET',json.dumps(result))
    def test_reasoning_exhaustion_without_reasoning_text_saved(self):
        o=self.outer();o['choices'][0]={'finish_reason':'length','message':{'content':'','reasoning':'PRIVATE_REASONING'}};o['usage']={'cost':0,'completion_tokens':8192,'completion_tokens_details':{'reasoning_tokens':8192}}
        result=d.inspect_response(o,200,'READY',d.inputs()['case']);self.assertEqual(result['diagnostics']['reasoning_tokens'],8192);self.assertEqual(result['failure_code'],'PROVIDER_INCOMPLETE');self.assertNotIn('PRIVATE_REASONING',json.dumps(result))
    def test_local_valid_citation_and_invalid_citation(self):
        c=d.inputs()['case'];e=c['evidence_records'][0]
        answer={'abstained':False,'paragraphs':[{'text':'Review this guidance.','supports':[{'citation_id':e['citation_id'],'quote':e['text']}]}]}
        result=d.inspect_response(self.outer(json.dumps(answer)),200,'F01_PROMPT_JSON',c);self.assertEqual(result['state'],'draft_requires_review');self.assertFalse(result['semantic_support_verified'])
        answer['paragraphs'][0]['supports'][0]['citation_id']='invented'
        self.assertEqual(d.inspect_response(self.outer(json.dumps(answer)),200,'F01_PROMPT_JSON',c)['failure_code'],'GENERATION_CITATION')
    def test_abstention_and_malformed_json(self):
        c=d.inputs()['case'];self.assertEqual(d.inspect_response(self.outer('{"abstained":true,"paragraphs":[]}'),200,'F01_PROMPT_JSON',c)['state'],'abstained')
        self.assertEqual(d.inspect_response(self.outer('FAKE_SECRET'),200,'F01_PROMPT_JSON',c)['failure_code'],'JSON_PARSE')
    def test_wrong_model_and_nonzero_cost_rejected(self):
        c=d.inputs()['case'];self.assertEqual(d.inspect_response(self.outer(model='openai/gpt-4o-mini'),200,'READY',c)['failure_code'],'PROVIDER_MODEL_MISMATCH')
        self.assertEqual(d.inspect_response(self.outer(usage={'cost':0.01}),200,'READY',c)['failure_code'],'PROVIDER_NONZERO_COST')
    def test_http_error_sanitized(self):
        result=d.inspect_response({'error':{'message':'Invalid API key FAKE_SECRET'}},401,'READY',d.inputs()['case'])
        self.assertEqual(result['diagnostics']['category'],'authentication');self.assertNotIn('FAKE_SECRET',json.dumps(result))
    def test_transport_one_post_no_response_format(self):
        value=d.inputs();calls=[]
        def handler(request):
            calls.append(request);self.assertNotIn('response_format',json.loads(request.content));return httpx.Response(200,json=self.outer())
        result=d.send(value['probes'][0],value['case'],'FAKE_SECRET',httpx.MockTransport(handler));self.assertEqual(len(calls),1);self.assertEqual(result['state'],'ready_match');self.assertNotIn('FAKE_SECRET',json.dumps(result))
    def test_two_reservations_only_and_no_retries(self):
        folder=ROOT/d.OUTPUT;folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);d.prepare(out);d.run(out,mock=True);d.run(out,mock=True)
            rows=d.base.journal(out/'mock-journal.jsonl');self.assertEqual(len(rows),4)
            with self.assertRaises(RuntimeError):d.check_rows(rows+[rows[0]],d.inputs())
    def test_interrupted_reservation_blocks_further_calls(self):
        folder=ROOT/d.OUTPUT;folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as temp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(temp);d.prepare(out);p=d.inputs()['probes'][0]
            d.base.append(out/'mock-journal.jsonl',{'event':'reserved','model':d.MODEL,'probe_id':p['id'],'request_sha256':p['request_sha256'],'epoch':0})
            with patch.object(d,'send') as send,self.assertRaises(RuntimeError):d.run(out,mock=True)
            send.assert_not_called()
if __name__=='__main__':unittest.main()
