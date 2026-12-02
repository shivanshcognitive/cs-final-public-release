"""Pinned embedding assets and CPU inference; no query-time downloads."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import ssl
import urllib.parse
import urllib.request
import certifi
from .schemas import IngestionError, contained, sha256

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODEL_RELATIVE = "knowledge/models/all-MiniLM-L6-v2/" + REVISION
EXPECTED_FILES = {"1_Pooling/config.json", "README.md", "config.json", "config_sentence_transformers.json",
                  "model.safetensors", "modules.json", "sentence_bert_config.json", "special_tokens_map.json",
                  "tokenizer.json", "tokenizer_config.json", "vocab.txt"}
ALLOWED_MODULES = {"sentence_transformers.models.Transformer", "sentence_transformers.models.Pooling",
                   "sentence_transformers.models.Normalize"}

def utc():
    return datetime.now(timezone.utc).isoformat()

def git_blob_sha1(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()

def check_asset(data, spec):
    if len(data) != spec["bytes"]:
        raise IngestionError("ASSET_SIZE", "Embedding asset byte count differs: " + spec["path"])
    if spec.get("sha256"):
        if sha256(data) != spec["sha256"]:
            raise IngestionError("ASSET_HASH", "Embedding asset SHA-256 differs: " + spec["path"])
    elif git_blob_sha1(data) != spec["git_blob_sha1"]:
        raise IngestionError("ASSET_HASH", "Embedding config/tokenizer Git blob hash differs: " + spec["path"])
    return sha256(data)

def validate_download_url(url):
    p = urllib.parse.urlsplit(url)
    host = p.hostname or ""
    good = host in {"huggingface.co", "cdn-lfs.huggingface.co", "cdn-lfs.hf.co", "cdn-lfs-us-1.hf.co"}
    good = good or host.endswith(".xethub.hf.co") or host.endswith(".cdn.hf.co")
    if p.scheme != "https" or not good or p.username or p.password or p.port not in (None, 443):
        raise IngestionError("DOWNLOAD_HOST", "Embedding redirect is outside approved HTTPS delivery hosts")
    return url

class ModelRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def load_embedding_plan(root):
    path = contained(root, "configs/knowledge/embedding-acquisition.v1.json")
    data = path.read_bytes()
    plan = json.loads(data.decode("utf-8-sig"))
    if plan["model"] != MODEL_ID or plan["revision"] != REVISION or plan["destination"] != MODEL_RELATIVE:
        raise IngestionError("MODEL_BINDING", "Unexpected embedding model/revision/destination")
    if not plan.get("user_download_approved") or plan.get("device") != "cpu":
        raise IngestionError("MODEL_APPROVAL", "Approved CPU acquisition binding missing")
    if len(plan["files"]) != 11 or {f["path"] for f in plan["files"]} != EXPECTED_FILES:
        raise IngestionError("MODEL_FILES", "Expected exactly the 11 approved model assets")
    if sum(f["bytes"] for f in plan["files"]) != 91578415:
        raise IngestionError("MODEL_SIZE", "Approved transfer size differs")
    proposal_raw = contained(root, plan["source_proposal"]).read_bytes()
    if sha256(proposal_raw) != plan["source_proposal_sha256"]:
        raise IngestionError("MODEL_PROPOSAL", "Reviewed inventory hash differs")
    proposal = json.loads(proposal_raw.decode("utf-8"))["embedding_acquisition_proposal"]
    if plan["files"] != proposal["files"]:
        raise IngestionError("MODEL_PROPOSAL", "Asset inventory differs from reviewed proposal")
    for spec in plan["files"]:
        contained(contained(root, MODEL_RELATIVE), spec["path"])
    return plan, sha256(data)

def validate_model_structure(directory):
    config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    if config.get("model_type") != "bert" or config.get("hidden_size") != 384:
        raise IngestionError("MODEL_ARCHITECTURE", "Unexpected encoder architecture")
    modules = json.loads((directory / "modules.json").read_text(encoding="utf-8"))
    if not modules or any(m.get("type") not in ALLOWED_MODULES for m in modules):
        raise IngestionError("MODEL_REMOTE_CODE", "Unexpected Sentence Transformers module type")
    for module in modules:
        if module.get("path"):
            contained(directory, module["path"])
    card = (directory / "README.md").read_text(encoding="utf-8")
    if "apache-2.0" not in card.lower():
        raise IngestionError("MODEL_LICENSE", "Expected model-card license declaration not found")
    return {"model_type": config["model_type"], "hidden_size": config["hidden_size"],
            "modules": [m["type"] for m in modules], "declared_license": "apache-2.0",
            "standalone_license_file_in_repository": False}

def acquire_assets(root):
    root = Path(root).resolve()
    plan, plan_hash = load_embedding_plan(root)
    directory = contained(root, MODEL_RELATIVE)
    directory.mkdir(parents=True, exist_ok=True)
    receipt_path = directory / "acquisition.json"
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    opener = urllib.request.build_opener(ModelRedirects(), urllib.request.HTTPSHandler(context=context))
    receipt = {"schema_version": 1, "model": MODEL_ID, "revision": REVISION,
               "manifest_sha256": plan_hash, "started_at_utc": utc(), "status": "in_progress",
               "device": "cpu", "files": [], "automatic_retries": 0,
               "certificate_verification": "system plus certifi roots; hostname verification enabled",
               "provider_calls": False, "classifier_training": False}
    for spec in plan["files"]:
        target = contained(directory, spec["path"])
        row = {"path": spec["path"], "bytes": spec["bytes"]}
        if target.exists():
            data = target.read_bytes()
            row.update(sha256=check_asset(data, spec), network_request=False)
            print("Verified existing", spec["path"], flush=True)
        else:
            url = "https://huggingface.co/" + MODEL_ID + "/resolve/" + REVISION + "/" + spec["path"]
            validate_download_url(url)
            print("Downloading", spec["path"], spec["bytes"], "bytes", flush=True)
            req = urllib.request.Request(url, headers={"User-Agent": "ChainShield-Academic-Capstone/1.0",
                                                       "Accept-Encoding": "identity"})
            with opener.open(req, timeout=90) as response:
                if response.status != 200:
                    raise IngestionError("ASSET_HTTP", "Unexpected model asset HTTP status")
                validate_download_url(response.geturl())
                parts, count = [], 0
                while True:
                    part = response.read(min(1024 * 1024, spec["bytes"] - count + 1))
                    if not part: break
                    count += len(part)
                    if count > spec["bytes"]:
                        raise IngestionError("ASSET_SIZE", "Response exceeds pinned asset size")
                    parts.append(part)
                data = b"".join(parts)
                final = urllib.parse.urlsplit(response.geturl())
                # Signed delivery queries are deliberately not recorded.
                row["delivery_host"] = final.hostname
            asset_hash = check_asset(data, spec)
            target.parent.mkdir(parents=True, exist_ok=True)
            staged = target.with_suffix(target.suffix + ".part")
            if staged.exists():
                raise IngestionError("ASSET_PARTIAL", "Uncommitted asset file exists; inspect before retry")
            staged.write_bytes(data)
            if sha256(staged.read_bytes()) != asset_hash:
                raise IngestionError("ASSET_WRITE", "Saved model asset hash differs")
            staged.replace(target)
            row.update(sha256=asset_hash, network_request=True)
        receipt["files"].append(row)
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    receipt.update(status="acquired_hash_verified", completed_at_utc=utc(), total_bytes=91578415,
                   structure=validate_model_structure(directory),
                   loading_smoke_test="pending_separate_offline_check")
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt

def verify_assets(root):
    root = Path(root).resolve()
    plan, plan_hash = load_embedding_plan(root)
    directory = contained(root, MODEL_RELATIVE)
    receipt = json.loads((directory / "acquisition.json").read_text(encoding="utf-8"))
    if receipt.get("status") != "acquired_hash_verified" or receipt["manifest_sha256"] != plan_hash:
        raise IngestionError("ASSET_RECEIPT", "Complete matching acquisition receipt required")
    if {x["path"] for x in receipt["files"]} != EXPECTED_FILES:
        raise IngestionError("ASSET_RECEIPT", "Receipt file set differs")
    rows = {x["path"]: x for x in receipt["files"]}
    for spec in plan["files"]:
        value = check_asset(contained(directory, spec["path"]).read_bytes(), spec)
        if rows[spec["path"]]["sha256"] != value:
            raise IngestionError("ASSET_RECEIPT", "Receipt hash differs")
    structure = validate_model_structure(directory)
    return directory, plan, structure

class LocalEmbeddingModel:
    """Fail closed on missing assets/oversized inputs; loading is local CPU only."""
    def __init__(self, root):
        from sentence_transformers import SentenceTransformer
        self.directory, self.plan, self.structure = verify_assets(root)
        self.model = SentenceTransformer(str(self.directory), device="cpu", trust_remote_code=False,
                                       local_files_only=True, model_kwargs={"use_safetensors": True},
                                       cache_folder=str(self.directory / ".cache"))
        self.tokenizer = self.model.tokenizer
        self.max_tokens = int(self.model.max_seq_length)
        self.dimension = int(self.model.get_sentence_embedding_dimension())
        if self.dimension != 384 or self.max_tokens != 256:
            raise IngestionError("MODEL_RUNTIME", "Runtime dimension/sequence limit differs from reviewed model")
        if str(self.model.device) != "cpu" or not self.tokenizer.is_fast:
            raise IngestionError("MODEL_RUNTIME", "CPU and fast tokenizer are required")
        self.model.eval()

    def token_count(self, text):
        return len(self.tokenizer(text, add_special_tokens=True, truncation=False)["input_ids"])

    def encode(self, texts):
        import numpy as np
        if not isinstance(texts, list) or not texts or any(not isinstance(t, str) or not t.strip() for t in texts):
            raise IngestionError("EMBEDDING_INPUT", "A nonempty list of nonempty strings is required")
        if any(self.token_count(t) > self.max_tokens for t in texts):
            raise IngestionError("EMBEDDING_TRUNCATION", "Oversized text rejected; no silent truncation")
        values = self.model.encode(texts, batch_size=8, show_progress_bar=False, prompt="",
                                   convert_to_numpy=True, precision="float32", device="cpu",
                                   normalize_embeddings=True)
        values = np.ascontiguousarray(values, dtype="float32")
        if values.shape != (len(texts), 384) or not np.isfinite(values).all():
            raise IngestionError("EMBEDDING_OUTPUT", "Invalid embedding dimensions/values")
        if not np.allclose(np.linalg.norm(values, axis=1), 1., atol=1e-5):
            raise IngestionError("EMBEDDING_OUTPUT", "Expected normalized embeddings")
        return values

    def describe(self):
        return {"model": MODEL_ID, "revision": REVISION, "dimension": self.dimension,
                "max_tokens_including_special_tokens": self.max_tokens, "device": "cpu",
                "local_files_only": True, "trust_remote_code": False, "safetensors": True,
                "versions": {p: metadata.version(p) for p in
                             ["sentence-transformers", "transformers", "tokenizers", "torch", "safetensors"]}}
