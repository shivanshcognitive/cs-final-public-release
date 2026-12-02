"""Hybrid rank fusion, source-role controls, diversity and shared-service checks."""
import copy,json,sys,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import numpy as np,faiss
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"src"))
from chainshield.knowledge.hybrid_retrieval import fuse,infer_scope,role_filters,context_group,context_candidates,policy_context_preference,hybrid_rank,load_config
from chainshield.knowledge.indexing import lexical_fit,lexical_restore
from chainshield.knowledge.service import KnowledgeService
from chainshield.knowledge.langchain_adapter import KnowledgeRetriever
from chainshield.knowledge.schemas import IngestionError
class FusionTests(unittest.TestCase):
    def test_two_ranks_contribute_without_mixing_raw_scales(self):
        chunks=[{"chunk_id":"a","document_id":"A"},{"chunk_id":"b","document_id":"B"}]
        result,components,_=fuse([(0,.99),(1,.8)],[(1,.001)],chunks)
        self.assertEqual(result[0][0],1);self.assertAlmostEqual(result[0][1],1/62+1/61)
        self.assertIn("dense",components[1]);self.assertIn("lexical",components[1])
    def test_declared_dense_weight_changes_rank_without_raw_score_scaling(self):
        chunks=[{"chunk_id":"a","document_id":"A"},{"chunk_id":"b","document_id":"B"}]
        result,_,_=fuse([(0,0.01),(1,0.009)],[(1,1000)],chunks,dense_weight=100)
        self.assertEqual(result[0][0],0)
    def test_declared_metadata_context_priority_is_applied_before_fused_scores(self):
        chunks=[{"chunk_id":"a","document_id":"A"},{"chunk_id":"b","document_id":"B"}]
        result,_,_=fuse([(0,1),(1,.1)],[],chunks,preferred_rows={1})
        self.assertEqual(result[0][0],1)
    def test_ties_are_deterministic(self):
        chunks=[{"chunk_id":"z","document_id":"A"},{"chunk_id":"a","document_id":"B"}]
        result,_,_=fuse([(0,1)],[(1,1)],chunks);self.assertEqual([i for i,_ in result],[1,0])
    def test_diversity_prevents_single_document_monopoly(self):
        chunks=[{"chunk_id":str(i),"document_id":"A" if i<4 else "B"} for i in range(5)]
        result,_,excluded=fuse([(i,1) for i in range(5)],[],chunks,max_per_context=2,top_k=5)
        self.assertEqual([i for i,_ in result],[0,1,4]);self.assertEqual(excluded,[2,3])
    def test_pdf_contexts_preserve_complementary_pages(self):
        chunks=[{"chunk_id":str(i),"document_id":"P","pdf_page":1 if i<2 else 2} for i in range(4)]
        result,_,_=fuse([(i,1) for i in range(4)],[],chunks,max_per_context=2,top_k=4)
        self.assertEqual(len(result),4)
    def test_roles_intersect_and_never_broaden_user_filters(self):
        filters={"document_id":{"P"},"source_kind":{"public_operational_guidance"}}
        out=role_filters(filters,"project_policy")
        self.assertEqual(out["source_kind"],set());self.assertEqual(filters["source_kind"],{"public_operational_guidance"})
    def test_general_scope_heuristics_and_ambiguity(self):
        self.assertEqual(infer_scope("classifier confidence and calibration")[0],"project_policy")
        self.assertEqual(infer_scope("warehouse layout and cargo access")[0],"operational_guidance")
        self.assertEqual(infer_scope("tell me more")[0],"mixed")
        self.assertEqual(infer_scope("disaster type eligibility")[0],"project_policy")
        self.assertEqual(infer_scope("road transport reference rather than project price")[0],"mixed")
    def test_empty_scope_does_not_execute_encoder(self):
        config,_=load_config(ROOT);encoder=mock.Mock()
        result,state,meta,_=hybrid_rank({"chunks":[{"document_id":"P","source_kind":"public_operational_guidance"}]},"model confidence",5,{},encoder,config,strategy="scoped_diverse",source_scope="project_policy")
        self.assertEqual(result,[]);self.assertEqual(state,"no_matching_documents");encoder.assert_not_called()
    def test_hazard_metadata_excludes_only_known_incompatible_sections(self):
        chunks=[{"chunk_id":"e","document_id":"P","pdf_page":1,"context_dependencies":{"hazard_sections":{"earthquake":[1],"flood":[2]}}},
                {"chunk_id":"f","document_id":"P","pdf_page":2,"context_dependencies":{"hazard_sections":{"earthquake":[1],"flood":[2]}}},
                {"chunk_id":"g","document_id":"L"}]
        filters,preferred,meta=context_candidates(chunks,"earthquake preparedness",{},True)
        self.assertEqual(filters["chunk_id"],{"e","g"});self.assertEqual(preferred,{0})
        self.assertFalse(meta["hazard_inference_is_verified"])
    def test_multi_hazard_or_unscoped_query_not_forced_to_one_hazard(self):
        chunks=[{"chunk_id":"a","document_id":"P"}]
        filters,preferred,meta=context_candidates(chunks,"flood and earthquake",{},True)
        self.assertEqual(filters,{});self.assertEqual(preferred,set())
        filters,preferred,meta=context_candidates(chunks,"flood preparedness",{},False)
        self.assertEqual(filters,{})
    def test_linkage_context_prefers_boundary_sections_not_performance_numbers(self):
        chunks=[{"document_id":"A","source_kind":"project_record","section_path":["Final evaluation"]},
                {"document_id":"B","source_kind":"project_design","section_path":["No invented numbers or linkage"]}]
        preferred,meta=policy_context_preference(chunks,"matching locations and shipment exposure","project_policy")
        self.assertEqual(preferred,{1});self.assertFalse(meta["policy_selection_is_semantic_proof"])
    def test_ordinary_input_question_does_not_force_boundary_sections(self):
        chunks=[{"document_id":"A","source_kind":"project_design","section_path":["No invented numbers or linkage"]}]
        preferred,meta=policy_context_preference(chunks,"which model fields are required","project_policy")
        self.assertEqual(preferred,set())
    def test_invalid_scope_or_strategy_rejected(self):
        config,_=load_config(ROOT)
        for scope,strategy in [("bad","fusion"),({}, "fusion"),("mixed",{}),("mixed","unknown")]:
            with self.assertRaises(IngestionError):hybrid_rank({"chunks":[]},"q",5,{},None,config,strategy=strategy,source_scope=scope)
