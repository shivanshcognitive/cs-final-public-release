"""Offline extraction checks; temporary fixtures stay within project-2/.tmp."""
from pathlib import Path
from copy import deepcopy
import io
import json
import logging
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from chainshield.knowledge import IngestionError
from chainshield.knowledge.ingestion import (
    extract_html, extract_markdown, extract_pdf, load_sources, run_extraction,
    EXPECTED_PUBLIC, EXPECTED_INTERNAL, quality_html, document_record,
)
from chainshield.knowledge.schemas import contained, sha256, make_block

def source(raw, kind="public_operational_guidance", fmt="html"):
    return {"document_id": "fixture", "title": "Fixture", "source_kind": kind,
            "path": "knowledge/sources/public/fixture." + fmt, "sha256": sha256(raw),
            "url": "https://example.invalid/fixture", "format": fmt,
            "rights": {"status": "fixture"}, "review_status": "fixture_only"}

def html_doc(body):
    return ('<html><nav>EXCLUDED NAVIGATION</nav><div class="field--name-field-text">' +
            body + '</div><footer>EXCLUDED FOOTER</footer></html>').encode()

class HtmlTests(unittest.TestCase):
    def test_main_body_excludes_navigation_scripts_and_styles(self):
        raw = html_doc('<h2 id="scope">Scope</h2><p>Water <b>supply</b>.</p><script>SECRET_SCRIPT</script><style>SECRET_STYLE</style>')
        blocks, diag = extract_html(source(raw), raw)
        joined = " ".join(b["text"] for b in blocks)
        self.assertIn("Water supply.", joined)
        for term in ["EXCLUDED NAVIGATION", "EXCLUDED FOOTER", "SECRET_SCRIPT", "SECRET_STYLE"]:
            self.assertNotIn(term, joined)
        self.assertEqual(diag["main_content_matches"], 1)
    def test_ambiguous_or_absent_main_body_is_rejected(self):
        for raw in [b"<p>Anything</p>", html_doc("<p>A</p>") + html_doc("<p>B</p>")]:
            with self.assertRaises(IngestionError) as error: extract_html(source(raw), raw)
            self.assertEqual(error.exception.code, "HTML_MAIN_CONTENT_AMBIGUOUS")
    def test_heading_and_dom_locators_and_stable_ids(self):
        raw = html_doc('<h2 id="safety">Safety</h2><p>Keep access clear.</p>')
        a, _ = extract_html(source(raw), raw)
        b, _ = extract_html(source(raw), raw)
        self.assertEqual(a, b)
        self.assertEqual(a[0]["locator"]["url"], "https://example.invalid/fixture#safety")
        self.assertEqual(a[1]["section_path"], ["Safety"])
        self.assertGreater(a[1]["locator"]["source_line"], 0)
        self.assertIn("/p[1]", a[1]["locator"]["dom_path"])
    def test_table_cells_headers_and_spans_are_preserved(self):
        raw = html_doc('<table><tr><th>Item</th><th>Count</th></tr><tr><td rowspan="2">Water</td><td>8</td></tr><tr><td>9</td></tr></table>')
        blocks, _ = extract_html(source(raw), raw)
        table = blocks[0]
        self.assertEqual(table["kind"], "table")
        self.assertTrue(table["structure"]["rows"][0][0]["is_header"])
        self.assertEqual(table["structure"]["rows"][1][0]["rowspan"], 2)
        self.assertIn("TABLE_SPANS_PRESERVED_NOT_EXPANDED", table["review_flags"])
        self.assertFalse(table["structure"]["grid_expansion_performed"])
    def test_nested_table_is_flagged_not_accepted(self):
        raw = html_doc('<table><tr><td>Outer<table><tr><td>Inner</td></tr></table></td></tr></table>')
        blocks, _ = extract_html(source(raw), raw)
        self.assertIn("NESTED_TABLE_REVIEW", blocks[0]["review_flags"])
        self.assertFalse(blocks[0]["embedding_eligible"])
    def test_links_are_not_fetched_and_nonweb_links_excluded(self):
        raw = html_doc('<p><a href="/attachment.pdf">Guide</a><a href="javascript:bad()">Bad</a><img src="/image.png"></p>')
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("No network")):
            blocks, diag = extract_html(source(raw), raw)
        self.assertEqual(diag["linked_resources"][0]["url"], "https://example.invalid/attachment.pdf")
        self.assertFalse(diag["linked_resources"][0]["followed"])
        self.assertEqual(diag["unsafe_or_nonweb_link_count"], 1)
        self.assertEqual(diag["image_elements_excluded"], 1)
    def test_nested_lists_do_not_duplicate_child_text(self):
        raw = html_doc('<ul><li>Parent<ul><li>Child</li></ul></li></ul>')
        blocks, _ = extract_html(source(raw), raw)
        self.assertEqual([b["text"] for b in blocks], ["Parent", "Child"])

