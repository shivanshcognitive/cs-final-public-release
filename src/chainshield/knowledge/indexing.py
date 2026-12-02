"""Versioned CPU research retrieval releases; vectors/TF-IDF only, no generation."""
from __future__ import annotations
from datetime import datetime, timezone
import importlib.metadata as metadata
import json
import io
from pathlib import Path
import time
import numpy as np
import faiss
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from .schemas import IngestionError, contained, sha256
from .embeddings import LocalEmbeddingModel, REVISION
from .chunking import read_jsonl

RELEASE_FILES = {"chunks.jsonl", "documents.jsonl", "blocks.jsonl", "vectors.npy",
                 "dense.faiss", "lexical.npz", "lexical.json"}
CONFIG_REL = "configs/knowledge/retrieval.v1.json"

def file_hash(path):
    return sha256(Path(path).read_bytes())

def signature(path):
    st = Path(path).stat()
    return (st.st_size, st.st_mtime_ns, st.st_ctime_ns)

def utc():
    return datetime.now(timezone.utc).isoformat()

def load_config(root):
    path = contained(root, CONFIG_REL)
    raw = path.read_bytes()
    config = json.loads(raw.decode("utf-8"))
    if config["mode"] != "provisional_research_retrieval" or config["variants"] != [160, 220]:
        raise IngestionError("RETRIEVAL_CONFIG", "Unexpected retrieval mode/variants")
    if config["model_revision"] != REVISION or config["output_directory"] != "artifacts/knowledge/retrieval-v1":
        raise IngestionError("RETRIEVAL_CONFIG", "Unexpected model/output binding")
    if config["production_approved"] is not False or config["generation_enabled"] is not False:
        raise IngestionError("RETRIEVAL_CONFIG", "This release cannot enable production or generation")
    canonical = json.dumps({k:v for k,v in config.items() if k != "release_sha256"},sort_keys=True,separators=(",",":")).encode("utf-8")
    return config, sha256(canonical)

def verify_inputs(root, config):
    for rel, expected in config["input_sha256"].items():
        if file_hash(contained(root, rel)) != expected:
            raise IngestionError("RETRIEVAL_INPUT", "Retrieval input hash differs: " + rel)

def validate_corpus(chunks, documents, blocks, review, budget):
    docs = {d["document_id"]: d for d in documents}
    by_block = {b["block_id"]: b for b in blocks}
    decisions = {d["block_id"]: d for d in review["block_decisions"]}
    expected = 156 if budget == 160 else 127
    if len(chunks) != expected or len({c["chunk_id"] for c in chunks}) != expected:
        raise IngestionError("RETRIEVAL_CORPUS", "Unexpected chunk count/identity")
    seen = set()
    for chunk in chunks:
        if chunk["token_budget"] != budget or chunk["production_approved"] is not False or chunk["truncated"] is not False:
            raise IngestionError("RETRIEVAL_CORPUS", "Unexpected chunk budget/approval/truncation")
        doc = docs[chunk["document_id"]]
        if doc["source_sha256"] != chunk["source_sha256"] or chunk["document_id"].startswith(("IFRC", "WB")):
            raise IngestionError("RETRIEVAL_CORPUS", "Held source/version entered research index")
        if sha256(chunk["embedding_input"].encode("utf-8")) != chunk["embedding_input_sha256"]:
            raise IngestionError("RETRIEVAL_CORPUS", "Chunk text hash differs")
        for span in chunk["source_spans"]:
            block = by_block[span["block_id"]]
            if not decisions[block["block_id"]]["candidate_for_research_chunking"]:
                raise IngestionError("RETRIEVAL_CORPUS", "Held block entered index")
            a,z = span["source_char_start"],span["source_char_end"]
            ca,cz = span["body_char_start"],span["body_char_end"]
            if block["text"][a:z] != chunk["body"][ca:cz]:
                raise IngestionError("RETRIEVAL_CORPUS", "Source span differs")
            seen.add(block["block_id"])
    if len(seen) != 249:
        raise IngestionError("RETRIEVAL_CORPUS", "Expected all 249 provisional candidate blocks")
    return {"chunks": len(chunks), "candidate_blocks": len(seen), "held_blocks_indexed": 0}

