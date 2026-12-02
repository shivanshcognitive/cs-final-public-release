"""Offline extraction of whitelisted source snapshots, with explicit review gates."""
from __future__ import annotations
from collections import Counter
from datetime import datetime, timezone
from html import escape
from html.parser import HTMLParser
import importlib.metadata as metadata
import json
import logging
from pathlib import Path
import re
from urllib.parse import quote, urljoin, urlsplit
from .schemas import SCHEMA_VERSION, IngestionError, contained, make_block, sha256

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
SKIP = {"script", "style", "nav", "header", "footer", "form", "svg", "iframe", "noscript"}
EXPECTED_PUBLIC = {f"LOG-{i:02d}" for i in range(1, 10)} | {"IFRC-01", "IFRC-02", "IFRC-03", "WB-01"}
EXPECTED_INTERNAL = {f"CS-P{i:02d}" for i in range(1, 8)}

def utc():
    return datetime.now(timezone.utc).isoformat()

class Node:
    def __init__(self, tag, attrs=None, line=0, path="/document"):
        self.tag, self.attrs, self.line, self.path = tag, attrs or {}, line, path
        self.children = []

class Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]
    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1]
        n = 1 + sum(isinstance(c, Node) and c.tag == tag for c in parent.children)
        node = Node(tag, dict(attrs), self.getpos()[0], parent.path + f"/{tag}[{n}]")
        parent.children.append(node)
        if tag not in VOID: self.stack.append(node)
    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID: self.handle_endtag(tag)
    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break
    def handle_data(self, data):
        self.stack[-1].children.append(data)

def nodes(node):
    yield node
    for child in node.children:
        if isinstance(child, Node): yield from nodes(child)

def node_text(node, skip=()):
    if isinstance(node, str): return node
    if node.tag in SKIP or node.tag in skip: return ""
    if node.tag == "br": return "\n"
    return "".join(node_text(c, skip) + ("\n" if isinstance(c, Node) and c.tag in {"p", "li", "tr", "div"} else "")
                   for c in node.children)

def compact(value):
    return " ".join(value.split())

def locator_html(source, node):
    anchor = node.attrs.get("id")
    return {
        "format": "html", "source_path": source["path"], "source_line": node.line,
        "dom_path": node.path, "anchor": anchor,
        "url": source.get("url", "") + ("#" + quote(anchor, safe="-_.:") if anchor else ""),
    }

def table_structure(node):
    rows, complex_spans = [], False
    nested = any(n.tag == "table" and n is not node for n in nodes(node))
    for row in (n for n in nodes(node) if n.tag == "tr"):
        cells = []
        for cell in (c for c in row.children if isinstance(c, Node) and c.tag in {"td", "th"}):
            span = {}
            for key in ("rowspan", "colspan"):
                try: span[key] = int(cell.attrs.get(key, "1"))
                except ValueError: span[key] = None
                if span[key] != 1: complex_spans = True
            cells.append({"text": compact(node_text(cell)), "is_header": cell.tag == "th", **span})
        if cells: rows.append(cells)
    return {"rows": rows, "complex_spans": complex_spans, "nested_table": nested,
            "grid_expansion_performed": False, "layout_acceptance": "review_required"}