class MarkdownTests(unittest.TestCase):
    def test_line_ranges_and_code_are_preserved_not_executed(self):
        raw = b'# Scope\n\nDescription.\n\n~~~python\nraise RuntimeError("must not execute")\n~~~\n'
        blocks, diag = extract_markdown(source(raw, fmt="markdown"), raw)
        code = next(b for b in blocks if b["kind"] == "code")
        self.assertEqual(code["locator"]["line_start"], 5)
        self.assertEqual(code["locator"]["line_end"], 7)
        self.assertIn("CODE_IS_DATA_NOT_EXECUTED", code["review_flags"])
        self.assertFalse(diag["code_executed"])
    def test_design_statements_never_become_implementation_evidence(self):
        raw = b"# Proposed workflow\nFuture capability.\n"
        blocks, _ = extract_markdown(source(raw, kind="project_design", fmt="markdown"), raw)
        self.assertTrue(all("PLANNED_CAPABILITY_NOT_IMPLEMENTATION_EVIDENCE" in b["review_flags"] for b in blocks))
    def test_unclosed_code_fence_is_rejected(self):
        raw = b"~~~python\nx=1\n"
        with self.assertRaises(IngestionError) as error: extract_markdown(source(raw, fmt="markdown"), raw)
        self.assertEqual(error.exception.code, "MARKDOWN_UNCLOSED_FENCE")

