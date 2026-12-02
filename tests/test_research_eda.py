"""In-memory EDA checks. No model fitting, external requests or fixture files."""
from pathlib import Path
import sys,unittest,math
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.research.eda import dataco_profile,text_profile,quantile,describe,minimal_clean,correlation
class ResearchEdaTests(unittest.TestCase):
    def test_quantiles_and_outlier_flags_are_descriptive(self):
        self.assertEqual(quantile([1,2,3,4],.5),2.5)
        values=[1,1,1,1,100];result=describe(values)
        self.assertEqual(result["count"],5);self.assertEqual(result["outside_tukey_fences"],1)
        self.assertEqual(values,[1,1,1,1,100])
    def test_dataco_profile_never_uses_development_or_test_labels(self):
        def row(split,value,label):
            return {"split":split,"eligible":"1","x":str(value),"mode":"one","label":str(label),"order_date":"2020-01-01"}
        records=[row("train",1,0),row("train",3,1),row("dev",900,1),row("test",10000,1)]
        result=dataco_profile(records,{"numeric_features":["x"],"categorical_features":["mode"]})
        self.assertEqual(result["records"],2);self.assertEqual(result["numeric_summary"]["x"]["mean"],2)
        self.assertEqual(sum(r["count"] for r in result["class_balance"]),2)
    def test_text_profile_rejects_nontraining_rows(self):
        row={"split":"test","text":"must stay sealed","label":"x","source":"a","record_id":"x","group_id":"g"}
        with self.assertRaises(ValueError):text_profile([row],"example")
    def test_true_token_lengths_are_not_whitespace_lengths(self):
        row={"split":"train","text":"flood assistance","label":"yes","source":"a","record_id":"x","group_id":"g"}
        def tokenizer(texts,**kwargs):
            self.assertFalse(kwargs["truncation"]);return {"input_ids":[[1]*130 for _ in texts]}
        result=text_profile([row],"example",tokenizer)
        self.assertEqual(result["lengths"]["whitespace_words"]["median"],2)
        self.assertEqual(result["lengths"]["distilbert_tokens_including_special"]["median"],130)
        limit=next(r for r in result["distilbert_coverage"] if r["limit"]==128)
        self.assertEqual(limit["fraction"],1)
        self.assertNotIn("private_redacted_examples",result)
    def test_negation_preserved_and_unknown_coverage_explicit(self):
        row={"split":"train","text":"NOT available","label":"no","source":"a","record_id":"x","group_id":"g"}
        result=text_profile([row],"example",vocabulary={"<pad>":0,"<unk>":1,"not":2})
        self.assertIn("not",[w for w,_ in result["top_words_display_filtered"]])
        self.assertEqual(result["inherited_bilstm_vocabulary"]["unknown_fraction"],.5)
        self.assertEqual(minimal_clean("  NOT &amp;   no\nhelp "),"NOT & no help")
    def test_correlations_ignore_missing_and_do_not_claim_causality(self):
        result=correlation([1,2,None,3],[2,4,9,6])
        self.assertEqual(result["records"],3);self.assertAlmostEqual(result["pearson_r"],1)
if __name__=="__main__":unittest.main()
