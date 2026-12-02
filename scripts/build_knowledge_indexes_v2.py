"""Build and demonstrate the opt-in expanded Knowledge Service; offline synthetic queries only."""
import html,json,socket,sys
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.knowledge.expanded_index import build_expanded,load_expanded_config,CONFIG
from chainshield.knowledge.indexing import load_release_variant,file_hash
from chainshield.knowledge.service import KnowledgeService
def review(root,release):
    output=root/"artifacts/knowledge/retrieval-v2"
    service=KnowledgeService(root,release_config=CONFIG)
    examples=[]
    for variant in [160,220]:
        for backend in ["lexical","dense"]:
            for name,query in [("preparedness","Plan household communication and evacuation transport"),("flood_context","Local catchment maps and neighbourhood flood planning")]:
                response=service.retrieve(query,backend=backend,variant=variant,top_k=3,filters={"document_id":"IFRC-02"})
                if response.error or not response.result["evidence"]:raise RuntimeError("Expanded synthetic retrieval failed: "+str(response.to_dict()))
                for e in response.result["evidence"]:
                    if e["document_id"]!="IFRC-02" or not e["locators"] or not e["context_dependencies"]:raise RuntimeError("Expanded locator/context missing")
                examples.append({"case":name,"query":query,"response":response.to_dict()})
    held=service.retrieve("preparedness",backend="lexical",filters={"document_id":"IFRC-01"})
    if held.error or held.result["retrieval_state"]!="no_matching_documents":raise RuntimeError("Held PDF unexpectedly searchable")
    examples.append({"case":"held_pdf_excluded","query":"preparedness","response":held.to_dict()})
    health=service.health()
    if health["status"]!="ready_research_only":raise RuntimeError("Expanded health check failed")
    baseline=KnowledgeService(root).retrieve("preparedness",backend="lexical",filters={"document_id":"IFRC-02"})
    if baseline.error or baseline.result["retrieval_state"]!="no_matching_documents":raise RuntimeError("V1 default changed")
    (output/"examples.json").write_text(json.dumps({"status":"synthetic_demo_not_benchmark","cases":examples,"health":health,"baseline_default_preserved":True},indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    e=lambda x:html.escape(str(x))
    parts=['<!doctype html><meta charset="utf-8"><title>ChainShield expanded vector index</title><style>body{font:17px system-ui;max-width:1200px;margin:40px auto;padding:20px}pre{white-space:pre-wrap;font-size:13px}details{padding:15px;border-bottom:1px solid #ccc}.notice{padding:20px;background:#fff0cf}</style><h1>Expanded embeddings and vector indexes</h1><p class="notice">Opt-in research release v2. V1 remains the default. Similarity is not factual confidence or claim support. No generation, reserved evaluation or production acceptance.</p><p>CPU MiniLM384-dimensional vectors; normalized inner product with exact FAISS IndexFlatIP. Existing vectors reused bit-for-bit; only new row chunks encoded. TF-IDF refitted for the expanded corpus as a lexical comparator.</p><pre>'+e(json.dumps({"variants":release["variants"],"resources":release["resource_evidence"],"limitations":release["limitations"]},indent=2))+'</pre><p><a href="release.json">Release manifest</a> | <a href="examples.json">Synthetic examples</a> | <a href="verification.json">Verification</a></p><h2>Opt-in Python use</h2><pre>from pathlib import Path\nfrom chainshield.knowledge.service import KnowledgeService\nservice = KnowledgeService(Path("project-2"), release_config="configs/knowledge/retrieval.v2.json")\nresponse = service.retrieve("household evacuation transport planning", variant=220, filters={"document_id": "IFRC-02"})\nprint(response.to_dict())</pre><p>Run this where project-2/src is on the Python module path, using .venv-rag. Direct requests return runtime objects; this build runner explicitly saves review artifacts. Creating the service does not rebuild indexes. Missing or corrupt artifacts fail explicitly.</p><h2>Synthetic query review</h2>']
    for item in examples:
        parts.append('<details><summary>'+e(item["case"]+" | "+str(item["response"]["result"]["variant"])+" | "+item["response"]["result"]["backend"])+'</summary><p>'+e(item["query"])+'</p><pre>'+e(json.dumps(item["response"],indent=2,ensure_ascii=False))+'</pre></details>')
    (output/"index.html").write_text("".join(parts),encoding="utf-8")
    config,config_hash=load_expanded_config(root)
    bundles={str(v):load_release_variant(root,config,config_hash,v,config_relative=CONFIG) for v in [160,220]}
    verification={"release_sha256":file_hash(output/"release.json"),"config_hash":config_hash,
                  "vectors_and_native_index_verified":True,"chunk_counts":{v:len(b["chunks"]) for v,b in bundles.items()},
                  "base_vectors_bitwise_equal":{v: b["manifest"]["base_vectors_bitwise_equal"] for v,b in bundles.items()},
                  "held_rows_indexed":0,"synthetic_cases":len(examples),"baseline_default_preserved":True,
                  "network_connections_blocked":True,"benchmark_questions_submitted":0,"reserved_queries_submitted":0,
                  "generation_enabled":False,"health":health}
    (output/"verification.json").write_text(json.dumps(verification,indent=2)+"\n",encoding="utf-8")
    return verification
if __name__=="__main__":
    with mock.patch.object(socket.socket,"connect",side_effect=RuntimeError("Offline approved build: network blocked")):
        release=build_expanded(ROOT)
        print(json.dumps(review(ROOT,release),indent=2))