def extract_html(source, raw):
    text = raw.decode("utf-8", errors="strict")
    tree = Tree()
    tree.feed(text)
    bodies = [n for n in nodes(tree.root) if "field--name-field-text" in n.attrs.get("class", "").split()]
    if len(bodies) != 1:
        raise IngestionError("HTML_MAIN_CONTENT_AMBIGUOUS", "Expected exactly one approved LOG content field")
    body = bodies[0]
    blocks, headings = [], []
    def emit(kind, value, node, extra=(), structure=None):
        value = value.strip()
        if value:
            blocks.append(make_block(source, len(blocks) + 1, kind, value, locator_html(source, node),
                                     [v for _, v in headings], extra, structure))
    def walk(node):
        if node.tag in SKIP or node.tag == "img": return
        if node.tag == "table":
            struct = table_structure(node)
            value = "\n".join(" | ".join(c["text"] for c in row) for row in struct["rows"])
            flags = ["TABLE_LAYOUT_REVIEW"]
            if struct["complex_spans"]: flags.append("TABLE_SPANS_PRESERVED_NOT_EXPANDED")
            if struct["nested_table"]: flags.append("NESTED_TABLE_REVIEW")
            emit("table", value, node, flags, struct)
            return
        if re.fullmatch(r"h[1-6]", node.tag):
            level = int(node.tag[1])
            value = compact(node_text(node))
            while headings and headings[-1][0] >= level: headings.pop()
            if value: headings.append((level, value))
            emit("heading", value, node)
            return
        if node.tag in {"p", "pre", "blockquote", "li", "dt", "dd"}:
            value = node_text(node, {"ul", "ol"}) if node.tag == "li" else node_text(node)
            value = value if node.tag == "pre" else compact(value)
            flags = ["ATTRIBUTED_QUOTE_REVIEW"] if node.tag == "blockquote" else []
            emit("code" if node.tag == "pre" else "list_item" if node.tag == "li" else "paragraph", value, node, flags)
            if node.tag == "li":
                for child in node.children:
                    if isinstance(child, Node) and child.tag in {"ul", "ol"}: walk(child)
            return
        for child in node.children:
            if isinstance(child, Node): walk(child)
            elif child.strip(): emit("text", compact(child), node, ["INLINE_CONTAINER_TEXT_REVIEW"])
    walk(body)
    if not blocks: raise IngestionError("HTML_EMPTY", "The selected content field has no text")
    images = [n for n in nodes(body) if n.tag == "img"]
    links = []
    excluded_schemes = 0
    for n in nodes(body):
        if n.tag != "a" or not n.attrs.get("href"): continue
        target = urljoin(source.get("url", ""), n.attrs["href"])
        parsed = urlsplit(target)
        if parsed.scheme in {"http", "https"} and not parsed.username and not parsed.password:
            links.append({"text": compact(node_text(n)), "url": target, "followed": False})
        else: excluded_schemes += 1
    return blocks, {
        "format": "html", "main_content_selector": ".field--name-field-text", "main_content_matches": 1,
        "navigation_scripts_styles_excluded": True, "table_blocks": sum(b["kind"] == "table" for b in blocks),
        "image_elements_excluded": len(images), "linked_resources": links,
        "unsafe_or_nonweb_link_count": excluded_schemes,
        "image_note": "Images/diagrams were not downloaded, transcribed or automatically treated as approved text.",
        "text_acceptance": "review_required",
    }

def extract_markdown(source, raw):
    text = raw.decode("utf-8-sig", errors="strict")
    lines = text.splitlines()
    blocks, headings = [], []
    start, pending, fence = None, [], None
    def emit(kind, value, first, last):
        if value.strip():
            locator = {"format": "markdown", "source_path": source["path"], "line_start": first, "line_end": last}
            flags = ["CODE_IS_DATA_NOT_EXECUTED"] if kind == "code" else []
            blocks.append(make_block(source, len(blocks) + 1, kind, value, locator,
                                     [v for _, v in headings], flags))
    def flush(last):
        nonlocal start, pending
        if pending: emit("paragraph", "\n".join(pending), start, last)
        pending, start = [], None
    for i, line in enumerate(lines, 1):
        marker = re.match(r"^\s*(\x60{3,}|~{3,})", line)
        if fence:
            pending.append(line)
            if marker and marker.group(1)[0] == fence[0] and len(marker.group(1)) >= len(fence):
                emit("code", "\n".join(pending), start, i)
                pending, start, fence = [], None, None
            continue
        if marker:
            flush(i - 1); fence = marker.group(1); start = i; pending = [line]; continue
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            flush(i - 1)
            level, title = len(heading.group(1)), heading.group(2)
            while headings and headings[-1][0] >= level: headings.pop()
            headings.append((level, title)); emit("heading", title, i, i)
        elif not line.strip(): flush(i - 1)
        else:
            if start is None: start = i
            pending.append(line)
    if fence:
        raise IngestionError("MARKDOWN_UNCLOSED_FENCE", "Unclosed code fence; do not infer text/code boundaries")
    flush(len(lines))
    if not blocks: raise IngestionError("MARKDOWN_EMPTY", "No Markdown blocks extracted")
    return blocks, {"format": "markdown", "lines": len(lines), "code_executed": False,
                    "text_acceptance": "review_required", "source_design_boundary_preserved": True}

