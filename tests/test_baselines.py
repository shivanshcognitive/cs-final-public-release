"""Focused baseline controls using tiny synthetic data and project-local fixtures."""
from __future__ import annotations
import csv
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
import numpy as np
import pandas as pd
from chainshield.ml.features import ShippingModeClassifier,feature_frame,preprocessor
from chainshield.ml.train import evaluate_predictions,load_order_partitions
from chainshield.nlp.baseline import build_text_baseline,load_text_partitions

CONFIG=json.loads((ROOT/"configs/training.json").read_text())


class FeatureTests(unittest.TestCase):
    def test_allowlist_drops_targets_ids_and_sensitive_fields(self):
        spec={"numeric_features":["amount"],"categorical_features":["mode"]}
        frame=feature_frame([{"amount":"2.5","mode":"air","label":1,"order_id":"secret",
                             "Customer Password":"secret"}],spec)
        self.assertEqual(list(frame),["amount","mode"])
        self.assertEqual(float(frame.iloc[0]["amount"]),2.5)

    def test_missing_feature_and_nonfinite_value_fail(self):
        spec={"numeric_features":["amount"],"categorical_features":[]}
        with self.assertRaises(ValueError):
            feature_frame([{"other":1}],spec)
        with self.assertRaises(ValueError):
            feature_frame([{"amount":"inf"}],spec)

    def test_numeric_imputation_and_vocab_fit_training_only(self):
        spec={"numeric_features":["amount"],"categorical_features":["mode"]}
        transform=preprocessor(spec)
        train=pd.DataFrame({"amount":[1.0,3.0,np.nan],"mode":["air","road","air"]})
        dev=pd.DataFrame({"amount":[1000.0],"mode":["never_seen"]})
        transform.fit(train)
        transform.transform(dev)
        imputer=transform.named_transformers_["numeric"].named_steps["impute"]
        encoder=transform.named_transformers_["categorical"].named_steps["encode"]
        self.assertEqual(float(imputer.statistics_[0]),2.0)
        self.assertNotIn("never_seen",encoder.categories_[0])

    def test_shipping_prior_and_unseen_mode_use_training_data(self):
        model=ShippingModeClassifier(smoothing=2)
        model.fit(pd.DataFrame({"shipping_mode":["air","air","road","road"]}),[1,1,0,0])
        probabilities=model.predict_proba(pd.DataFrame({"shipping_mode":["air","unknown"]}))
        np.testing.assert_allclose(probabilities[:,1],[0.75,0.5])
        np.testing.assert_allclose(probabilities.sum(axis=1),1)


class MetricTests(unittest.TestCase):
    def test_binary_positive_label_is_not_assumed_last_column(self):
        metrics=evaluate_predictions(["informative","not_informative"],
            [[0.9,0.1],[0.2,0.8]],["informative","not_informative"],"informative")
        self.assertEqual(metrics["roc_auc"],1.0)
        self.assertAlmostEqual(metrics["brier_score"],0.025)
        self.assertEqual(metrics["classification_report"]["informative"]["recall"],1.0)

    def test_multiclass_report_preserves_class_support(self):
        metrics=evaluate_predictions(["one","two","three"],
            [[0.8,0.1,0.1],[0.1,0.8,0.1],[0.1,0.1,0.8]],["one","two","three"])
        self.assertEqual(metrics["macro_f1"],1.0)
        self.assertAlmostEqual(metrics["log_loss"],-float(np.log(0.8)))
        self.assertEqual(metrics["classification_report"]["three"]["support"],1.0)
        self.assertNotIn("roc_auc",metrics)

    def test_invalid_probabilities_are_rejected(self):
        for probabilities in ([[float("nan"),0.5]],[[0.8,0.8]],[[-0.1,1.1]]):
            with self.assertRaises(ValueError):
                evaluate_predictions([0],probabilities,[0,1])

    def test_float32_roundoff_is_normalized_for_metrics(self):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            metrics=evaluate_predictions([0,1],np.array([[0.8,0.2],[0.2,0.8]],dtype=np.float32),[0,1],1)
        self.assertAlmostEqual(metrics["log_loss"],-float(np.log(0.8)),places=6)

    def test_unseen_validation_target_is_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_predictions(["unknown"],[[0.5,0.5]],["one","two"])


