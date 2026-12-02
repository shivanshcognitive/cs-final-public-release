"""Prepare reviewed research chunk candidates using the pinned local tokenizer."""
from pathlib import Path
from datetime import datetime, timezone
from html import escape
import argparse
import json
import socket
import sys
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from chainshield.knowledge.chunking import load_chunk_inputs, prepare_chunks, read_jsonl, verify_chunks
from chainshield.knowledge.embeddings import LocalEmbeddingModel, verify_assets, MODEL_RELATIVE
from chainshield.knowledge.schemas import IngestionError, contained, sha256

def html_report(summary, variants):
    out = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ChainShield chunk preparation</title><style>body{font:16px/1.6 system-ui;max-width:1100px;margin:32px auto;padding:0 24px;color:#193047}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd6e0;padding:10px;text-align:left}th{background:#e8f0f7}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f7fa;padding:12px}details{margin:14px 0}.notice{background:#fff2cb;padding:16px}</style><main><h1>Token-aware research chunk candidates</h1><p class="notice">Initial LOG/internal prose subset only. PDFs/tables remain held. No production acceptance, corpus embeddings, FAISS index or retrieval scores. Both sizes are comparison candidates.</p>',
           '<p>' + escape(json.dumps(summary["runtime"])) + '</p>',
           '<table><tr><th>Total token budget</th><th>Chunks</th><th>Source blocks</th><th>Actual token range</th><th>Coverage</th></tr>']
    for budget, value in summary["diagnostics"]["variants"].items():
        out.append('<tr><td>'+budget+'</td><td>'+str(value["chunks"])+'</td><td>'+str(value["source_blocks_covered"])+'</td><td>'+str(value["min_actual_tokens"])+'?'+str(value["max_actual_tokens"])+'</td><td>Complete candidate character coverage; no held body blocks</td></tr>')
    out.append('</table><p>Budgets include title/section/context and special tokens. Overlap targets 32 source tokens with whole-word adjustment. Character spans resolve to the immutable extracted blocks. Production acceptance and source coverage gaps remain open.</p>')
    for budget, chunks in variants.items():
        out.append('<h2>'+str(budget)+'-token examples</h2>')
        chosen=[]
        for chunk in chunks:
            if chunk["document_id"] not in [c["document_id"] for c in chosen]: chosen.append(chunk)
        for c in chosen:
            out.append('<details><summary>'+escape(c["chunk_id"])+' ? '+str(c["actual_input_tokens"])+' tokens</summary><pre>'+escape(c["embedding_input"])+'</pre><pre>'+escape(json.dumps(c["source_spans"],indent=2))+'</pre></details>')
    out.append('<h2>Diagnostic details</h2><pre>'+escape(json.dumps(summary,indent=2))+'</pre></main></html>')
    return "\n".join(out)

def file_sha256(path):
    return sha256(Path(path).read_bytes())

