"""Allowlisted provider diagnostics and two-probe interruption/secret controls."""
import contextlib,copy,io,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/"src"),str(ROOT/"scripts")]
import diagnose_free_generation as diag
from chainshield.knowledge.providers import OpenRouterProvider,ProviderFailure,safe_diagnostics,load_config
from chainshield.knowledge.synthesis import SCHEMA,GroundedSynthesizer,packet
from chainshield.services.reporting import GroundedReportService
from chainshield.services.types import ServiceResponse
SECRET="FAKE_SECRET_DO_NOT_RETAIN"
def config():return {**load_config(ROOT),"live_enabled":True,"model":"test/offline"}
def answer(reason="stop",message=None,**kw):
    return {"model":"test/offline","choices":[{"finish_reason":reason,"message":message or {"content":json.dumps({"abstained":True,"paragraphs":[]})}}],**kw}
class ProviderDiagnosticTests(unittest.TestCase):
    def provider(self,handler):
        self.calls=0
        def capture(request):self.calls+=1;return handler(request)
        return OpenRouterProvider(config(),SECRET,transport=httpx.MockTransport(capture))
    def error(self,value,status=200):
        p=self.provider(lambda r:httpx.Response(status,json=value))
        with self.assertRaises(ProviderFailure) as error:p.generate({},SCHEMA)
        self.assertEqual(self.calls,1)
        serialized=json.dumps(error.exception.diagnostics)
        self.assertNotIn(SECRET,serialized);self.assertNotIn(SECRET,str(error.exception))
        return error.exception
    def test_http_status_and_privacy_category_retained_without_raw_message(self):
        e=self.error({"error":{"code":404,"message":"No endpoints found matching your data policy. "+SECRET,"metadata":{"headers":{"Authorization":SECRET}}}},404)
        self.assertEqual(e.code,"PROVIDER_HTTP");self.assertEqual(e.diagnostics["http_status"],404)
        self.assertEqual(e.diagnostics["category"],"privacy_policy")
        self.assertEqual(e.diagnostics["upstream_error_code"],404)
    def test_other_error_categories_bounded(self):
        for message,category in [("No endpoints available","no_compatible_endpoint"),("Invalid response_format parameter","schema_or_parameter"),("Model unavailable","model_unavailable"),(SECRET,"http_error")]:
            with self.subTest(category=category):
                self.assertEqual(self.error({"error":{"message":message}},400).diagnostics["category"],category)
    def test_auth_rate_credit_statuses_preserve_codes(self):
        for status,code in [(401,"PROVIDER_AUTH"),(402,"PROVIDER_CREDIT"),(403,"PROVIDER_FORBIDDEN"),(429,"PROVIDER_RATE_LIMIT"),(503,"PROVIDER_HTTP")]:
            with self.subTest(status=status):
                e=self.error({"error":{"message":SECRET}},status);self.assertEqual(e.code,code);self.assertEqual(e.diagnostics["http_status"],status)
    def test_length_and_reasoning_tokens_explicit(self):
        e=self.error(answer("length",{"content":""},usage={"completion_tokens":2048,"completion_tokens_details":{"reasoning_tokens":2048},"cost":0}))
        self.assertEqual(e.code,"PROVIDER_INCOMPLETE");self.assertEqual(e.diagnostics["finish_reason"],"length")
        self.assertEqual(e.diagnostics["category"],"token_limit");self.assertEqual(e.diagnostics["reasoning_tokens"],2048)
        self.assertFalse(e.diagnostics["has_content"])
    def test_refusal_text_not_retained(self):
        e=self.error(answer(message={"refusal":SECRET,"content":None}))
        self.assertTrue(e.diagnostics["has_refusal"]);self.assertEqual(e.diagnostics["category"],"refused")
    def test_tool_arguments_not_retained(self):
        e=self.error(answer("tool_calls",{"tool_calls":[{"name":"execute","arguments":SECRET}]}))
        self.assertTrue(e.diagnostics["has_tool_calls"]);self.assertEqual(e.diagnostics["category"],"tool_response")
    def test_content_filter_explicit(self):
        self.assertEqual(self.error(answer("content_filter")).diagnostics["category"],"content_filtered")
    def test_unknown_finish_reason_not_echoed(self):
        e=self.error(answer(SECRET));self.assertEqual(e.diagnostics["finish_reason"],"unknown")
    def test_error_on_http200_retains_status(self):
        e=self.error({"error":{"code":502,"message":SECRET}});self.assertEqual(e.diagnostics["http_status"],200)
        self.assertEqual(e.diagnostics["upstream_error_code"],502)
    def test_success_metadata_has_safe_completion_details(self):
        p=self.provider(lambda r:httpx.Response(200,json=answer()))
        result=p.generate({},SCHEMA);d=result["metadata"]["diagnostics"]
        self.assertEqual(d["finish_reason"],"stop");self.assertEqual(d["http_status"],200)
    def test_diagnostics_allowlist_rejects_arbitrary_values(self):
        d=safe_diagnostics({"http_status":True,"category":SECRET,"finish_reason":SECRET,"headers":SECRET,"prompt":SECRET,"reasoning_tokens":SECRET,"completion_tokens":True,"reported_cost_usd":float("inf")})
        self.assertNotIn(SECRET,json.dumps(d));self.assertNotIn("headers",d);self.assertNotIn("completion_tokens",d)
    def test_malformed_body_safe(self):
        p=self.provider(lambda r:httpx.Response(200,text=SECRET))
        with self.assertRaises(ProviderFailure) as e:p.generate({},SCHEMA)
        self.assertEqual(e.exception.diagnostics["category"],"malformed_response")
    def test_timeout_safe(self):
        def handler(r):raise httpx.ReadTimeout(SECRET,request=r)
        p=self.provider(handler)
        with self.assertRaises(ProviderFailure) as e:p.generate({},SCHEMA)
        self.assertEqual(e.exception.diagnostics["category"],"timeout");self.assertNotIn(SECRET,str(e.exception))
    def test_error_body_byte_limit(self):
        p=self.provider(lambda r:httpx.Response(500,content=b"x"*140000))
        with self.assertRaises(ProviderFailure) as e:p.generate({},SCHEMA)
        self.assertEqual(e.exception.diagnostics["http_status"],500);self.assertEqual(e.exception.code,"PROVIDER_RESPONSE_LIMIT")
    def test_report_propagates_safe_details_and_keeps_predictions(self):
        provider=self.provider(lambda r:httpx.Response(404,json={"error":{"message":"No endpoints found matching your data policy. "+SECRET}}))
        evidence=[{"citation_id":"220|fixture","text":"Review carrier contact information.","source_kind":"public_operational_guidance"}]
        k=ServiceResponse("knowledge_retrieval","k","review_required",{"evidence":evidence})
        prediction=ServiceResponse("shipment_risk","s","ok",{"confidence":0.7})
        response=GroundedReportService(synthesizer=GroundedSynthesizer(provider)).build("Question",knowledge=k,shipment=prediction)
        generation=response.result["generation"];self.assertEqual(generation["provider_diagnostics"]["http_status"],404)
        self.assertIsNone(generation["free_form_answer"]);self.assertEqual(response.result["model_predictions"]["shipment"]["result"]["confidence"],0.7)
        self.assertNotIn(SECRET,json.dumps(response.to_dict()))
class DiagnosticRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=(ROOT/"artifacts/reporting/free-diagnostic-v1/test-tmp").resolve();cls.base.relative_to(ROOT);cls.base.mkdir(parents=True,exist_ok=True)
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=self.base);self.out=Path(self.tmp.name).resolve();self.out.relative_to(self.base)
        self.data=diag.inputs(ROOT)
    def tearDown(self):self.tmp.cleanup()
    def reservation(self,model=None):return {"event":"reserved","model":model or diag.base.MODELS[0],"packet_sha256":self.data["case"]["packet_sha256"],"epoch":0}
    def test_original_packet_and_limits(self):
        self.assertEqual(self.data["protocol"]["maximum_total_requests"],2)
        self.assertEqual(self.data["case"]["id"],"F01")
        self.assertEqual(diag.base.digest(self.data["case"]["packet"]),self.data["case"]["packet_sha256"])
    def test_prepare_and_frozen_load(self):
        with contextlib.redirect_stdout(io.StringIO()):diag.prepare(ROOT,self.out)
        self.assertEqual(diag.load(ROOT,self.out),self.data)
    def test_preparation_refuses_overwrite(self):
        with contextlib.redirect_stdout(io.StringIO()):diag.prepare(ROOT,self.out)
        with self.assertRaises(RuntimeError):diag.prepare(ROOT,self.out)
    def test_changed_binding_rejected(self):
        with contextlib.redirect_stdout(io.StringIO()):diag.prepare(ROOT,self.out)
        p=self.out/"prepared.json";p.write_text(p.read_text()+" ",encoding="utf-8")
        with self.assertRaises(RuntimeError):diag.load(ROOT,self.out)
    def test_duplicate_reservation_and_unknown_model_rejected(self):
        row=self.reservation()
        for rows in [[row,row],[{**row,"model":"paid/model"}],[{**row,"event":"result"}]]:
            with self.assertRaises(RuntimeError):diag.validate_rows(rows,row["packet_sha256"])
    def test_mock_two_probes_and_no_repeat(self):
        with patch.object(diag,"load",return_value=self.data),contextlib.redirect_stdout(io.StringIO()):
            diag.run(ROOT,self.out,mock=True)
            p=self.out/"mock-journal.jsonl";before=p.read_bytes()
            diag.run(ROOT,self.out,mock=True)
        self.assertEqual(p.read_bytes(),before)
        rows=diag.base.journal(p);reserved,finished=diag.validate_rows(rows,self.data["case"]["packet_sha256"])
        self.assertEqual(len(reserved),2);self.assertEqual(len(finished),2)
        summary=json.loads((self.out/"mock-summary.json").read_text())
        self.assertTrue(summary["mock_responses_are_illustrative"]);self.assertFalse(summary["live_quality_evaluated"])
        self.assertEqual(summary["results"][0]["safe_diagnostics"]["finish_reason"],"length")
        self.assertEqual(summary["results"][1]["safe_diagnostics"]["http_status"],404)
        self.assertNotIn("FAKE_DO_NOT_PERSIST",p.read_text())
    def test_interrupted_probe_not_repeated(self):
        diag.base.append(self.out/"mock-journal.jsonl",self.reservation())
        with patch.object(diag,"load",return_value=self.data),contextlib.redirect_stdout(io.StringIO()):diag.run(ROOT,self.out,mock=True)
        rows=diag.base.journal(self.out/"mock-journal.jsonl")
        self.assertEqual(sum(x["event"]=="reserved" for x in rows),2)
        self.assertEqual(sum(x["event"]=="result" for x in rows),1)
        self.assertIn("interrupted_not_retried",(self.out/"mock-index.html").read_text())
    def test_missing_key_makes_no_call_and_no_journal(self):
        with patch.object(diag,"load",return_value=self.data),patch.dict(os.environ,{"OPENROUTER_API_KEY":""}):
            with self.assertRaises(RuntimeError):diag.run(ROOT,self.out,mock=False)
        self.assertFalse((self.out/"live-journal.jsonl").exists())
if __name__=="__main__":unittest.main()
