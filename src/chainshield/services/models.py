"""Application-owned registry with freeze-bound loading and a thread-safe cache."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path,PureWindowsPath
from threading import RLock
from copy import deepcopy
import hashlib,importlib.metadata,json,io
import joblib
from .types import ServiceFault
from .calibration import validate_map

def sha256(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def signature(path):
    s=path.stat();return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

@dataclass(frozen=True)
class _Bundle:
    entry: dict
    model: object
    metadata: dict
    calibration: dict
    classes: list
    provenance: dict
    files: tuple
    signatures: tuple

class ModelRegistry:
    """Only trusted locally trained artifacts referenced by the application config."""
    def __init__(self,root,registry_path="configs/research-v2/deployment-registry.json"):
        self.root=Path(root).resolve();self._lock=RLock();self._cache={}
        self.registry_path=self._path(registry_path)
        try:
            self._registry_digest=sha256(self.registry_path)
            registry=json.loads(self.registry_path.read_text(encoding="utf-8"))
            self.freeze_path=self._path(registry["freeze_path"])
            self.freeze_sha256=registry["freeze_sha256"]
            if sha256(self.freeze_path)!=self.freeze_sha256:raise ServiceFault("REGISTRY_INTEGRITY_ERROR","Frozen registry checksum differs")
            frozen=json.loads(self.freeze_path.read_text(encoding="utf-8"))
            if registry["models"]!=frozen["models"] or registry["review_policy"]!=frozen["review_policy"]:raise ServiceFault("REGISTRY_INTEGRITY_ERROR","Application registry differs from frozen choices")
            entries=registry["models"]
            if not entries or len({x["id"] for x in entries})!=len(entries):raise ValueError("Invalid model IDs")
            self._entries={x["id"]:deepcopy(x) for x in entries}
            self._policy=deepcopy(frozen["review_policy"])
            threshold=self._policy["confidence_threshold"]
            if isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or not 0<=threshold<=1:raise ValueError("Invalid review threshold")
            self._bound={self._key(self._path(k)):v for k,v in frozen["file_sha256"].items()}
            for entry in entries:
                for p in (self._path(entry["model_path"]),self._path(entry["calibration_path"]),self._path(self._key(self._path(entry["model_path"]).parent/"metadata.json"))):
                    if self._key(p) not in self._bound:raise ServiceFault("REGISTRY_INTEGRITY_ERROR","A service artifact is not bound by the freeze")
        except ServiceFault:raise
        except (OSError,ValueError,KeyError,TypeError) as e:raise ServiceFault("REGISTRY_INVALID","The application model registry is missing or invalid") from e

    def _path(self,value):
        if not isinstance(value,str) or not value:raise ServiceFault("REGISTRY_PATH_INVALID","Artifact paths must be project-relative")
        normalized=value.replace("\\","/")
        if Path(normalized).is_absolute() or PureWindowsPath(value).drive:raise ServiceFault("REGISTRY_PATH_INVALID","Absolute artifact paths are not allowed")
        target=(self.root/normalized).resolve()
        try:target.relative_to(self.root)
        except ValueError as e:raise ServiceFault("REGISTRY_PATH_INVALID","Artifact path leaves the project root") from e
        return target

    def _key(self,path):return path.relative_to(self.root).as_posix()
    @property
    def review_policy(self):return deepcopy(self._policy)
    @property
    def model_ids(self):return tuple(self._entries)

    def _check_registry(self):
        try:
            if sha256(self.registry_path)!=self._registry_digest or sha256(self.freeze_path)!=self.freeze_sha256:
                self._cache.clear();raise ServiceFault("REGISTRY_INTEGRITY_ERROR","Registry or frozen policy changed; reload only after an approved review")
        except OSError as e:
            self._cache.clear();raise ServiceFault("REGISTRY_MISSING","Registry or freeze file is unavailable") from e

    def _get(self,model_id,force_verify=False):
        with self._lock:
            self._check_registry()
            if not isinstance(model_id,str) or model_id not in self._entries:raise ServiceFault("MODEL_UNKNOWN","Requested model ID is not registered")
            entry=self._entries[model_id]
            files=(self._path(entry["model_path"]),self._path(self._key(self._path(entry["model_path"]).parent/"metadata.json")),self._path(entry["calibration_path"]))
            try:
                signs=tuple(signature(p) for p in files)
                cached=self._cache.get(model_id)
                if cached and signs==cached.signatures and not force_verify:return cached
                payloads=tuple(p.read_bytes() for p in files)
                for p,payload in zip(files,payloads):
                    if hashlib.sha256(payload).hexdigest()!=self._bound[self._key(p)]:
                        self._cache.pop(model_id,None);raise ServiceFault("MODEL_INTEGRITY_ERROR","Saved model, metadata or calibration checksum differs")
                if cached:
                    bundle=_Bundle(cached.entry,cached.model,cached.metadata,cached.calibration,cached.classes,cached.provenance,files,signs)
                    self._cache[model_id]=bundle;return bundle
                metadata=json.loads(payloads[1].decode("utf-8"));calibration=json.loads(payloads[2].decode("utf-8"))
                if metadata["dataset"]!=entry["dataset"] or metadata["task"]!=entry["task"]:raise ServiceFault("MODEL_INTEGRITY_ERROR","Artifact task does not match registry")
                for name in ("numpy","pandas","scikit-learn","joblib"):
                    expected=metadata.get("libraries",{}).get(name)
                    if expected and importlib.metadata.version(name)!=expected:raise ServiceFault("ENVIRONMENT_MISMATCH","Use the resolved training environment to load these saved models",fields=(name,))
                # Hashes establish consistency, not safety of untrusted pickle uploads.
                model=joblib.load(io.BytesIO(payloads[0]))
                classes=model.classes_.tolist()
                if classes!=metadata["classes"]:raise ServiceFault("MODEL_INTEGRITY_ERROR","Saved estimator class order differs")
                validate_map(calibration,classes)
                provenance={"freeze_sha256":self.freeze_sha256,"model_sha256":self._bound[self._key(files[0])],"metadata_sha256":self._bound[self._key(files[1])],"calibration_sha256":self._bound[self._key(files[2])],"model_version":metadata["model_version"],"artifact_origin":"application-owned locally trained model"}
                bundle=_Bundle(deepcopy(entry),model,metadata,calibration,classes,provenance,files,signs);self._cache[model_id]=bundle;return bundle
            except ServiceFault:raise
            except FileNotFoundError as e:self._cache.pop(model_id,None);raise ServiceFault("MODEL_MISSING","A required saved artifact is unavailable") from e
            except (OSError,ValueError,KeyError,TypeError,AttributeError,importlib.metadata.PackageNotFoundError) as e:self._cache.pop(model_id,None);raise ServiceFault("MODEL_LOAD_FAILED","The saved artifact could not be loaded consistently") from e

            except Exception as e:self._cache.pop(model_id,None);raise ServiceFault("MODEL_LOAD_FAILED","Saved model deserialization failed") from e

    def describe(self,model_id):
        bundle=self._get(model_id)
        return {"model_id":model_id,"dataset":bundle.entry["dataset"],"task":bundle.entry["task"],"classes":list(bundle.classes),"model_version":bundle.metadata["model_version"],"calibration_method":bundle.calibration["method"],"always_review_labels":list(bundle.entry.get("always_review_labels",[])),"provenance":deepcopy(bundle.provenance)}

    def health(self,verify_artifacts=True):
        result=[]
        for model_id in self.model_ids:
            try:self._get(model_id,force_verify=verify_artifacts);result.append({"model_id":model_id,"status":"ready"})
            except ServiceFault as e:result.append({"model_id":model_id,"status":"error","code":e.code,"message":e.message})
        return {"status":"ready" if all(x["status"]=="ready" for x in result) else "error","models":result,"cached_models":len(self._cache),"freeze_sha256":self.freeze_sha256,"verification":"Full hash verification" if verify_artifacts else "Verified load / cached signature check"}

    def clear_cache(self):
        with self._lock:self._cache.clear()
