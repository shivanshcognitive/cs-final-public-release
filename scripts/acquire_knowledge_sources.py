"""Acquire explicitly approved knowledge snapshots; never index or call a model.

Run from workspace with the isolated RAG Python. Existing committed files are
verified and skipped. Failed requests are recorded without automatic retries.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import importlib.metadata
import io
import json
from pathlib import Path
import re
import sys
import time
import ssl
import certifi
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "knowledge/sources/public"
MANIFEST = ROOT / "configs/knowledge/source-acquisition.v1.json"
EXPECTED_IDS = {f"LOG-{i:02d}" for i in range(1, 10)} | {"IFRC-01", "IFRC-02", "IFRC-03", "WB-01"}
DEFAULT_MANIFEST = "configs/knowledge/source-acquisition.v1.json"

def utc():
    return datetime.now(timezone.utc).isoformat()

def digest(data):
    return hashlib.sha256(data).hexdigest()

def contained(value, base=ROOT):
    candidate = (ROOT / value).resolve()
    candidate.relative_to(base.resolve())
    return candidate

def safe_url(value, allowed):
    p = urllib.parse.urlsplit(value)
    if p.scheme != "https" or p.hostname not in allowed or p.username or p.password:
        raise ValueError("URL/redirect outside approved HTTPS hosts")
    if p.port not in (None, 443) or p.fragment:
        raise ValueError("Unexpected URL port/fragment")
    return value

class ApprovedRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed):
        self.allowed = allowed
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe_url(newurl, self.allowed)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

class HTMLDiagnostics(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_depth = 0
        self.suppressed = 0
        self.title = []
        self.text = []
        self.headings = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"): self.suppressed += 1
        if tag == "title": self.title_depth += 1
        if re.fullmatch(r"h[1-6]", tag): self.headings += 1
    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.suppressed: self.suppressed -= 1
        if tag == "title" and self.title_depth: self.title_depth -= 1
    def handle_data(self, data):
        if self.title_depth: self.title.append(data)
        if not self.suppressed: self.text.append(data)

def normalized(value):
    return " ".join(value.split()).casefold()

def validate_bytes(data, source, content_type):
    if source["format"] == "pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("Expected PDF signature; possible error/challenge page")
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("Encrypted PDF requires separate review")
        counts = []
        samples = []
        for i, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            counts.append(len(text.strip()))
            if i < 8 or i == len(reader.pages) - 1: samples.append(text)
        if not counts or sum(counts) < 500:
            raise ValueError("PDF has insufficient extractable text; do not silently ingest scans")
        if normalized(source["expected_text"]) not in normalized(" ".join(samples)):
            raise ValueError("PDF title/content marker differs from approved source")
        return {
            "format": "pdf", "parser": "pypdf", "parser_version": importlib.metadata.version("pypdf"),
            "pages": len(counts), "pages_with_no_extracted_text": [i + 1 for i, n in enumerate(counts) if n == 0],
            "pages_with_under_40_characters": [i + 1 for i, n in enumerate(counts) if n < 40],
            "extracted_characters": sum(counts), "page_locator_policy": "1-based PDF page; printed page labels remain a later extraction task",
            "quality_note": "Text presence/marker checks only; reading order, tables, component rights and scope still need review",
        }
    if source["format"] != "html":
        raise ValueError("Unapproved source format")
    if b"<html" not in data[:20000].lower() and b"<!doctype html" not in data[:20000].lower():
        raise ValueError("Expected HTML response")
    charset = "utf-8"
    match = re.search(r"charset=([a-zA-Z0-9_-]+)", content_type)
    if match: charset = match.group(1)
    text = data.decode(charset, errors="strict")
    parsed = HTMLDiagnostics()
    parsed.feed(text)
    title = " ".join(parsed.title).strip()
    visible = " ".join(parsed.text)
    if normalized(source["expected_text"]) not in normalized(title):
        raise ValueError("HTML title differs from approved source")
    if len(visible.strip()) < 500 or parsed.headings < 1:
        raise ValueError("HTML has insufficient content/headings")
    if any(x in normalized(title) for x in ["access denied", "just a moment", "captcha"]):
        raise ValueError("Challenge/error page is not a source snapshot")
    return {
        "format": "html", "encoding": charset, "html_title": title,
        "heading_count": parsed.headings, "text_characters_including_navigation": len(visible),
        "quality_note": "Original HTML preserved; main-content extraction and stable section locators are pending. Navigation is not approved retrieval content.",
    }

def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(path.suffix + ".part")
    staged.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    staged.replace(path)

def load_plan(path):
    if path.resolve() != MANIFEST.resolve():
        raise ValueError("Only the explicitly approved batch-v1 manifest is supported")
    raw = path.read_bytes()
    plan = json.loads(raw.decode("utf-8-sig"))
    if plan["acquisition_id"] != "approved-public-batch-v1" or plan["approval"]["status"] != "explicit_user_approval":
        raise ValueError("Approval binding missing")
    sources = plan["sources"]
    if len(sources) != 13 or {s["document_id"] for s in sources} != EXPECTED_IDS:
        raise ValueError("Expected exactly the 13 approved source IDs")
    if len({s["path"] for s in sources}) != 13 or len({s["url"] for s in sources}) != 13:
        raise ValueError("Duplicate source path/URL")
    hosts = set(plan["network"]["allowed_hosts"])
    if hosts != {"log.logcluster.org", "www.ifrc.org", "ifrc.org", "documents1.worldbank.org"}:
        raise ValueError("Unexpected approved-host set")
    for source in sources:
        safe_url(source["url"], hosts)
        contained(source["path"], PUBLIC)
        if source.get("production_ingestion_approved") is not False:
            raise ValueError("Acquisition cannot approve production ingestion")
    return plan, digest(raw)

def acquire(plan, manifest_hash):
    receipt_path = contained(plan["receipt_path"], PUBLIC)
    prior = {}
    if receipt_path.exists():
        previous = json.loads(receipt_path.read_text(encoding="utf-8"))
        if previous["manifest_sha256"] != manifest_hash:
            raise ValueError("Existing receipts belong to a different manifest; review required")
        prior = {r["document_id"]: r for r in previous["sources"]}
    report = {
        "schema_version": 1, "acquisition_id": plan["acquisition_id"],
        "manifest_path": MANIFEST.relative_to(ROOT).as_posix(), "manifest_sha256": manifest_hash,
        "started_at_utc": utc(), "status": "in_progress", "sources": [],
        "external_source_entries": 13, "external_parent_publications": 5,
        "production_ingestion_approved": False, "index_built": False,
        "embedding_weights_downloaded": False, "LLM_calls": False,
        "automatic_retries": 0,
    }
    tls_context = ssl.create_default_context()
    tls_context.load_verify_locations(cafile=certifi.where())
    report["tls_validation"] = "System trust plus installed certifi roots; hostname/certificate verification enabled"
    report["certifi_version"] = importlib.metadata.version("certifi")
    opener = urllib.request.build_opener(ApprovedRedirects(set(plan["network"]["allowed_hosts"])), urllib.request.HTTPSHandler(context=tls_context))
    maximum = int(plan["network"]["max_bytes_per_source"])
    if not 0 < maximum <= 64 * 1024 * 1024: raise ValueError("Invalid transfer bound")
    for source in plan["sources"]:
        started = time.monotonic()
        entry = {
            "document_id": source["document_id"], "title": source["title"],
            "url": source["url"], "path": source["path"],
            "parent_publication_id": source["parent_publication_id"],
            "rights": source["rights"], "review_status": source["review_status"],
            "production_ingestion_approved": False,
        }
        target = contained(source["path"], PUBLIC)
        try:
            if target.exists():
                old = prior.get(source["document_id"], {})
                data = target.read_bytes()
                if old.get("status") != "acquired_not_ingestion_approved" or old.get("sha256") != digest(data) or old.get("url") != source["url"]:
                    raise ValueError("Existing snapshot lacks matching committed receipt; refusing overwrite")
                entry = dict(old)
                entry["resume_verification_at_utc"] = utc()
                entry["network_request_this_execution"] = False
                print(source["document_id"], "verified existing snapshot; no download", flush=True)
            else:
                print(source["document_id"], "acquiring", source["title"], flush=True)
                req = urllib.request.Request(source["url"], headers={"User-Agent": "ChainShield-Academic-Capstone/1.0", "Accept-Encoding": "identity"})
                with opener.open(req, timeout=plan["network"]["timeout_seconds"]) as response:
                    if response.status != 200: raise ValueError("Unexpected HTTP status")
                    final_url = safe_url(response.geturl(), set(plan["network"]["allowed_hosts"]))
                    content_type = response.headers.get("Content-Type", "")
                    length = response.headers.get("Content-Length")
                    if length and int(length) > maximum: raise ValueError("Source exceeds approved transfer limit")
                    pieces, size = [], 0
                    while True:
                        block = response.read(min(1024 * 1024, maximum - size + 1))
                        if not block: break
                        size += len(block)
                        if size > maximum: raise ValueError("Source exceeds approved transfer limit")
                        pieces.append(block)
                    data = b"".join(pieces)
                    if length and size != int(length): raise ValueError("Incomplete response body")
                    http = {k: response.headers[k] for k in ["Content-Type", "Content-Length", "ETag", "Last-Modified"] if response.headers.get(k) is not None}
                diagnostics = validate_bytes(data, source, content_type)
                target.parent.mkdir(parents=True, exist_ok=True)
                partial = target.with_suffix(target.suffix + ".part")
                if partial.exists(): raise ValueError("Uncommitted .part file exists; review before retry")
                partial.write_bytes(data)
                if digest(partial.read_bytes()) != digest(data): raise ValueError("Snapshot write hash mismatch")
                partial.replace(target)
                entry.update(status="acquired_not_ingestion_approved", acquired_at_utc=utc(),
                             final_url=final_url, sha256=digest(data), bytes=len(data),
                             http_headers=http, extraction_diagnostics=diagnostics,
                             network_request_this_execution=True)
                print(source["document_id"], "saved", len(data), "bytes; SHA256", entry["sha256"], flush=True)
        except Exception as error:
            entry.update(status="failed", failure_at_utc=utc(), error_type=type(error).__name__, error=str(error), retry_performed=False)
            print(source["document_id"], "FAILED:", type(error).__name__, str(error), flush=True)
        entry["elapsed_seconds_this_execution"] = round(time.monotonic() - started, 3)
        report["sources"].append(entry)
        save_json(receipt_path, report)
    good = sum(r["status"] == "acquired_not_ingestion_approved" for r in report["sources"])
    report.update(completed_at_utc=utc(), acquired_count=good, failed_count=13-good,
                  status="acquired_not_ingestion_approved" if good == 13 else "partial_acquisition_requires_review",
                  total_snapshot_bytes=sum(r.get("bytes", 0) for r in report["sources"] if r["status"] == "acquired_not_ingestion_approved"))
    save_json(receipt_path, report)
    print("Acquisition complete:", good, "/13; index/model/LLM work not performed", flush=True)
    return 0 if good == 13 else 1

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--verify-only", action="store_true", help="Verify manifest, receipt and existing source bytes without network requests or writes")
    args = parser.parse_args()
    plan, manifest_hash = load_plan(contained(args.manifest))
    if args.verify_only:
        receipt = json.loads(contained(plan["receipt_path"], PUBLIC).read_text(encoding="utf-8"))
        assert receipt["manifest_sha256"] == manifest_hash
        assert len(receipt["sources"]) == 13
        specs = {s["document_id"]: s for s in plan["sources"]}
        good = 0
        for record in receipt["sources"]:
            if record["status"] != "acquired_not_ingestion_approved": continue
            source = specs[record["document_id"]]
            assert record["url"] == source["url"] and record["path"] == source["path"]
            data = contained(record["path"], PUBLIC).read_bytes()
            assert len(data) == record["bytes"] and digest(data) == record["sha256"]
            assert record["production_ingestion_approved"] is False
            good += 1
        print("Verified", good, "acquired snapshots; missing/failed:", 13-good, "; no network/writes")
        return 0 if good == 13 else 1
    return acquire(plan, manifest_hash)

if __name__ == "__main__":
    sys.exit(main())