class ParserWarnings(logging.Handler):
    def __init__(self):
        super().__init__()
        self.counts, self.examples = Counter(), []
    def emit(self, record):
        message = record.getMessage()
        key = "OPTIONAL_FONTTOOLS_MISSING" if "fontTools" in message else message.split("\n", 1)[0][:140]
        self.counts[key] += 1
        if len(self.examples) < 8 and key not in self.examples: self.examples.append(key)

def classify_empty_page(page, reader):
    from pypdf.generic import ContentStream
    stream = page.get_contents()
    if stream is None: return "blank_no_content", {}
    counts = Counter(op.decode("ascii", errors="replace") for _, op in ContentStream(stream, reader).operations)
    text_ops = {"Tj", "TJ", "'", '"'}
    paint_ops = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "sh"}
    if text_ops.intersection(counts): return "text_operators_but_no_extracted_text", dict(counts)
    if "Do" in counts or "BI" in counts: return "image_or_form_without_extractable_text", dict(counts)
    if paint_ops.intersection(counts): return "vector_content_without_extractable_text", dict(counts)
    return "apparently_blank_markup_only", dict(counts)

def extract_pdf(source, raw):
    from pypdf import PdfReader
    import io
    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted: raise IngestionError("PDF_ENCRYPTED", "Encrypted source requires review")
    labels = reader.page_labels
    blocks, pages = [], []
    capture = ParserWarnings()
    logger = logging.getLogger("pypdf")
    handlers, propagate = logger.handlers[:], logger.propagate
    logger.handlers, logger.propagate = [capture], False
    try:
        for i, page in enumerate(reader.pages):
            before = dict(capture.counts)
            text = page.extract_text(extraction_mode="plain") or ""
            label = labels[i] if i < len(labels) else None
            row = {"pdf_page": i + 1, "page_label": label, "characters": len(text),
                   "review_flags": [], "text_present": bool(text.strip())}
            if text.strip():
                locator = {"format": "pdf", "source_path": source["path"], "pdf_page": i + 1,
                           "page_label": label, "text_extraction": "pypdf_plain",
                           "section_heading": None, "coordinates": None}
                blocks.append(make_block(source, len(blocks) + 1, "pdf_page", text, locator,
                                         flags=["PDF_READING_ORDER_AND_TABLE_REVIEW"]))
                row["content_classification"] = "text_extracted_layout_not_accepted"
                if len(text.strip()) < 40: row["review_flags"].append("SHORT_PAGE_TEXT")
            else:
                kind, ops = classify_empty_page(page, reader)
                row["content_classification"], row["content_operator_counts"] = kind, ops
                if not kind.startswith(("apparently_blank", "blank_no")):
                    row["review_flags"].append("NONEMPTY_PAGE_WITHOUT_EXTRACTABLE_TEXT")
            row["parser_warning_count"] = sum(capture.counts.values()) - sum(before.values())
            if row["parser_warning_count"]: row["review_flags"].append("PARSER_WARNING")
            row["replacement_glyph_count"] = text.count("\ufffd")
            row["private_use_glyph_count"] = sum(0xE000 <= ord(c) <= 0xF8FF for c in text)
            row["control_character_count"] = sum(ord(c) < 32 and c not in "\r\n\t" for c in text)
            if row["replacement_glyph_count"] or row["private_use_glyph_count"] or row["control_character_count"]:
                row["review_flags"].append("GLYPH_REVIEW")
            pages.append(row)
    finally:
        logger.handlers, logger.propagate = handlers, propagate
    if not blocks: raise IngestionError("PDF_NO_TEXT", "No extractable text; separate OCR review required")
    return blocks, {
        "format": "pdf", "parser": "pypdf", "parser_version": metadata.version("pypdf"),
        "fonttools_version": metadata.version("fonttools"), "pdf_pages": len(reader.pages),
        "pages": pages, "parser_warning_counts": dict(capture.counts),
        "parser_warning_examples": capture.examples, "ocr_performed": False,
        "text_acceptance": "review_required", "table_extraction_claimed": False,
        "layout_note": "Page text retained with PDF number and page label; no reliable table/column reconstruction or inferred section headings claimed.",
    }

