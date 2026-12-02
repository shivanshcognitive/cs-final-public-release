"""Focused, in-memory correctness checks; no training or test filesystem writes."""
from __future__ import annotations
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"scripts")]
from chainshield.data.dataco import aggregate_orders, assign_chronological_splits
from chainshield.data.india_nepal import clean_text, text_key, reliable_id, apply_group_policy
from chainshield.data.crisismmd import resolve_votes, shared_split, apply_text_policy
from prepare_datasets import validate_bundle

CONFIG=json.loads((ROOT/"configs/preprocessing.json").read_text(encoding="utf-8"))


def order(**changes):
    row={"Order Id":"A","Order Item Id":"item1","Late_delivery_risk":"1",
         "order date (DateOrders)":"1/1/2020 10:00",
         "Shipping Mode":"Same Day","Type":"DEBIT","Customer Segment":"Consumer",
         "Market":"Europe","Order Country":"France","Order Region":"Western Europe",
         "Order State":"Example","Days for shipment (scheduled)":"0",
         "Order Item Quantity":"2","Order Item Total":"12.50",
         "Order Item Discount":"2.50","Sales":"15.00",
         "Category Id":"1","Department Id":"2","Order Item Cardprod Id":"3",
         "Customer Password":"must-never-be-exported","Delivery Status":"Late delivery",
         "Days for shipping (real)":"99","shipping date (DateOrders)":"future"}
    row.update(changes)
    return row


def text_row(identifier,text,label,tid="",collection="india",task="relevance"):
    return {"record_id":identifier,"text_key":text_key(text),"raw_tweet_id":tid,
            "collection":collection,"task":task,"label":label,"_reasons":[]}


def crisis_row(tid,text,split,label="informative",state="unanimous"):
    return {"tweet_id":tid,"text_key":text_key(text),"text_normalized":text,
            "text_status":"unanimous","event_count":1,
            "informative_split":split,"shared_split":split,
            "informative_label":label,"informative_status":state}


class DataCoTests(unittest.TestCase):
    def test_order_item_aggregation_and_leakage_exclusion(self):
        first=order()
        second=order(**{"Order Item Id":"item2"})
        rows,count=aggregate_orders([first,second],CONFIG["dataco"])
        self.assertEqual(count,2)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["order_total"],"25.00")
        self.assertEqual(rows[0]["total_quantity"],"4")
        self.assertEqual(rows[0]["category_count"],1)
        self.assertTrue(rows[0]["eligible"])
        self.assertNotIn("Customer Password",rows[0])
        self.assertNotIn("Days for shipping (real)",rows[0])
        self.assertNotIn("Delivery Status",rows[0])

    def test_zero_scheduled_days_is_valid_same_day(self):
        rows,_=aggregate_orders([order()],CONFIG["dataco"])
        self.assertTrue(rows[0]["eligible"])

    def test_conflicting_target_is_quarantined(self):
        rows,_=aggregate_orders([order(),order(**{"Order Item Id":"item2","Late_delivery_risk":"0"})],CONFIG["dataco"])
        self.assertFalse(rows[0]["eligible"])
        self.assertIn("conflicting_target",rows[0]["exclusion_reasons"])

    def test_duplicate_item_ids_are_not_silently_accepted(self):
        rows,_=aggregate_orders([order(),order()],CONFIG["dataco"])
        self.assertFalse(rows[0]["eligible"])
        self.assertIn("duplicate_order_item_id",rows[0]["exclusion_reasons"])

    def test_nonfinite_numeric_is_quarantined(self):
        rows,_=aggregate_orders([order(**{"Sales":"NaN"})],CONFIG["dataco"])
        self.assertFalse(rows[0]["eligible"])

    def test_calendar_dates_do_not_cross_partitions(self):
        rows=[{"eligible":True,"order_date":f"2020-01-{day:02d}T{hour:02d}:00:00"}
              for day in range(1,11) for hour in (1,20)]
        assign_chronological_splits(rows,CONFIG["splits"])
        dates={}
        for row in rows:
            self.assertEqual(dates.setdefault(row["order_date"][:10],row["split"]),row["split"])
        self.assertEqual({r["split"] for r in rows},{"train","dev","test"})
        self.assertLess(max(r["order_date"] for r in rows if r["split"]=="train"),
                        min(r["order_date"] for r in rows if r["split"]=="dev"))

    def test_too_few_dates_fails_explicitly(self):
        with self.assertRaises(ValueError):
            assign_chronological_splits([{"eligible":True,"order_date":"2020-01-01"}],CONFIG["splits"])