def lexical_fit(texts):
    params = {"ngram_range": (1,2), "lowercase": True, "norm": "l2",
              "use_idf": True, "smooth_idf": True, "sublinear_tf": True}
    vectorizer = TfidfVectorizer(**params)
    matrix = vectorizer.fit_transform(texts).tocsr()
    spec = {"schema_version":1, "parameters": {**params,"ngram_range":[1,2]},
            "vocabulary":{term:int(i) for term,i in vectorizer.vocabulary_.items()},
            "idf":vectorizer.idf_.tolist(), "serialization":"JSON vocabulary/IDF and scipy NPZ; no pickle"}
    return matrix,spec

def lexical_restore(spec):
    vocabulary=spec["vocabulary"];idf=np.asarray(spec["idf"],dtype=float)
    if not vocabulary or len(vocabulary)!=len(idf) or not np.isfinite(idf).all() or (idf<=0).any():
        raise IngestionError("LEXICAL_FORMAT","Invalid lexical vocabulary/IDF")
    values=list(vocabulary.values())
    if any(type(v) is not int for v in values) or set(values)!=set(range(len(values))):
        raise IngestionError("LEXICAL_FORMAT","Lexical vocabulary indices differ")
    params=dict(spec["parameters"]);params["ngram_range"]=tuple(params["ngram_range"])
    if params!={"ngram_range":(1,2),"lowercase":True,"norm":"l2","use_idf":True,"smooth_idf":True,"sublinear_tf":True}:
        raise IngestionError("LEXICAL_FORMAT","Unexpected lexical parameters")
    vectorizer=TfidfVectorizer(vocabulary=vocabulary,**params)
    vectorizer.idf_=idf
    return vectorizer

def process_resources():
    # A process peak is not a training-step peak or a machine-wide measurement.
    result={"process_cpu_seconds":time.process_time(),"scope":"Current builder process including imports/model loading"}
    try:
        import ctypes
        from ctypes import wintypes
        class PMC(ctypes.Structure):
            _fields_=[("cb",wintypes.DWORD),("PageFaultCount",wintypes.DWORD),
                      ("PeakWorkingSetSize",ctypes.c_size_t),("WorkingSetSize",ctypes.c_size_t),
                      ("QuotaPeakPagedPoolUsage",ctypes.c_size_t),("QuotaPagedPoolUsage",ctypes.c_size_t),
                      ("QuotaPeakNonPagedPoolUsage",ctypes.c_size_t),("QuotaNonPagedPoolUsage",ctypes.c_size_t),
                      ("PagefileUsage",ctypes.c_size_t),("PeakPagefileUsage",ctypes.c_size_t)]
        pmc=PMC();pmc.cb=ctypes.sizeof(pmc)
        ctypes.windll.kernel32.GetCurrentProcess.argtypes=[]
        ctypes.windll.kernel32.GetCurrentProcess.restype=wintypes.HANDLE
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(PMC),wintypes.DWORD]
        ctypes.windll.psapi.GetProcessMemoryInfo.restype=wintypes.BOOL
        handle=ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(handle,ctypes.byref(pmc),pmc.cb):
            result["peak_working_set_bytes"]=int(pmc.PeakWorkingSetSize)
    except Exception as error:
        result["peak_working_set_bytes"]=None
        result["resource_measurement_error"]=type(error).__name__
    return result

