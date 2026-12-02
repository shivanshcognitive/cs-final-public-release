"""Expanded release isolation, admission and service regression checks."""
import json,shutil,socket,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.knowledge.service import KnowledgeService
from chainshield.knowledge.expanded_index import CONFIG,load_expanded_config,convert_added
from chainshield.knowledge.indexing import load_config,load_release_variant
from chainshield.knowledge.schemas import IngestionError
class ExpandedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service=KnowledgeService(ROOT,release_config=CONFIG)
        cls.config,cls.config_hash=load_expanded_config(ROOT)
        cls.bundles={v:load_release_variant(ROOT,cls.config,cls.config_hash,v,config_relative=CONFIG) for v in [160,220]}
    def test_expected_counts(self):
        self.assertEqual([len(self.bundles[v]["chunks"]) for v in [160,220]],[177,150])
    def test_baseline_vectors_bitwise_unchanged(self):
        config,h=load_config(ROOT)
        for v,n in [(160,156),(220,127)]:
            old=load_release_variant(ROOT,config,h,v)
            self.assertTrue(np.array_equal(old["vectors"],self.bundles[v]["vectors"][:n]))
            self.assertEqual(old["chunks"],self.bundles[v]["chunks"][:n])
    def test_only_explicitly_admitted_rows_added(self):
        plan=json.loads((ROOT/"configs/knowledge/structured-admission.v4.json").read_text(encoding="utf-8"))
        allowed={d["row_id"] for d in plan["decisions"] if d["decision"]=="research_admitted"}
        for v in [160,220]:
            added=[c for c in self.bundles[v]["chunks"] if c["document_id"]=="IFRC-02"]
            self.assertTrue({c["row_id"] for c in added}<=allowed)
            self.assertEqual(len(added),21 if v==160 else 23)
            self.assertTrue(all(not c["truncated"] and not c["production_approved"] for c in added))
    def test_default_stays_v1_and_held_sources_excluded(self):
        response=KnowledgeService(ROOT).retrieve("preparedness",backend="lexical",filters={"document_id":"IFRC-02"})
        self.assertIsNone(response.error);self.assertEqual(response.result["retrieval_state"],"no_matching_documents")
        response=self.service.retrieve("preparedness",backend="lexical",filters={"document_id":"IFRC-01"})
        self.assertEqual(response.result["retrieval_state"],"no_matching_documents")
    def test_dense_and_lexical_return_pdf_provenance_and_context(self):
        for backend in ["lexical","dense"]:
            with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("No network")):
                response=self.service.retrieve("household evacuation transport planning",variant=220,backend=backend,filters={"document_id":"IFRC-02"},top_k=3)
            self.assertIsNone(response.error,response.to_dict())
            self.assertTrue(response.result["evidence"])
            self.assertEqual(response.result["coverage"]["external_parent_publications"],2)
            for e in response.result["evidence"]:
                self.assertEqual(e["document_id"],"IFRC-02")
                self.assertTrue(e["context_dependencies"]);self.assertFalse(e["context_dependencies_fully_indexed"])
                locator=e["locators"][0]["source_locator"]
                self.assertEqual(locator["format"],"pdf_structured_row");self.assertTrue(locator["fragments"])
                self.assertTrue(locator["pdf_page"])
    def test_faiss_matches_saved_vectors(self):
        for b in self.bundles.values():
            self.assertTrue(np.array_equal(b["index"].reconstruct_n(0,len(b["chunks"])),b["vectors"]))
    def test_budget_and_source_text_match(self):
        for v,b in self.bundles.items():
            for c in b["chunks"]:
                if c["document_id"]!="IFRC-02":continue
                self.assertLessEqual(c["actual_input_tokens"],v)
                span=c["source_spans"][0]
                self.assertEqual(b["blocks"][span["block_id"]]["text"],c["body"])
                self.assertFalse(c["context_dependencies_fully_indexed"])
    def test_unknown_config_rejected(self):
        with self.assertRaises(IngestionError):KnowledgeService(ROOT,release_config="../untrusted.json")
    def test_health_research_only(self):
        health=self.service.health()
        self.assertEqual(health["status"],"ready_research_only");self.assertFalse(health["generation_enabled"])
class ExpandedFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="fixture-",dir=ROOT/"artifacts/knowledge/retrieval-v2")
        self.root=Path(self.tmp.name).resolve()
        self.assertTrue(self.root.is_relative_to((ROOT/"artifacts/knowledge/retrieval-v2").resolve()))
        p=self.root/CONFIG;p.parent.mkdir(parents=True);shutil.copyfile(ROOT/CONFIG,p)
        output=self.root/"artifacts/knowledge/retrieval-v2";output.mkdir(parents=True)
        shutil.copyfile(ROOT/"artifacts/knowledge/retrieval-v2/release.json",output/"release.json")
        for v in [160,220]:shutil.copytree(ROOT/f"artifacts/knowledge/retrieval-v2/{v}",output/str(v))
    def tearDown(self):self.tmp.cleanup()
    def test_runtime_lexical_needs_no_original_sources_or_benchmark(self):
        response=KnowledgeService(self.root,release_config=CONFIG).retrieve("evacuation",backend="lexical",filters={"document_id":"IFRC-02"})
        self.assertIsNone(response.error)
        self.assertTrue(response.result["evidence"])
    def test_corruption_rejected_before_native_parse(self):
        path=self.root/"artifacts/knowledge/retrieval-v2/160/dense.faiss"
        path.write_bytes(path.read_bytes()+b"bad")
        with mock.patch("faiss.deserialize_index") as parser:
            response=KnowledgeService(self.root,release_config=CONFIG).retrieve("evacuation",backend="lexical")
        self.assertEqual(response.error.code,"RETRIEVAL_INTEGRITY");parser.assert_not_called()
    def test_v2_config_change_invalidates_v2_cache(self):
        service=KnowledgeService(self.root,release_config=CONFIG)
        path=self.root/CONFIG;path.write_bytes(path.read_bytes()+b" ")
        response=service.retrieve("evacuation",backend="lexical")
        self.assertEqual(response.error.code,"RETRIEVAL_CONFIG_CHANGED")
if __name__=="__main__":unittest.main()
