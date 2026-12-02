"""Admission/exclusion, provenance and whole-row budget checks."""
import copy,importlib.util,json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("admissions",ROOT/"scripts/prepare_knowledge_admissions.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class AdmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config=m.read(ROOT/"configs/knowledge/structured-admission.v4.json")
        cls.rows=m.records(ROOT/cls.config["input_rows"])
        cls.admitted=m.validate(ROOT,cls.config,cls.rows)
    def test_all_96_have_unique_decisions(self):
        self.assertEqual(len(self.config["decisions"]),96)
        self.assertEqual(len({d["row_id"] for d in self.config["decisions"]}),96)
    def test_exact_23_admitted_without_flags(self):
        self.assertEqual(len(self.admitted),23);self.assertTrue(all(not row["flags"] for row in self.admitted))
    def test_73_excluded_never_enter_admitted(self):
        held={d["row_id"] for d in self.config["decisions"] if d["decision"]=="retain_hold"}
        self.assertEqual(len(held),73);self.assertFalse(held&{row["row_id"] for row in self.admitted})
    def test_reviewed_fragment_texts_match(self):
        pages=m.validate_fragments(ROOT,self.config,self.admitted)
        self.assertTrue(all(row["pdf_page"] in pages for row in self.admitted))
    def test_admitted_row_mutation_rejected(self):
        rows=copy.deepcopy(self.rows);rows[0]["context_details"]+=" changed"
        with self.assertRaises(ValueError):m.validate(ROOT,self.config,rows)
    def test_flagged_row_admission_rejected(self):
        config=copy.deepcopy(self.config)
        decision=next(d for d in config["decisions"] if d["source_flags"])
        decision["decision"]="research_admitted"
        with self.assertRaises(ValueError):m.validate(ROOT,config,self.rows)
    def test_missing_decision_rejected(self):
        config=copy.deepcopy(self.config);config["decisions"].pop()
        with self.assertRaises(ValueError):m.validate(ROOT,config,self.rows)
    def test_production_admission_rejected(self):
        config=copy.deepcopy(self.config);config["decisions"][0]["production_approved"]=True
        with self.assertRaises(ValueError):m.validate(ROOT,config,self.rows)
    def test_budget_rejection_is_explicit_not_truncation(self):
        chunk,rejection=m.make_chunk(self.admitted[0],self.config,160,lambda text:161)
        self.assertIsNone(chunk);self.assertEqual(rejection["reason"],"COMPLETE_ROW_EXCEEDS_BUDGET")
        self.assertFalse(rejection["truncated"]);self.assertFalse(rejection["row_split"])
    def test_exact_budget_is_allowed(self):
        chunk,rejection=m.make_chunk(self.admitted[0],self.config,160,lambda text:160)
        self.assertIsNone(rejection);self.assertEqual(chunk["actual_input_tokens"],160)
    def test_complete_key_details_and_context_preserved(self):
        row=self.admitted[0];chunk,_=m.make_chunk(row,self.config,220,lambda text:100)
        self.assertIn(row["key_message"],chunk["body"]);self.assertIn(row["context_details"],chunk["body"])
        self.assertEqual(row["context_dependencies"],chunk["context_dependencies"])
        self.assertFalse(chunk["context_dependencies_fully_indexed"]);self.assertFalse(chunk["production_approved"])
    def test_actual_local_tokenizer_counts_with_specials(self):
        from tokenizers import Tokenizer
        config=self.config
        tokenizer=Tokenizer.from_file(str(ROOT/"knowledge/models/all-MiniLM-L6-v2/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/tokenizer.json"))
        tokenizer.no_truncation();tokenizer.no_padding()
        count=lambda text:len(tokenizer.encode(text,add_special_tokens=True).ids)
        self.assertEqual(count("test")-len(tokenizer.encode("test",add_special_tokens=False).ids),2)
        for budget in [160,220]:
            for row in self.admitted:
                chunk,rejection=m.make_chunk(row,config,budget,count)
                if chunk:
                    self.assertLessEqual(count(chunk["embedding_input"]),budget)
                    self.assertEqual(chunk["actual_input_tokens"],count(chunk["embedding_input"]))
                else:self.assertGreater(rejection["actual_input_tokens"],budget)
    def test_path_escape_rejected(self):
        with self.assertRaises(ValueError):m.contained(ROOT,"../outside")
if __name__=="__main__":unittest.main()