def build_indexes(root):
    root=Path(root).resolve();config,config_hash=load_config(root)
    verify_inputs(root,config)
    output=contained(root,config["output_directory"])
    if output.exists():raise IngestionError("RETRIEVAL_EXISTS","Preserve existing release; explicit new revision required")
    documents=read_jsonl(contained(root,config["documents_path"]))
    blocks=read_jsonl(contained(root,config["blocks_path"]))
    review=json.loads(contained(root,config["review_path"]).read_text(encoding="utf-8"))
    model=LocalEmbeddingModel(root)
    built={};start=time.perf_counter()
    for budget in config["variants"]:
        print("Preparing retrieval variant",budget,flush=True)
        chunks=read_jsonl(contained(root,config["chunks"][str(budget)]))
        corpus=validate_corpus(chunks,documents,blocks,review,budget)
        texts=[c["embedding_input"] for c in chunks]
        t=time.perf_counter();vectors=model.encode(texts);embedding_seconds=time.perf_counter()-t
        index=faiss.IndexFlatIP(384);index.add(vectors)
        matrix,lex=lexical_fit(texts)
        # Validate the safe lexical serialization against the fitted representation.
        restored=lexical_restore(lex)
        delta=restored.transform(texts)-matrix
        if delta.nnz and abs(delta.data).max()>1e-10:
            raise IngestionError("LEXICAL_ROUNDTRIP","Restored lexical matrix differs")
        built[budget]=(chunks,vectors,index,matrix,lex,corpus,embedding_seconds)
        print("  encoded",len(chunks),"chunks on CPU;",round(embedding_seconds,3),"seconds",flush=True)
    output.mkdir(parents=True,exist_ok=False)
    release={"schema_version":1,"release_id":"retrieval-v1","created_at_utc":utc(),
             "config_sha256":config_hash,"model":model.describe(),"variants":{},
             "research_only":True,"generation_enabled":False,"full_corpus_accepted":False,
             "initial_external_parent_publications":1,"corpus_vectors_computed":True,
             "classifier_training":False,"LLM_calls":False,"benchmark_scored":False}
    for budget,(chunks,vectors,index,matrix,lex,corpus,seconds) in built.items():
        folder=output/str(budget);folder.mkdir()
        selected_docs={c["document_id"] for c in chunks}
        selected_blocks={s["block_id"] for c in chunks for s in c["source_spans"]}
        for c in chunks:
            if c["preamble_source_span"]:selected_blocks.add(c["preamble_source_span"]["block_id"])
        saved_docs=[d for d in documents if d["document_id"] in selected_docs]
        saved_blocks=[b for b in blocks if b["block_id"] in selected_blocks]
        for name,rows in [("chunks.jsonl",chunks),("documents.jsonl",saved_docs),("blocks.jsonl",saved_blocks)]:
            (folder/name).write_text("".join(json.dumps(row,ensure_ascii=False,allow_nan=False)+"\n" for row in rows),encoding="utf-8")
        np.save(folder/"vectors.npy",vectors,allow_pickle=False)
        faiss.write_index(index,str(folder/"dense.faiss"))
        sparse.save_npz(folder/"lexical.npz",matrix)
        (folder/"lexical.json").write_text(json.dumps(lex,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
        manifest={"schema_version":1,"variant":budget,"corpus":corpus,"dimensions":384,"metric":"normalized_inner_product",
                  "faiss_index_type":"IndexFlatIP","embedding_seconds":seconds,
                  "libraries":{p:metadata.version(p) for p in ["numpy","scipy","scikit-learn","faiss-cpu"]},
                  "output_sha256":{name:file_hash(folder/name) for name in sorted(RELEASE_FILES)},
                  "research_only":True,"generation_enabled":False,"source_document_ids":sorted(selected_docs),
                  "all_acquired_source_ids":[d["document_id"] for d in documents]}
        (folder/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
        release["variants"][str(budget)]={"manifest_path":str(budget)+"/manifest.json",
                                        "manifest_sha256":file_hash(folder/"manifest.json"),"chunks":len(chunks)}
    release["build_wall_seconds"]=time.perf_counter()-start
    release["resource_evidence"]=process_resources()
    release["code_sha256"]={rel:file_hash(contained(root,rel)) for rel in [
        "src/chainshield/knowledge/indexing.py","src/chainshield/knowledge/embeddings.py","scripts/build_knowledge_indexes.py"]}
    (output/"release.json").write_text(json.dumps(release,indent=2)+"\n",encoding="utf-8")
    config["release_sha256"]=file_hash(output/"release.json")
    contained(root,CONFIG_REL).write_text(json.dumps(config,indent=2)+"\n",encoding="utf-8")
    return release

def load_release_variant(root,config,config_hash,budget,config_relative=CONFIG_REL):
    root=Path(root).resolve();output=contained(root,config["output_directory"])
    release_path=output/"release.json"
    raw=release_path.read_bytes()
    if not config.get("release_sha256") or sha256(raw)!=config["release_sha256"]:
        raise IngestionError("RETRIEVAL_INTEGRITY","Release differs from trusted configuration binding")
    release=json.loads(raw.decode("utf-8"))
    if release["config_sha256"]!=config_hash or not release["research_only"] or release["generation_enabled"]:
        raise IngestionError("RETRIEVAL_RELEASE","Release/config/state mismatch")
    if release["model"]["revision"]!=REVISION or release["model"]["dimension"]!=384:
        raise IngestionError("RETRIEVAL_RELEASE","Unexpected embedding model/dimension")
    variant=release["variants"][str(budget)]
    manifest_path=contained(output,variant["manifest_path"])
    manifest_raw=manifest_path.read_bytes()
    if sha256(manifest_raw)!=variant["manifest_sha256"]:
        raise IngestionError("RETRIEVAL_INTEGRITY","Variant manifest hash differs")
    manifest=json.loads(manifest_raw.decode("utf-8"));folder=manifest_path.parent
    if set(manifest["output_sha256"])!=RELEASE_FILES or manifest["variant"]!=budget:
        raise IngestionError("RETRIEVAL_MANIFEST","Variant file set/budget differs")
    paths=[contained(root,config_relative),release_path,manifest_path]
    payloads={}
    for name,expected in manifest["output_sha256"].items():
        path=contained(folder,name);payload=path.read_bytes()
        if sha256(payload)!=expected:raise IngestionError("RETRIEVAL_INTEGRITY","Saved index asset differs: "+name)
        payloads[name]=payload
        paths.append(path)
    for name,version in manifest["libraries"].items():
        if metadata.version(name)!=version:raise IngestionError("RETRIEVAL_ENVIRONMENT","Index library version differs")
    def payload_rows(name):
        return [json.loads(line) for line in io.StringIO(payloads[name].decode("utf-8")) if line.strip()]
    chunks=payload_rows("chunks.jsonl")
    documents=payload_rows("documents.jsonl")
    blocks=payload_rows("blocks.jsonl")
    vectors=np.load(io.BytesIO(payloads["vectors.npy"]),allow_pickle=False)
    n=len(chunks)
    if n!=manifest["corpus"]["chunks"] or vectors.shape!=(n,384) or vectors.dtype!=np.float32 or not np.isfinite(vectors).all():
        raise IngestionError("RETRIEVAL_VECTOR","Invalid saved vectors")
    if not np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-5):
        raise IngestionError("RETRIEVAL_VECTOR","Vectors are not normalized")
    index=faiss.deserialize_index(np.frombuffer(payloads["dense.faiss"],dtype=np.uint8))
    if not isinstance(index,faiss.IndexFlatIP) or index.d!=384 or index.ntotal!=n or index.metric_type!=faiss.METRIC_INNER_PRODUCT:
        raise IngestionError("RETRIEVAL_INDEX","Invalid FAISS type/dimension/row count")
    if not np.allclose(index.reconstruct_n(0,n),vectors,atol=1e-7):
        raise IngestionError("RETRIEVAL_INDEX","FAISS stored vectors differ")
    lex_spec=json.loads(payloads["lexical.json"].decode("utf-8"))
    vectorizer=lexical_restore(lex_spec);matrix=sparse.load_npz(io.BytesIO(payloads["lexical.npz"])).tocsr()
    if matrix.shape!=(n,len(lex_spec["vocabulary"])) or not np.isfinite(matrix.data).all():
        raise IngestionError("LEXICAL_FORMAT","Invalid sparse lexical matrix")
    vectors.flags.writeable=False
    return {"release":release,"release_sha256":sha256(raw),"manifest":manifest,
            "chunks":chunks,"documents":{d["document_id"]:d for d in documents},
            "blocks":{b["block_id"]:b for b in blocks},"vectors":vectors,"index":index,
            "lexical_matrix":matrix,"vectorizer":vectorizer,"paths":paths,
            "signatures":{str(p):signature(p) for p in paths}}
