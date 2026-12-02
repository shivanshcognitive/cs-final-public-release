"""Synthetic retrieval inspection. Terminal-only unless --output-dir is supplied."""
from pathlib import Path
from datetime import datetime,timezone
from html import escape
import argparse
import json
import socket
import sys
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.knowledge.service import KnowledgeService
from chainshield.knowledge.langchain_adapter import KnowledgeRetriever
from chainshield.knowledge.schemas import contained

def render(result):
    out=['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ChainShield retrieval review</title><style>body{font:16px/1.65 system-ui;max-width:1150px;margin:32px auto;padding:0 24px;color:#183047}h2{margin-top:36px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f7fa;padding:16px}table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid #ccd6e0;padding:10px;text-align:left}th{background:#e8f0f7}.notice{background:#fff2c9;padding:18px}details{margin:16px 0}</style><main><h1>Knowledge retrieval review</h1><p class="notice">Provisional LOG/internal source subset. Examples are technical demonstrations, not a scored benchmark or generated answers. Similarity is not confidence, source truth or shipment exposure.</p>',
         '<p>Both chunk sizes remain comparison candidates. No LLM, current-route verification, classifier fitting or source acceptance is implied.</p>']
    for item in result["examples"]:
        response=item["response"];data=response.get("result")
        out.append('<h2>'+escape(item["query"])+'</h2><p>'+escape("Backend="+item["backend"]+"; variant="+str(item["variant"])+"; filters="+json.dumps(item["filters"])+"; status="+response["status"])+'</p>')
        if response.get("error"):
            out.append('<pre>'+escape(json.dumps(response["error"],indent=2))+'</pre>');continue
        out.append('<p>Retrieval state: '+escape(data["retrieval_state"])+'; answer generation unavailable.</p>')
        for e in data["evidence"]:
            score=e["retrieval_score"]
            out.append('<details><summary>'+escape(e["citation_id"])+' ? score '+format(score,".4f")+'</summary><p>'+escape(e["source_kind"])+'; review required</p><pre>'+escape(e["context_prefix"]+e["text"])+'</pre><pre>'+escape(json.dumps(e["locators"],indent=2))+'</pre></details>')
    out.append('<h2>LangChain reuse check</h2><pre>'+escape(json.dumps(result["langchain_adapter"],indent=2))+'</pre><h2>Benchmark coverage</h2><p>40 draft questions remain unscored: 20 have potential source content, eight external-guidance cases lack current supporting content, eight are negative/tool cases and four need conflict/policy review. None has expert-reviewed gold.</p><h2>Health and provenance</h2><pre>'+escape(json.dumps(result["health"],indent=2))+'</pre></main></html>')
    return "\n".join(out)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir")
    args=parser.parse_args()
    cases=[
        ("Which input fields are used by the shipment-risk model?",{"source_kind":"project_record"}),
        ("What considerations affect transport mode selection?",{"source_kind":"public_operational_guidance"}),
        ("How can stock records help identify supply shortages?",{"document_id":["LOG-06","LOG-07"]}),
        ("Which capability is planned rather than implemented?",{"source_kind":"project_design"}),
    ]
    examples=[]
    with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Offline review forbids network")):
        service=KnowledgeService(ROOT)
        for variant in (160,220):
            for backend in ("dense","lexical"):
                for query,filters in cases:
                    response=service.retrieve(query,backend=backend,variant=variant,top_k=3,filters=filters)
                    if response.error:raise RuntimeError(response.error.code+": "+response.error.message)
                    examples.append({"query":query,"backend":backend,"variant":variant,"filters":filters,"response":response.to_dict()})
                    print(variant,backend,response.result["retrieval_state"],len(response.result["evidence"]),query,flush=True)
        for query,backend,filters in [
            ("Flood preparedness reference","dense",{"document_id":"IFRC-02"}),
            ("zzzxqvnotinvocabulary","lexical",{}),
            ("Local operational guidance","dense",{"geography":"Nepal"}),
        ]:
            response=service.retrieve(query,backend=backend,filters=filters)
            examples.append({"query":query,"backend":backend,"variant":160,"filters":filters,"response":response.to_dict()})
        query=cases[0][0];filters=cases[0][1]
        direct=service.retrieve(query,backend="lexical",variant=160,top_k=3,filters=filters)
        adapter=KnowledgeRetriever(service=service,backend="lexical",variant=160,top_k=3,filters=filters)
        docs=adapter.invoke(query,config={"callbacks":[]})
        expected=[e["citation_id"] for e in direct.result["evidence"]]
        got=[d.metadata["citation_id"] for d in docs]
        if got!=expected:raise RuntimeError("LangChain adapter differs from direct retrieval")
        check=service.validate_citations(expected,direct)
        health=service.health()
    result={"created_at_utc":datetime.now(timezone.utc).isoformat(),"input_origin":"Synthetic inspection cases, not benchmark scoring",
            "examples":examples,"langchain_adapter":{"same_citations_as_direct_service":got==expected,"citations":got,**check},
            "health":health,"network_blocked":True,"LLM_calls":False,"classifier_training":False,"benchmark_scored":False}
    if args.output_dir:
        target=contained(ROOT,args.output_dir)
        target.relative_to((ROOT/"artifacts/knowledge/retrieval-v1").resolve())
        if target.exists():raise RuntimeError("Preserve existing review outputs")
        target.mkdir(parents=True,exist_ok=False)
        (target/"examples.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        (target/"index.html").write_text(render(result),encoding="utf-8")
        print("Review:",target/"index.html")
    else:
        print(json.dumps({"health":health,"examples":len(examples),"langchain_adapter":result["langchain_adapter"]},indent=2))
    if health["status"]!="ready_research_only":raise SystemExit(1)
    return 0
if __name__=="__main__":raise SystemExit(main())
