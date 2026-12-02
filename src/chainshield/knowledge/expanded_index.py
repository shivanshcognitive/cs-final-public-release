"""Explicit expanded research release; old vectors reused, only admitted rows encoded."""
from __future__ import annotations
import json,io,time
from pathlib import Path
import importlib.metadata as metadata
import numpy as np
import faiss
from scipy import sparse
from .schemas import IngestionError,contained,sha256
from .embeddings import LocalEmbeddingModel,REVISION
from .chunking import read_jsonl
from .indexing import (file_hash,load_config,load_release_variant,lexical_fit,lexical_restore,RELEASE_FILES,process_resources,utc)
CONFIG="configs/knowledge/retrieval.v2.json"
def load_expanded_config(root):
    config=json.loads(contained(root,CONFIG).read_text(encoding="utf-8"))
    if config.get("mode")!="expanded_provisional_research_retrieval" or config.get("variants")!=[160,220] or config.get("model_revision")!=REVISION or config.get("output_directory")!="artifacts/knowledge/retrieval-v2":raise IngestionError("RETRIEVAL_CONFIG","Unexpected expanded release binding")
    if config.get("production_approved") is not False or config.get("generation_enabled") is not False:raise IngestionError("RETRIEVAL_CONFIG","Expanded release is research only")
    if config.get("expected_counts")!={"160":{"base":156,"added":21,"total":177},"220":{"base":127,"added":23,"total":150}} or config.get("admitted_document_ids")!=["IFRC-02"]:raise IngestionError("RETRIEVAL_CONFIG","Expanded corpus scope differs")
    canonical=json.dumps({k:v for k,v in config.items() if k!="release_sha256"},sort_keys=True,separators=(",",":")).encode()
    return config,sha256(canonical)
def verify_inputs(root,config):
    for path,value in {**config["input_sha256"],**config["protected_sha256"]}.items():
        if file_hash(contained(root,path))!=value:raise IngestionError("RETRIEVAL_INPUT","Expanded input differs: "+path)
def convert_added(raw,admitted,decisions,document,budget):
    row=admitted[raw["row_id"]]
    if decisions.get(raw["row_id"])!="research_admitted" or row["flags"] or raw["document_id"]!="IFRC-02":raise IngestionError("RETRIEVAL_ADMISSION","Nonadmitted or ambiguous row")
    body="Key message:\n"+row["key_message"]+"\nContext-specific details:\n"+row["context_details"]
    if raw["body"]!=body or raw["embedding_input"]!=raw["prefix"]+body or sha256(raw["embedding_input"].encode())!=raw["embedding_input_sha256"]:raise IngestionError("RETRIEVAL_ADMISSION","Whole-row text differs")
    if raw["actual_input_tokens"]>budget or raw["token_budget"]!=budget or raw["truncated"] or raw["row_split"] or raw["production_approved"] is not False:raise IngestionError("RETRIEVAL_ADMISSION","Token/admission policy differs")
    if raw["source_sha256"]!=document["source_sha256"] or row["source_sha256"]!=document["source_sha256"]:raise IngestionError("RETRIEVAL_ADMISSION","PDF version mismatch")
    bid=raw["row_id"]+":whole-row"
    locator={"format":"pdf_structured_row","source_path":row["source_path"],"pdf_page":row["pdf_page"],"page_label":row["page_label"],
             "row_id":row["row_id"],"row_ordinal":row["row_ordinal"],"source_fields":raw["source_fields"],
             "fragments":row["source_fragment_records"],"preview_sha256":row["preview_sha256"],
             "coordinate_note":"Pinned PDF text/current matrices retained; document-specific extraction heuristics"}
    block={"schema_version":2,"block_id":bid,"document_id":"IFRC-02","source_sha256":document["source_sha256"],
           "source_kind":"public_operational_guidance","kind":"structured_row","text":body,
           "content_sha256":sha256(body.encode()),"locator":locator,"production_ingestion_approved":False}
    chunk={**raw,"rights":document["rights"],"parent_publication_id":document["parent_publication_id"],
           "source_spans":[{"block_id":bid,"source_char_start":0,"source_char_end":len(body),"body_char_start":0,"body_char_end":len(body)}],
           "preamble_source_span":None,"research_candidate_only":True,"production_approved":False}
    return chunk,block