def read_bound_json(root, relative, expected):
    path = contained(root, relative)
    raw = path.read_bytes()
    if sha256(raw) != expected:
        raise IngestionError("MANIFEST_INTEGRITY", "Bound manifest/receipt hash differs: " + relative)
    return json.loads(raw.decode("utf-8-sig"))

def load_sources(root, config):
    if config.get("mode") != "research_extraction_only" or config.get("production_ingestion_approved") is not False:
        raise IngestionError("MODE_INVALID", "This stage cannot authorize production ingestion")
    public = read_bound_json(root, config["public_manifest"], config["public_manifest_sha256"])
    receipts = read_bound_json(root, config["public_receipts"], config["public_receipts_sha256"])
    catalog = read_bound_json(root, config["internal_catalog"], config["internal_catalog_sha256"])
    if receipts["manifest_sha256"] != config["public_manifest_sha256"]:
        raise IngestionError("RECEIPT_BINDING", "Acquisition receipt/manifest binding differs")
    if len(receipts["sources"]) != 13 or {s["document_id"] for s in receipts["sources"]} != EXPECTED_PUBLIC:
        raise IngestionError("RECEIPT_BINDING", "Unexpected acquisition receipt source set")
    saved = {s["document_id"]: s for s in receipts["sources"]}
    public_sources, internal_sources = public["sources"], catalog["project_sources"]
    if len(public_sources) != 13 or {s["document_id"] for s in public_sources} != EXPECTED_PUBLIC:
        raise IngestionError("SOURCE_SET", "Expected the 13 explicitly approved public source entries")
    if len(internal_sources) != 7 or {s["document_id"] for s in internal_sources} != EXPECTED_INTERNAL:
        raise IngestionError("SOURCE_SET", "Expected seven draft project references")
    sources = []
    for item in public_sources:
        spec = dict(item)
        receipt = saved.get(spec["document_id"], {})
        if receipt.get("status") != "acquired_not_ingestion_approved" or receipt.get("path") != spec["path"] or receipt.get("url") != spec["url"]:
            raise IngestionError("ACQUISITION_INCOMPLETE", "Missing or mismatched acquisition receipt")
        spec["sha256"] = receipt["sha256"]
        sources.append(spec)
    for item in internal_sources:
        spec = dict(item)
        spec["format"] = "markdown"
        sources.append(spec)
    if set(s["document_id"] for s in sources) != set(config["source_ids"]) or len(config["source_ids"]) != 20:
        raise IngestionError("SOURCE_SET", "Configuration does not match the explicit 20-source whitelist")
    for source in sources:
        path = contained(root, source["path"])
        if not (source["path"].startswith("knowledge/sources/") or source["path"] == "docs/application-services.md"):
            raise IngestionError("SOURCE_PATH", "Only approved reference paths may be processed")
        if source.get("production_ingestion_approved") is not False:
            raise IngestionError("SOURCE_APPROVAL", "Unexpected change to draft approval boundary")
        if sha256(path.read_bytes()) != source["sha256"]:
            raise IngestionError("SOURCE_INTEGRITY", "Source hash differs: " + source["document_id"])
        for evidence in source.get("evidence", []):
            if sha256(contained(root, evidence["path"]).read_bytes()) != evidence["sha256"]:
                raise IngestionError("EVIDENCE_INTEGRITY", "Internal reference evidence differs")
    return sources

def document_record(source, blocks, diagnostics):
    flags = ["SOURCE_PERMISSION_SCOPE_AND_CONTENT_REVIEW_PENDING"]
    if source["document_id"] == "IFRC-01": flags.append("RIGHTS_NOTICE_DISCREPANCY")
    if source["source_kind"] == "project_design": flags.append("PLANNED_CAPABILITY_NOT_IMPLEMENTATION_EVIDENCE")
    return {
        "schema_version": SCHEMA_VERSION, "document_id": source["document_id"], "title": source["title"],
        "source_path": source["path"], "source_sha256": source["sha256"], "source_kind": source["source_kind"],
        "publisher": source.get("publisher", source.get("authority")), "url": source.get("url"),
        "parent_publication_id": source.get("parent_publication_id"),
        "publication_year": source.get("publication_year"), "rights": source["rights"],
        "source_version": source.get("version", source["sha256"]),
        "dataset_scope": source.get("dataset_scope", []),
        "source_review_status": source["review_status"], "review_flags": flags,
        "geographic_scope": source.get("geographic_scope", source.get("scope_note")),
        "status": "extracted_review_required", "block_count": len(blocks),
        "extracted_characters": sum(len(b["text"]) for b in blocks),
        "production_ingestion_approved": False, "embedding_eligible": False,
        "diagnostics": diagnostics,
    }

