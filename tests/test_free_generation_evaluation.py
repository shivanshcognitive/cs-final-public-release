"""Free-only policy, frozen inputs, request journaling and comparison reporting."""
import copy,contextlib,hashlib,io,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/"src"),str(ROOT/"scripts")]
import evaluate_free_generation as ev
from chainshield.knowledge.providers import OpenRouterProvider,load_config
from chainshield.knowledge.synthesis import SCHEMA,packet
from chainshield.services.types import ServiceFault
def evidence():
    return {"citation_id":"220|fixture","text":"Review carrier contact details.","source_kind":"public_operational_guidance","planned_design":False}
def value():return packet("Synthetic question",[evidence()])
def policy(p=None,allow=True):
    return {"public_synthetic_only":True,"allow_data_collection":allow,"packet_sha256s":[ev.digest(value() if p is None else p)]}
def config(model=ev.MODELS[0],**kw):
    return {**load_config(ROOT),"live_enabled":True,"model":model,"max_calls":12,"max_output_tokens":2048,**kw}
def response(model,cost=0):
    return httpx.Response(200,json={"model":model,"choices":[{"finish_reason":"stop","message":{"content":json.dumps({"abstained":True,"paragraphs":[]})}}],"usage":{"cost":cost}})
class PolicyTests(unittest.TestCase):
    def test_only_approved_free_models_allowed(self):
        for model in ["test/offline","openai/gpt-4.1-mini","liquid/lfm-3-1.7b"]:
            with self.assertRaises(ServiceFault):OpenRouterProvider(config(model),evaluation_policy=policy())
    def test_liquid_retention_exception_and_zero_prices(self):
        requests=[]
        def handle(r):requests.append(json.loads(r.content));return response(ev.MODELS[0])
        p=OpenRouterProvider(config(),"FAKE",transport=httpx.MockTransport(handle),evaluation_policy=policy())
        p.generate(value(),SCHEMA);options=requests[0]["provider"]
        self.assertEqual(options["data_collection"],"allow")
        self.assertEqual(options["max_price"],{"prompt":0,"completion":0,"request":0})
        self.assertFalse(options["allow_fallbacks"]);self.assertNotIn("models",requests[0])
    def test_particle_keeps_data_collection_denied(self):
        requests=[]
        def handle(r):requests.append(json.loads(r.content));return response(ev.MODELS[1])
        p=OpenRouterProvider(config(ev.MODELS[1]),"FAKE",transport=httpx.MockTransport(handle),evaluation_policy=policy(allow=False))
        p.generate(value(),SCHEMA);self.assertEqual(requests[0]["provider"]["data_collection"],"deny")
    def test_exception_cannot_be_applied_to_particle(self):
        with self.assertRaises(ServiceFault):OpenRouterProvider(config(ev.MODELS[1]),evaluation_policy=policy())
    def test_changed_packet_cannot_be_sent(self):
        p=OpenRouterProvider(config(),"FAKE",transport=httpx.MockTransport(lambda r:self.fail("No request allowed")),evaluation_policy=policy())
        bad=value();bad["question"]="Different question"
        with self.assertRaises(ServiceFault) as e:p.generate(bad,SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_EVALUATION_PACKET")
    def test_nonpublic_source_rejected_even_with_matching_hash(self):
        bad=value();bad["evidence"][0]["source_kind"]="project_record"
        p=OpenRouterProvider(config(),"FAKE",transport=httpx.MockTransport(lambda r:self.fail("No request")),evaluation_policy=policy(bad))
        with self.assertRaises(ServiceFault) as e:p.generate(bad,SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_EVALUATION_PACKET")
    def test_base_id_for_same_free_variant_recorded(self):
        base=ev.MODELS[0].removesuffix(":free")
        p=OpenRouterProvider(config(),"FAKE",transport=httpx.MockTransport(lambda r:response(base)),evaluation_policy=policy())
        out=p.generate(value(),SCHEMA);self.assertEqual(out["metadata"]["returned_model"],base)
        self.assertEqual(out["metadata"]["model"],ev.MODELS[0])
    def test_different_model_still_rejected(self):
        p=OpenRouterProvider(config(),"FAKE",transport=httpx.MockTransport(lambda r:response(ev.MODELS[1])),evaluation_policy=policy())
        with self.assertRaises(ServiceFault) as e:p.generate(value(),SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_MODEL_MISMATCH")
    def test_nonzero_reported_cost_stops_free_evaluation(self):
        p=OpenRouterProvider(config(),"FAKE",transport=httpx.MockTransport(lambda r:response(ev.MODELS[0],0.01)),evaluation_policy=policy())
        with self.assertRaises(ServiceFault) as e:p.generate(value(),SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_NONZERO_COST")
    def test_bad_hashes_and_limits_rejected(self):
        for ep in [{**policy(),"packet_sha256s":[]},{**policy(),"packet_sha256s":["bad"]},{**policy(),"public_synthetic_only":False}]:
            with self.assertRaises(ServiceFault):OpenRouterProvider(config(),evaluation_policy=ep)
        for kw in [{"max_calls":13},{"max_output_tokens":2049}]:
            with self.assertRaises(ServiceFault):OpenRouterProvider(config(**kw),evaluation_policy=policy())

class RunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=(ROOT/"artifacts/reporting/free-comparison-v1/test-tmp").resolve();cls.base.relative_to(ROOT);cls.base.mkdir(parents=True,exist_ok=True)
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=self.base);self.out=Path(self.tmp.name).resolve();self.out.relative_to(self.base)
        c=ev.protocol(ROOT);cases=[]
        for original in c["cases"]:
            e=evidence();p=packet(original["question"],[e])
            cases.append({**original,"packet":p,"packet_sha256":ev.digest(p),"evidence_records":[e],"retrieval_provenance":{"fixture":True}})
        self.data={"protocol":c,"cases":cases}
    def tearDown(self):self.tmp.cleanup()
    def prepared(self):
        ev.write_json(self.out/"prepared.json",self.data)
        ev.write_json(self.out/"frozen.json",{"protocol_sha256":ev.sha(ROOT/ev.PROTOCOL),"prepared_sha256":ev.sha(self.out/"prepared.json"),"code_sha256":{p:ev.sha(ROOT/p) for p in ev.PINNED}})
    def reservation(self,case=None,model=None):
        case=case or self.data["cases"][0]
        return {"event":"reserved","model":model or ev.MODELS[0],"case_id":case["id"],"packet_sha256":case["packet_sha256"],"epoch":0}
    def test_fixed_case_counts_and_models(self):
        c=self.data["protocol"];self.assertEqual(len(c["cases"]),12)
        self.assertEqual(sum(x["expected"]=="answer" for x in c["cases"]),8)
        self.assertEqual(sum(x["expected"]=="abstain" for x in c["cases"]),4)
        self.assertEqual(c["max_total_requests"],24)
    def test_prepared_integrity_passes(self):
        self.prepared();self.assertEqual(ev.load_prepared(ROOT,self.out),self.data)
    def test_prepared_tampering_rejected(self):
        self.prepared();p=self.out/"prepared.json";p.write_text(p.read_text()+" ",encoding="utf-8")
        with self.assertRaises(RuntimeError):ev.load_prepared(ROOT,self.out)
    def test_existing_preparation_refuses_overwrite(self):
        self.prepared()
        with self.assertRaises(RuntimeError):ev.prepare(ROOT,self.out)
    def test_journal_duplicate_reservation_rejected(self):
        row=self.reservation()
        with self.assertRaises(RuntimeError):ev.validate_journal([row,row],self.data)
    def test_journal_requires_matching_input_and_prior_reservation(self):
        row=self.reservation()
        for bad in [{**row,"packet_sha256":"changed"},{**row,"event":"result"},{**row,"model":"paid/model"}]:
            with self.assertRaises(RuntimeError):ev.validate_journal([bad],self.data)
    def test_unfinished_reservation_consumed(self):
        reserved,finished=ev.validate_journal([self.reservation()],self.data)
        self.assertEqual(len(reserved),1);self.assertEqual(len(finished),0)
    def test_mock_full_run_and_resume_make_no_duplicate_attempts(self):
        with patch.object(ev,"load_prepared",return_value=self.data),contextlib.redirect_stdout(io.StringIO()):
            ev.run(ROOT,self.out,mock=True)
            journal=self.out/"mock-journal.jsonl";before=journal.read_bytes()
            ev.run(ROOT,self.out,mock=True)
        self.assertEqual(journal.read_bytes(),before)
        rows=ev.journal(journal);reserved,finished=ev.validate_journal(rows,self.data)
        self.assertEqual(len(reserved),24);self.assertEqual(len(finished),24)
        result=json.loads((self.out/"mock-summary.json").read_text())
        self.assertIsNone(result["winner"]);self.assertFalse(result["live_quality_evaluated"])
        self.assertFalse(result["human_review_completed"])
    def test_interrupted_mock_call_is_not_reissued(self):
        ev.append(self.out/"mock-journal.jsonl",self.reservation())
        with patch.object(ev,"load_prepared",return_value=self.data),contextlib.redirect_stdout(io.StringIO()):ev.run(ROOT,self.out,mock=True)
        rows=ev.journal(self.out/"mock-journal.jsonl")
        self.assertEqual(sum(x["event"]=="reserved" for x in rows),24)
        self.assertEqual(sum(x["event"]=="result" for x in rows),23)
        self.assertIn("interrupted_not_retried",(self.out/"mock-index.html").read_text())
    def test_missing_credential_stops_before_preflight_and_journal(self):
        with patch.object(ev,"load_prepared",return_value=self.data),patch.dict(os.environ,{"OPENROUTER_API_KEY":""}),patch.object(ev,"preflight",side_effect=AssertionError("No network")):
            with self.assertRaises(RuntimeError):ev.run(ROOT,self.out,mock=False)
        self.assertFalse((self.out/"live-journal.jsonl").exists())
    def test_zero_price_structured_preflight_required(self):
        good={"status":0,"pricing":{"prompt":"0","completion":"0"},"supported_parameters":["response_format","structured_outputs","max_tokens"]}
        self.assertTrue(ev.compatible(good))
        for bad in [{**good,"pricing":{"prompt":"0.01","completion":"0"}},{**good,"supported_parameters":["max_tokens"]},{**good,"status":-2},{**good,"pricing":{}}]:
            self.assertFalse(ev.compatible(bad))
    def test_human_review_never_prefilled_as_pass(self):
        ev.render(self.out,self.data,[{**self.reservation(),"event":"result","response":{"result":{"generation":{"state":"abstained"}}},"latency_seconds":1}],True)
        reviews=json.loads((self.out/"mock-human-review.json").read_text())["reviews"]
        self.assertEqual(len(reviews),24);self.assertTrue(all(x["claim_support"] is None for x in reviews))
    def test_report_escapes_untrusted_question(self):
        self.data["cases"][0]["question"]="<script>alert(1)</script>"
        ev.render(self.out,self.data,[],False)
        page=(self.out/"index.html").read_text();self.assertNotIn("<script>",page);self.assertIn("&lt;script&gt;",page)
    def test_process_lock_is_exclusive(self):
        with ev.exclusive(self.out/"lock"):
            with self.assertRaises((RuntimeError,BlockingIOError)):
                with ev.exclusive(self.out/"lock"):pass
if __name__=="__main__":unittest.main()
