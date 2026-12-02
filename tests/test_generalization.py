"""In-memory checks for domain isolation and exactly-once held-out coverage."""
from __future__ import annotations
import copy
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.data.india_nepal import text_key
from chainshield.nlp.generalization import (
    validate_pool,construct_fold,manifest_bytes,manifest_digest,holdout_metrics,aggregate_predictions,
)


def row(identifier,domain,label,text=None,group=None,partition="train"):
    text=text or "independent report "+identifier
    return {"record_id":identifier,"domain":domain,"label":label,"text":text,
            "text_key":text_key(text),"group_id":group or identifier,
            "original_partition":partition}


def pool():
    return [row("o1","original","yes"),row("o2","original","no",partition="dev"),
            row("i1","india","yes"),row("i2","india","no",partition="dev")]


class PoolTests(unittest.TestCase):
    def test_final_test_cannot_enter_pool(self):
        values=pool()
        values[0]["original_partition"]="test"
        with self.assertRaises(ValueError):
            validate_pool(values)

    def test_duplicate_id_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_pool(pool()+[pool()[0]])

    def test_missing_text_group_or_domain_is_rejected(self):
        for key in ("text","text_key","group_id","domain"):
            values=pool()
            values[0][key]=""
            with self.assertRaises(ValueError):
                validate_pool(values)

    def test_original_development_records_are_permitted(self):
        validate_pool(pool())


class FoldTests(unittest.TestCase):
    def test_source_is_excluded_from_training(self):
        fold=construct_fold(pool(),["original"],"india",["no","yes"])
        self.assertEqual({r["domain"] for r in fold["training"]},{"original"})
        self.assertEqual({r["domain"] for r in fold["heldout"]},{"india"})

    def test_domain_cannot_hold_out_itself(self):
        with self.assertRaises(ValueError):
            construct_fold(pool(),["original","india"],"india",["no","yes"])

    def test_exact_text_and_connected_group_overlap_are_purged(self):
        values=pool()
        values += [
            row("shadow-text","original","yes",text=values[2]["text"]),
            row("shadow-group","original","yes",text="different text",group=values[2]["group_id"])]
        fold=construct_fold(values,["original"],"india",["no","yes"])
        self.assertEqual(fold["purged_training_rows"],2)
        self.assertEqual({r["record_id"] for r in fold["training"]},{"o1","o2"})
        roles={r["record_id"]:r["role"] for r in fold["manifest"]}
        self.assertEqual(roles["shadow-text"],"purged_training_overlap")
        self.assertEqual(roles["shadow-group"],"purged_training_overlap")

    def test_training_requires_all_declared_labels(self):
        values=[r for r in pool() if r["record_id"]!="o2"]
        with self.assertRaises(ValueError):
            construct_fold(values,["original"],"india",["no","yes"])

    def test_empty_heldout_domain_fails(self):
        with self.assertRaises(ValueError):
            construct_fold(pool(),["original"],"absent",["no","yes"])

    def test_inputs_are_not_modified(self):
        values=pool()
        before=copy.deepcopy(values)
        construct_fold(values,["original"],"india",["no","yes"])
        self.assertEqual(values,before)

    def test_unselected_event_is_outside_fold(self):
        values=pool()+[row("other","other-event","yes")]
        fold=construct_fold(values,["original"],"india",["no","yes"])
        self.assertEqual(next(r["role"] for r in fold["manifest"] if r["record_id"]=="other"),
                         "outside_fold")

    def test_manifest_hash_covers_partition_and_role(self):
        fold=construct_fold(pool(),["original"],"india",["no","yes"])
        digest=manifest_digest(fold["manifest"])
        self.assertIn(b"heldout_development",manifest_bytes(fold["manifest"]))
        changed=copy.deepcopy(fold["manifest"])
        changed[0]["role"]="heldout_development"
        self.assertNotEqual(digest,manifest_digest(changed))


class MetricTests(unittest.TestCase):
    def folds(self):
        return [
            {"ids":["a","b"],"labels":["yes","no"],"classes":["no","yes"],
             "probabilities":[[0.1,0.9],[0.9,0.1]]},
            {"ids":["c","d"],"labels":["yes","no"],"classes":["no","yes"],
             "probabilities":[[0.2,0.8],[0.8,0.2]]}]

    def test_exactly_once_coverage(self):
        metrics=aggregate_predictions(self.folds(),["a","b","c","d"],["no","yes"],"yes")
        self.assertEqual(metrics["records"],4)
        self.assertEqual(metrics["fold_count"],2)
        self.assertEqual(metrics["macro_f1"],1)
        self.assertFalse(metrics["test_evaluated"])

    def test_duplicate_heldout_id_fails(self):
        folds=self.folds()
        folds[1]["ids"][0]="a"
        with self.assertRaises(ValueError):
            aggregate_predictions(folds,["a","b","c","d"],["no","yes"])

    def test_incomplete_coverage_fails(self):
        with self.assertRaises(ValueError):
            aggregate_predictions(self.folds(),["a","b","c","d","e"],["no","yes"])

    def test_inconsistent_probability_order_fails(self):
        folds=self.folds()
        folds[1]["classes"]=["yes","no"]
        with self.assertRaises(ValueError):
            aggregate_predictions(folds,["a","b","c","d"],["no","yes"])

    def test_global_and_supported_class_macro_are_distinct(self):
        metrics=holdout_metrics(["one"],[[0.9,0.05,0.05]],["one","three","two"])
        self.assertAlmostEqual(metrics["macro_f1"],1/3)
        self.assertEqual(metrics["macro_f1_supported_classes"],1)
        self.assertEqual(metrics["classification_report"]["three"]["support"],0)


if __name__=="__main__":
    unittest.main()
