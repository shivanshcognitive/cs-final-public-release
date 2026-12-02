"""Offline transport and cited-draft boundaries, including known semantic limits."""
import copy,json,socket,sys,unittest
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from chainshield.knowledge.providers import OpenRouterProvider,ENDPOINT,load_config,strict_json
from chainshield.knowledge.synthesis import SCHEMA,GroundedSynthesizer,validate_synthesis
from chainshield.services.reporting import GroundedReportService
from chainshield.services.types import ServiceResponse,ServiceFault
def evidence(**kw):
    return {"citation_id":"220|a","text":"Check carrier contact details. Maintain 3 copies.","source_kind":"public_guidance","planned_design":False,**kw}
def candidate(text="Review carrier contact details.",**kw):
    return {"abstained":False,"paragraphs":[{"text":text,"supports":[{"citation_id":"220|a","quote":"Check carrier contact details."}]}],**kw}
def envelope(value=None,**kw):
    return {"model":"test/offline","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":json.dumps(candidate() if value is None else value)}}],"usage":{"prompt_tokens":30,"completion_tokens":20,"total_tokens":50,"cost":0.0001},**kw}
def config(**kw):
    return {**load_config(ROOT),"live_enabled":True,"model":"test/offline",**kw}
class ProviderTests(unittest.TestCase):
    def provider(self,handler=None,**kw):
        self.requests=[]
        def handle(request):
            self.requests.append(request)
            return handler(request) if handler else httpx.Response(200,json=envelope())
        return OpenRouterProvider(config(**kw),"FAKE_OFFLINE_CREDENTIAL",transport=httpx.MockTransport(handle))
    def test_schema_and_single_model_request(self):
        p=self.provider();out=p.generate({"question":"q"},SCHEMA)
        body=json.loads(self.requests[0].content)
        self.assertEqual(str(self.requests[0].url),ENDPOINT)
        self.assertFalse(body["stream"]);self.assertTrue(body["response_format"]["json_schema"]["strict"])
        self.assertFalse(body["provider"]["allow_fallbacks"]);self.assertTrue(body["provider"]["require_parameters"])
        self.assertEqual(body["model"],"test/offline");self.assertNotIn("models",body)
        self.assertEqual(out["metadata"]["transport"],"mock");self.assertEqual(out["metadata"]["usage"]["total_tokens"],50)
    def test_repository_configuration_disabled(self):
        c=load_config(ROOT);self.assertFalse(c["live_enabled"]);self.assertIsNone(c["model"])
        p=OpenRouterProvider(c,"",transport=httpx.MockTransport(lambda r:self.fail("No request permitted")))
        with self.assertRaises(ServiceFault) as e:p.generate({},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_DISABLED")
    def test_live_requires_explicit_authorization_before_connecting(self):
        with self.assertRaises(ServiceFault) as e:OpenRouterProvider(config(),"FAKE").generate({},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_APPROVAL_REQUIRED")
    def test_missing_or_header_injected_credentials_rejected(self):
        for key in ["","bad\nvalue","bad\tvalue",None]:
            p=OpenRouterProvider(config(),key,transport=httpx.MockTransport(lambda r:self.fail("No request")))
            with self.subTest(key_type=type(key).__name__),self.assertRaises(ServiceFault) as e:p.generate({},SCHEMA)
            self.assertEqual(e.exception.code,"PROVIDER_CREDENTIAL")
    def test_no_key_in_repr(self):
        self.assertNotIn("FAKE_OFFLINE_CREDENTIAL",repr(self.provider()))
    def test_http_statuses_sanitized_and_no_retry(self):
        for status,code in [(401,"PROVIDER_AUTH"),(402,"PROVIDER_CREDIT"),(403,"PROVIDER_FORBIDDEN"),(429,"PROVIDER_RATE_LIMIT"),(500,"PROVIDER_HTTP"),(302,"PROVIDER_HTTP")]:
            p=self.provider(lambda r:httpx.Response(status,text="DO_NOT_EXPOSE_RAW_BODY_OR_TOKEN"))
            with self.subTest(status=status),self.assertRaises(ServiceFault) as e:p.generate({},SCHEMA)
            self.assertEqual(e.exception.code,code);self.assertNotIn("DO_NOT_EXPOSE",str(e.exception));self.assertEqual(len(self.requests),1)
    def test_timeout_sanitized_and_no_retry(self):
        def handler(r):raise httpx.ReadTimeout("DO_NOT_EXPOSE",request=r)
        p=self.provider(handler)
        with self.assertRaises(ServiceFault) as e:p.generate({},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_TIMEOUT");self.assertEqual(len(self.requests),1)
    def test_network_failure_sanitized(self):
        def handler(r):raise httpx.ConnectError("DO_NOT_EXPOSE",request=r)
        with self.assertRaises(ServiceFault) as e:self.provider(handler).generate({},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_NETWORK")
    def test_call_limit_applies_after_failure(self):
        p=self.provider(lambda r:httpx.Response(500))
        for expected in ["PROVIDER_HTTP","PROVIDER_CALL_LIMIT"]:
            with self.assertRaises(ServiceFault) as e:p.generate({},SCHEMA)
            self.assertEqual(e.exception.code,expected)
        self.assertEqual(len(self.requests),1)
    def test_input_limit_checked_before_request(self):
        p=self.provider(max_input_bytes=1000)
        with self.assertRaises(ServiceFault) as e:p.generate({"text":"x"*2000},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_INPUT_LIMIT");self.assertEqual(self.requests,[])
    def test_nonfinite_input_rejected(self):
        with self.assertRaises(ServiceFault) as e:self.provider().generate({"x":float("nan")},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_INPUT_LIMIT");self.assertEqual(self.requests,[])
    def test_response_limit(self):
        p=self.provider(lambda r:httpx.Response(200,content=b"x"*2048),max_response_bytes=1024)
        with self.assertRaises(ServiceFault) as e:p.generate({},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_RESPONSE_LIMIT")
    def test_duplicate_keys_and_nonfinite_json_rejected(self):
        for content in ['{"a":1,"a":2}','{"a":NaN}']:
            with self.assertRaises(ValueError):strict_json(content)
            p=self.provider(lambda r:httpx.Response(200,text=content))
            with self.assertRaises(ServiceFault) as e:p.generate({},SCHEMA)
            self.assertEqual(e.exception.code,"PROVIDER_RESPONSE")
    def test_model_mismatch_fails_closed(self):
        with self.assertRaises(ServiceFault) as e:self.provider(lambda r:httpx.Response(200,json=envelope(model="other/model"))).generate({},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_MODEL_MISMATCH")
    def test_incomplete_refused_and_tool_answers_rejected(self):
        for patch in [{"finish_reason":"length"},{"finish_reason":"content_filter"},{"message":{"refusal":"No"}},{"message":{"tool_calls":[{"name":"execute"}]}}]:
            value=envelope();value["choices"][0].update(patch)
            with self.subTest(patch=patch),self.assertRaises(ServiceFault) as e:self.provider(lambda r:httpx.Response(200,json=value)).generate({},SCHEMA)
            self.assertEqual(e.exception.code,"PROVIDER_INCOMPLETE")
    def test_body_error_on_http200_rejected(self):
        with self.assertRaises(ServiceFault) as e:self.provider(lambda r:httpx.Response(200,json={"error":{"message":"DO_NOT_EXPOSE"}})).generate({},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_RESPONSE")
    def test_malformed_content_rejected(self):
        value=envelope();value["choices"][0]["message"]["content"]="not JSON"
        with self.assertRaises(ServiceFault) as e:self.provider(lambda r:httpx.Response(200,json=value)).generate({},SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_RESPONSE")
    def test_config_copy_not_mutable_by_caller(self):
        c=config();p=OpenRouterProvider(c,"FAKE",transport=httpx.MockTransport(lambda r:httpx.Response(200,json=envelope())))
        c["model"]="other/model";self.assertEqual(p.generate({},SCHEMA)["metadata"]["model"],"test/offline")
    def test_bad_config_and_transport_rejected(self):
        for c in [config(endpoint="https://other.invalid"),config(max_calls=True),config(model="openrouter/auto"),config(model=None),config(extra=True)]:
            with self.assertRaises(ServiceFault):OpenRouterProvider(c)
        with self.assertRaises(ValueError):OpenRouterProvider(config(),transport=object())

class SynthesisTests(unittest.TestCase):
    def validate(self,value):return validate_synthesis(value,[evidence()])
    def test_cited_paraphrase_remains_semantically_unverified(self):
        out=self.validate(candidate());self.assertIn("[220|a]",out["draft_answer"])
        self.assertFalse(out["validation"]["semantic_support_verified"])
    def test_unknown_citation_rejected(self):
        c=candidate();c["paragraphs"][0]["supports"][0]["citation_id"]="invented"
        with self.assertRaises(ServiceFault) as e:self.validate(c)
        self.assertEqual(e.exception.code,"GENERATION_CITATION")
    def test_altered_support_rejected(self):
        c=candidate();c["paragraphs"][0]["supports"][0]["quote"]="Different instruction"
        with self.assertRaises(ServiceFault) as e:self.validate(c)
        self.assertEqual(e.exception.code,"GENERATION_QUOTE")
    def test_uncited_or_extra_fields_rejected(self):
        for c in [candidate(extra=1),{"abstained":False,"paragraphs":[{"text":"Hello","supports":[]}]},candidate()]:
            if c==candidate():c["paragraphs"][0]["action"]="authorize"
            with self.assertRaises(ServiceFault):self.validate(c)
    def test_unsupported_quantity_rejected(self):
        with self.assertRaises(ServiceFault) as e:self.validate(candidate("Maintain 9 copies."))
        self.assertEqual(e.exception.code,"SYNTHESIS_NUMBER")
    def test_supported_quantity_preserved(self):
        c=candidate("Maintain 3 copies.");c["paragraphs"][0]["supports"][0]["quote"]="Maintain 3 copies."
        self.assertIn("3",self.validate(c)["draft_answer"])
    def test_unicode_digit_cannot_bypass_number_check(self):
        with self.assertRaises(ServiceFault) as e:self.validate(candidate("Maintain "+chr(0xff19)+" copies."))
        self.assertEqual(e.exception.code,"SYNTHESIS_NUMBER")
    def test_model_quantity_even_in_quote_rejected(self):
        e=evidence(text="Risk probability is 0.7.")
        c=candidate("Risk probability is 0.7.");c["paragraphs"][0]["supports"][0]["quote"]=e["text"]
        with self.assertRaises(ServiceFault) as error:validate_synthesis(c,[e])
        self.assertEqual(error.exception.code,"SYNTHESIS_MODEL_NUMBER")
    def test_protected_claim_patterns_rejected(self):
        for text in ["Shipment exposure is confirmed.","The action is authorized.","The event caused the shipment delay."]:
            with self.subTest(text=text),self.assertRaises(ServiceFault) as e:self.validate(candidate(text))
            self.assertEqual(e.exception.code,"SYNTHESIS_PROTECTED_CLAIM")
    def test_abstention_consistency(self):
        self.assertIsNone(self.validate({"abstained":True,"paragraphs":[]})["draft_answer"])
        for c in [candidate(abstained=True),{"abstained":False,"paragraphs":[]},{"abstained":"true","paragraphs":[]}]:
            with self.assertRaises(ServiceFault):self.validate(c)
    def test_planned_design_remains_flagged(self):
        out=validate_synthesis(candidate(),[evidence(planned_design=True,source_kind="project_design")])
        self.assertTrue(out["paragraphs"][0]["contains_project_design"])
    def test_irrelevant_but_cited_claim_not_claimed_verified(self):
        # Documents a real remaining limitation: lexical checks cannot establish entailment.
        out=self.validate(candidate("The moon is made of cheese."))
        self.assertFalse(out["validation"]["semantic_support_verified"])
    def test_duplicate_support_rejected(self):
        c=candidate();c["paragraphs"][0]["supports"]*=2
        with self.assertRaises(ServiceFault):self.validate(c)
    def test_overlong_paragraph_rejected(self):
        with self.assertRaises(ServiceFault):self.validate(candidate("a"*2001))

class ReportIntegrationTests(unittest.TestCase):
    def report(self,value=None,handler=None,evidence_rows=None):
        c=config();transport=httpx.MockTransport(handler or (lambda r:httpx.Response(200,json=envelope(value))))
        engine=GroundedSynthesizer(OpenRouterProvider(c,"FAKE",transport=transport))
        k=ServiceResponse("knowledge_retrieval","k","review_required",{"evidence":[evidence()] if evidence_rows is None else evidence_rows})
        p=ServiceResponse("shipment_risk","s","ok",{"label":1,"confidence":0.6888})
        return GroundedReportService(synthesizer=engine).build("Review shipment guidance",knowledge=k,shipment=p)
    def test_real_adapter_to_report_offline(self):
        r=self.report();self.assertIsNone(r.error,r.to_dict())
        self.assertEqual(r.result["generation"]["state"],"draft_requires_review")
        self.assertEqual(r.result["generation"]["provider_metadata"]["transport"],"mock")
        self.assertEqual(r.result["model_predictions"]["shipment"]["result"]["confidence"],0.6888)
        self.assertFalse(r.result["validation"]["semantic_support_verified"])
    def test_invalid_candidate_has_no_draft(self):
        r=self.report(candidate("Maintain 9 copies."))
        self.assertEqual(r.result["generation"]["state"],"rejected")
        self.assertIsNone(r.result["generation"]["free_form_answer"])
    def test_provider_failure_keeps_predictions(self):
        r=self.report(handler=lambda r:httpx.Response(429,text="DO_NOT_EXPOSE"))
        self.assertEqual(r.result["generation"]["failure_code"],"PROVIDER_RATE_LIMIT")
        self.assertEqual(r.result["model_predictions"]["shipment"]["result"]["confidence"],0.6888)
        self.assertNotIn("DO_NOT_EXPOSE",json.dumps(r.to_dict()))
    def test_no_evidence_no_provider_call(self):
        r=self.report(handler=lambda r:self.fail("No call allowed"),evidence_rows=[])
        self.assertEqual(r.result["generation"]["state"],"no_evidence")
    def test_abstention_report(self):
        r=self.report({"abstained":True,"paragraphs":[]})
        self.assertEqual(r.result["generation"]["state"],"abstained");self.assertIsNone(r.result["generation"]["free_form_answer"])
    def test_generation_modes_exclusive(self):
        with self.assertRaises(ValueError):GroundedReportService(selector=object(),synthesizer=object())
if __name__=="__main__":unittest.main()
