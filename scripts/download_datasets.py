"""Download only the explicitly selected ChainShield research inputs.

Uses the standard library, pins source versions, verifies upstream integrity,
and refuses to overwrite existing datasets, partial files, or manifests.
No archive extraction, dependency installation, training, or automatic retry.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REVISION = "10a5626ba112ab9c50369c473a2062bcf205d708"
USER_AGENT = "ChainShield-Academic-Capstone/0.1"
EVENTS = (
    "california_wildfires", "hurricane_harvey", "hurricane_irma",
    "hurricane_maria", "iraq_iran_earthquake", "mexico_earthquake",
    "srilanka_floods",
)
MENDELEY = {
    "dataco": {
        "dataset": "8gx2fvg2k6", "version": 5,
        "files": {
            "DataCoSupplyChainDataset.csv": (
                95910149,
                "fa6d022ed437155e1a2f0378710602848703c8a7f203f7ff5d77805bf8480aa6",
            ),
            "DescriptionDataCoSupplyChain.csv": (
                3444,
                "9828e34669bd6d77e3b4463364cc44a5d52446b5e246fc258758cfe592566c4b",
            ),
        },
    },
    "india_nepal": {
        "dataset": "psv6b4zy9f", "version": 1,
        "files": {
            "dataset.zip": (
                2618917,
                "17f7ee65d3f7b1151cc4affdc1527d5d598725ba01b3d0f955c5440dd39f501d",
            ),
        },
    },
}


def now():
    return datetime.now(timezone.utc).isoformat()


def metadata(url):
    """Read bounded JSON metadata into memory, without caching to disk."""
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as response:
        data = response.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError("Unexpectedly large metadata response")
    return json.loads(data.decode("utf-8"))


def within_root(relative):
    target = (ROOT / relative).resolve()
    target.relative_to(ROOT)
    return target


def public_url(url):
    """Avoid persisting signed CDN query parameters."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def mendeley_plan(key):
    spec = MENDELEY[key]
    dataset, version = spec["dataset"], spec["version"]
    listing = metadata(
        f"https://data.mendeley.com/public-api/datasets/{dataset}"
        f"/files?folder_id=root&version={version}"
    )
    if not isinstance(listing, list):
        raise ValueError("Expected a Mendeley file listing")
    plan = []
    for filename, (size, checksum) in spec["files"].items():
        matches = [item for item in listing if item.get("filename") == filename]
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one source file: {filename}")
        details = matches[0]["content_details"]
        if details["size"] != size or details["sha256_hash"] != checksum:
            raise ValueError(f"Source metadata changed: {filename}")
        url = details["download_url"]
        if urlsplit(url).scheme != "https" or urlsplit(url).hostname != "data.mendeley.com":
            raise ValueError("Unexpected Mendeley download URL")
        plan.append({
            "relative_path": f"data/raw/{key}/{filename}",
            "url": url, "expected_bytes": size,
            "upstream_sha256": checksum, "upstream_git_blob_sha1": None,
        })
    return {
        "dataset_id": key,
        "source_url": f"https://data.mendeley.com/datasets/{dataset}/{version}",
        "source_revision": str(version),
        "published_license": "CC BY 4.0",
        "license_basis": "Published dataset landing page verified during access review",
        "files": plan,
    }


def crisismmd_plan():
    api = f"https://huggingface.co/api/datasets/QCRI/CrisisMMD/tree/{REVISION}"
    desired = {"README.md", "licenses_by-nc-sa_4.0_legalcode.txt"}
    desired.update(f"{task}/{split}.json"
                   for task in ("informative", "humanitarian")
                   for split in ("train", "dev", "test"))
    desired.update(f"files_individual_events/{event}_final_data.tsv" for event in EVENTS)
    entries = []
    for directory in ("", "informative", "humanitarian", "files_individual_events"):
        url = api + ("/" + directory if directory else "")
        listing = metadata(url)
        if not isinstance(listing, list):
            raise ValueError("Expected a Hugging Face file listing")
        entries.extend(item for item in listing
                       if item.get("type") == "file" and item.get("path") in desired)
    by_path = {item["path"]: item for item in entries}
    if set(by_path) != desired or len(entries) != len(desired):
        raise ValueError("Pinned CrisisMMD snapshot is missing or duplicating selected files")
    plan = []
    for name in sorted(desired):
        item = by_path[name]
        size = item["size"]
        if not isinstance(size, int) or not 0 < size < 10_000_000:
            raise ValueError(f"Unexpected CrisisMMD file size: {name}")
        lfs = item.get("lfs")
        sha256 = lfs["oid"] if lfs else None
        git_blob = None if lfs else item["oid"]
        if lfs and lfs["size"] != size:
            raise ValueError("Inconsistent LFS file size")
        plan.append({
            "relative_path": "data/raw/crisismmd/" + name,
            "url": f"https://huggingface.co/datasets/QCRI/CrisisMMD/resolve/"
                   f"{REVISION}/{quote(name, safe='/')}",
            "expected_bytes": size,
            "upstream_sha256": sha256,
            "upstream_git_blob_sha1": git_blob,
        })
    return {
        "dataset_id": "crisismmd",
        "source_url": "https://huggingface.co/datasets/QCRI/CrisisMMD",
        "source_revision": REVISION,
        "published_license": "CC BY-NC-SA 4.0",
        "license_basis": "Repository metadata and included license text; retain source restrictions",
        "excluded": ["data_image/", "damage/"],
        "files": plan,
    }


