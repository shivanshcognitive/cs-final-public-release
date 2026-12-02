"""Local filesystem exercise of controller collection/recovery; no Drive or models."""
from pathlib import Path
import json,hashlib,shutil
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
def main():
    package=ROOT/"notebooks/colab/v3-research-dataset-split"
    book=json.loads((package/"00_environment_and_persistence.ipynb").read_text())
    source=next("".join(c["source"]).split("\n",1)[1] for c in book["cells"] if "".join(c["source"]).startswith("%%chainshield_file .replication/controller.py"))
    sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
    namespace={"__name__":"controller_fixture","CONTROLLER_SHA":hashlib.sha256(source.encode()).hexdigest(),"IMPLEMENTATION_SHA256":hashlib.sha256(source.encode()).hexdigest()}
    exec(compile(source,"<controller fixture>","exec"),namespace)
    base=ROOT/".tmp"/("colab_controller_check_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    base.resolve().relative_to((ROOT/".tmp").resolve());base.mkdir(parents=True)
    runtime=namespace["Replica"].__new__(namespace["Replica"])
    runtime.root=base/"runtime";runtime.control=base/"control";runtime.mirror=base/"mirror"
    runtime.sources={};runtime._hash_cache={};runtime._active_process=None;runtime.run_dir=runtime.root/".replication/runs"
    runtime.root.mkdir();runtime.control.mkdir();runtime.mirror.mkdir()
    def write(relative,value):
        p=runtime.root/relative;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(value) if isinstance(value,dict) else value,encoding="utf-8");return p
    blob=write("data/processed/research-v2/paired_v2/control/dataco/canonical.csv","synthetic preparation fixture")
    manifest=write("data/processed/research-v2/paired_v2/preparation-manifest.json",{"file_sha256":{"control/dataco/canonical.csv":sha(blob)}})
    write("data/processed/research-v2/paired_v2/completion.json",{"manifest_sha256":sha(manifest)})
    stats=write("artifacts/research-v2/eda/fixture/dataset-profiles.json",{"synthetic":True})
    write("artifacts/research-v2/eda/fixture/completion.json",{"file_sha256":{"dataset-profiles.json":sha(stats)}})
    figure=write("artifacts/research-v2/eda/fixture/figures_v2/figure.png","synthetic figure bytes")
    write("artifacts/research-v2/eda/fixture/visualization-completion-v2.json",{"file_sha256":{"figures_v2/figure.png":sha(figure)}})
    write("artifacts/research-v2/search/dataco/task/candidate.json",{"status":"success","synthetic":True})
    stage_blob=write("data/processed/research-v2/dataset_stages/dataco/control/dataco/canonical.csv","synthetic independent dataset")
    stage_manifest=write("data/processed/research-v2/dataset_stages/dataco/preparation-manifest.json",{"file_sha256":{"control/dataco/canonical.csv":sha(stage_blob)}})
    write("data/processed/research-v2/dataset_stages/dataco/completion.json",{"manifest_sha256":sha(stage_manifest)})
    committed=runtime.collect_committed()
    assert len(committed)==11
    for name,record in committed.items():runtime.copy_verified(runtime.root/name,runtime.mirror/name,record["sha256"])
    (runtime.control/"workspace-index.json").write_text(json.dumps({"implementation_sha256":namespace["IMPLEMENTATION_SHA256"],"files":committed}))
    original=runtime.root;runtime.root=base/"restored";runtime.root.mkdir();runtime.restore()
    for name,record in committed.items():assert sha(runtime.root/name)==record["sha256"]
    runtime.root=original;figure.write_text("tampered fixture bytes changed size")
    try:runtime.collect_committed()
    except ValueError:pass
    else:raise AssertionError("Tampering was not detected")
    report={"kind":"synthetic local controller check","committed_files":len(committed),"collection_restore_and_tamper_detection":"passed","hosted_drive_execution":False,"fixture_root":base.relative_to(ROOT).as_posix()}
    (package/"persistence-check.json").write_text(json.dumps(report,indent=2)+"\n")
    print("Eleven synthetic research files collected/restored; tampering rejected. Actual hosted Drive recovery remains unverified.")
if __name__=="__main__":main()