def quality_html(report, documents, blocks):
    out = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ChainShield extraction quality</title>',
           '<style>body{font:16px/1.6 system-ui,sans-serif;max-width:1200px;margin:32px auto;padding:0 24px;color:#183047}table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid #ccd7e2;padding:10px;text-align:left;vertical-align:top}th{background:#e8f0f7}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f7fa;padding:16px}details{margin:16px 0}h2{margin-top:36px}.warning{padding:16px;background:#fff3ce}</style><main>',
           '<h1>Knowledge extraction quality review</h1>',
           '<p class="warning">Research extraction only. No source/block is accepted for production, embedding or retrieval. No embeddings, index, OCR or LLM calls were performed.</p>',
           '<p>' + escape(json.dumps(report["summary"], ensure_ascii=False)) + '</p>',
           '<p>Source entries are not independent-publication counts. PDF text is page-level plain extraction; table order, columns, figures and meaning require review. Printed labels are reported separately from PDF page numbers.</p>',
           '<table><tr><th>ID</th><th>Title</th><th>Blocks</th><th>Text characters</th><th>Status</th></tr>']
    for d in documents:
        out.append('<tr><td><a href="#' + escape(d["document_id"]) + '">' + escape(d["document_id"]) + '</a></td><td>' + escape(d["title"]) + '</td><td>' + str(d["block_count"]) + '</td><td>' + str(d["extracted_characters"]) + '</td><td>' + escape(d["status"]) + '</td></tr>')
    out.append('</table>')
    for d in documents:
        out.append('<h2 id="' + escape(d["document_id"]) + '">' + escape(d["document_id"] + ' ? ' + d["title"]) + '</h2>')
        out.append('<p>Source SHA-256: ' + escape(d["source_sha256"]) + '</p><p>' + escape('; '.join(d["review_flags"])) + '</p>')
        diag = d["diagnostics"]
        if diag["format"] == "pdf":
            out.append('<p>Parser warnings: ' + escape(json.dumps(diag["parser_warning_counts"])) + '. OCR: not performed. Tables/reading order: not accepted.</p>')
            flagged = [p for p in diag["pages"] if p["review_flags"] or not p["text_present"]]
            out.append('<details><summary>Page quality and empty/nontext pages (' + str(len(flagged)) + ')</summary><pre>' + escape(json.dumps(flagged, indent=2, ensure_ascii=False)) + '</pre></details>')
        elif diag["format"] == "html":
            out.append('<p>Main-content matches: ' + str(diag["main_content_matches"]) + '; table blocks: ' + str(diag["table_blocks"]) + '; excluded image elements: ' + str(diag["image_elements_excluded"]) + '. Linked files were not followed.</p>')
        examples = [b for b in blocks if b["document_id"] == d["document_id"]]
        selected = examples[:3]
        for candidate in examples:
            if candidate["kind"] == "table" and candidate not in selected: selected.append(candidate); break
        for b in selected:
            out.append('<details><summary>' + escape(b["kind"] + ' ? ' + b["block_id"]) + '</summary><pre>' + escape(json.dumps(b["locator"], ensure_ascii=False)) + '\n\n' + escape(b["text"][:5000]) + '</pre><p>' + escape('; '.join(b["review_flags"])) + '</p></details>')
        out.append('<details><summary>Full document diagnostics</summary><pre>' + escape(json.dumps(diag, indent=2, ensure_ascii=False)) + '</pre></details>')
    out.append('<h2>Next acceptance checks</h2><p>Review source/component permissions and geography, PDF columns/tables/glyphs and vector-only pages, HTML attributed quotations/figures and complex spans. Review gold evidence separately. The 40 draft evaluation questions were not processed as knowledge. Sources with unresolved rights remain excluded from any future index.</p></main></html>')
    return "\n".join(out)

