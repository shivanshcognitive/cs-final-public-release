"""Traceable research extraction records; these are not retrieval chunks."""
from __future__ import annotations
from pathlib import Path, PureWindowsPath
import hashlib
import json

SCHEMA_VERSION = 1
class IngestionError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def contained(root, relative):
    if not isinstance(relative, str) or not relative or "\x00" in relative:
        raise IngestionError("PATH_INVALID", "A project-relative path is required")
    raw = Path(relative)
    if raw.is_absolute() or PureWindowsPath(relative).is_absolute() or ".." in PureWindowsPath(relative).parts:
        raise IngestionError("PATH_INVALID", "Absolute/traversing paths are not permitted")
    base = Path(root).resolve()
    result = (base / raw).resolve()
    try: result.relative_to(base)
    except ValueError as error:
        raise IngestionError("PATH_INVALID", "Path escapes the approved project") from error
    return result

def text_flags(text):
    flags = []
    if "\ufffd" in text: flags.append("REPLACEMENT_GLYPH")
    if any(ord(c) < 32 and c not in "\r\n\t" for c in text): flags.append("CONTROL_CHARACTER")
    if any(0xE000 <= ord(c) <= 0xF8FF for c in text): flags.append("PRIVATE_USE_GLYPH")
    return flags

def make_block(source, ordinal, kind, text, locator, sections=(), flags=(), structure=None):
    if not text.strip():
        raise IngestionError("EMPTY_BLOCK", "Empty extracted text is not a knowledge block")
    content_hash = sha256(text.encode("utf-8"))
    identity = json.dumps([source["document_id"], source["sha256"], kind, locator, ordinal, content_hash],
                          sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    reasons = ["SOURCE_REVIEW_PENDING", *flags, *text_flags(text)]
    if source["source_kind"] == "project_design":
        reasons.append("PLANNED_CAPABILITY_NOT_IMPLEMENTATION_EVIDENCE")
    return {
        "schema_version": SCHEMA_VERSION,
        "block_id": source["document_id"] + ":" + sha256(identity.encode("utf-8"))[:24],
        "document_id": source["document_id"], "source_sha256": source["sha256"],
        "source_kind": source["source_kind"], "ordinal": ordinal, "kind": kind,
        "text": text, "content_sha256": content_hash, "locator": dict(locator),
        "section_path": list(sections), "structure": structure,
        "review_flags": list(dict.fromkeys(reasons)),
        "production_ingestion_approved": False,
        "embedding_eligible": False, "record_role": "research_extraction_not_token_chunk",
    }
