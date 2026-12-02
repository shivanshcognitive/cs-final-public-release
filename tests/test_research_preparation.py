"""In-memory preparation tests; no model fitting or external requests."""
from pathlib import Path
import sys,unittest,copy
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.research.preparation import comparison_cohort,apply_variant,key,frozen_test_digest,validate_partition_groups,yes
def canonical(identifier,text):
    return {"tweet_id":identifier,"text_normalized":text,"text_original":text,"text_key":key(text),
            "informative_shared_eligible":True,"informative_shared_exclusion_reasons":""}
def entry(identifier,text,split,label="yes"):
    return {"record_id":identifier,"task":"informative","view":"shared","group_id":key(text),
            "text_key":key(text),"split":split,"label":label,"eligible":True,"exclusion_reasons":""}
class RevisedPreparationTests(unittest.TestCase):
    def test_collision_excludes_earlier_partition_without_moving_test(self):
        rows=[canonical("a","bridge closed https://t.co/a"),canonical("b","bridge closed https://t.co/b"),canonical("c","rescue needed")]
        manifest=[entry("a",rows[0]["text_normalized"],"train"),entry("b",rows[1]["text_normalized"],"test"),entry("c",rows[2]["text_normalized"],"train")]
        before=copy.deepcopy(manifest);result=comparison_cohort(rows,manifest)
        self.assertFalse(yes(result[0]["eligible"]));self.assertTrue(yes(result[1]["eligible"]))
        self.assertEqual(result[1]["split"],"test")
        self.assertEqual(frozen_test_digest(before),frozen_test_digest(result))
        self.assertEqual(manifest,before);self.assertTrue(validate_partition_groups(result))
    def test_conflicting_training_labels_quarantined(self):
        rows=[canonical("a","same @one"),canonical("b","same @two")]
        result=comparison_cohort(rows,[entry("a",rows[0]["text_normalized"],"train","yes"),entry("b",rows[1]["text_normalized"],"train","no")])
        self.assertTrue(all(not yes(r["eligible"]) for r in result))
        self.assertTrue(all("training_label_conflict" in r["exclusion_reasons"] for r in result))
    def test_training_duplicate_representative_is_deterministic(self):
        rows=[canonical("b","same @two"),canonical("a","same @one")]
        result=comparison_cohort(rows,[entry("b",rows[0]["text_normalized"],"train"),entry("a",rows[1]["text_normalized"],"train")])
        self.assertEqual([r["record_id"] for r in result if yes(r["eligible"])],["a"])
    def test_final_test_duplicates_are_preserved(self):
        rows=[canonical("a","same @one"),canonical("b","same @two")]
        original=[entry("a",rows[0]["text_normalized"],"test","yes"),entry("b",rows[1]["text_normalized"],"test","no")]
        result=comparison_cohort(rows,original)
        self.assertEqual(frozen_test_digest(result),frozen_test_digest(original))
        self.assertTrue(all(yes(r["eligible"]) for r in result))
    def test_original_task_views_remain_independent(self):
        row=canonical("a","same text")
        first=entry("a","same text","train");first["view"]="original_task"
        second=entry("a","same text","dev");second["view"]="original_task";second["task"]="humanitarian"
        result=comparison_cohort([row],[first,second])
        self.assertTrue(all(yes(r["eligible"]) for r in result))
        self.assertTrue(validate_partition_groups(result))
    def test_shared_view_still_isolates_tasks_together(self):
        row=canonical("a","same text")
        first=entry("a","same text","train")
        second=entry("a","same text","dev");second["task"]="humanitarian"
        result=comparison_cohort([row],[first,second])
        self.assertFalse(yes(result[0]["eligible"]));self.assertTrue(yes(result[1]["eligible"]))
    def test_variants_share_cohort_only_representation_changes(self):
        row=canonical("a","NOT flooded @rescue https://t.co/a")
        base={"canonical":[row],"split_manifest":[entry("a",row["text_normalized"],"train")],"quality":{}}
        cohort=comparison_cohort(base["canonical"],base["split_manifest"])
        control=apply_variant(base,cohort,False);candidate=apply_variant(base,cohort,True)
        self.assertEqual(control["canonical"][0]["text_normalized"],row["text_normalized"])
        self.assertEqual(candidate["canonical"][0]["text_normalized"],"NOT flooded usertoken urltoken")
        for name in ["record_id","label","split","eligible","group_id"]:
            self.assertEqual(control["split_manifest"][0][name],candidate["split_manifest"][0][name])
        self.assertEqual(base["canonical"][0],row)
if __name__=="__main__":unittest.main()
