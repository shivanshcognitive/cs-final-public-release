"""Session-scoped, bounded Luna transport. Construction performs no network requests."""
from copy import deepcopy
from pathlib import Path
import json,math,threading
import httpx
from chainshield.services.types import ServiceFault
from .providers import ENDPOINT,SYSTEM as BASE_SYSTEM,strict_json,response_diagnostics,error_category,ProviderFailure
from .synthesis import SCHEMA
from .generation import finite_copy
from .quote_resolution import resolve_quotes
MODEL="openai/gpt-6-luna"
CONFIG="configs/knowledge/luna-service.v1.json"
KEY_ENDPOINT="https://openrouter.ai/api/v1/key"
SYSTEM=BASE_SYSTEM+'\nOutput contract requirements:\n1. If the evidence is insufficient, set abstained to true and paragraphs to []. An abstention must contain no paragraphs, explanation or supports. If abstained is false, return one to six cited paragraphs.\n2. Every support quote must be one unchanged, contiguous substring of the text field of the evidence record with that citation_id. Copy it verbatim, preserving all line breaks, spaces, punctuation and hyphens, including line-end hyphenation. Do not combine disjoint passages into one quote or repair source wording. Use shorter contiguous quotations where necessary.\n3. Every number or percentage written in a paragraph must occur in that same paragraphs support quotations. Quote the actual numeric statement, including its qualifications, or omit the number. Do not add numbered list labels inside paragraph text.\nContent support requirements:\n4. Preserve the source qualifications, scope, uncertainty and exceptions. Do not broaden a qualified statement into a general recommendation or turn guidance into a mandatory rule.\n5. Each operational claim in a paragraph must be supported by that same paragraphs own quotations, not just another paragraph or unquoted source text. Omit claims whose supporting passages have not been quoted. Retain necessary source conditions and limits when paraphrasing.'
DEFAULTS={'schema_version': 1, 'live_enabled': False, 'model': 'openai/gpt-6-luna', 'max_calls': None, 'max_output_tokens': 2048, 'max_input_bytes': 40000, 'max_response_bytes': 131072, 'timeout_seconds': 60, 'key_cap_usd': None, 'per_request_reservation_usd': 0.0, 'automatic_retries': 0, 'reasoning_effort': 'none', 'public_synthetic_only': True}

def load_policy(root):
    try:value=strict_json((Path(root)/CONFIG).read_text(encoding="utf-8"))
    except Exception:raise ServiceFault("PROVIDER_CONFIG","Luna policy unavailable") from None
    validate_policy(value)
    return value

def validate_policy(value):
    if not isinstance(value,dict) or set(value)!=set(DEFAULTS):raise ServiceFault("PROVIDER_CONFIG","Unsupported Luna policy")
    for k,v in DEFAULTS.items():
        if k=="live_enabled":
            if type(value[k]) is not bool:raise ServiceFault("PROVIDER_CONFIG","Live setting must be boolean")
        elif type(value[k]) is not type(v) or value[k]!=v:raise ServiceFault("PROVIDER_CONFIG","Unapproved Luna limits")

def key_budget(data):
    """Provider account metadata for visibility, without application spending caps."""
    if not isinstance(data,dict) or not data:
        raise ServiceFault("PROVIDER_BUDGET","Provider account information unavailable")
    def amount(value):
        if value is None:return None
        if type(value) not in (int,float) or not math.isfinite(value):
            raise ServiceFault("PROVIDER_BUDGET","Malformed provider account information")
        return value
    return {"key_limit_usd":amount(data.get("limit")),"key_remaining_usd":amount(data.get("limit_remaining")),"limit_reset":data.get("limit_reset")}

