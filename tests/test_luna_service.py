"""Offline contract tests: mock HTTP only, no keys or live inference."""
from copy import deepcopy
from pathlib import Path
import json,unittest
import httpx
from chainshield.knowledge.luna_provider import LunaProvider,DEFAULTS,MODEL,key_budget,load_policy
from chainshield.knowledge.synthesis import SCHEMA,packet
from chainshield.services.guidance import GuidanceService
from chainshield.services.types import ServiceResponse,ServiceFault
ROOT=Path(__file__).resolve().parents[1]
EVIDENCE=[{"citation_id":"public-1","text":"Gather logistics data.\n\nCheck access.","source_kind":"public_operational_guidance","planned_design":False}]
RAW={"abstained":False,"paragraphs":[{"text":"Gather logistics data and check access.","supports":[{"citation_id":"public-1","quote":"Gather logistics data. Check access."}]}]}
class Knowledge:
    def __init__(self,evidence=None):self.evidence=deepcopy(EVIDENCE if evidence is None else evidence);self.calls=[]
    def retrieve_guidance(self,question,**kwargs):
        self.calls.append((question,kwargs))
        return ServiceResponse("knowledge_retrieval",kwargs["request_id"],"review_required",{"evidence":deepcopy(self.evidence),"provenance":{"fixture":True}})

def outer(candidate=None,**changes):
    result={"model":MODEL,"choices":[{"finish_reason":"stop","message":{"content":json.dumps(RAW if candidate is None else candidate)}}],"usage":{"cost":0.0004,"completion_tokens_details":{"reasoning_tokens":0}}}
    result.update(changes);return result

def provider(*,candidate=None,body=None,status=200,budget=None,post_error=None,enabled=True):
    calls=[]
    def handler(request):
        calls.append(request)
        if request.method=="GET":return httpx.Response(200,content=json.dumps({"data":{"limit":0.5,"limit_remaining":0.49,"limit_reset":None} if budget is None else budget}).encode())
        if post_error:raise post_error
        return httpx.Response(status,json=outer(candidate) if body is None else body)
    policy=deepcopy(DEFAULTS);policy["live_enabled"]=enabled
    return LunaProvider(policy,"FAKE_PRIVATE_TEST_KEY",allow_live=enabled,transport=httpx.MockTransport(handler)),calls

