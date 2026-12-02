"""Candidate diagnostics are counts/hash checks, not classifier training."""
from pathlib import Path
import importlib.util,unittest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("prep_audit",ROOT/"scripts/research_preprocessing_audit.py")
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)
class PreparationAuditTests(unittest.TestCase):
    def test_conservative_normalization_keeps_negation_hashtags_and_unicode(self):
        raw="NOT safe @aid https://t.co/Ab9 #Flood caf?"
        value=audit.normalize_candidate(raw)
        self.assertEqual(value,"NOT safe usertoken urltoken #Flood caf?")
        self.assertEqual(audit.normalize_candidate("help@example.com needs help"),"help@example.com needs help")
    def test_collision_check_requires_no_heldout_labels(self):
        entries=[{"split":"train","text":"bridge closed https://t.co/a"},
                 {"split":"test","text":"bridge closed https://t.co/b"},
                 {"split":"dev","text":"other information"}]
        before=audit.overlaps(entries,audit.minimal_clean)
        after=audit.overlaps(entries,audit.normalize_candidate)
        self.assertEqual(before["groups_crossing_partitions"],0)
        self.assertEqual(after["groups_crossing_partitions"],1)
        self.assertEqual(after["training_rows_sharing_text_with_development_or_test"],1)
        self.assertEqual(entries[0]["split"],"train")
    def test_frequency_profile_is_not_a_fitted_model(self):
        result=audit.vocabulary_summary(audit.Counter({"common":5,"rare":1}))
        self.assertEqual(result["types_meeting_min_frequency_2"],1)
        self.assertEqual(result["singleton_types"],1)
if __name__=="__main__":unittest.main()
