"""Checks metric behavior and reserved-question isolation without running models."""
import copy,importlib.util,json
from pathlib import Path
from types import SimpleNamespace
import unittest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("knowledge_eval",ROOT/"scripts/evaluate_knowledge_retrieval.py")
ev=importlib.util.module_from_spec(spec);spec.loader.exec_module(ev)
def chunk(name,a,b,doc="D"):
    return {"chunk_id":name,"document_id":doc,"source_spans":[{"block_id":"B","source_char_start":a,"source_char_end":b}]}
class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.unit={"block_id":"B","document_id":"D","char_start":0,"char_end":100}
    def test_interval_union_does_not_double_count(self):
        self.assertEqual(ev.merged_length([(0,60),(40,90),(90,100)],0,100),100)
    def test_span_is_clipped(self):
        self.assertEqual(ev.merged_length([(-10,20),(80,120)],0,100),40)
    def test_empty_gap_not_covered(self):
        self.assertEqual(ev.fraction(self.unit,[chunk("a",0,40),chunk("b",60,100)]),.8)
    def test_full_unit_can_require_multiple_chunks(self):
        a,b=chunk("a",0,60),chunk("b",40,100)
        self.assertEqual(ev.metrics([self.unit],[a],[a,b],1)["evidence_unit_recall"],0)
        self.assertEqual(ev.metrics([self.unit],[a,b],[a,b],2)["evidence_unit_recall"],1)
    def test_wrong_passage_document_is_not_evidence_hit(self):
        wrong=chunk("wrong",110,150)
        value=ev.metrics([self.unit],[wrong],[wrong,chunk("right",0,100)],5)
        self.assertEqual(value["document_recall"],1);self.assertEqual(value["hit"],0)
    def test_tiny_overlap_not_relevant(self):
        self.assertFalse(ev.relevant(chunk("tiny",99,120),[self.unit]))
        self.assertTrue(ev.relevant(chunk("half",50,100),[self.unit]))
    def test_mrr_respects_rank_and_cutoff(self):
        wrong,right=chunk("wrong",120,150),chunk("right",0,100)
        self.assertEqual(ev.metrics([self.unit],[wrong,right],[wrong,right],1)["mrr"],0)
        self.assertEqual(ev.metrics([self.unit],[wrong,right],[wrong,right],3)["mrr"],.5)
    def test_negative_cases_have_no_positive_metric(self):
        self.assertIsNone(ev.metrics([],[],[],5))
    def test_current_annotations_validate(self):
        questions=ev.validate(ROOT,ev.read(ROOT/"knowledge/evaluation/protocol.v2.json"),ev.read(ROOT/"knowledge/evaluation/annotations.v2.json"))
        self.assertEqual(sum(q["partition"]=="reserved" for q in questions),10)
    def test_annotation_mutation_detected(self):
        annotations=ev.read(ROOT/"knowledge/evaluation/annotations.v2.json")
        annotations["annotations"][0]["evidence_units"][0]["char_end"]=999999
        with self.assertRaises(ValueError):ev.validate(ROOT,ev.read(ROOT/"knowledge/evaluation/protocol.v2.json"),annotations)
    def test_family_split_rejected(self):
        annotations=ev.read(ROOT/"knowledge/evaluation/annotations.v2.json")
        # Swap partitions of two questions to preserve counts, but split families.
        annotations["annotations"][0]["partition"]="reserved"
        annotations["annotations"][2]["partition"]="development"
        with self.assertRaises(ValueError):ev.validate(ROOT,ev.read(ROOT/"knowledge/evaluation/protocol.v2.json"),annotations)
    def test_reserved_text_never_submitted(self):
        protocol=ev.read(ROOT/"knowledge/evaluation/protocol.v2.json")
        annotations=ev.read(ROOT/"knowledge/evaluation/annotations.v2.json")
        seen=[]
        class Service:
            def retrieve(self,query,**kwargs):
                seen.append(query)
                return SimpleNamespace(to_dict=lambda:{"status":"review_required","error":None,"result":{"evidence":[],"retrieval_state":"no_match","generation_state":"generation_unavailable"}})
        result=ev.evaluate(ROOT,protocol,annotations,Service())
        reserved={q["question"] for q in annotations["annotations"] if q["partition"]=="reserved"}
        self.assertFalse(set(seen)&reserved)
        self.assertEqual(len(seen),120);self.assertEqual(len(set(seen)),30)
        self.assertEqual(result["reserved_questions_submitted"],0)
if __name__=="__main__":unittest.main()