def preflight(plans):
    """Check every destination before making any local changes."""
    targets = []
    for plan in plans:
        targets.append(within_root(f"data/manifests/{plan['dataset_id']}.json"))
        for item in plan["files"]:
            target = within_root(item["relative_path"])
            targets.extend((target, target.with_name(target.name + ".partial")))
    if len(set(targets)) != len(targets):
        raise ValueError("Duplicate destinations in acquisition plan")
    for target in targets:
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target.relative_to(ROOT)}")


def download(item):
    target = within_root(item["relative_path"])
    partial = target.with_name(target.name + ".partial")
    target.parent.mkdir(parents=True, exist_ok=True)
    expected = item["expected_bytes"]
    sha256 = hashlib.sha256()
    blob = hashlib.sha1()
    blob.update(f"blob {expected}\0".encode("ascii"))
    started = now()
    count = 0
    progress_mark = 0
    print(f"Downloading {item['relative_path']} ({expected:,} bytes)", flush=True)
    request = Request(item["url"], headers={
        "User-Agent": USER_AGENT, "Accept-Encoding": "identity",
    })
    # Exclusive creation protects existing data. A failed partial is retained
    # for inspection; reruns stop rather than delete or silently replace it.
    with urlopen(request, timeout=60) as response, partial.open("xb") as handle:
        if response.status != 200:
            raise ValueError(f"Unexpected download status: {response.status}")
        length = response.headers.get("Content-Length")
        if length is not None and int(length) != expected:
            raise ValueError("HTTP Content-Length differs from source metadata")
        while chunk := response.read(1024 * 1024):
            count += len(chunk)
            if count > expected:
                raise ValueError("Transfer exceeds expected source size")
            handle.write(chunk)
            sha256.update(chunk)
            blob.update(chunk)
            if count - progress_mark >= 8 * 1024 * 1024:
                print(f"  {count:,} / {expected:,} bytes", flush=True)
                progress_mark = count
        final_source = public_url(response.url)
    if count != expected:
        raise ValueError(f"Incomplete transfer: expected {expected}, received {count}")
    digest = sha256.hexdigest()
    if item["upstream_sha256"] and digest != item["upstream_sha256"]:
        raise ValueError("SHA-256 differs from the upstream checksum")
    if item["upstream_git_blob_sha1"] and blob.hexdigest() != item["upstream_git_blob_sha1"]:
        raise ValueError("Git blob digest differs from the pinned repository")
    # Recheck before rename; Windows rename refuses an existing target.
    if target.exists():
        raise FileExistsError("Destination appeared during download")
    partial.rename(target)
    print(f"Verified {item['relative_path']}", flush=True)
    return {
        "file": item["relative_path"],
        "bytes": count, "sha256": digest,
        "upstream_sha256": item["upstream_sha256"],
        "upstream_git_blob_sha1": item["upstream_git_blob_sha1"],
        "integrity_check": "sha256" if item["upstream_sha256"] else "git_blob_sha1",
        "source_url": item["url"],
        "resolved_download_url_without_query": final_source,
        "acquired_at_utc": started,
        "verified_at_utc": now(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True,
                        choices=("all", "dataco", "india_nepal", "crisismmd"))
    args = parser.parse_args()
    if not (ROOT / "pyproject.toml").is_file():
        raise ValueError("Run from the approved project checkout")
    selected = ["dataco", "india_nepal", "crisismmd"] if args.dataset == "all" else [args.dataset]
    plans = [crisismmd_plan() if key == "crisismmd" else mendeley_plan(key)
             for key in selected]
    preflight(plans)
    total = sum(item["expected_bytes"] for plan in plans for item in plan["files"])
    print(f"Selected {sum(len(p['files']) for p in plans)} files; {total:,} bytes", flush=True)
    for plan in plans:
        results = [download(item) for item in plan["files"]]
        manifest = {key: value for key, value in plan.items() if key != "files"}
        manifest.update({
            "schema_version": 1, "status": "downloaded_and_integrity_verified",
            "created_at_utc": now(), "files": results,
            "file_count": len(results),
            "total_bytes": sum(item["bytes"] for item in results),
            "archive_extracted": False if plan["dataset_id"] == "india_nepal" else None,
            "limitations": [
                "Integrity verification does not validate labels, licensing interpretations, or model suitability.",
                "No preprocessing, model training, or archive extraction performed.",
            ],
        })
        target = within_root(f"data/manifests/{plan['dataset_id']}.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        print(f"Manifest saved: {target.relative_to(ROOT)}", flush=True)
    print("Acquisition complete; all selected files passed integrity checks.", flush=True)


if __name__ == "__main__":
    main()