class LunaProvider:
    """Keep one instance per user session; never put it in a global/shared cache.

    Public/synthetic input approval is supplied by GuidanceService on each request.
    Direct low-level callers must apply the same consent boundary themselves.
    """
    def __init__(self,policy,api_key="",*,allow_live=False,transport=None):
        validate_policy(policy)
        if type(allow_live) is not bool:raise ValueError("allow_live must be boolean")
        if transport is not None and not isinstance(transport,httpx.MockTransport):raise ValueError("MockTransport only")
        if not isinstance(api_key,str):raise ValueError("Credential must be text")
        self._policy=deepcopy(policy);self._key=api_key;self._allow_live=allow_live
        self._transport=transport;self._lock=threading.RLock();self._calls=0;self._closed=False
    def __repr__(self):return "<LunaProvider credentials=redacted>"
    @property
    def calls(self):
        with self._lock:return self._calls
    def close(self):
        with self._lock:self._key="";self._closed=True
    def _read(self,client,method,url,**kwargs):
        with client.stream(method,url,headers={"Authorization":"Bearer "+self._key,"Content-Type":"application/json"},**kwargs) as response:
            raw=bytearray()
            for block in response.iter_bytes():
                raw.extend(block)
                if len(raw)>self._policy["max_response_bytes"]:
                    raise ProviderFailure("PROVIDER_RESPONSE_LIMIT","Provider response exceeded limit",{"category":"response_limit","http_status":response.status_code})
            try:data=strict_json(raw.decode("utf-8"))
            except Exception:raise ProviderFailure("PROVIDER_RESPONSE","Malformed provider response",{"category":"malformed_response","http_status":response.status_code}) from None
            if response.status_code!=200:
                raise ProviderFailure("PROVIDER_HTTP","Provider request failed; no automatic retry",{**response_diagnostics(data,response.status_code),"category":error_category(data,response.status_code)})
            return data
    def generate(self,value,schema):
        with self._lock:
            if self._closed:raise ServiceFault("PROVIDER_CLOSED","Session provider closed")
            if not self._allow_live or not self._policy["live_enabled"]:raise ServiceFault("PROVIDER_DISABLED","Live generation is disabled")
            if not self._key or any(ord(c)<33 or ord(c)>126 for c in self._key):raise ServiceFault("PROVIDER_KEY","A private valid key is required")
            value=finite_copy(value)
            if schema!=SCHEMA or not isinstance(value,dict) or set(value)!={"question","evidence"}:
                raise ServiceFault("PROVIDER_PACKET","Only the guidance packet/schema is supported")
            if not isinstance(value["question"],str) or not value["question"].strip() or len(value["question"])>2000:
                raise ServiceFault("PROVIDER_PACKET","Invalid guidance question")
            evidence=value["evidence"]
            if not isinstance(evidence,list) or not 1<=len(evidence)<=5:raise ServiceFault("PROVIDER_PACKET","One to five public excerpts required")
            ids=set()
            for e in evidence:
                allowed={"citation_id","text","context_prefix","source_kind","planned_design","context_dependencies"}
                if not isinstance(e,dict) or set(e)-allowed or e.get("source_kind")!="public_operational_guidance" or e.get("planned_design") is not False:
                    raise ServiceFault("PROVIDER_PUBLIC_INPUT_REQUIRED","Only public operational guidance may be transmitted")
                cid=e.get("citation_id");text=e.get("text")
                if not isinstance(cid,str) or not cid or cid in ids or not isinstance(text,str) or not text.strip():raise ServiceFault("PROVIDER_PACKET","Invalid evidence identifiers/text")
                ids.add(cid)
            payload={"model":MODEL,"messages":[{"role":"system","content":SYSTEM},{"role":"user","content":json.dumps(value,ensure_ascii=False)}],"max_tokens":2048,"stream":False,"reasoning":{"effort":"none"},"provider":{"only":["openai"],"require_parameters":True,"allow_fallbacks":False,"data_collection":"deny"},"response_format":{"type":"json_schema","json_schema":{"name":"chainshield_guidance","strict":True,"schema":SCHEMA}}}
            raw=json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf-8")
            if len(raw)>self._policy["max_input_bytes"]:raise ServiceFault("PROVIDER_INPUT_LIMIT","Request byte limit exceeded")
            try:
                with httpx.Client(timeout=20,transport=self._transport,trust_env=False,follow_redirects=False) as client:
                    budget_data=self._read(client,"GET",KEY_ENDPOINT)
                    budget=key_budget(budget_data.get("data") if isinstance(budget_data,dict) else None)
                    # Reserve before POST. Failed/unknown attempts consume this session allowance.
                    self._calls+=1
                    outer=self._read(client,"POST",ENDPOINT,content=raw,timeout=60)
            except httpx.TimeoutException:raise ProviderFailure("PROVIDER_TIMEOUT","Provider timed out; no automatic retry",{"category":"timeout"}) from None
            except httpx.HTTPError:raise ProviderFailure("PROVIDER_NETWORK","Provider unavailable; no automatic retry",{"category":"network_error"}) from None
            details=response_diagnostics(outer)
            def fail(code,category):raise ProviderFailure(code,"Luna response rejected; no automatic retry",{**details,"category":category})
            if not isinstance(outer,dict) or outer.get("error"):fail("PROVIDER_RESPONSE","upstream_error")
            if outer.get("model") not in (MODEL,"openai/gpt-6-luna-20260922"):fail("PROVIDER_MODEL_MISMATCH","unknown")
            if "reported_cost_usd" not in details:fail("PROVIDER_USAGE_MISSING","unknown")
            if details.get("reasoning_tokens",0)>0:fail("PROVIDER_REASONING_UNEXPECTED","unknown")
            choices=outer.get("choices");choice=choices[0] if isinstance(choices,list) and len(choices)==1 and isinstance(choices[0],dict) else {}
            msg=choice.get("message");msg=msg if isinstance(msg,dict) else {}
            if choice.get("finish_reason")!="stop" or choice.get("error") or msg.get("refusal") or msg.get("tool_calls"):
                fail("PROVIDER_INCOMPLETE","token_limit" if choice.get("finish_reason")=="length" else "incomplete_response")
            try:candidate=strict_json(msg["content"])
            except Exception:fail("PROVIDER_RESPONSE","malformed_response")
            metadata={"model":MODEL,"returned_model":outer["model"],"transport":"mock" if self._transport is not None else "live","diagnostics":{**details,"category":"complete"},"key_budget_check":budget,"automatic_retries":0,"raw_candidate":deepcopy(candidate),"prompt_revision":"paragraph-support-and-source-qualifiers-v3","semantic_support_verified":False}
            try:
                resolved=resolve_quotes(candidate,evidence)
                metadata["quote_resolution"]={k:v for k,v in resolved.items() if k!="candidate"}
                candidate=resolved["candidate"]
            except ServiceFault as error:
                metadata["quote_resolution"]={"failure_code":error.code,"validation_still_required":True}
            return {"candidate":candidate,"metadata":metadata}