def run_extraction(root, config, config_path=None):
    root = Path(root).resolve()
    sources = load_sources(root, config)
    output = contained(root, config["output_directory"])
    if output != (root / "artifacts/knowledge/ingestion-v1").resolve():
        raise IngestionError("OUTPUT_PATH", "Only the approved ingestion-v1 output directory is supported")
    if output.exists():
        raise IngestionError("OUTPUT_EXISTS", "Preserve existing evidence; choose a separately approved revision instead")
    started = utc()
    documents, blocks = [], []
    for i, source in enumerate(sources, 1):
        print(f'[{i:02d}/20] Extracting {source["document_id"]}', flush=True)
        raw = contained(root, source["path"]).read_bytes()
        if sha256(raw) != source["sha256"]:
            raise IngestionError("SOURCE_INTEGRITY", "Source changed after preflight")
        extractor = {"html": extract_html, "pdf": extract_pdf, "markdown": extract_markdown}[source["format"]]
        extracted, diagnostics = extractor(source, raw)
        document = document_record(source, extracted, diagnostics)
        documents.append(document); blocks.extend(extracted)
        warnings = sum(diagnostics.get("parser_warning_counts", {}).values())
        print(f'  {len(extracted)} blocks; parser warnings={warnings}; review required', flush=True)
    ids = [b["block_id"] for b in blocks]
    if len(ids) != len(set(ids)): raise IngestionError("BLOCK_ID_COLLISION", "Extracted block IDs are not unique")
    pdfs = [d for d in documents if d["diagnostics"]["format"] == "pdf"]
    summary = {
        "source_entries": len(documents), "public_entries": 13, "external_parent_publications": 5,
        "internal_project_references": 7, "source_kinds": dict(Counter(d["source_kind"] for d in documents)),
        "extracted_blocks": len(blocks), "extracted_characters": sum(len(b["text"]) for b in blocks),
        "pdf_pages": sum(d["diagnostics"]["pdf_pages"] for d in pdfs),
        "pdf_warning_count": sum(sum(d["diagnostics"]["parser_warning_counts"].values()) for d in pdfs),
        "html_table_blocks": sum(d["diagnostics"].get("table_blocks", 0) for d in documents),
        "all_documents_require_review": True, "production_approved_blocks": 0,
        "token_chunks_created": False, "embedding_weights_downloaded": False,
        "index_built": False, "OCR_performed": False, "LLM_calls": False,
        "distinct_document_target_met": False,
    }
    report = {"schema_version": SCHEMA_VERSION, "stage": "research_extraction_only", "started_at_utc": started,
              "completed_at_utc": utc(), "summary": summary,
              "configuration": config, "configuration_path": config_path,
              "document_status": {d["document_id"]: d["status"] for d in documents},
              "quality_acceptance": "pending_review"}
    environment = {name: metadata.version(name) for name in
                   ["pypdf", "fonttools", "sentence-transformers", "faiss-cpu", "langchain-core", "numpy", "pandas", "scikit-learn", "joblib", "torch", "transformers", "safetensors"]}
    output.mkdir(parents=True, exist_ok=False)
    files = {
        "documents.jsonl": "".join(json.dumps(d, ensure_ascii=False, allow_nan=False) + "\n" for d in documents),
        "blocks.jsonl": "".join(json.dumps(b, ensure_ascii=False, allow_nan=False) + "\n" for b in blocks),
        "quality-report.json": json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        "quality-report.html": quality_html(report, documents, blocks),
        "environment.json": json.dumps(environment, indent=2) + "\n",
    }
    for name, text in files.items(): (output / name).write_text(text, encoding="utf-8")
    code_files = [Path(__file__), Path(__file__).with_name("schemas.py"), Path(__file__).with_name("__init__.py"),
                  root / "scripts/prepare_knowledge_corpus.py"]
    completion = {"schema_version": SCHEMA_VERSION, "status": "extraction_complete_acceptance_pending",
                  "completed_at_utc": utc(), "summary": summary,
                  "source_sha256": {d["document_id"]: d["source_sha256"] for d in documents},
                  "output_sha256": {name: sha256((output / name).read_bytes()) for name in files},
                  "code_sha256": {p.relative_to(root).as_posix(): sha256(p.read_bytes()) for p in code_files},
                  "configuration_sha256": sha256(contained(root, config_path).read_bytes()) if config_path else None,
                  "no_network_requests": True}
    (output / "completion.json").write_text(json.dumps(completion, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return completion
