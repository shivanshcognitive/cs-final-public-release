"""Shared research Knowledge Service: evidence retrieval without answer generation."""
from __future__ import annotations
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path
from threading import RLock
from uuid import uuid4
from chainshield.contracts import Evidence
from chainshield.services.types import ServiceResponse,ServiceFault,failed
from .schemas import IngestionError
from .embeddings import LocalEmbeddingModel,MODEL_RELATIVE,verify_assets
from .indexing import CONFIG_REL,load_config,load_release_variant,signature
from .retrieval import validate_request,rank

class KnowledgeService:
    """One instance can be shared by dashboard calls and the LangChain adapter."""
    def __init__(self,root,*,release_config=CONFIG_REL):
        self.root=Path(root).resolve()
        self._lock=RLock();self._bundles={};self._encoder=None;self._encoder_signatures={};self._hybrid_cache=None
        if release_config not in {CONFIG_REL,"configs/knowledge/retrieval.v2.json"}:
            raise IngestionError("RETRIEVAL_CONFIG","Only explicitly supported release configs are allowed")
        self._config_relative=release_config
        if release_config==CONFIG_REL:
            self.config,self._config_hash=load_config(self.root)
        else:
            from .expanded_index import load_expanded_config
            self.config,self._config_hash=load_expanded_config(self.root)
        # Build-input provenance remains in the manifest; queries load the pinned release.
        self._config_signature=signature(self.root/self._config_relative)

    @classmethod
    def for_guidance(cls,root):
        return cls(root,release_config="configs/knowledge/retrieval.v2.json")

    def retrieve_guidance(self,query,*,source_scope="auto",filters=None,request_id=None):
        return self.retrieve(query,backend="hybrid",variant=220,top_k=5,
                             source_scope=source_scope,filters=filters,request_id=request_id)

    def _hybrid_configuration(self):
        from .hybrid_retrieval import CONFIG,load_config
        path=self.root/CONFIG
        with self._lock:
            if self._hybrid_cache is None:
                config,digest=load_config(self.root)
                self._hybrid_cache=(config,digest,signature(path))
            config,digest,expected=self._hybrid_cache
            if signature(path)!=expected:
                raise IngestionError("HYBRID_CONFIG_CHANGED","Hybrid configuration changed; construct a new reviewed service")
            return config,digest

    def _config_unchanged(self):
        if signature(self.root/self._config_relative)!=self._config_signature:
            raise IngestionError("RETRIEVAL_CONFIG_CHANGED","Configuration changed; construct an explicitly reviewed new service")

    def _bundle(self,variant,force=False):
        with self._lock:
            self._config_unchanged()
            if variant not in self._bundles or force:
                self._bundles[variant]=load_release_variant(self.root,self.config,self._config_hash,variant,config_relative=self._config_relative)
            bundle=self._bundles[variant]
            if any(signature(path)!=expected for path,expected in bundle["signatures"].items()):
                raise IngestionError("RETRIEVAL_INTEGRITY","A cached index file changed; no fallback or rebuild")
            return bundle

    def _model(self,force=False):
        with self._lock:
            if force:verify_assets(self.root)
            if self._encoder is None:
                self._encoder=LocalEmbeddingModel(self.root)
                directory=self.root/MODEL_RELATIVE
                paths=[directory/spec["path"] for spec in self._encoder.plan["files"]]
                paths += [directory/"acquisition.json",self.root/"configs/knowledge/embedding-acquisition.v1.json"]
                self._encoder_signatures={str(p):signature(p) for p in paths}
            if any(signature(p)!=value for p,value in self._encoder_signatures.items()):
                raise IngestionError("RETRIEVAL_MODEL_CHANGED","Cached embedding assets changed")
            return self._encoder

    def _evidence(self,bundle,row,score,variant):
        chunk=bundle["chunks"][row];document=bundle["documents"][chunk["document_id"]]
        locators=[]
        for span in chunk["source_spans"]:
            block=bundle["blocks"][span["block_id"]]
            locators.append({"block_id":block["block_id"],"source_locator":deepcopy(block["locator"]),
                             "char_start":span["source_char_start"],"char_end":span["source_char_end"]})
        value=Evidence(document_id=chunk["document_id"],chunk_id=chunk["chunk_id"],text=chunk["body"],
                       source=document.get("url") or document["source_path"],
                       document_version=document.get("source_version") or document["source_sha256"],
                       locator=json.dumps(locators,ensure_ascii=False),retrieval_score=score)
        evidence=asdict(value)
        evidence.update(citation_id=str(variant)+"|"+chunk["chunk_id"],context_prefix=chunk["prefix"],
                        source_kind=chunk["source_kind"],scope=chunk.get("scope"),
                        planned_design=chunk["source_kind"]=="project_design",
                        source_sha256=chunk["source_sha256"],locators=locators,
                        rights=deepcopy(chunk["rights"]),review_required=True,
                        context_dependencies=deepcopy(chunk.get("context_dependencies")),
                        context_dependencies_fully_indexed=chunk.get("context_dependencies_fully_indexed",False),
                        review_reasons=["PROVISIONAL_RESEARCH_SOURCE","SIMILARITY_IS_NOT_CLAIM_SUPPORT"],
                        index_release_sha256=bundle["release_sha256"],chunk_variant=variant)
        preamble=chunk.get("preamble_source_span")
        if preamble:
            evidence["preamble_locator"]={"block_id":preamble["block_id"],
                "source_locator":deepcopy(bundle["blocks"][preamble["block_id"]]["locator"]),
                "char_start":preamble["char_start"],"char_end":preamble["char_end"]}
        return evidence

    def retrieve(self,query,*,backend="dense",variant=160,top_k=5,filters=None,request_id=None,source_scope="auto",hybrid_strategy=None):
        service="knowledge_retrieval"
        rid=request_id if isinstance(request_id,str) else str(uuid4())
        try:
            if request_id is not None and (not isinstance(request_id,str) or not request_id.strip() or len(request_id)>200):
                raise IngestionError("INPUT_REQUEST_ID","request_id must be a nonempty string of at most 200 characters")
            # Validate scalar fields before indexing the variant dictionary.
            query,normalized=validate_request(query,backend,variant,top_k,filters,
                                              [f"LOG-{i:02d}" for i in range(1,10)]+["IFRC-01","IFRC-02","IFRC-03","WB-01"]+[f"CS-P{i:02d}" for i in range(1,8)])
            bundle=self._bundle(variant)
            strategy_metadata=None;components={};hybrid_hash=None
            with self._lock:
                if backend=="hybrid":
                    if self._config_relative!="configs/knowledge/retrieval.v2.json":
                        raise IngestionError("INPUT_HYBRID_RELEASE","Hybrid guidance requires explicit v2 release")
                    from .hybrid_retrieval import hybrid_rank
                    options,hybrid_hash=self._hybrid_configuration()
                    matched,state,strategy_metadata,components=hybrid_rank(bundle,query,top_k,normalized,self._model,
                        options,strategy=hybrid_strategy,source_scope=source_scope)
                else:
                    if source_scope!="auto" or hybrid_strategy is not None:
                        raise IngestionError("INPUT_SOURCE_SCOPE","Role/strategy controls require explicit hybrid backend")
                    matched,state=rank(bundle,query,backend,top_k,normalized,self._model if backend=="dense" else None)
            evidence=[self._evidence(bundle,row,score,variant) for row,score in matched]
            if backend=="hybrid":
                for e,(row,score) in zip(evidence,matched):
                    e["hybrid_components"]=deepcopy(components.get(row,{}))
            result={"evidence":evidence,"retrieval_state":state,"backend":backend,"variant":variant,
                    "variant_selection":"Development-selected hybrid guidance" if backend=="hybrid" and hybrid_strategy is None else "Explicit comparison candidate",
                    "retrieval_strategy":strategy_metadata,
                    "scores_are":"Metadata-aware weighted rank fusion; uncalibrated ranking score" if backend=="hybrid" else "Normalized inner-product similarity" if backend=="dense" else "TF-IDF cosine similarity",
                    "scores_are_confidence":False,"semantic_support_verified":False,
                    "generation_state":"generation_unavailable","generated_answer":None,
                    "review_reasons":["RESEARCH_CORPUS_NOT_FULLY_ACCEPTED","GENERATION_NOT_ENABLED"],
                    "coverage":{"indexed_document_ids":sorted(bundle["documents"]),
                                "known_unindexed_document_ids":sorted(set(bundle["manifest"]["all_acquired_source_ids"])-set(bundle["documents"])),
                                "external_parent_publications":bundle["release"].get("external_parent_publications",1),"current_route_or_incident_verification":False},
                    "provenance":{"release_sha256":bundle["release_sha256"],"model_revision":bundle["release"]["model"]["revision"],
                                  "config_hash":self._config_hash,"hybrid_config_hash":hybrid_hash},
                    "query_time_download_or_rebuild":False,"LLM_calls":False}
            return ServiceResponse(service,rid,"review_required",result=result)
        except IngestionError as error:
            return failed(service,rid,ServiceFault(error.code,str(error)))
        except FileNotFoundError:
            return failed(service,rid,ServiceFault("RETRIEVAL_MISSING","A required local retrieval artifact is missing"))
        except Exception:
            return failed(service,rid,ServiceFault("RETRIEVAL_FAILED","Local retrieval could not complete consistently"))

    def resolve(self,citation_id):
        if not isinstance(citation_id,str) or "|" not in citation_id:
            raise ServiceFault("INPUT_CITATION","Expected variant|chunk_id")
        variant,chunk_id=citation_id.split("|",1)
        if variant not in {"160","220"}:raise ServiceFault("INPUT_CITATION","Unknown chunk variant")
        bundle=self._bundle(int(variant))
        for i,chunk in enumerate(bundle["chunks"]):
            if chunk["chunk_id"]==chunk_id:return self._evidence(bundle,i,None,int(variant))
        raise ServiceFault("CITATION_UNKNOWN","Citation does not resolve in this release")

    @staticmethod
    def validate_citations(citation_ids,response):
        if not isinstance(citation_ids,list) or any(not isinstance(x,str) for x in citation_ids):
            raise ServiceFault("INPUT_CITATION","Citation IDs must be a list of strings")
        if response.service!="knowledge_retrieval" or response.result is None:
            raise ServiceFault("CITATION_CONTEXT","A successful retrieval response is required")
        available={e["citation_id"] for e in response.result["evidence"]}
        if set(citation_ids)-available:raise ServiceFault("CITATION_NOT_RETRIEVED","A citation was not retrieved for this request")
        return {"structural_citations_valid":True,"semantic_support_verified":False,"claim_completeness_verified":False}

    def health(self,verify_artifacts=True):
        try:
            for variant in (160,220):self._bundle(variant,force=verify_artifacts)
            if verify_artifacts:verify_assets(self.root)
            return {"status":"ready_research_only","variants":[160,220],"cached_variants":sorted(self._bundles),
                    "encoder_loaded":self._encoder is not None,"generation_enabled":False}
        except Exception as error:
            return {"status":"error","code":getattr(error,"code","RETRIEVAL_HEALTH_FAILED")}
