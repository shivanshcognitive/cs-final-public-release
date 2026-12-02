"""Create provenance records in memory; never write or download files."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
from typing import Any


def sha256_file(path: str | Path) -> str:
    """Hash a local file using bounded memory."""
    source = Path(path)
    digest = hashlib.sha256()
    with source.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_file_manifest(
    path: str | Path,
    *,
    dataset_id: str,
    source_url: str,
    source_revision: str,
    license_status: str,
    relative_to: str | Path,
    acquired_at_utc: str | None = None,
) -> dict[str, Any]:
    """Describe one file with an explicit dataset root and acquisition metadata.

    observed_at_utc is the audit timestamp, not an inferred download timestamp.
    The resolved file must stay under the explicitly supplied root.
    """
    for name, value in (
        ("dataset_id", dataset_id),
        ("source_url", source_url),
        ("source_revision", source_revision),
        ("license_status", license_status),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} is required")
    source = Path(path).resolve(strict=True)
    root = Path(relative_to).resolve(strict=True)
    relative = source.relative_to(root)
    before = source.stat()
    checksum = sha256_file(source)
    after = source.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise RuntimeError("File changed during checksum calculation")
    return {
        "schema_version": 1,
        "dataset_id": dataset_id,
        "file": relative.as_posix(),
        "bytes": after.st_size,
        "sha256": checksum,
        "source_url": source_url,
        "source_revision": source_revision,
        "license_status": license_status,
        "acquired_at_utc": acquired_at_utc,
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
    }
