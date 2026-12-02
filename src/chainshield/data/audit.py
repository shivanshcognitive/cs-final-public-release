"""Read-only structural audits; no inferred label mappings or split changes."""

from __future__ import annotations

from collections import Counter
import csv
import json
from pathlib import Path
from typing import Any, Iterable


def _audit_records(
    records: Iterable[dict[str, Any]],
    *,
    id_column: str | None,
    text_column: str | None,
    label_columns: tuple[str, ...],
    required_columns: tuple[str, ...],
    missing_tokens: tuple[str, ...],
) -> dict[str, Any]:
    missing_values = {value.casefold() for value in missing_tokens}
    columns: set[str] = set()
    missing_by_column: Counter[str] = Counter()
    absent_by_column: Counter[str] = Counter()
    labels = {name: Counter() for name in label_columns}
    identifiers: Counter[str] = Counter()
    texts: Counter[str] = Counter()
    malformed_rows = 0
    count = 0
    checks = set(required_columns) | set(label_columns)
    checks.update(name for name in (id_column, text_column) if name)

    def is_missing(value: Any) -> bool:
        return value is None or (
            isinstance(value, str) and value.strip().casefold() in missing_values
        )

    for row in records:
        if not isinstance(row, dict):
            raise ValueError("Every record must be an object with named fields")
        count += 1
        row_columns = {str(key) for key in row if key is not None}
        columns.update(row_columns)
        if None in row:
            malformed_rows += 1  # CSV row contained more fields than its header.
        for name in checks - row_columns:
            absent_by_column[name] += 1
        for name in row_columns:
            if is_missing(row[name]):
                missing_by_column[name] += 1
        for name, counter in labels.items():
            value = row.get(name)
            if not is_missing(value):
                counter[str(value).strip()] += 1
        if id_column and not is_missing(row.get(id_column)):
            identifiers[str(row[id_column]).strip()] += 1
        if text_column and not is_missing(row.get(text_column)):
            # Exact normalized-text candidates only, not semantic deduplication.
            key = " ".join(str(row[text_column]).casefold().split())
            texts[key] += 1

    return {
        "row_count": count,
        "columns": sorted(columns),
        "missing_requested_columns": sorted(checks - columns),
        "requested_field_absent_rows": dict(sorted(absent_by_column.items())),
        "missing_values_in_present_columns": dict(sorted(missing_by_column.items())),
        "malformed_csv_rows": malformed_rows,
        "label_counts": {name: dict(sorted(values.items())) for name, values in labels.items()},
        "duplicate_id_groups": sum(value > 1 for value in identifiers.values()),
        "duplicate_id_excess_rows": sum(value - 1 for value in identifiers.values()),
        "duplicate_normalized_text_groups": sum(value > 1 for value in texts.values()),
        "duplicate_normalized_text_excess_rows": sum(value - 1 for value in texts.values()),
        "limitations": [
            "No source text or example identifiers are included in this summary.",
            "Duplicate counters use memory proportional to distinct identifiers and texts.",
            "No cross-file split, near-duplicate, temporal, or label-conflict audit is performed.",
            "Labels are observed strings, not validated task semantics.",
        ],
    }


def audit_csv(
    path: str | Path,
    *,
    encoding: str = "utf-8-sig",
    delimiter: str = ",",
    id_column: str | None = None,
    text_column: str | None = None,
    label_columns: tuple[str, ...] = (),
    required_columns: tuple[str, ...] = (),
    missing_tokens: tuple[str, ...] = ("", "null", "none", "nan", "n/a"),
) -> dict[str, Any]:
    """Stream CSV/TSV rows and return a structural summary without writing files.

    Encoding and delimiter are explicit; no lossy decoding fallback is applied.
    Duplicate headers are rejected because DictReader would hide their values.
    """
    with Path(path).open("r", encoding=encoding, newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        if not reader.fieldnames:
            raise ValueError("CSV requires a header")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Duplicate CSV headers require explicit source reconciliation")
        return _audit_records(
            reader, id_column=id_column, text_column=text_column,
            label_columns=label_columns, required_columns=required_columns,
            missing_tokens=missing_tokens,
        )


def audit_json(
    path: str | Path,
    *,
    records_key: str | None = None,
    encoding: str = "utf-8-sig",
    id_column: str | None = None,
    text_column: str | None = None,
    label_columns: tuple[str, ...] = (),
    required_columns: tuple[str, ...] = (),
    missing_tokens: tuple[str, ...] = ("", "null", "none", "nan", "n/a"),
) -> dict[str, Any]:
    """Audit a JSON array or explicit top-level array key.

    Loads the JSON document in memory. JSONL and arbitrary nested source schemas
    require dedicated adapters; no assumptions about CrisisMMD layout are made.
    """
    with Path(path).open("r", encoding=encoding) as handle:
        payload = json.load(handle)
    if records_key is not None:
        if not isinstance(payload, dict) or records_key not in payload:
            raise ValueError("records_key must identify a top-level JSON field")
        payload = payload[records_key]
    if not isinstance(payload, list):
        raise ValueError("Expected a JSON array of record objects")
    return _audit_records(
        payload, id_column=id_column, text_column=text_column,
        label_columns=label_columns, required_columns=required_columns,
        missing_tokens=missing_tokens,
    )