class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.service=KnowledgeService.for_guidance(ROOT)
    def test_project_scope_returns_only_project_sources_and_fusion_metadata(self):
        result=self.service.retrieve("classifier confidence calibration",backend="hybrid",variant=220,hybrid_strategy="scoped_diverse",source_scope="project_policy")
        self.assertIsNone(result.error,result.to_dict())
        self.assertTrue(result.result["evidence"])
        self.assertTrue(all(e["source_kind"] in {"project_record","project_design"} for e in result.result["evidence"]))
        self.assertIn("fusion",result.result["scores_are"])
        self.assertTrue(result.result["retrieval_strategy"]["both_branches_explicit"])
    def test_operational_scope_returns_only_public_sources(self):
        r=self.service.retrieve("warehouse layout cargo",backend="hybrid",variant=220,hybrid_strategy="scoped_diverse",source_scope="operational_guidance")
        self.assertIsNone(r.error);self.assertTrue(all(e["source_kind"]=="public_operational_guidance" for e in r.result["evidence"]))
    def test_conflicting_filters_return_empty_without_broadening(self):
        r=self.service.retrieve("warehouse",backend="hybrid",variant=220,hybrid_strategy="scoped_diverse",source_scope="project_policy",filters={"document_id":"IFRC-02"})
        self.assertIsNone(r.error);self.assertEqual(r.result["retrieval_state"],"no_matching_documents")
    def test_legacy_v1_does_not_silently_switch_release(self):
        r=KnowledgeService(ROOT).retrieve("stock",backend="hybrid",hybrid_strategy="fusion")
        self.assertEqual(r.error.code,"INPUT_HYBRID_RELEASE")
    def test_dense_scope_controls_not_silently_ignored(self):
        r=self.service.retrieve("stock",backend="dense",source_scope="operational_guidance")
        self.assertEqual(r.error.code,"INPUT_SOURCE_SCOPE")
    def test_langchain_and_direct_share_identical_repaired_evidence(self):
        query="warehouse layout cargo"
        kwargs={"backend":"hybrid","variant":220,"top_k":5,"source_scope":"operational_guidance","hybrid_strategy":"scoped_diverse"}
        direct=self.service.retrieve(query,**kwargs)
        docs=KnowledgeRetriever(service=self.service,**kwargs).invoke(query,config={"callbacks":[]})
        self.assertEqual([d.metadata["citation_id"] for d in docs],[e["citation_id"] for e in direct.result["evidence"]])
    def test_activated_guidance_and_langchain_factory_use_selected_strategy(self):
        config,_=load_config(ROOT)
        self.assertIsNotNone(config["selected_strategy"])
        query="classifier confidence calibration"
        direct=KnowledgeService.for_guidance(ROOT).retrieve_guidance(query)
        self.assertIsNone(direct.error,direct.to_dict())
        self.assertEqual(direct.result["backend"],"hybrid")
        self.assertEqual(direct.result["variant"],220)
        self.assertEqual(direct.result["retrieval_strategy"]["strategy"],config["selected_strategy"])
        adapter=KnowledgeRetriever.for_guidance(ROOT)
        docs=adapter.invoke(query,config={"callbacks":[]})
        self.assertEqual([d.metadata["citation_id"] for d in docs],[e["citation_id"] for e in direct.result["evidence"]])
    def test_result_metadata_does_not_mutate_hybrid_config(self):
        r=self.service.retrieve("warehouse",backend="hybrid",variant=220,hybrid_strategy="scoped_diverse")
        r.result["retrieval_strategy"]["rrf_constant"]=0
        r2=self.service.retrieve("warehouse",backend="hybrid",variant=220,hybrid_strategy="scoped_diverse")
        self.assertEqual(r2.result["retrieval_strategy"]["rrf_constant"],60)
if __name__=="__main__":unittest.main()
