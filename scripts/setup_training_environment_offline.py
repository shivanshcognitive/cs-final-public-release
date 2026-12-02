"""Create an independent project-2 training environment from verified workspace packages."""
from pathlib import Path
import hashlib,json,os,subprocess,sys,time
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
def sha(p):
    h=hashlib.sha256()
    with Path(p).open("rb") as f:
        for b in iter(lambda:f.read(1048576),b""):h.update(b)
    return h.hexdigest()
def main():
    started=time.perf_counter();target=ROOT/".venv-training"
    if target.exists():raise FileExistsError("Inspect existing environment before reuse")
    sources=[ROOT.parent/"project-1/.venv/Lib/site-packages",ROOT/".venv-analysis/Lib/site-packages"]
    mapping={};ignored=[]
    for source in sources:
        for path in sorted(source.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix==".pyc":continue
            relative=path.relative_to(source).as_posix()
            if relative in mapping:
                previous=mapping[relative]
                if sha(previous)!=sha(path):
                    if relative.endswith(".dist-info/RECORD"):ignored.append(relative);continue
                    raise ValueError("Offline package collision: "+relative)
            else:mapping[relative]=path
    print("Verified offline package merge:",len(mapping),"files",flush=True)
    subprocess.run([sys.executable,"-B","-m","venv","--without-pip",str(target)],check=True)
    records=[]
    for index,(name,source) in enumerate(mapping.items(),1):
        destination=target/"Lib/site-packages"/name;destination.parent.mkdir(parents=True,exist_ok=True)
        import shutil
        shutil.copyfile(source,destination)
        digest=sha(source)
        if sha(destination)!=digest:raise ValueError("Copied package changed: "+name)
        records.append({"file":name,"sha256":digest})
        if index%2000==0:print("Copied/verified",index,"package files",flush=True)
    python=target/"Scripts/python.exe";env=os.environ.copy()
    env.update(CUDA_VISIBLE_DEVICES="-1",PYTHONDONTWRITEBYTECODE="1",PIP_CONFIG_FILE=os.devnull,OMP_NUM_THREADS="2",MKL_NUM_THREADS="2")
    subprocess.run([str(python),"-B","-m","pip","check"],env=env,check=True)
    probe="""import json,sys,importlib.metadata,torch,numpy,pandas,sklearn,xgboost,transformers,matplotlib
torch.set_num_threads(2)
assert all('project-1' not in p for p in sys.path),sys.path
print(json.dumps({'python':sys.version,'prefix':sys.prefix,'sys_path':sys.path,'torch_cuda_build':torch.version.cuda,'torch_threads':torch.get_num_threads(),'libraries':{n:importlib.metadata.version(n) for n in ['numpy','pandas','scikit-learn','xgboost','torch','transformers','matplotlib']}}))
"""
    evidence=json.loads(subprocess.check_output([str(python),"-B","-c",probe],env=env,text=True))
    freeze=subprocess.check_output([str(python),"-B","-m","pip","freeze"],env=env,text=True)
    (ROOT/"requirements-training-resolved.txt").write_text(freeze,encoding="utf-8")
    manifest=ROOT/"docs/research-v2/training-environment-files.json"
    manifest.write_text(json.dumps(records,indent=2)+"\n")
    record={"created_at_utc":datetime.now(timezone.utc).isoformat(),"method":"Independent byte-verified copies of existing workspace packages; no download or global changes",
        "environment":target.relative_to(ROOT).as_posix(),"files":len(records),"record_file_collisions_retained_from_primary":ignored,
        "file_manifest_sha256":sha(manifest),"wall_seconds":time.perf_counter()-started,"probe":evidence,"pip_check":"passed","network_requests":False,"model_training":False}
    (ROOT/"docs/research-v2/training-environment.json").write_text(json.dumps(record,indent=2)+"\n")
    print("Independent offline CPU training environment verified.",flush=True)
if __name__=="__main__":main()
