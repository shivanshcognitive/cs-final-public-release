"""Offline ranking/service/integrity checks; no benchmark scoring or fitting."""
from pathlib import Path
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import asyncio
import json
import shutil
import socket
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace
import numpy as np
import faiss

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.knowledge.indexing import lexical_fit,lexical_restore,load_release_variant,load_config,build_indexes
from chainshield.knowledge.retrieval import rank,validate_request
from chainshield.knowledge.service import KnowledgeService
from chainshield.knowledge.langchain_adapter import KnowledgeRetriever
from chainshield.knowledge.schemas import IngestionError
from chainshield.services.types import ServiceFault

class RankingTests(unittest.TestCase):
    def bundle(self):
        texts=["road bridge closure","inventory warehouse stock","road inventory"]
        matrix,spec=lexical_fit(texts)
        vectors=np.array([[1.,0.],[0.,1.],[1/np.sqrt(2),1/np.sqrt(2)]],dtype="float32")
        index=faiss.IndexFlatIP(2);index.add(vectors)
        chunks=[{"chunk_id":str(i),"document_id":d,"source_kind":"project_record"} for i,d in enumerate(["A","B","C"])]
        return {"chunks":chunks,"index":index,"vectors":vectors,"lexical_matrix":matrix,"vectorizer":lexical_restore(spec)}
    def test_faiss_scores_match_numpy_and_filter_is_not_applied_after_top_k(self):
        bundle=self.bundle()
        encoder=SimpleNamespace(max_tokens=256,token_count=lambda query:4,
                                encode=lambda texts:np.array([[1.,0.]],dtype="float32"))
        result,state=rank(bundle,"road","dense",3,{},encoder)
        expected=bundle["vectors"]@np.array([1.,0.],dtype="float32")
        self.assertEqual([row for row,_ in result],[0,2,1])
        for row,score in result:self.assertAlmostEqual(score,float(expected[row]),places=6)
        result,_=rank(bundle,"road","dense",1,{"document_id":{"B"}},encoder)
        self.assertEqual(result[0][0],1)
    def test_lexical_oov_returns_no_match_without_dense_fallback(self):
        result,state=rank(self.bundle(),"zzzzxqv","lexical",3,{},encoder=mock.Mock(side_effect=AssertionError()))
        self.assertEqual(result,[]);self.assertEqual(state,"no_lexical_match")
    def test_empty_filtered_subset_does_not_load_encoder(self):
        provider=mock.Mock(side_effect=AssertionError("No encoder needed"))
        result,state=rank(self.bundle(),"road","dense",3,{"document_id":{"held"}},provider)
        self.assertEqual(result,[]);self.assertEqual(state,"no_matching_documents");provider.assert_not_called()
    def test_lexical_serialization_roundtrip_and_invalid_vocabulary(self):
        matrix,spec=lexical_fit(["road access","warehouse stock"])
        delta=lexical_restore(spec).transform(["road access","warehouse stock"])-matrix
        self.assertTrue(not delta.nnz or abs(delta.data).max()<1e-10)
        bad=deepcopy(spec);bad["idf"][0]=float("nan")
        with self.assertRaises(IngestionError):lexical_restore(bad)
    def test_request_validation_rejects_boolean_sizes_and_unsupported_filters(self):
        for query,backend,variant,k,filters in [
            ("","dense",160,5,None),("ok","bad",160,5,None),("ok","dense",True,5,None),
            ("ok","dense",160,True,None),("ok","dense",160,11,None),("ok","dense",160,5,{"geography":"Nepal"}),
            ("ok","dense",160,5,{"document_id":[]}),("ok","dense",160,5,{"source_kind":"unknown"})]:
            with self.subTest(query=query,backend=backend,variant=variant,k=k,filters=filters):
                with self.assertRaises(IngestionError):validate_request(query,backend,variant,k,filters,["A"])

class LiveServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.service=KnowledgeService(ROOT)
    def retrieve(self,query="shipment model inputs",**kwargs):
        with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Offline service")):
            response=self.service.retrieve(query,**kwargs)
        self.assertIsNone(response.error,response.to_dict())
        return response
    def test_both_variants_and_backends_return_traceable_review_only_evidence(self):
        for variant in (160,220):
            for backend in ("dense","lexical"):
                response=self.retrieve(variant=variant,backend=backend,filters={"source_kind":"project_record"},top_k=3)
                self.assertEqual(response.status,"review_required")
                self.assertEqual(response.result["generation_state"],"generation_unavailable")
                self.assertFalse(response.result["scores_are_confidence"])
                self.assertTrue(response.result["evidence"])
                for e in response.result["evidence"]:
                    self.assertEqual(e["source_kind"],"project_record")
                    self.assertTrue(e["source_sha256"])
                    self.assertTrue(e["locators"])
                    self.assertTrue(e["review_required"])
                    self.assertIn(str(variant)+"|",e["citation_id"])
    def test_resolved_citations_and_request_scope_validation(self):
        response=self.retrieve(backend="lexical",top_k=1)
        citation=response.result["evidence"][0]["citation_id"]
        resolved=self.service.resolve(citation)
        self.assertEqual(resolved["text"],response.result["evidence"][0]["text"])
        checked=self.service.validate_citations([citation],response)
        self.assertTrue(checked["structural_citations_valid"]);self.assertFalse(checked["semantic_support_verified"])
        other=next(c["chunk_id"] for c in self.service._bundle(160)["chunks"] if "160|"+c["chunk_id"]!=citation)
        with self.assertRaises(ServiceFault):self.service.validate_citations(["160|"+other],response)
        with self.assertRaises(ServiceFault):self.service.resolve("160|nonexistent")
    def test_held_pdf_filter_has_no_results_and_does_not_load_encoder(self):
        with mock.patch.object(self.service,"_model",side_effect=AssertionError("No model expected")):
            response=self.retrieve("Flood preparedness",backend="dense",filters={"document_id":"IFRC-02"})
        self.assertEqual(response.result["evidence"],[])
        self.assertEqual(response.result["retrieval_state"],"no_matching_documents")
    def test_invalid_inputs_return_structured_errors(self):
        for kwargs in [{"variant":True},{"backend":"auto"},{"filters":{"geography":"Nepal"}},{"request_id":""}]:
            response=self.service.retrieve("guidance",**kwargs)
            self.assertEqual(response.status,"invalid_input");self.assertIsNotNone(response.error)
    def test_dense_long_query_is_rejected_without_truncation(self):
        response=self.service.retrieve("word "*350,backend="dense")
        self.assertEqual(response.status,"invalid_input")
        self.assertEqual(response.error.code,"INPUT_QUERY_TOKENS")
    def test_cache_reuses_variant_and_encoder_without_refitting(self):
        query="warehouse inventory stock"
        first=self.retrieve(query,backend="dense",variant=160)
        encoder=self.service._encoder
        with mock.patch("chainshield.knowledge.service.load_release_variant",side_effect=AssertionError("Cached variant expected")):
            self.retrieve(query,backend="dense",variant=160)
        self.assertIs(self.service._encoder,encoder)
        self.assertFalse(first.result["query_time_download_or_rebuild"])
    def test_returned_metadata_cannot_mutate_cached_sources(self):
        response=self.retrieve(backend="lexical",top_k=1)
        response.result["evidence"][0]["rights"]["status"]="changed"
        again=self.retrieve(backend="lexical",top_k=1)
        self.assertNotEqual(again.result["evidence"][0]["rights"]["status"],"changed")
    def test_langchain_sync_uses_same_service_and_citations(self):
        query="warehouse inventory stock";filters={"document_id":["LOG-06","LOG-07"]}
        direct=self.retrieve(query,backend="lexical",filters=filters,top_k=3)
        adapter=KnowledgeRetriever(service=self.service,backend="lexical",filters=filters,top_k=3)
        with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("No adapter network")):
            docs=adapter.invoke(query,config={"callbacks":[]})
        self.assertEqual([d.metadata["citation_id"] for d in docs],[e["citation_id"] for e in direct.result["evidence"]])
        self.assertTrue(all("Scope:" in d.page_content for d in docs))
    def test_langchain_async_and_errors_are_explicit(self):
        adapter=KnowledgeRetriever(service=self.service,backend="lexical",top_k=2)
        async def check():
            with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("No async network")):
                return await adapter.ainvoke("warehouse stock",config={"callbacks":[]})
        docs=asyncio.run(check());self.assertTrue(docs)
        bad=KnowledgeRetriever(service=self.service,backend="unsupported")
        with self.assertRaises(ServiceFault):bad.invoke("stock",config={"callbacks":[]})
    def test_concurrent_lexical_calls_share_verified_cache(self):
        with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("No network")):
            with ThreadPoolExecutor(max_workers=3) as pool:
                results=list(pool.map(lambda _:self.service.retrieve("stock records",backend="lexical"),range(6)))
        self.assertTrue(all(r.error is None and r.status=="review_required" for r in results))
    def test_health_verifies_artifacts_without_generation(self):
        state=self.service.health()
        self.assertEqual(state["status"],"ready_research_only")
        self.assertFalse(state["generation_enabled"])

class CorruptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="knowledge-retrieval-",dir=ROOT/".tmp")
        self.root=Path(self.tmp.name).resolve()
        self.assertTrue(self.root.is_relative_to((ROOT/".tmp").resolve()))
        config=json.loads((ROOT/"configs/knowledge/retrieval.v1.json").read_text(encoding="utf-8"))
        for rel in config["input_sha256"]:
            target=self.root/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/rel,target)
        target=self.root/"configs/knowledge/retrieval.v1.json";target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/"configs/knowledge/retrieval.v1.json",target)
        shutil.copytree(ROOT/"artifacts/knowledge/retrieval-v1",self.root/"artifacts/knowledge/retrieval-v1")
    def tearDown(self):self.tmp.cleanup()
    def test_runtime_does_not_require_draft_benchmark_questions(self):
        path=self.root/"knowledge/evaluation/questions.draft.json"
        path.relative_to(self.root);path.unlink()
        response=KnowledgeService(self.root).retrieve("stock",backend="lexical")
        self.assertIsNone(response.error)
    def test_lexical_runtime_uses_release_without_original_preparation_inputs(self):
        config=json.loads((self.root/"configs/knowledge/retrieval.v1.json").read_text())
        for rel in config["input_sha256"]:
            path=self.root/rel;path.relative_to(self.root);path.unlink()
        response=KnowledgeService(self.root).retrieve("stock",backend="lexical")
        self.assertIsNone(response.error)
    def test_corrupt_index_is_rejected_before_native_deserialization_without_fallback(self):
        path=self.root/"artifacts/knowledge/retrieval-v1/160/dense.faiss"
        path.write_bytes(path.read_bytes()+b"changed")
        service=KnowledgeService(self.root)
        with mock.patch("faiss.deserialize_index") as parser:
            response=service.retrieve("stock",backend="lexical")
        self.assertEqual(response.error.code,"RETRIEVAL_INTEGRITY");parser.assert_not_called()
    def test_release_manifest_tampering_is_rejected(self):
        path=self.root/"artifacts/knowledge/retrieval-v1/release.json"
        data=json.loads(path.read_text());data["research_only"]=False;path.write_text(json.dumps(data))
        response=KnowledgeService(self.root).retrieve("stock",backend="lexical")
        self.assertEqual(response.error.code,"RETRIEVAL_INTEGRITY")
    def test_missing_index_never_triggers_rebuild(self):
        path=self.root/"artifacts/knowledge/retrieval-v1/160/dense.faiss"
        path.relative_to(self.root);path.unlink()
        with mock.patch("chainshield.knowledge.indexing.build_indexes",side_effect=AssertionError("No rebuild")):
            response=KnowledgeService(self.root).retrieve("stock",backend="lexical")
        self.assertEqual(response.error.code,"RETRIEVAL_MISSING");self.assertFalse(path.exists())
    def test_cached_asset_change_is_detected(self):
        service=KnowledgeService(self.root)
        self.assertIsNone(service.retrieve("stock",backend="lexical").error)
        path=self.root/"artifacts/knowledge/retrieval-v1/160/lexical.json"
        path.write_bytes(path.read_bytes()+b" ")
        response=service.retrieve("stock",backend="lexical")
        self.assertEqual(response.error.code,"RETRIEVAL_INTEGRITY")
    def test_configuration_change_invalidates_existing_service(self):
        service=KnowledgeService(self.root)
        path=self.root/"configs/knowledge/retrieval.v1.json"
        path.write_bytes(path.read_bytes()+b" ")
        response=service.retrieve("stock",backend="lexical")
        self.assertEqual(response.error.code,"RETRIEVAL_CONFIG_CHANGED")

class CoverageTests(unittest.TestCase):
    def test_all_draft_cases_retained_unscored_and_gold_not_in_index(self):
        coverage=json.loads((ROOT/"knowledge/evaluation/coverage.v1.json").read_text(encoding="utf-8"))
        self.assertEqual(len(coverage["questions"]),40)
        self.assertEqual(coverage["partitions"],{"development":28,"heldout":12})
        self.assertEqual(coverage["counts"]["not_covered_by_initial_subset"],8)
        self.assertFalse(coverage["retrieval_benchmark_scored"])
        self.assertTrue(all(not q["evaluation_enabled"] and not q["gold_chunk_ids"] for q in coverage["questions"]))
        for variant in (160,220):
            with (ROOT/f"artifacts/knowledge/retrieval-v1/{variant}/chunks.jsonl").open(encoding="utf-8") as f:
                chunks=[json.loads(x) for x in f]
            self.assertTrue(all(not c["document_id"].startswith(("IFRC","WB")) for c in chunks))
            self.assertTrue(all(c["document_id"].startswith(("LOG-","CS-P")) for c in chunks))
            self.assertTrue(all("gold_chunk_ids" not in c and "evaluation_enabled" not in c for c in chunks))

if __name__=="__main__":unittest.main()