def pdf_fixture(text=True, encrypted=False):
    from pypdf import PdfWriter
    from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject, ArrayObject, NumberObject, TextStringObject
    writer = PdfWriter()
    for _ in range(3): writer.add_blank_page(width=300, height=200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    writer.pages[0][NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 100 Td (Traceable text) Tj ET" if text else b"")
    writer.pages[0][NameObject("/Contents")] = writer._add_object(stream)
    vector = DecodedStreamObject(); vector.set_data(b"10 10 50 50 re S")
    writer.pages[2][NameObject("/Contents")] = writer._add_object(vector)
    writer._root_object[NameObject("/PageLabels")] = DictionaryObject({NameObject("/Nums"): ArrayObject([
        NumberObject(0), DictionaryObject({NameObject("/P"): TextStringObject("cover-"), NameObject("/S"): NameObject("/D")})
    ])})
    if encrypted: writer.encrypt("fixture-password")
    out = io.BytesIO(); writer.write(out); return out.getvalue()

class PdfTests(unittest.TestCase):
    def test_page_labels_blank_pages_and_vector_gap(self):
        raw = pdf_fixture()
        blocks, diag = extract_pdf(source(raw, fmt="pdf"), raw)
        self.assertEqual(diag["pdf_pages"], 3)
        self.assertEqual(blocks[0]["locator"]["pdf_page"], 1)
        self.assertEqual(blocks[0]["locator"]["page_label"], "cover-1")
        self.assertEqual(diag["pages"][1]["content_classification"], "blank_no_content")
        self.assertEqual(diag["pages"][2]["content_classification"], "vector_content_without_extractable_text")
        self.assertIn("NONEMPTY_PAGE_WITHOUT_EXTRACTABLE_TEXT", diag["pages"][2]["review_flags"])
        self.assertFalse(diag["ocr_performed"])
        self.assertFalse(diag["table_extraction_claimed"])
    def test_pdf_with_no_text_needs_review_not_silent_empty_success(self):
        raw = pdf_fixture(text=False)
        with self.assertRaises(IngestionError) as error: extract_pdf(source(raw, fmt="pdf"), raw)
        self.assertEqual(error.exception.code, "PDF_NO_TEXT")
    def test_encrypted_pdf_rejected(self):
        raw = pdf_fixture(encrypted=True)
        with self.assertRaises(IngestionError) as error: extract_pdf(source(raw, fmt="pdf"), raw)
        self.assertEqual(error.exception.code, "PDF_ENCRYPTED")
    def test_parser_logger_state_restored(self):
        logger = logging.getLogger("pypdf")
        handlers, propagate = logger.handlers[:], logger.propagate
        raw = pdf_fixture(); extract_pdf(source(raw, fmt="pdf"), raw)
        self.assertEqual(logger.handlers, handlers)
        self.assertEqual(logger.propagate, propagate)

class IntegrityAndReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="knowledge-ingestion-", dir=ROOT / ".tmp")
        self.root = Path(self.tmp.name).resolve()
        self.assertTrue(self.root.is_relative_to((ROOT / ".tmp").resolve()))
        self.pub, self.internal, self.receipts = [], [], []
        for ident in sorted(EXPECTED_PUBLIC):
            raw = html_doc("<p>Fixture guidance.</p>")
            rel = "knowledge/sources/public/" + ident + ".html"
            self.write(rel, raw)
            s = source(raw); s.update(document_id=ident, path=rel, production_ingestion_approved=False)
            self.pub.append(s)
            self.receipts.append({"document_id": ident, "url": s["url"], "path": rel,
                                  "sha256": sha256(raw), "status": "acquired_not_ingestion_approved"})
        for ident in sorted(EXPECTED_INTERNAL):
            raw = b"# Internal\nDraft fact.\n"
            rel = "knowledge/sources/project/" + ident + ".md"
            self.write(rel, raw)
            s = source(raw, kind="project_record", fmt="markdown")
            s.update(document_id=ident, path=rel, production_ingestion_approved=False)
            self.internal.append(s)
        self.config = {"mode": "research_extraction_only", "production_ingestion_approved": False,
                       "public_manifest": "configs/knowledge/public.json", "public_receipts": "configs/knowledge/receipts.json",
                       "internal_catalog": "configs/knowledge/internal.json", "source_ids": sorted(EXPECTED_PUBLIC | EXPECTED_INTERNAL),
                       "output_directory": "artifacts/knowledge/ingestion-v1"}
        self.commit()
    def tearDown(self): self.tmp.cleanup()
    def write(self, rel, raw):
        p = self.root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(raw)
    def commit(self):
        def bind(key, data):
            raw = (json.dumps(data) + "\n").encode()
            self.write(self.config[key], raw); self.config[key + "_sha256"] = sha256(raw)
        bind("public_manifest", {"sources": self.pub})
        bind("public_receipts", {"manifest_sha256": self.config["public_manifest_sha256"], "sources": self.receipts})
        bind("internal_catalog", {"project_sources": self.internal})
    def test_exact_whitelist_loads_and_unrelated_files_are_not_read(self):
        self.write("knowledge/evaluation/DO_NOT_INDEX.txt", b"Secret gold answer")
        sources = load_sources(self.root, self.config)
        self.assertEqual(len(sources), 20)
        self.assertTrue(all("evaluation" not in s["path"] for s in sources))
    def test_source_tampering_fails_before_any_output_write(self):
        self.write(self.pub[0]["path"], b"changed")
        with self.assertRaises(IngestionError) as error: run_extraction(self.root, self.config)
        self.assertEqual(error.exception.code, "SOURCE_INTEGRITY")
        self.assertFalse((self.root / "artifacts").exists())
    def test_jsonl_unicode_separators_are_string_data_not_record_boundaries(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("knowledge_runner_regression", ROOT / "scripts/prepare_knowledge_corpus.py")
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        expected = [{"text": "one\u0085two\u2028three\u2029four"}, {"text": "next record"}]
        path = self.root / "unicode-records.jsonl"
        path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in expected), encoding="utf-8")
        self.assertEqual(module.read_jsonl(path), expected)
    def test_manifest_tampering_rejected(self):
        self.write(self.config["public_manifest"], b"{}")
        with self.assertRaises(IngestionError) as error: load_sources(self.root, self.config)
        self.assertEqual(error.exception.code, "MANIFEST_INTEGRITY")
    def test_incomplete_receipt_rejected(self):
        self.receipts[0]["status"] = "failed"; self.commit()
        with self.assertRaises(IngestionError): load_sources(self.root, self.config)
    def test_unapproved_extra_source_and_production_mode_rejected(self):
        c = deepcopy(self.config); c["source_ids"].append("EXTRA")
        with self.assertRaises(IngestionError): load_sources(self.root, c)
        c = deepcopy(self.config); c["production_ingestion_approved"] = True
        with self.assertRaises(IngestionError): load_sources(self.root, c)
    def test_output_revision_is_not_overwritten(self):
        out = self.root / self.config["output_directory"]; out.mkdir(parents=True)
        with self.assertRaises(IngestionError) as error: run_extraction(self.root, self.config)
        self.assertEqual(error.exception.code, "OUTPUT_EXISTS")
    def test_traversal_and_absolute_paths_rejected(self):
        for path in ["../outside", "C:\\outside\\file", "/absolute", "..\\outside"]:
            with self.assertRaises(IngestionError): contained(self.root, path)
    def test_review_gates_and_content_hash_are_explicit(self):
        raw = b"text"; s = source(raw)
        b = make_block(s, 1, "paragraph", "Text \ue000", {"format": "html"})
        self.assertFalse(b["production_ingestion_approved"]); self.assertFalse(b["embedding_eligible"])
        self.assertIn("PRIVATE_USE_GLYPH", b["review_flags"])
        self.assertEqual(b["content_sha256"], sha256(b["text"].encode()))
    def test_report_escapes_extracted_markup(self):
        raw = b'# Scope\n<script>alert("bad")</script>\n'
        s = source(raw, fmt="markdown"); blocks, diag = extract_markdown(s, raw)
        document = document_record(s, blocks, diag)
        rendered = quality_html({"summary": {}}, [document], blocks)
        self.assertNotIn('<script>alert("bad")</script>', rendered)
        self.assertIn("&lt;script&gt;", rendered)

if __name__ == "__main__":
    unittest.main()
