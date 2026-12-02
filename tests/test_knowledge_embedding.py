"""Embedding integrity, real-tokenizer budgets and chunk source coverage."""
from pathlib import Path
from copy import deepcopy
import json
import socket
import sys
import unittest
from unittest import mock
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.knowledge.embeddings import (
    LocalEmbeddingModel, verify_assets, validate_download_url, check_asset, git_blob_sha1,
)
from chainshield.knowledge.schemas import IngestionError,make_block,sha256
from chainshield.knowledge.chunking import (
    build_groups, prepare_chunks, verify_chunks, load_chunk_inputs, token_length,
)

def fixture(parts,source_kind="project_record"):
    source={"document_id":"FIX","sha256":sha256(b"fixture source"),"source_kind":source_kind}
    blocks=[]
    decisions={}
    for i,(kind,text,accepted) in enumerate(parts,1):
        block=make_block(source,i,kind,text,{"format":"markdown","line_start":i,"line_end":i},["Scope"])
        blocks.append(block)
        decisions[block["block_id"]]={"candidate_for_research_chunking":accepted,
                                     "status":"provisional_research_candidate" if accepted else "hold"}
    docs=[{"document_id":"FIX","source_sha256":source["sha256"],"source_kind":source_kind,
           "title":"Fixture source","rights":{"status":"fixture"},"geographic_scope":"Fixture only",
           "parent_publication_id":None}]
    return docs,blocks,decisions

class AssetTests(unittest.TestCase):
    def test_git_and_sha_hash_validation_rejects_changed_bytes(self):
        raw=b"small config"
        spec={"path":"config.json","bytes":len(raw),"git_blob_sha1":git_blob_sha1(raw)}
        self.assertEqual(check_asset(raw,spec),sha256(raw))
        with self.assertRaises(IngestionError):check_asset(b"other config",spec)
        spec={"path":"model.safetensors","bytes":len(raw),"sha256":sha256(raw)}
        self.assertEqual(check_asset(raw,spec),sha256(raw))
        with self.assertRaises(IngestionError):check_asset(b"small conFiG",spec)
    def test_redirect_host_and_scheme_boundaries(self):
        for url in ["https://huggingface.co/a","https://us.aws.cdn.hf.co/a","https://cas-bridge.xethub.hf.co/a"]:
            self.assertEqual(validate_download_url(url),url)
        for url in ["http://huggingface.co/a","https://example.com/a","https://huggingface.co.evil.example/a",
                    "https://u:p@huggingface.co/a","https://huggingface.co:8443/a"]:
            with self.assertRaises(IngestionError):validate_download_url(url)
    def test_completion_hash_helper_accepts_file_paths(self):
        import importlib.util
        import hashlib
        path = ROOT / "configs/knowledge/chunking.v1.json"
        spec = importlib.util.spec_from_file_location("knowledge_chunk_runner", ROOT / "scripts/prepare_knowledge_chunks.py")
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        self.assertEqual(module.file_sha256(path),hashlib.sha256(path.read_bytes()).hexdigest())
    def test_exact_pinned_assets_verify_without_network(self):
        with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("No network")):
            _,plan,structure=verify_assets(ROOT)
        self.assertEqual(len(plan["files"]),11)
        self.assertEqual(structure["hidden_size"],384)
        self.assertEqual(sum(s["bytes"] for s in plan["files"]),91578415)

class RealTokenizerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("Local model only")):
            cls.model=LocalEmbeddingModel(ROOT)
        cls.tokenizer=cls.model.tokenizer
    def config(self):return {"token_budgets":[160,220],"overlap_tokens":32}
    def test_cpu_embeddings_are_normalized_and_duplicate_inputs_match(self):
        with mock.patch.object(socket.socket,"connect",side_effect=AssertionError("No embedding network")):
            result=self.model.encode(["Road access requires review.","Road access requires review."])
        self.assertEqual(result.shape,(2,384))
        self.assertEqual(result.dtype,np.dtype("float32"))
        self.assertTrue(np.allclose(result[0],result[1],atol=1e-6))
        self.assertTrue(np.allclose(np.linalg.norm(result,axis=1),1.,atol=1e-5))
        self.assertEqual(str(self.model.model.device),"cpu")
    def test_oversized_or_empty_inputs_are_rejected_before_encoder(self):
        with mock.patch.object(self.model.model,"encode",side_effect=AssertionError("Encoder must not run")):
            for texts in [["word "*1000],[],[""]]:
                with self.assertRaises(IngestionError):self.model.encode(texts)
    def test_long_text_has_complete_character_coverage_and_no_truncation(self):
        docs,blocks,decisions=fixture([("paragraph","Flooded roads require review. "*180,True)])
        variants,diag=prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"protocol",256)
        for budget,chunks in variants.items():
            self.assertGreater(len(chunks),1)
            self.assertTrue(all(c["actual_input_tokens"]<=budget for c in chunks))
            self.assertEqual(diag["variants"][str(budget)]["source_blocks_covered"],1)
            self.assertEqual(diag["variants"][str(budget)]["truncated_chunks"],0)
    def test_prefix_and_special_tokens_count_inside_budget(self):
        docs,blocks,decisions=fixture([("paragraph","Warehouse records need reconciliation. "*60,True)])
        variants,_=prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"protocol",256)
        for budget,chunks in variants.items():
            for c in chunks:
                self.assertEqual(c["actual_input_tokens"],token_length(self.tokenizer,c["embedding_input"]))
                self.assertGreater(c["prefix_tokens_including_special_tokens"],2)
                self.assertLessEqual(c["actual_input_tokens"],budget)
    def test_groups_do_not_cross_held_blocks(self):
        docs,blocks,decisions=fixture([("paragraph","Accepted before.",True),
                                       ("table","Held table content.",False),
                                       ("paragraph","Accepted after.",True)])
        groups=build_groups(docs,blocks,decisions)
        self.assertEqual(len(groups),2)
        variants,_=prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"protocol",256)
        for chunks in variants.values():
            self.assertTrue(all("Held table content." not in c["embedding_input"] for c in chunks))
    def test_list_preamble_is_traceable_and_repeated_as_context(self):
        parts=[("paragraph","Advantages to contracted transport:",True)]
        parts.extend(("list_item","Flexible capacity and locally available drivers for shipment "+str(i)+".",True) for i in range(40))
        docs,blocks,decisions=fixture(parts)
        variants,_=prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"protocol",256)
        for chunks in variants.values():
            self.assertGreater(len(chunks),1)
            self.assertTrue(all("Context: Advantages to contracted transport:" in c["prefix"] for c in chunks))
            self.assertTrue(all(c["preamble_source_span"]["block_id"]==blocks[0]["block_id"] for c in chunks))
    def test_design_status_is_visible_in_embedding_input(self):
        docs,blocks,decisions=fixture([("paragraph","The planned service will return citations.",True)],"project_design")
        variants,_=prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"protocol",256)
        self.assertTrue(all("Planned project design; not implemented capability" in c["prefix"] for c in variants[160]))
    def test_chunks_are_deterministic_for_fixed_protocol(self):
        docs,blocks,decisions=fixture([("paragraph","Route access remains unknown. "*40,True)])
        a,_=prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"same",256)
        b,_=prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"same",256)
        self.assertEqual(a,b)
    def test_unicode_and_whitespace_source_spans_resolve_exactly(self):
        docs,blocks,decisions=fixture([("paragraph","Caf? ? flood review.\u0085Keep original text.\u2028"+("Roads  and bridges.\n"*70),True)])
        _,diag=prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"protocol",256)
        self.assertTrue(diag["variants"]["160"]["character_coverage_complete"])
    def test_tampered_span_and_held_block_are_rejected(self):
        docs,blocks,decisions=fixture([("paragraph","Keep access clear. "*50,True)])
        variants,_=prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"protocol",256)
        changed=deepcopy(variants[160]);changed[0]["source_spans"][0]["source_char_end"]+=1
        with self.assertRaises(IngestionError):verify_chunks(changed,blocks,decisions,self.tokenizer,160,256)
        decisions[blocks[0]["block_id"]]["candidate_for_research_chunking"]=False
        with self.assertRaises(IngestionError):verify_chunks(variants[160],blocks,decisions,self.tokenizer,160,256)
    def test_actual_review_whitelist_is_exact_and_pdf_bodies_excluded(self):
        config=json.loads((ROOT/"configs/knowledge/chunking.v1.json").read_text(encoding="utf-8"))
        docs,blocks,decisions=load_chunk_inputs(ROOT,config)
        selected=[b for b in blocks if decisions[b["block_id"]]["candidate_for_research_chunking"]]
        self.assertEqual(len(selected),249)
        self.assertTrue(all(not b["document_id"].startswith(("IFRC","WB")) for b in selected))
        config["expected_candidate_blocks"]=250
        with self.assertRaises(IngestionError):load_chunk_inputs(ROOT,config)
    def test_overlong_prefix_fails_instead_of_truncating(self):
        docs,blocks,decisions=fixture([("paragraph","Content.",True)])
        docs[0]["title"]="verylongtitle "*200
        with self.assertRaises(IngestionError):prepare_chunks(docs,blocks,decisions,self.tokenizer,self.config(),"protocol",256)

if __name__=="__main__":
    unittest.main()