class LunaServiceTests(unittest.TestCase):
    def test_default_disabled_without_network(self):
        p,calls=provider(enabled=False)
        with self.assertRaises(ServiceFault) as e:p.generate(packet("q",EVIDENCE),SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_DISABLED");self.assertEqual(calls,[])
        self.assertFalse(load_policy(ROOT)["live_enabled"])
    def test_unique_quote_restored_raw_retained(self):
        p,calls=provider();out=p.generate(packet("q",EVIDENCE),SCHEMA)
        self.assertEqual(out["metadata"]["raw_candidate"],RAW)
        self.assertEqual(out["candidate"]["paragraphs"][0]["supports"][0]["quote"],EVIDENCE[0]["text"])
        self.assertEqual(out["metadata"]["quote_resolution"]["changed_count"],1)
        self.assertEqual([x.method for x in calls],["GET","POST"])
        sent=json.loads(calls[-1].content)
        self.assertEqual(calls[-1].headers["content-type"],"application/json")
        self.assertEqual(sent["reasoning"],{"effort":"none"});self.assertEqual(sent["provider"]["only"],["openai"])
        self.assertFalse(sent["provider"]["allow_fallbacks"]);self.assertEqual(sent["provider"]["data_collection"],"deny")
        self.assertNotIn("FAKE_PRIVATE_TEST_KEY",json.dumps(out));self.assertNotIn("FAKE_PRIVATE_TEST_KEY",repr(p))
    def test_complete_guidance_preserves_snapshots(self):
        p,calls=provider();k=Knowledge();s=GuidanceService(ROOT,knowledge=k,provider=p)
        shipment=ServiceResponse("shipment_risk","m","review_required",{"probability":0.83,"original_date":"2016-01-01"})
        scenario=ServiceResponse("scenario_evaluation","s","review_required",{"budget":500,"exposure":"unknown"})
        out=s.answer("q",generate=True,public_synthetic_input_confirmed=True,shipment=shipment,scenario=scenario).to_dict()
        result=out["result"];self.assertEqual(result["generation"]["state"],"draft_requires_review")
        self.assertEqual(result["model_predictions"]["shipment"],shipment.to_dict())
        self.assertEqual(result["scenario_assumptions_and_constraints"],scenario.to_dict())
        self.assertFalse(result["validation"]["semantic_support_verified"]);self.assertFalse(result["validation"]["actions_executed"])
        self.assertFalse(result["validation"]["input_origin_authenticated"])
        sent=json.loads(calls[-1].content)["messages"][-1]["content"]
        self.assertNotIn("original_date",sent);self.assertNotIn("probability",sent);self.assertNotIn("budget",sent)
        self.assertEqual(k.calls[0][1]["source_scope"],"operational_guidance")
    def test_retrieval_only_without_key(self):
        p,calls=provider();out=GuidanceService(ROOT,knowledge=Knowledge(),provider=p).answer("q")
        self.assertEqual(out.result["generation"]["state"],"unavailable");self.assertEqual(calls,[])
        self.assertIsNone(out.result["generation_audit"])
    def test_no_evidence_never_calls(self):
        p,calls=provider();out=GuidanceService(ROOT,knowledge=Knowledge([]),provider=p).answer("q",generate=True,public_synthetic_input_confirmed=True)
        self.assertEqual(out.result["generation"]["state"],"no_evidence");self.assertEqual(calls,[])
    def test_per_request_consent_and_scope(self):
        p,calls=provider();s=GuidanceService(ROOT,knowledge=Knowledge(),provider=p)
        for kwargs in ({},{"public_synthetic_input_confirmed":True,"source_scope":"mixed"},{"public_synthetic_input_confirmed":True,"source_scope":"project_policy"}):
            out=s.answer("q",generate=True,**kwargs)
            self.assertEqual(out.result["generation"]["failure_code"],"PROVIDER_PUBLIC_INPUT_REQUIRED")
        self.assertEqual(calls,[])
    def test_private_evidence_blocked(self):
        p,calls=provider();e=deepcopy(EVIDENCE);e[0]["source_kind"]="project_record"
        out=GuidanceService(ROOT,knowledge=Knowledge(e),provider=p).answer("q",generate=True,public_synthetic_input_confirmed=True)
        self.assertEqual(out.result["generation"]["failure_code"],"PROVIDER_PUBLIC_INPUT_REQUIRED");self.assertEqual(calls,[])
    def test_missing_provider_explicit(self):
        out=GuidanceService(ROOT,knowledge=Knowledge()).answer("q",generate=True,public_synthetic_input_confirmed=True)
        self.assertEqual(out.result["generation"]["failure_code"],"PROVIDER_DISABLED")
    def test_rejection_keeps_raw_audit(self):
        bad=deepcopy(RAW);bad["paragraphs"][0]["supports"][0]["quote"]="Invented text"
        p,_=provider(candidate=bad)
        out=GuidanceService(ROOT,knowledge=Knowledge(),provider=p).answer("q",generate=True,public_synthetic_input_confirmed=True)
        self.assertEqual(out.result["generation"]["state"],"rejected")
        self.assertEqual(out.result["generation"]["failure_code"],"GENERATION_QUOTE")
        self.assertEqual(out.result["generation_audit"]["metadata"]["raw_candidate"],bad)
        self.assertIsNone(out.result["generation"]["free_form_answer"])
    def test_schema_rejection_not_provider_failure(self):
        p,_=provider(candidate={"abstained":True,"paragraphs":[{}]})
        out=GuidanceService(ROOT,knowledge=Knowledge(),provider=p).answer("q",generate=True,public_synthetic_input_confirmed=True)
        self.assertEqual(out.result["generation"]["state"],"rejected")
        self.assertIsNotNone(out.result["generation_audit"])
    def test_numeric_guard_remains(self):
        bad=deepcopy(RAW);bad["paragraphs"][0]["text"]="Save 50 percent."
        p,_=provider(candidate=bad)
        out=GuidanceService(ROOT,knowledge=Knowledge(),provider=p).answer("q",generate=True,public_synthetic_input_confirmed=True)
        self.assertEqual(out.result["generation"]["failure_code"],"SYNTHESIS_NUMBER")
    def test_abstention(self):
        p,_=provider(candidate={"abstained":True,"paragraphs":[]})
        out=GuidanceService(ROOT,knowledge=Knowledge(),provider=p).answer("q",generate=True,public_synthetic_input_confirmed=True)
        self.assertEqual(out.result["generation"]["state"],"abstained")
    def test_malformed_account_metadata_no_post(self):
        for budget in ({'limit':True,'limit_remaining':.5},{'limit':.5,'limit_remaining':float('inf')}):
            p,calls=provider(budget=budget)
            with self.assertRaises(ServiceFault):p.generate(packet('q',EVIDENCE),SCHEMA)
            self.assertEqual([c.method for c in calls],['GET']);self.assertEqual(p.calls,0)

    def test_account_limits_do_not_impose_application_caps(self):
        for budget in ({'limit':None,'limit_remaining':100},{'limit':50,'limit_remaining':49,'limit_reset':'daily'},{'limit':.5,'limit_remaining':.001}):
            p,calls=provider(budget=budget);p.generate(packet('q',EVIDENCE),SCHEMA)
            self.assertEqual([c.method for c in calls],['GET','POST'])
            self.assertNotIn('max_price',json.loads(calls[-1].content)['provider'])
    def test_rate_credit_timeout_no_retry(self):
        for status,code in ((429,"PROVIDER_HTTP"),(402,"PROVIDER_HTTP")):
            p,calls=provider(status=status,body={"error":{"message":"secret provider text","code":status}})
            out=GuidanceService(ROOT,knowledge=Knowledge(),provider=p).answer("q",generate=True,public_synthetic_input_confirmed=True)
            self.assertEqual(out.result["generation"]["failure_code"],code)
            self.assertEqual(len(calls),2);self.assertNotIn("secret provider text",json.dumps(out.to_dict()))
        p,calls=provider(post_error=httpx.ReadTimeout("private details"))
        out=GuidanceService(ROOT,knowledge=Knowledge(),provider=p).answer("q",generate=True,public_synthetic_input_confirmed=True)
        self.assertEqual(out.result["generation"]["failure_code"],"PROVIDER_TIMEOUT");self.assertEqual(p.calls,1)
    def test_response_guards(self):
        cases=[(outer(model="other/model"),"PROVIDER_MODEL_MISMATCH"),(outer(usage={}),"PROVIDER_USAGE_MISSING"),(outer(usage={"cost":0.0001,"completion_tokens_details":{"reasoning_tokens":1}}),"PROVIDER_REASONING_UNEXPECTED"),(outer(choices=[{"finish_reason":"length","message":{"content":""}}]),"PROVIDER_INCOMPLETE"),(outer(choices=[{"finish_reason":"stop","message":{"content":"not json"}}]),"PROVIDER_RESPONSE")]
        for body,code in cases:
            with self.subTest(code=code):
                p,_=provider(body=body)
                with self.assertRaises(ServiceFault) as e:p.generate(packet("q",EVIDENCE),SCHEMA)
                self.assertEqual(e.exception.code,code)
    def test_unlimited_totals_close_and_session_isolation(self):
        p,calls=provider(body=outer(usage={'cost':.05}));other,_=provider()
        for _ in range(15):p.generate(packet('q',EVIDENCE),SCHEMA)
        self.assertEqual(p.calls,15);self.assertEqual(len(calls),30)
        self.assertEqual(other.calls,0);p.close()
        with self.assertRaises(ServiceFault) as e:p.generate(packet('q',EVIDENCE),SCHEMA)
        self.assertEqual(e.exception.code,'PROVIDER_CLOSED');self.assertEqual(p._key,'')
    def test_invalid_inputs_never_retrieve(self):
        k=Knowledge();s=GuidanceService(ROOT,knowledge=k)
        for q,kwargs in (("",{}),("q",{"generate":1}),("q",{"public_synthetic_input_confirmed":1}),("q",{"source_scope":"bad"}),("q",{"request_id":[]})):
            self.assertIsNotNone(s.answer(q,**kwargs).error)
        self.assertEqual(k.calls,[])
    def test_factory_no_network_default_disabled(self):
        s=GuidanceService.with_luna(ROOT,"fake",knowledge=Knowledge())
        out=s.answer("q",generate=True,public_synthetic_input_confirmed=True)
        self.assertEqual(out.result["generation"]["failure_code"],"PROVIDER_DISABLED");s.close()
    def test_packet_bounds(self):
        for value in ({"question":"q","evidence":[]},{"question":"q","evidence":EVIDENCE,"extra":1},{"question":"q","evidence":EVIDENCE*2}):
            p,calls=provider()
            with self.assertRaises(ServiceFault):p.generate(value,SCHEMA)
            self.assertEqual(calls,[])
        e=deepcopy(EVIDENCE);e[0]["text"]="x"*45000;p,calls=provider()
        with self.assertRaises(ServiceFault) as ex:p.generate(packet("q",e),SCHEMA)
        self.assertEqual(ex.exception.code,"PROVIDER_INPUT_LIMIT");self.assertEqual(calls,[])
    def test_response_byte_bound(self):
        p,calls=provider(body={"padding":"x"*131073})
        with self.assertRaises(ServiceFault) as e:p.generate(packet("q",EVIDENCE),SCHEMA)
        self.assertEqual(e.exception.code,"PROVIDER_RESPONSE_LIMIT");self.assertEqual(p.calls,1)
if __name__=="__main__":unittest.main()
