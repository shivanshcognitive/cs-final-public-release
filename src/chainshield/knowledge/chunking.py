"""Token-aware research chunks with character-level provenance and held-content gates."""
from __future__ import annotations
from collections import Counter
import json
from pathlib import Path
import re
from .schemas import IngestionError, contained, sha256
from .embeddings import REVISION

def read_jsonl(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

def token_length(tokenizer, text, special=True):
    return len(tokenizer(text, add_special_tokens=special, truncation=False, verbose=False)["input_ids"])

def load_chunk_inputs(root, config):
    if config.get("mode") != "research_chunk_candidates" or config.get("production_approved") is not False:
        raise IngestionError("CHUNK_MODE", "Only provisional research chunking is supported")
    if config["token_budgets"] != [160, 220] or config["overlap_tokens"] != 32 or config["model_revision"] != REVISION:
        raise IngestionError("CHUNK_PROTOCOL", "Unexpected chunk budgets, overlap or model revision")
    for relative, expected in config["input_sha256"].items():
        if sha256(contained(root, relative).read_bytes()) != expected:
            raise IngestionError("CHUNK_INPUT_HASH", "Chunk input differs: " + relative)
    review = json.loads(contained(root, config["review_path"]).read_text(encoding="utf-8"))
    blocks = read_jsonl(contained(root, config["blocks_path"]))
    documents = read_jsonl(contained(root, config["documents_path"]))
    by_id = {b["block_id"]: b for b in blocks}
    decisions = {d["block_id"]: d for d in review["block_decisions"]}
    if len(by_id) != 924 or len(decisions) != 924 or set(by_id) != set(decisions):
        raise IngestionError("CHUNK_SOURCE_SET", "Expected decisions for exactly 924 source blocks")
    docs = {d["document_id"]: d for d in documents}
    for document in documents:
        if sha256(contained(root, document["source_path"]).read_bytes()) != document["source_sha256"]:
            raise IngestionError("CHUNK_SOURCE_HASH", "Original source snapshot differs")
    selected = []
    for block in blocks:
        decision = decisions[block["block_id"]]
        if block["content_sha256"] != sha256(block["text"].encode("utf-8")) or decision["content_sha256"] != block["content_sha256"]:
            raise IngestionError("CHUNK_CONTENT_HASH", "Block content differs from review")
        if decision["source_sha256"] != block["source_sha256"] or docs[block["document_id"]]["source_sha256"] != block["source_sha256"]:
            raise IngestionError("CHUNK_PROVENANCE", "Block/source hash mismatch")
        if decision["candidate_for_research_chunking"]:
            if decision["status"] != "provisional_research_candidate" or block["kind"] not in {"paragraph", "list_item", "text"}:
                raise IngestionError("CHUNK_ELIGIBILITY", "Unsupported research candidate type")
            if block["document_id"].startswith(("IFRC", "WB")):
                raise IngestionError("CHUNK_ELIGIBILITY", "Held PDF content cannot enter first research subset")
            selected.append(block["block_id"])
    if len(selected) != config["expected_candidate_blocks"] or len(selected) != 249:
        raise IngestionError("CHUNK_CANDIDATES", "Expected exactly the reviewed 249 prose candidates")
    return documents, blocks, decisions

def preamble_excerpt(block):
    text = block["text"]
    cuts = list(re.finditer(r"[.!?]\s+", text))
    start = cuts[-1].end() if cuts else 0
    return {"block_id": block["block_id"], "char_start": start, "char_end": len(text),
            "text": text[start:]}

def build_groups(documents, blocks, decisions):
    docs = {d["document_id"]: d for d in documents}
    groups, pending, context, active_key = [], [], None, None
    def flush():
        nonlocal pending, context, active_key
        if pending:
            text, spans, position = "", [], 0
            for block in pending:
                if text: text += "\n\n"; position += 2
                start = position
                text += block["text"]; position += len(block["text"])
                spans.append({"block_id": block["block_id"], "start": start, "end": position})
            source = pending[0]
            identity = json.dumps([source["document_id"], source["section_path"],
                                   [b["block_id"] for b in pending], context], sort_keys=True)
            groups.append({"group_id": sha256(identity.encode())[:24], "document": docs[source["document_id"]],
                           "section_path": source["section_path"], "text": text, "spans": spans,
                           "preamble": context, "source_blocks": [b["block_id"] for b in pending]})
        pending, context, active_key = [], None, None
    for block in blocks:
        decision = decisions[block["block_id"]]
        if not decision["candidate_for_research_chunking"]:
            flush()
            continue
        key = (block["document_id"], tuple(block["section_path"]))
        if active_key is not None and key != active_key: flush()
        introductory = block["kind"] == "paragraph" and block["text"].rstrip().endswith(":")
        if introductory:
            flush(); active_key = key; context = preamble_excerpt(block); pending = [block]
        elif context is not None and pending and block["kind"] != "list_item":
            flush(); active_key = key; pending = [block]
        else:
            active_key = key; pending.append(block)
    flush()
    return groups

def make_prefix(group):
    document = group["document"]
    section = " / ".join(group["section_path"])
    role = "Planned project design; not implemented capability" if document["source_kind"] == "project_design" else (
        "Internal project record" if document["source_kind"] == "project_record" else "General humanitarian guidance")
    value = "Title: " + document["title"] + "\nScope: " + role + "\n"
    if section: value += "Section: " + section + "\n"
    if group["preamble"] and group["preamble"]["text"]:
        value += "Context: " + group["preamble"]["text"] + "\n"
    return value + "\n"

def chunk_group(group, tokenizer, budget, overlap, runtime_limit, protocol_hash):
    if not 0 <= overlap < budget <= runtime_limit:
        raise IngestionError("CHUNK_BUDGET", "Invalid overlap/budget/runtime limit")
    prefix = make_prefix(group)
    prefix_tokens = token_length(tokenizer, prefix)
    if prefix_tokens >= budget - 1:
        raise IngestionError("CHUNK_PREFIX", "Title/section/context leaves no body capacity; review instead of truncating")
    text = group["text"]
    encoded = tokenizer(text, add_special_tokens=False, truncation=False, return_offsets_mapping=True, verbose=False)
    ids, offsets = encoded["input_ids"], encoded["offset_mapping"]
    if not ids: raise IngestionError("CHUNK_EMPTY", "Candidate group contains no tokenizer tokens")
    pieces = tokenizer.convert_ids_to_tokens(ids)
    start, previous_end = 0, 0
    result = []
    while start < len(ids):
        end = min(len(ids), start + budget - prefix_tokens)
        # Prefer whole-word endings rather than cutting a continuation wordpiece.
        while end < len(ids) and end > start + 1 and pieces[end].startswith("##"): end -= 1
        a = 0 if start == 0 else offsets[start][0]
        while end > start:
            z = len(text) if end == len(ids) else offsets[end][0]
            body = text[a:z]
            value = prefix + body
            count = token_length(tokenizer, value)
            if count <= budget: break
            end -= 1
        if end <= start or z <= a:
            raise IngestionError("CHUNK_PROGRESS", "Cannot fit text without losing source coverage")
        spans = []
        for span in group["spans"]:
            left, right = max(a, span["start"]), min(z, span["end"])
            if left < right:
                spans.append({"block_id": span["block_id"], "source_char_start": left - span["start"],
                              "source_char_end": right - span["start"], "body_char_start": left - a,
                              "body_char_end": right - a})
        identity = json.dumps([protocol_hash, budget, group["group_id"], a, z, value], ensure_ascii=False)
        document = group["document"]
        result.append({
            "schema_version": 1, "chunk_id": document["document_id"] + ":" + sha256(identity.encode())[:24],
            "token_budget": budget, "actual_input_tokens": count, "runtime_max_tokens": runtime_limit,
            "prefix_tokens_including_special_tokens": prefix_tokens,
            "overlap_target_source_tokens": overlap,
            "overlap_with_previous_source_tokens": max(0, previous_end - start) if result else 0,
            "document_id": document["document_id"], "source_sha256": document["source_sha256"],
            "source_kind": document["source_kind"], "parent_publication_id": document.get("parent_publication_id"),
            "rights": document["rights"], "scope": document.get("geographic_scope"),
            "section_path": group["section_path"], "group_id": group["group_id"],
            "group_char_start": a, "group_char_end": z, "source_spans": spans,
            "prefix": prefix, "preamble_source_span": group["preamble"], "body": body,
            "embedding_input": value, "embedding_input_sha256": sha256(value.encode("utf-8")),
            "model_revision": REVISION, "protocol_sha256": protocol_hash,
            "truncated": False, "production_approved": False, "research_candidate_only": True,
            "review_note": "Provisional source subset; corpus coverage, source acceptance and retrieval evaluation remain incomplete",
        })
        if end == len(ids): break
        previous_end = end
        following = max(start + 1, end - overlap)
        while following > start + 1 and pieces[following].startswith("##"): following -= 1
        if following >= end: following = end
        start = following
    return result

def verify_chunks(chunks, blocks, decisions, tokenizer, budget, runtime_limit):
    by_id = {b["block_id"]: b for b in blocks}
    expected = {bid for bid, d in decisions.items() if d["candidate_for_research_chunking"]}
    coverage = {bid: [] for bid in expected}
    if len({c["chunk_id"] for c in chunks}) != len(chunks):
        raise IngestionError("CHUNK_IDS", "Chunk IDs are not unique")
    for chunk in chunks:
        actual = token_length(tokenizer, chunk["embedding_input"])
        if actual != chunk["actual_input_tokens"] or actual > budget or budget > runtime_limit:
            raise IngestionError("CHUNK_TOKENS", "Actual token budget violated")
        if chunk["embedding_input"] != chunk["prefix"] + chunk["body"]:
            raise IngestionError("CHUNK_TEXT", "Embedding input/prefix/body mismatch")
        if sha256(chunk["embedding_input"].encode()) != chunk["embedding_input_sha256"]:
            raise IngestionError("CHUNK_HASH", "Embedding input hash differs")
        if chunk["truncated"] is not False or chunk["production_approved"] is not False:
            raise IngestionError("CHUNK_STATE", "Unexpected truncation/approval")
        for span in chunk["source_spans"]:
            bid = span["block_id"]
            if bid not in expected:
                raise IngestionError("CHUNK_HELD_CONTENT", "Held/context-only content included in chunk body")
            block = by_id[bid]
            a, z = span["source_char_start"], span["source_char_end"]
            ca, cz = span["body_char_start"], span["body_char_end"]
            if not 0 <= a < z <= len(block["text"]) or not 0 <= ca < cz <= len(chunk["body"]):
                raise IngestionError("CHUNK_SPAN", "Invalid source/body character span")
            if block["text"][a:z] != chunk["body"][ca:cz]:
                raise IngestionError("CHUNK_SPAN", "Source/body text does not resolve exactly")
            if block["document_id"] != chunk["document_id"] or block["source_sha256"] != chunk["source_sha256"]:
                raise IngestionError("CHUNK_PROVENANCE", "Chunk mixes documents or source versions")
            coverage[bid].append((a, z))
        preamble = chunk.get("preamble_source_span")
        if preamble:
            if preamble["block_id"] not in expected:
                raise IngestionError("CHUNK_CONTEXT", "Context came from held content")
            original = by_id[preamble["block_id"]]["text"]
            if original[preamble["char_start"]:preamble["char_end"]] != preamble["text"]:
                raise IngestionError("CHUNK_CONTEXT", "Context excerpt is not traceable")
    for bid, intervals in coverage.items():
        stop = 0
        for a, z in sorted(intervals):
            if a > stop:
                raise IngestionError("CHUNK_COVERAGE", "Gap in candidate block character coverage")
            stop = max(stop, z)
        if stop != len(by_id[bid]["text"]):
            raise IngestionError("CHUNK_COVERAGE", "Candidate block not completely represented")
    return {"chunks": len(chunks), "source_blocks_covered": len(coverage), "character_coverage_complete": True,
            "max_actual_tokens": max(c["actual_input_tokens"] for c in chunks),
            "min_actual_tokens": min(c["actual_input_tokens"] for c in chunks),
            "max_prefix_tokens": max(c["prefix_tokens_including_special_tokens"] for c in chunks),
            "max_overlap_source_tokens": max(c["overlap_with_previous_source_tokens"] for c in chunks),
            "min_overlap_source_tokens_nonzero": min((c["overlap_with_previous_source_tokens"] for c in chunks if c["overlap_with_previous_source_tokens"]), default=0),
            "truncated_chunks": 0, "held_body_blocks": 0}

def prepare_chunks(documents, blocks, decisions, tokenizer, config, protocol_hash, runtime_limit):
    groups = build_groups(documents, blocks, decisions)
    variants, diagnostics = {}, {}
    for budget in config["token_budgets"]:
        chunks = []
        for group in groups:
            chunks.extend(chunk_group(group, tokenizer, budget, config["overlap_tokens"], runtime_limit, protocol_hash))
        diagnostics[str(budget)] = verify_chunks(chunks, blocks, decisions, tokenizer, budget, runtime_limit)
        variants[budget] = chunks
    return variants, {"group_count": len(groups), "variants": diagnostics,
                      "selection_note": "160/220 are comparison candidates; neither is selected using final/held-out results",
                      "overlap_note": "Target 32 source tokens; whole-word adjustments may increase overlap, actual counts reported",
                      "all_source_blocks_review_only": True, "index_built": False, "LLM_calls": False}
