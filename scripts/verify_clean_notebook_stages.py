"""Offline validation: each dataset runs with only its own modules installed; D is separate."""
from pathlib import Path
import json,hashlib,os,subprocess,shutil,sys,time
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/"notebooks/colab/v3-research-clean"
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def main():
    books={p.name:json.loads(p.read_text(encoding="utf-8")) for p in PACKAGE.glob("*.ipynb")}
    files={};by_stage={}
    for name,b in books.items():
        stage=name.split("_",1)[0];by_stage[stage]=[]
        for c in b["cells"]:
            s="".join(c["source"])
            if s.startswith("%%chainshield_file "):
                h,body=s.split("\n",1);path=h.split(" ",1)[1];files[path]=body;by_stage[stage].append(path)
    base=ROOT/".tmp"/("clean_notebook_validation_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"));base.mkdir()
    env=os.environ.copy();env.update(PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1",MPLBACKEND="module://matplotlib_inline.backend_inline",CUDA_VISIBLE_DEVICES="-1",HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",TOKENIZERS_PARALLELISM="false",OMP_NUM_THREADS="2",MKL_NUM_THREADS="2")
    python=ROOT/".venv-training/Scripts/python.exe"
    def install(work,stages):
        for stage in stages:
            for name in by_stage[stage]:
                p=work/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(files[name],encoding="utf-8",newline="\n")
        (work/".tmp").mkdir(exist_ok=True);(work/"docs").mkdir(exist_ok=True)
    def execute(work,args):
        environment={**env,"TEMP":str(work/".tmp"),"TMP":str(work/".tmp"),"TMPDIR":str(work/".tmp")}
        result=subprocess.run([str(python),"-B"]+args,cwd=work,env=environment,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
        with (base/"execution.log").open("a",encoding="utf-8") as f:f.write("\n"+str(work)+" "+repr(args)+"\n"+result.stdout)
        if result.returncode:raise RuntimeError(result.stdout[-5000:])
        return result.stdout
    results=[];roots={}
    for dataset,stage,panels in (("dataco","02A",5),("india_nepal","02B",12),("crisismmd","02C",16)):
        work=base/dataset;work.mkdir();install(work,["00",stage]);roots[dataset]=work
        for other in ("dataco","india_nepal","crisismmd"):
            if other!=dataset:assert not (work/"src/chainshield/data"/(other+".py")).exists()
        shutil.copytree(ROOT/"data/raw"/dataset,work/"data/raw"/dataset)
        target=work/"data/manifests"/(dataset+".json");target.parent.mkdir(parents=True);shutil.copyfile(ROOT/"data/manifests"/(dataset+".json"),target)
        if dataset!="dataco":
            source=ROOT/"artifacts/neural/pretrained/distilbert";assets=work/"artifacts/research-v2/tokenizer/distilbert";assets.mkdir(parents=True)
            manifest=json.loads((source/"manifest.json").read_text());manifest["files"]=[x for x in manifest["files"] if x["file"]!="model.safetensors"]
            for item in manifest["files"]:shutil.copyfile(source/item["file"],assets/item["file"])
            (assets/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
        print("ISOLATED",dataset,"prepare: no other dataset modules present",flush=True)
        execute(work,["scripts/dataset_research_workflow.py","prepare","--dataset",dataset])
        execute(work,["scripts/dataset_research_workflow.py","eda","--dataset",dataset])
        preparation=work/"data/processed/research-v2/dataset_stages"/dataset;record=json.loads((preparation/"preparation-manifest.json").read_text())
        for name,digest in record["file_sha256"].items():
            if not name.endswith("quality.json"):assert sha(ROOT/"data/processed/research-v2/paired_v2"/name)==digest,name
        count=sum(len(json.loads(p.read_text())["panels"]) for p in (work/"artifacts/research-v2/eda").glob("*/visualization-completion-v2.json"))
        assert count==panels,(dataset,count)
        results.append({"dataset":dataset,"no_other_dataset_modules_installed":True,"canonical_splits_labels_provenance_match":True,"rendered_panels":count})
        print("PASSED",dataset,count,"panels",flush=True)
    combined=base/"handoff";combined.mkdir();install(combined,["00","02D"])
    try:execute(combined,["scripts/cross_dataset_handoff.py"])
    except RuntimeError:pass
    else:raise AssertionError("Handoff accepted missing datasets")
    for dataset,work in roots.items():
        shutil.copytree(work/"data/processed/research-v2/dataset_stages"/dataset,combined/"data/processed/research-v2/dataset_stages"/dataset)
        for d in (work/"artifacts/research-v2/eda").iterdir():shutil.copytree(d,combined/"artifacts/research-v2/eda"/d.name)
        shutil.copyfile(work/"docs"/("dataset-readiness-"+dataset+".md"),combined/"docs"/("dataset-readiness-"+dataset+".md"))
    execute(combined,["scripts/cross_dataset_handoff.py"])
    for dataset in roots:assert not (combined/"src/chainshield/data"/(dataset+".py")).exists()
    install(combined,[stage for stage in by_stage if stage not in ("00","02A","02B","02C","02D")])
    for dataset,stage in (("dataco","02A"),("india_nepal","02B"),("crisismmd","02C")):install(combined,[stage])
    output=execute(combined,["-m","unittest","discover","-s","tests","-v"])
    print(output[-300:],flush=True)
    report={"validated_at_utc":datetime.now(timezone.utc).isoformat(),"isolated_datasets":results,"handoff_separate_without_dataset_readers":True,"missing_input_gate":True,"fixture_checks":"passed","backend_contamination_tested":True,"validation_root":base.relative_to(ROOT).as_posix(),"hosted_colab_execution_verified":False,"research_model_training":False}
    (PACKAGE/"isolated-stage-validation.json").write_text(json.dumps(report,indent=2)+"\n")
    print("All isolated dataset stages, separate handoff and fixture checks passed.",flush=True)
if __name__=="__main__":main()