class TextTests(unittest.TestCase):
    def test_tfidf_never_learns_validation_tokens(self):
        model=build_text_baseline(CONFIG)
        model.fit(["flood relief urgent","flood relief help","quiet sports music","quiet sports game"],
                  ["disaster","disaster","non_disaster","non_disaster"])
        original=dict(model.named_steps["tfidf"].vocabulary_)
        model.predict_proba(["validationonlyunique"])
        self.assertEqual(original,model.named_steps["tfidf"].vocabulary_)
        self.assertNotIn("validationonlyunique",original)


class LoaderTests(unittest.TestCase):
    def setUp(self):
        temp_root=(ROOT/".tmp").resolve()
        if not temp_root.is_dir():
            raise ValueError("Approved local temporary directory is missing")
        self.temporary=tempfile.TemporaryDirectory(prefix="baseline-test-",dir=temp_root)
        self.directory=Path(self.temporary.name).resolve()
        self.directory.relative_to(temp_root)

    def tearDown(self):
        self.temporary.cleanup()

    def fixture(self,name,rows):
        path=self.directory/name
        with path.open("x",encoding="utf-8",newline="") as handle:
            writer=csv.DictWriter(handle,fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def quality(self,filenames):
        values={name:hashlib.sha256((self.directory/name).read_bytes()).hexdigest() for name in filenames}
        (self.directory/"quality.json").write_text(json.dumps({"output_sha256":values}))

    def test_order_loader_excludes_test_and_quarantined_rows(self):
        self.fixture("canonical.csv",[
            {"order_id":"a","label":"0","eligible":"1","split":"train"},
            {"order_id":"b","label":"1","eligible":"1","split":"dev"},
            {"order_id":"test","label":"MUST_NOT_PARSE","eligible":"1","split":"test"},
            {"order_id":"excluded","label":"MUST_NOT_PARSE","eligible":"0","split":"train"}])
        self.quality(["canonical.csv"])
        data=load_order_partitions(self.directory)
        self.assertEqual([r["order_id"] for r in data["train"]],["a"])
        self.assertEqual([r["order_id"] for r in data["dev"]],["b"])

    def test_crisismmd_loader_requires_selected_view_and_excludes_test(self):
        self.fixture("canonical.csv",[
            {"tweet_id":"a","text_normalized":"train text"},
            {"tweet_id":"b","text_normalized":"dev text"},
            {"tweet_id":"c","text_normalized":"DO_NOT_USE_TEST"}])
        self.fixture("split_manifest.csv",[
            {"record_id":"a","task":"informative","view":"shared","eligible":"1","split":"train","label":"yes","group_id":"a"},
            {"record_id":"b","task":"informative","view":"shared","eligible":"1","split":"dev","label":"no","group_id":"b"},
            {"record_id":"c","task":"informative","view":"shared","eligible":"1","split":"test","label":"BAD","group_id":"c"},
            {"record_id":"a","task":"informative","view":"original_task","eligible":"1","split":"dev","label":"yes","group_id":"a"}])
        self.quality(["canonical.csv","split_manifest.csv"])
        result=load_text_partitions(self.directory,"crisismmd","informative","shared")
        self.assertEqual(result["train"]["texts"],["train text"])
        self.assertEqual(result["dev"]["texts"],["dev text"])

    def test_integrity_mismatch_prevents_loading(self):
        self.fixture("canonical.csv",[{"order_id":"a","label":"0","eligible":"1","split":"train"}])
        self.quality(["canonical.csv"])
        with (self.directory/"canonical.csv").open("a") as handle:
            handle.write("tampered")
        with self.assertRaises(ValueError):
            load_order_partitions(self.directory)


if __name__=="__main__":
    unittest.main()
