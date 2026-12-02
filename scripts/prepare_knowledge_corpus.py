"""Extract approved local knowledge sources, or verify a completed extraction."""
from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from chainshield.knowledge import IngestionError, run_extraction, load_sources
from chainshield.knowledge.schemas import contained, sha256, make_block

def read_jsonl(path):
    """JSONL uses file newlines; Unicode separators inside strings are data."""
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

def verify(config, config_path):
    sources = load_sources(ROOT, config)
    output = contained(ROOT, config["output_directory"])
    completion = json.loads((output / "completion.json").read_text(encoding="utf-8"))
    if completion["configuration_sha256"] != sha256(contained(ROOT, config_path).read_bytes()):
        raise IngestionError("CONFIGURATION_CHANGED", "Configuration differs from completed extraction")
    for rel, expected in completion["code_sha256"].items():
        if sha256(contained(ROOT, rel).read_bytes()) != expected:
            raise IngestionError("CODE_CHANGED", "Extractor differs from recorded implementation")
    for rel, expected in completion.get("executed_code_snapshots", {}).items():
        if sha256(contained(ROOT, rel).read_bytes()) != expected:
            raise IngestionError("EXECUTION_SNAPSHOT_CHANGED", "Original executed source snapshot differs")
    for name, expected in completion["output_sha256"].items():
        if sha256(contained(output, name).read_bytes()) != expected:
            raise IngestionError("OUTPUT_CHANGED", "Extraction output hash differs: " + name)
    docs = read_jsonl(output / "documents.jsonl")
    blocks = read_jsonl(output / "blocks.jsonl")
    by_id = {s["document_id"]: s for s in sources}
    assert len(docs) == len(by_id) == 20
    assert {d["document_id"] for d in docs} == set(by_id)
    assert len({b["block_id"] for b in blocks}) == len(blocks)
    for d in docs:
        assert not d["production_ingestion_approved"] and not d["embedding_eligible"]
        assert d["source_sha256"] == by_id[d["document_id"]]["sha256"]
        assert d["block_count"] == sum(b["document_id"] == d["document_id"] for b in blocks)
    for b in blocks:
        source = by_id[b["document_id"]]
        expected = make_block(source, b["ordinal"], b["kind"], b["text"], b["locator"])
        assert b["source_sha256"] == source["sha256"]
        assert b["block_id"] == expected["block_id"] and b["content_sha256"] == expected["content_sha256"]
        assert b["production_ingestion_approved"] is False and b["embedding_eligible"] is False
    print("Verified extraction:", len(docs), "sources,", len(blocks), "stable blocks; all source/output/code hashes match.")
    print("No network requests, writes, embeddings, index or LLM calls.")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="configs/knowledge/ingestion.v1.json")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    config_path = contained(ROOT, args.config)
    if config_path != (ROOT / "configs/knowledge/ingestion.v1.json").resolve():
        raise IngestionError("CONFIGURATION_PATH", "Only the approved ingestion-v1 configuration is supported")
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    if args.verify_only:
        verify(config, args.config)
    else:
        result = run_extraction(ROOT, config, args.config)
        print(json.dumps(result["summary"], indent=2))
        print("Report:", ROOT / config["output_directory"] / "quality-report.html")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except IngestionError as error:
        print(error.code + ": " + str(error), file=sys.stderr)
        raise SystemExit(1)
