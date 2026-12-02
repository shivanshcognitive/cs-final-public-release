"""In-memory regression tests for bounded, non-destructive text diagnostics."""
from __future__ import annotations
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.data.robustness import (
    template_signature,deterministic_sample_indexes,template_candidates,near_candidates,
    prediction_metrics,grouped_prediction_metrics,subset_prediction_metrics,
)


def partition(ids,texts,labels):
    return {"ids":ids,"texts":texts,"labels":labels}


class TemplateTests(unittest.TestCase):
    def test_numbers_urls_mentions_normalize_but_words_remain(self):
        one="RT Flood waters damaged bridge near town at 10 https://one.example @alice"
        two="Flood waters damaged bridge near town at 20 https://two.example @bob"
        self.assertEqual(template_signature(one),template_signature(two))
        self.assertTrue(template_signature(one))

    def test_place_names_are_preserved(self):
        self.assertNotEqual(template_signature("Flood waters damaged bridge near Delhi today"),
                            template_signature("Flood waters damaged bridge near Mumbai today"))

    def test_short_generic_messages_are_not_template_evidence(self):
        self.assertEqual(template_signature("pray 10 @alice"),"")

    def test_templates_do_not_call_exact_text_a_mechanical_variant(self):
        train=partition(["a"],["Flood waters damaged bridge near town today"],["flood"])
        dev=partition(["b"],["Flood waters damaged bridge near town today"],["flood"])
        candidates,summary=template_candidates(train,dev)
        self.assertEqual(candidates,[])
        self.assertEqual(summary["dev_candidate_rows"],0)

    def test_mechanical_variants_are_candidates_not_label_decisions(self):
        train=partition(["a"],["Flood waters damaged bridge near town at 10"],["flood"])
        dev=partition(["b"],["Flood waters damaged bridge near town at 20"],["earthquake"])
        candidates,summary=template_candidates(train,dev)
        self.assertEqual(summary["dev_candidate_rows"],1)
        self.assertFalse(candidates[0]["labels_agree"])
        self.assertNotIn("text",candidates[0])


class SamplingTests(unittest.TestCase):
    def test_sample_is_reproducible_and_independent_of_input_order(self):
        ids=["a","b","c","d","e"]
        forward={ids[i] for i in deterministic_sample_indexes(ids,3,42)}
        reverse=list(reversed(ids))
        backward={reverse[i] for i in deterministic_sample_indexes(reverse,3,42)}
        self.assertEqual(forward,backward)
        self.assertEqual(len(forward),3)

    def test_bad_cap_and_duplicate_ids_are_rejected(self):
        with self.assertRaises(ValueError):
            deterministic_sample_indexes(["a"],0)
        with self.assertRaises(ValueError):
            deterministic_sample_indexes(["a","a"],1)


class NearTests(unittest.TestCase):
    def test_nearest_search_reports_exact_match_and_respects_query_cap(self):
        train=partition(["a","b","c","d"],
            ["flood bridge closed after heavy rain near river"]*2+
            ["quiet city school open this sunny morning"]*2,
            ["flood","flood","other","other"])
        dev=partition(["v1","v2"],
            ["flood bridge closed after heavy rain near river",
             "quiet city school open this sunny morning"],["flood","other"])
        rows,summary=near_candidates(train,dev,maximum_queries=1,maximum_features=200,
                                     batch_size=1,seed=42)
        self.assertEqual(len(rows),1)
        self.assertTrue(rows[0]["candidate"])
        self.assertTrue(rows[0]["exact_normalized_text"])
        self.assertEqual(summary["query_count"],1)
        self.assertLessEqual(summary["vocabulary_features"],200)
        self.assertNotIn("text",rows[0])

    def test_empty_partitions_are_rejected(self):
        with self.assertRaises(ValueError):
            near_candidates(partition([],[],[]),partition(["b"],["text"],["yes"]))


class MetricsTests(unittest.TestCase):
    def rows(self):
        return [{"record_id":"a","actual_label":"yes","predicted_label":"yes"},
                {"record_id":"b","actual_label":"yes","predicted_label":"no"},
                {"record_id":"c","actual_label":"no","predicted_label":"no"}]

    def test_supported_and_global_macro_are_distinguished(self):
        metrics=prediction_metrics(self.rows()[:1],["no","yes"])
        self.assertEqual(metrics["accuracy"],1)
        self.assertEqual(metrics["macro_f1_supported_classes"],1)
        self.assertEqual(metrics["macro_f1_global_classes"],0.5)

    def test_empty_subset_has_no_fabricated_score(self):
        metrics=prediction_metrics([],["no","yes"])
        self.assertEqual(metrics["records"],0)
        self.assertIsNone(metrics["accuracy"])

    def test_grouping_preserves_record_counts(self):
        rows=self.rows()
        meta={"a":{"collection":"india"},"b":{"collection":"original"},
              "c":{"collection":"india"}}
        metrics=grouped_prediction_metrics(rows,meta,"collection",["no","yes"])
        self.assertEqual(metrics["india"]["records"],2)
        self.assertEqual(metrics["original"]["records"],1)

    def test_missing_source_metadata_fails_explicitly(self):
        with self.assertRaises(ValueError):
            grouped_prediction_metrics(self.rows(),{},"collection",["no","yes"])

    def test_subsets_never_promote_unqueried_rows_to_unflagged_sample(self):
        subsets=subset_prediction_metrics(self.rows(),[],
                    [{"dev_record_id":"a","candidate":False},
                     {"dev_record_id":"b","candidate":True}],["no","yes"])
        self.assertEqual(subsets["sampled_neither_detector_flagged"]["records"],1)
        self.assertEqual(subsets["sampled_near_candidates"]["records"],1)
        self.assertEqual(subsets["all_validation"]["records"],3)


if __name__=="__main__":
    unittest.main()
