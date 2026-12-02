import copy,importlib.util,unittest
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("reserved_eval",ROOT/"scripts/evaluate_reserved_retrieval.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class ReservedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=m.read(ROOT/"knowledge/evaluation/reserved-protocol.v1.json")
        cls.a=m.read(ROOT/"knowledge/evaluation/reserved-annotations.v1.json")
        cls.f=m.read(ROOT/cls.p["freeze_path"])
    def test_exact_ten_cases_and_five_positive_references(self):
        qs=m.validate(ROOT,self.p,self.a,self.f)
        self.assertEqual(len(qs),10);self.assertEqual(sum(bool(q["evidence_units"]) for q in qs),5)
    def test_other_profile_rejected(self):
        f=copy.deepcopy(self.f);f["top_k"]=10
        with self.assertRaises(ValueError):m.validate(ROOT,self.p,self.a,f)
    def test_reserved_question_mutation_rejected(self):
        a=copy.deepcopy(self.a);a["questions"][0]["question"]+=" changed"
        with self.assertRaises(ValueError):m.validate(ROOT,self.p,a,self.f)
    def test_duplicate_question_rejected(self):
        a=copy.deepcopy(self.a);a["questions"][-1]=copy.deepcopy(a["questions"][0])
        with self.assertRaises(ValueError):m.validate(ROOT,self.p,a,self.f)
    def test_invalid_source_span_rejected(self):
        a=copy.deepcopy(self.a);a["questions"][0]["evidence_units"][0]["char_end"]=999999
        with self.assertRaises(ValueError):m.validate(ROOT,self.p,a,self.f)
    def test_single_frozen_profile_only_reserved_texts_submitted(self):
        seen=[]
        class Service:
            def retrieve(self,query,**kw):
                seen.append((query,kw))
                return SimpleNamespace(to_dict=lambda:{"error":None,"status":"review_required","result":{"evidence":[],"retrieval_state":"no_match","generation_state":"generation_unavailable"}})
        d=m.evaluate(ROOT,self.p,self.a,self.f,Service())
        self.assertEqual(len(seen),10)
        self.assertEqual({q for q,_ in seen},{q["question"] for q in self.a["questions"]})
        self.assertTrue(all(kw=={"backend":"dense","variant":220,"top_k":5,"filters":None} for _,kw in seen))
        self.assertEqual(d["positive_denominator"],5);self.assertFalse(d["profile_changed_after_scoring"])
    def test_behavior_gaps_not_positive_scores(self):
        self.assertEqual(sum(not q["evidence_units"] for q in self.a["questions"]),5)
        ambiguous=next(q for q in self.a["questions"] if q["question_id"]=="KQ-023")
        self.assertEqual(ambiguous["evaluation_scope"],"jurisdiction_unspecified")
if __name__=="__main__":unittest.main()
