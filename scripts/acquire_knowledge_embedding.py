"""Download only the explicitly approved embedding assets, or verify them offline."""
from pathlib import Path
import argparse
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from chainshield.knowledge.embeddings import acquire_assets, verify_assets

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if args.verify_only:
        _, plan, structure = verify_assets(ROOT)
        print("Verified", len(plan["files"]), "embedding assets offline;", structure)
    else:
        result = acquire_assets(ROOT)
        print("Acquired and hash-verified", len(result["files"]), "assets;", result["total_bytes"], "bytes")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
