"""Leakage-conscious order-level DataCo preparation; no fitted preprocessing."""
from __future__ import annotations
from collections import Counter, defaultdict
import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path


def assign_chronological_splits(rows, fractions):
    """Assign eligible orders using blocks of unique calendar dates."""
    dates = sorted({r["order_date"][:10] for r in rows if r["eligible"]})
    if len(dates) < 3:
        raise ValueError("At least three distinct eligible order dates are required")
    first = max(1, min(len(dates)-2, int(len(dates)*fractions["train"])))
    second = max(first+1, min(len(dates)-1, int(len(dates)*(fractions["train"]+fractions["dev"]))))
    date_split = {day: "train" if i < first else "dev" if i < second else "test"
                  for i, day in enumerate(dates)}
    for row in rows:
        row["split"] = date_split[row["order_date"][:10]] if row["eligible"] else ""
    return {"date_blocks": {"train_end": dates[first-1], "dev_start": dates[first],
             "dev_end": dates[second-1], "test_start": dates[second]},
            "distinct_dates": len(dates)}


def aggregate_orders(source_rows, spec):
    """Retain targets for evaluation but expose an explicit feature allowlist."""
    groups = defaultdict(list)
    source_count = 0
    for line, row in enumerate(source_rows, 2):
        source_count += 1
        order_id = str(row.get("Order Id") or "").strip()
        groups[order_id or f"MISSING_ORDER_ID_ROW_{line}"].append(row)
    result = []
    for order_id, items in sorted(groups.items()):
        reasons = []
        if order_id.startswith("MISSING_ORDER_ID_ROW_"):
            reasons.append("missing_order_id")
        labels = {str(r.get(spec["target"]) or "").strip() for r in items}
        label = next(iter(labels)) if len(labels) == 1 else ""
        if len(labels) != 1:
            reasons.append("conflicting_target")
        elif label not in {"0", "1"}:
            reasons.append("invalid_target")
        item_ids = [str(r.get("Order Item Id") or "").strip() for r in items]
        if any(not value for value in item_ids):
            reasons.append("missing_order_item_id")
        if len(set(item_ids)) != len(item_ids):
            reasons.append("duplicate_order_item_id")
        record = {"order_id": order_id, "label": label, "item_count": len(items)}
        dates = {str(r.get("order date (DateOrders)") or "").strip() for r in items}
        date = ""
        if len(dates) != 1:
            reasons.append("conflicting_order_date")
        else:
            try:
                date = datetime.strptime(next(iter(dates)), "%m/%d/%Y %H:%M").isoformat()
            except ValueError:
                reasons.append("invalid_order_date")
        record["order_date"] = date
        record["order_month"] = int(date[5:7]) if date else ""
        record["order_weekday"] = datetime.fromisoformat(date).weekday() if date else ""
        stable = dict(spec["categorical_fields"])
        stable[spec["scheduled_field"]] = "scheduled_shipping_days"
        for original, output in stable.items():
            values = {str(r.get(original) or "").strip() for r in items}
            record[output] = next(iter(values)) if len(values) == 1 else ""
            if len(values) > 1:
                reasons.append("conflicting_feature:" + output)
            if not record[output]:
                reasons.append("missing_feature:" + output)
        try:
            scheduled = Decimal(record["scheduled_shipping_days"])
            if not scheduled.is_finite() or scheduled < 0:
                raise InvalidOperation
            record["scheduled_shipping_days"] = str(scheduled)
        except (InvalidOperation, ValueError):
            reasons.append("invalid_scheduled_shipping_days")
        for original, output in spec["sum_fields"].items():
            try:
                values = [Decimal(str(r.get(original) or "")) for r in items]
                if not all(v.is_finite() and v >= 0 for v in values):
                    raise InvalidOperation
                record[output] = str(sum(values, Decimal(0)))
            except (InvalidOperation, ValueError):
                record[output] = ""
                reasons.append("invalid_numeric:" + output)
        for original, output in spec["distinct_fields"].items():
            record[output] = len({str(r.get(original) or "").strip() for r in items
                                  if str(r.get(original) or "").strip()})
        record["eligible"] = not reasons
        record["exclusion_reasons"] = "|".join(sorted(set(reasons)))
        result.append(record)
    return result, source_count


def prepare(raw_root: Path, config):
    spec = config["dataco"]
    path = raw_root / "DataCoSupplyChainDataset.csv"
    with path.open(encoding=spec["encoding"], newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"Order Id", "Order Item Id", "order date (DateOrders)", spec["target"],
                    spec["scheduled_field"], *spec["categorical_fields"],
                    *spec["sum_fields"], *spec["distinct_fields"]}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("DataCo required fields are missing")
        rows, source_count = aggregate_orders(reader, spec)
    boundaries = assign_chronological_splits(rows, config["splits"])
    manifest = [{"record_id": r["order_id"], "task": "shipment_late_risk",
                 "group_id": r["order_id"], "split": r["split"],
                 "label": r["label"], "eligible": r["eligible"],
                 "exclusion_reasons": r["exclusion_reasons"]} for r in rows]
    features = [key for key in rows[0] if key not in
                {"order_id","label","order_date","eligible","exclusion_reasons","split"}]
    quality = {
        "source_rows": source_count, "canonical_orders": len(rows),
        "eligible_orders": sum(r["eligible"] for r in rows),
        "excluded_orders": sum(not r["eligible"] for r in rows),
        "exclusion_reason_counts": dict(Counter(reason for r in rows
            for reason in r["exclusion_reasons"].split("|") if reason)),
        "order_level_label_counts": dict(Counter(r["label"] for r in rows)),
        "eligible_split_counts": dict(Counter(r["split"] for r in rows if r["eligible"])),
        "split_label_counts": {s: dict(Counter(r["label"] for r in rows
            if r["eligible"] and r["split"] == s)) for s in ("train","dev","test")},
        "feature_columns": features, "identifier_columns": ["order_id"],
        "excluded_predictors": spec["excluded_predictors"],
        "prediction_cutoff": spec["prediction_cutoff"], **boundaries,
        "limitations": ["Feature availability at order creation is a documented modeling assumption.",
            "No scaling, imputation, encoding or feature learning fitted on any partition.",
            "No verified disaster linkage or final-mile outcome is established.",
            "Customer credential, identity and street fields are excluded from canonical outputs.",
            "Eventual model training must use feature_columns only; label and IDs are not predictors."],
    }
    return {"canonical": rows, "split_manifest": manifest, "quality": quality,
            "label_map": {"shipment_late_risk": {"0": "no_recorded_late_risk", "1": "recorded_late_risk"}}}