def save_rows(path,rows):path.write_text("".join(json.dumps(row,ensure_ascii=False,allow_nan=False)+"\n" for row in rows),encoding="utf-8")
def build_expanded(root):
    root=Path(root).resolve();config,config_hash=load_expanded_config(root);verify_inputs(root,config)
    output=contained(root,config["output_directory"])
    if output.exists():raise IngestionError("RETRIEVAL_EXISTS","Preserve existing expanded release")
    base_config,base_hash=load_config(root)
    admission=json.loads(contained(root,"configs/knowledge/structured-admission.v4.json").read_text(encoding="utf-8"))
    decisions={d["row_id"]:d["decision"] for d in admission["decisions"]}
    admitted_rows=read_jsonl(contained(root,"artifacts/knowledge/admission-v4/admitted-rows.jsonl"))
    admitted={r["row_id"]:r for r in admitted_rows}
    if len(admitted)!=23 or set(admitted)!={rid for rid,d in decisions.items() if d=="research_admitted"}:raise IngestionError("RETRIEVAL_ADMISSION","Expected exactly23 admitted rows")
    documents=read_jsonl(contained(root,"artifacts/knowledge/ingestion-v1/documents.jsonl"))
    document=next(d for d in documents if d["document_id"]=="IFRC-02")
    model=LocalEmbeddingModel(root);built={};started=time.perf_counter()
    for budget in config["variants"]:
        base=load_release_variant(root,base_config,base_hash,budget)
        raw=read_jsonl(contained(root,f"artifacts/knowledge/admission-v4/chunks-{budget}.jsonl"))
        converted=[convert_added(c,admitted,decisions,document,budget) for c in raw]
        added=[x[0] for x in converted];blocks={**base["blocks"],**{b["block_id"]:b for _,b in converted}}
        counts=config["expected_counts"][str(budget)]
        if len(base["chunks"])!=counts["base"] or len(added)!=counts["added"]:raise IngestionError("RETRIEVAL_CORPUS","Expanded chunk count mismatch")
        if any(model.token_count(c["embedding_input"])!=c["actual_input_tokens"] for c in added):raise IngestionError("RETRIEVAL_CORPUS","Runtime tokenizer count differs")
        t=time.perf_counter();new_vectors=model.encode([c["embedding_input"] for c in added]);seconds=time.perf_counter()-t
        chunks=base["chunks"]+added;vectors=np.concatenate([base["vectors"],new_vectors],axis=0)
        if len({c["chunk_id"] for c in chunks})!=counts["total"]:raise IngestionError("RETRIEVAL_CORPUS","Duplicate expanded chunks")
        index=faiss.IndexFlatIP(384);index.add(vectors)
        matrix,lex=lexical_fit([c["embedding_input"] for c in chunks])
        delta=lexical_restore(lex).transform([c["embedding_input"] for c in chunks])-matrix
        if delta.nnz and abs(delta.data).max()>1e-10:raise IngestionError("LEXICAL_ROUNDTRIP","Expanded lexical serialization differs")
        built[budget]=(chunks,vectors,index,matrix,lex,blocks,{**base["documents"],"IFRC-02":document},seconds,base)
        print(f"CPU encoded {len(added)} new chunks; reused {len(base['chunks'])} vectors; total {len(chunks)}; {seconds:.3f}s",flush=True)
    output.mkdir(parents=True)
    release={"schema_version":1,"release_id":"retrieval-v2","created_at_utc":utc(),"config_sha256":config_hash,
             "model":model.describe(),"variants":{},"research_only":True,"generation_enabled":False,
             "full_corpus_accepted":False,"external_parent_publications":2,"corpus_vectors_computed":True,
             "classifier_training":False,"LLM_calls":False,"benchmark_scored":False,
             "baseline_release_sha256":base_config["release_sha256"],"reused_base_vectors":True,
             "source_coverage_differs_by_budget":True,"new_document_ids":["IFRC-02"],
             "limitations":["Selected2018 international household-preparedness excerpts; not complete procedures or jurisdiction endorsement.",
                            "Context dependencies referenced, not fully indexed or validated.",
                            "160 includes21 added rows;220 includes23. No controlled size-effect claim or winner selection."]}
    for budget,(chunks,vectors,index,matrix,lex,blocks,docs,seconds,base) in built.items():
        folder=output/str(budget);folder.mkdir()
        save_rows(folder/"chunks.jsonl",chunks);save_rows(folder/"blocks.jsonl",list(blocks.values()));save_rows(folder/"documents.jsonl",list(docs.values()))
        np.save(folder/"vectors.npy",vectors,allow_pickle=False);faiss.write_index(index,str(folder/"dense.faiss"))
        sparse.save_npz(folder/"lexical.npz",matrix)
        (folder/"lexical.json").write_text(json.dumps(lex,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
        counts=config["expected_counts"][str(budget)]
        manifest={"schema_version":1,"variant":budget,"corpus":{"chunks":len(chunks),"baseline_chunks":counts["base"],"added_chunks":counts["added"],"held_rows_indexed":0},
                  "dimensions":384,"metric":"normalized_inner_product","faiss_index_type":"IndexFlatIP",
                  "embedding_seconds_new_chunks":seconds,"base_vectors_bitwise_equal":bool(np.array_equal(vectors[:counts["base"]],base["vectors"])),
                  "libraries":{p:metadata.version(p) for p in ["numpy","scipy","scikit-learn","faiss-cpu"]},
                  "output_sha256":{name:file_hash(folder/name) for name in sorted(RELEASE_FILES)},
                  "research_only":True,"generation_enabled":False,"source_document_ids":sorted(docs),
                  "all_acquired_source_ids":[d["document_id"] for d in documents]}
        (folder/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
        release["variants"][str(budget)]={"manifest_path":str(budget)+"/manifest.json","manifest_sha256":file_hash(folder/"manifest.json"),"chunks":len(chunks)}
    release["build_wall_seconds_after_model_load"]=time.perf_counter()-started
    release["resource_evidence"]=process_resources()
    release["code_sha256"]={p:file_hash(contained(root,p)) for p in ["src/chainshield/knowledge/expanded_index.py","src/chainshield/knowledge/indexing.py","src/chainshield/knowledge/service.py","scripts/build_knowledge_indexes_v2.py"]}
    (output/"release.json").write_text(json.dumps(release,indent=2)+"\n",encoding="utf-8")
    config["release_sha256"]=file_hash(output/"release.json")
    contained(root,CONFIG).write_text(json.dumps(config,indent=2)+"\n",encoding="utf-8")
    return release