class IndiaNepalTests(unittest.TestCase):
    def test_normalization_and_identity_policy(self):
        self.assertEqual(clean_text(" Flood &amp;\n  aid "),"Flood & aid")
        self.assertEqual(text_key(" FLOOD  aid "),text_key("flood aid"))
        self.assertFalse(reliable_id("6.78E+17"))
        self.assertFalse(reliable_id("678123456789012345.0"))
        self.assertTrue(reliable_id("678123456789012345"))

    def test_transitive_id_and_text_groups_stay_together(self):
        rows=[text_row("a","text one","yes","123456789012345"),
              text_row("b","text two","yes","123456789012345"),
              text_row("c","TEXT TWO","yes","987654321098765")]
        apply_group_policy(rows,42,CONFIG["splits"])
        self.assertEqual(len({r["group_id"] for r in rows}),1)
        self.assertEqual(len({r["split"] for r in rows}),1)
        self.assertEqual(sum(r["eligible"] for r in rows),1)

    def test_rounded_ids_do_not_merge_different_text(self):
        rows=[text_row("a","text one","yes","6.78E+17"),
              text_row("b","text two","yes","6.78E+17")]
        apply_group_policy(rows,42,CONFIG["splits"])
        self.assertEqual(len({r["group_id"] for r in rows}),2)

    def test_conflicting_labels_quarantine_all_members(self):
        rows=[text_row("a","same","yes"),text_row("b","same","no")]
        apply_group_policy(rows,42,CONFIG["splits"])
        self.assertTrue(all(not r["eligible"] for r in rows))

    def test_distinct_task_labels_are_not_treated_as_conflicts(self):
        rows=[text_row("a","same","disaster",task="relevance"),
              text_row("b","same","flood",task="type")]
        apply_group_policy(rows,42,CONFIG["splits"])
        self.assertTrue(all(r["eligible"] for r in rows))
        self.assertEqual(rows[0]["split"],rows[1]["split"])

    def test_determinism_does_not_depend_on_input_order(self):
        original=[text_row("a","one","yes"),text_row("b","two","no")]
        a,b=copy.deepcopy(original),list(reversed(copy.deepcopy(original)))
        apply_group_policy(a,42,CONFIG["splits"])
        apply_group_policy(b,42,CONFIG["splits"])
        self.assertEqual({r["record_id"]:r["split"] for r in a},
                         {r["record_id"]:r["split"] for r in b})

    def test_type_zero_is_excluded_not_renamed_to_flood(self):
        for source in CONFIG["india_nepal"]["files"]:
            if source["task"]=="disaster_type":
                self.assertNotIn("0",source["labels"])


class CrisisMMDTests(unittest.TestCase):
    def test_annotation_conflict_and_invalid_vote(self):
        allowed=["informative","not_informative"]
        self.assertEqual(resolve_votes(["informative","not_informative"],allowed)[1],"conflict")
        self.assertEqual(resolve_votes(["informative","wrong"],allowed)[1],"invalid")
        self.assertEqual(resolve_votes([""],allowed)[1],"missing")

    def test_latest_source_split_protects_shared_holdout(self):
        self.assertEqual(shared_split(["train","dev","test"]),"test")
        self.assertEqual(shared_split(["train","dev"]),"dev")

    def test_cross_split_exact_text_is_quarantined(self):
        rows=[crisis_row("1","same text","train"),crisis_row("2","SAME TEXT","test")]
        result=apply_text_policy(rows,"informative","shared")
        self.assertTrue(all(not r["eligible"] for r in result))
        self.assertTrue(all("cross_split_exact_text" in r["exclusion_reasons"] for r in result))

    def test_same_text_conflicting_labels_are_quarantined(self):
        rows=[crisis_row("1","same","train"),crisis_row("2","same","train","not_informative")]
        self.assertTrue(all(not r["eligible"] for r in apply_text_policy(rows,"informative","shared")))

    def test_unresolved_peer_does_not_discard_valid_task_example(self):
        rows=[crisis_row("1","same","train","",state="missing"),crisis_row("2","same","train")]
        result=apply_text_policy(rows,"informative","shared")
        self.assertFalse(result[0]["eligible"])
        self.assertTrue(result[1]["eligible"])

    def test_missing_original_split_cannot_be_promoted_by_shared_view(self):
        row=crisis_row("1","text","")
        row["shared_split"]="train"
        self.assertFalse(apply_text_policy([row],"informative","shared")[0]["eligible"])


class InvariantTests(unittest.TestCase):
    def test_shared_cross_task_group_leakage_is_rejected(self):
        bundle={"canonical":[{"record_id":"a"},{"record_id":"b"}],
                "split_manifest":[
                    {"eligible":True,"split":"train","label":"x","task":"one","group_id":"same"},
                    {"eligible":True,"split":"test","label":"y","task":"two","group_id":"same"}]}
        with self.assertRaises(ValueError):
            validate_bundle("india_nepal",bundle)

    def test_duplicate_canonical_identifiers_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_bundle("india_nepal",{"canonical":[{"record_id":"a"},{"record_id":"a"}],
                                          "split_manifest":[]})


if __name__=="__main__":
    unittest.main()