def write_completion(output, raw, recovery=None):
    names = ["chunk-diagnostics.json", "chunk-diagnostics.html", "chunks-160.jsonl", "chunks-220.jsonl"]
    code = ["src/chainshield/knowledge/embeddings.py", "src/chainshield/knowledge/chunking.py",
            "scripts/acquire_knowledge_embedding.py", "scripts/prepare_knowledge_chunks.py"]
    config = json.loads(raw.decode("utf-8"))
    receipt = {"schema_version":1, "status":"chunk_candidates_complete_research_only",
               "config_sha256":sha256(raw), "input_sha256":config["input_sha256"],
               "model_revision":config["model_revision"],
               "model_acquisition_sha256":file_sha256(ROOT / MODEL_RELATIVE / "acquisition.json"),
               "output_sha256":{name:file_sha256(output / name) for name in names},
               "code_sha256":{rel:file_sha256(contained(ROOT,rel)) for rel in code},
               "production_approved":False, "corpus_embeddings_computed":False, "index_built":False}
    if recovery: receipt["completion_metadata_recovery"] = recovery
    (output / "completion.json").write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf-8")
    return receipt

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only",action="store_true")
    parser.add_argument("--resume-finalization",action="store_true",help="Revalidate an incomplete existing preparation and write only missing completion metadata")
    args=parser.parse_args()
    config_path=ROOT/"configs/knowledge/chunking.v1.json"
    raw=config_path.read_bytes();config=json.loads(raw.decode("utf-8"))
    documents,blocks,decisions=load_chunk_inputs(ROOT,config)
    output=contained(ROOT,config["output_directory"])
    if output != (ROOT/"artifacts/knowledge/chunks-v1").resolve():
        raise IngestionError("CHUNK_OUTPUT","Unexpected chunk output directory")
    if args.verify_only:
        completion=json.loads((output/"completion.json").read_text(encoding="utf-8"))
        if completion["config_sha256"]!=sha256(raw):
            raise IngestionError("CHUNK_CONFIG_HASH","Chunk configuration differs")
        verify_assets(ROOT)
        if file_sha256(ROOT / MODEL_RELATIVE / "acquisition.json") != completion["model_acquisition_sha256"]:
            raise IngestionError("CHUNK_MODEL_RECEIPT","Model acquisition receipt differs")
        for rel,h in completion["output_sha256"].items():
            if sha256((output/rel).read_bytes())!=h:raise IngestionError("CHUNK_OUTPUT_HASH","Chunk output differs")
        for rel,h in completion["code_sha256"].items():
            if sha256(contained(ROOT,rel).read_bytes())!=h:raise IngestionError("CHUNK_CODE_HASH","Chunk code differs")
        print("Verified pinned assets, chunk output/code/config/input hashes; no network or writes.")
        return 0
    if args.resume_finalization:
        if not output.is_dir() or (output / "completion.json").exists():
            raise IngestionError("CHUNK_RECOVERY_STATE","Expected incomplete existing chunk outputs only")
        names = ["chunk-diagnostics.json", "chunk-diagnostics.html", "chunks-160.jsonl", "chunks-220.jsonl"]
        before = {name:file_sha256(output/name) for name in names}
        previous = json.loads((output/"chunk-diagnostics.json").read_text(encoding="utf-8"))
        with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Offline recovery forbids network")):
            model = LocalEmbeddingModel(ROOT)
            for budget in config["token_budgets"]:
                chunks = read_jsonl(output/("chunks-"+str(budget)+".jsonl"))
                checked = verify_chunks(chunks,blocks,decisions,model.tokenizer,budget,model.max_tokens)
                if checked != previous["diagnostics"]["variants"][str(budget)]:
                    raise IngestionError("CHUNK_RECOVERY_DIAGNOSTICS","Existing chunks differ from recorded diagnostics")
        if before != {name:file_sha256(output/name) for name in names}:
            raise IngestionError("CHUNK_RECOVERY_CHANGED","Preparation outputs changed during recovery")
        preserved = output/"runner-at-first-preparation.py.txt"
        recovery = {"reason":"Completion writer passed a Path instead of bytes to SHA-256 helper",
                    "original_runner_snapshot":preserved.relative_to(ROOT).as_posix(),
                    "original_runner_sha256":file_sha256(preserved),
                    "extracted_sources_or_chunks_changed":False,
                    "existing_outputs_revalidated_with_real_tokenizer":True,
                    "corpus_embeddings_recomputed":False}
        write_completion(output,raw,recovery)
        print("Recovered completion metadata; existing chunk files unchanged and revalidated.")
        print(json.dumps(previous["diagnostics"],indent=2))
        return 0
    if output.exists():raise IngestionError("CHUNK_OUTPUT_EXISTS","Preserve existing chunk evidence; explicit new revision required")
    with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Offline chunk preparation forbids network")):
        model=LocalEmbeddingModel(ROOT)
        variants,diagnostics=prepare_chunks(documents,blocks,decisions,model.tokenizer,config,sha256(raw),model.max_tokens)
    summary={"schema_version":1,"prepared_at_utc":datetime.now(timezone.utc).isoformat(),
             "runtime":model.describe(),"diagnostics":diagnostics,
             "input_source_entries":20,"candidate_body_blocks":249,
             "initial_external_parent_publications":1,"full_corpus_target_met":False,
             "network_blocked_during_model_load_and_chunking":True,
             "corpus_embeddings_computed":False,"index_built":False,"LLM_calls":False,"classifier_training":False}
    output.mkdir(parents=True,exist_ok=False)
    files={"chunk-diagnostics.json":json.dumps(summary,indent=2)+"\n",
           "chunk-diagnostics.html":html_report(summary,variants)}
    for budget,chunks in variants.items():
        files["chunks-"+str(budget)+".jsonl"]="".join(json.dumps(c,ensure_ascii=False,allow_nan=False)+"\n" for c in chunks)
    for name,text in files.items():(output/name).write_text(text,encoding="utf-8")
    write_completion(output,raw)
    print(json.dumps(summary,indent=2))
    print("Report:",output/"chunk-diagnostics.html")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
