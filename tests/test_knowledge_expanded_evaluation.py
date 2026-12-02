"""Expanded evaluation metrics, source provenance and reserved isolation."""
import copy,importlib.util,json,unittest
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("expanded_eval",ROOT/"scripts/evaluate_knowledge_retrieval_v2.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class ExpandedEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=m.read(ROOT/"knowledge/evaluation/protocol.v3.json")
        cls.a=m.read(ROOT/"knowledge/evaluation/annotations.v3.json")
    def test_pre_score_inventory_and_references_validate(self):
        dev,reserved=m.validate(ROOT,self.p,self.a)
        self.assertEqual(len(dev),33);self.assertEqual(len(reserved),10)
        self.assertEqual(sum(bool(q["evidence_units"]) for q in dev),20)
    def test_common_references_remain_unchanged(self):
        a=copy.deepcopy(self.a)
        next(q for q in a["questions"] if q["question_id"]=="KQ-001")["evidence_units"]=[]
        with self.assertRaises(ValueError):m.validate(ROOT,self.p,a)
    def test_original_question_mutation_rejected(self):
        a=copy.deepcopy(self.a);a["questions"][0]["question"]+=" changed"
        with self.assertRaises(ValueError):m.validate(ROOT,self.p,a)
    def test_reserved_family_probe_rejected(self):
        a=copy.deepcopy(self.a);a["questions"][-1]["family_id"]="earthquake_guidance"
        with self.assertRaises(ValueError):m.validate(ROOT,self.p,a)
    def test_invalid_new_source_span_rejected(self):
        a=copy.deepcopy(self.a);a["questions"][-1]["evidence_units"][0]["char_end"]=9999999
        with self.assertRaises(ValueError):m.validate(ROOT,self.p,a)
    def test_missing_source_unit_stays_in_raw_recall(self):
        unit={"block_id":"missing","document_id":"D","char_start":0,"char_end":10}
        metrics=m.base.metrics([unit],[],[],5)
        self.assertEqual(metrics["evidence_unit_recall"],0);self.assertEqual(metrics["hit"],0)
    def test_generic_jurisdiction_case_not_positive_gold(self):
        q=next(q for q in self.a["questions"] if q["question_id"]=="KQ-021")
        self.assertFalse(q["evidence_units"]);self.assertEqual(q["annotation_status"],"jurisdiction_unspecified")
    def test_new_flood_risk_unit_absent_from_160_present_in_220(self):
        q=next(q for q in self.a["questions"] if q["question_id"]=="DEV-SC03")
        counts=[]
        for variant in [160,220]:
            corpus=m.base.rows(ROOT/f"artifacts/knowledge/retrieval-v2/{variant}/chunks.jsonl")
            counts.append(sum(m.base.fraction(u,corpus)>=1-1e-10 for u in q["evidence_units"]))
        self.assertEqual(counts,[1,2])
    def test_reserved_queries_never_submitted(self):
        seen=[]
        class Service:
            def retrieve(self,query,**kwargs):
                seen.append(query)
                return SimpleNamespace(to_dict=lambda:{"status":"review_required","error":None,"result":{"evidence":[],"retrieval_state":"no_match","generation_state":"generation_unavailable"}})
        result=m.evaluate(ROOT,self.p,self.a,Service())
        reserved={q["question"] for q in self.a["questions"] if q["partition"]=="reserved"}
        self.assertFalse(set(seen)&reserved);self.assertEqual(len(seen),132);self.assertEqual(len(set(seen)),33)
        self.assertEqual(result["reserved_questions_submitted"],0)
if __name__=="__main__":unittest.main()
