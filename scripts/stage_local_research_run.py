"""Freeze a fresh local CPU runtime equivalent to the delivered Colab implementation."""
from pathlib import Path
from datetime import datetime,timezone
import json,hashlib,shutil,subprocess
ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
    env=ROOT/".venv-training"
    evidence=json.loads((ROOT/"docs/research-v2/training-environment.json").read_text())
    if evidence["pip_check"]!="passed":raise ValueError("Training environment not verified")
    package=ROOT/"notebooks/colab/v3-research-dataset-split"
    manifest=json.loads((package/"replication-manifest.json").read_text())
    run_id="cpu_research_v2_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run=ROOT/"artifacts/research-v2/local_runs"/run_id;work=run/"workspace"
    work.mkdir(parents=True,exist_ok=False);(work/".tmp").mkdir();(work/"docs").mkdir()
    for notebook in sorted(package.glob("*.ipynb")):
        for c in json.loads(notebook.read_text(encoding="utf-8"))["cells"]:
            text="".join(c["source"])
            if not text.startswith("%%chainshield_file "):continue
            header,body=text.split("\n",1);name=header.split(" ",1)[1];body=body.rstrip("\n")+"\n"
            if hashlib.sha256(body.encode()).hexdigest()!=manifest["source_sha256"][name]:raise ValueError("Notebook implementation changed")
            if name.startswith(".replication/"):continue
            target=work/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(body,encoding="utf-8",newline="\n")
    # Freeze independently re-prepared, byte-equivalent datasets with current preparation provenance.
    source_code=ROOT/"src/chainshield/research/preparation.py"
    records={}
    for dataset in ("dataco","india_nepal","crisismmd"):
        source=ROOT/"data/processed/research-v2/dataset_split_validation"/dataset
        record=json.loads((source/"preparation-manifest.json").read_text())
        if record["preparation_code_sha256"]!=sha(source_code):raise ValueError("Preparation source snapshot differs")
        for name,digest in record["file_sha256"].items():
            if sha(source/name)!=digest:raise ValueError("Prepared data changed")
        records[dataset]=record
        for variant in ("control","url_mentions"):
            shutil.copytree(source/variant/dataset,work/"data/processed/research-v2/paired_v2"/variant/dataset)
        shutil.copytree(ROOT/"data/processed"/dataset,work/"data/processed"/dataset)
    provenance=work/"provenance";provenance.mkdir()
    shutil.copyfile(source_code,provenance/"preparation-source.py")
    (provenance/"prepared-inputs.json").write_text(json.dumps(records,indent=2)+"\n")
    assets=ROOT/"artifacts/neural/pretrained/distilbert";asset_record=json.loads((assets/"manifest.json").read_text())
    for item in asset_record["files"]:
        if sha(assets/item["file"])!=item["sha256"]:raise ValueError("Pinned model asset changed")
    shutil.copytree(assets,work/"artifacts/neural/pretrained/distilbert")
    subprocess.run(["powershell","-NoProfile","-Command","New-Item","-ItemType","Junction","-Path",str(work/".venv"),"-Target",str(env)],check=True,capture_output=True)
    shutil.copyfile(ROOT/"scripts/research_training_queue.py",run/"controller.py")
    def job(name,args,terminal):return {"id":name,"arguments":args,"terminal":terminal,"status":"pending"}
    jobs=[
        job("shipment-controls",["scripts/train_shipment_baselines.py"],"artifacts/baselines/shipment_summary.json"),
        job("shipment-candidates",["scripts/research_workflow.py","search-shipment"],"artifacts/research-v2/search/dataco/summary.json"),
        job("text-controls",["scripts/train_text_baselines.py"],"artifacts/baselines/text_summary.json"),
        job("text-candidates",["scripts/research_workflow.py","search-text"],"artifacts/research-v2/search/crisismmd/summary.json"),
        job("merge-baselines",["scripts/merge_baseline_results.py"],"artifacts/baselines/baseline_summary.json"),
        job("text-robustness",["scripts/audit_text_robustness.py"],"artifacts/baselines/robustness/summary.json"),
        job("classical-domain",["scripts/evaluate_generalization.py"],"artifacts/generalization/summary.json"),
        job("neural-screening",["scripts/train_neural.py","--task","screening","--phase","main"],"artifacts/neural/main/screening/main/completion.json"),
        job("neural-type",["scripts/train_neural.py","--task","disaster_type","--phase","main"],"artifacts/neural/main/disaster_type/main/completion.json"),
        job("neural-humanitarian",["scripts/train_neural.py","--task","humanitarian","--phase","main"],"artifacts/neural/main/humanitarian/main/completion.json"),
        job("neural-domain",["scripts/train_neural.py","--task","all","--phase","generalization"],"artifacts/neural/summary.json"),
        job("evaluation",["scripts/research_workflow.py","evaluation"],"artifacts/research-v2/evaluation/completion.json")]
    binding={"run_id":run_id,"created_at_utc":datetime.now(timezone.utc).isoformat(),"environment":str(env),"package":str(package),
        "source_package_sha256":sha(package/"replication-manifest.json"),"controller_sha256":sha(run/"controller.py"),
        "workspace_input_sha256":{p.relative_to(work).as_posix():sha(p) for base in ("src","scripts","configs","data","provenance","artifacts/neural/pretrained") for p in (work/base).rglob("*") if p.is_file()}}
    (run/"binding.json").write_text(json.dumps(binding,indent=2)+"\n")
    (run/"queue.json").write_text(json.dumps({"run_id":run_id,"status":"staged_pending_verification","device":"cpu","threads":2,"fit_budget":134,"jobs":jobs,"final_test_scoring":False},indent=2)+"\n")
    pointer=ROOT/"artifacts/research-v2/local_runs/current-run.json"
    pointer.write_text(json.dumps({"run_id":run_id,"run_directory":str(run),"workspace":str(work),"queue":str(run/"queue.json"),"training_log":str(run/"training.log")},indent=2)+"\n")
    print(json.dumps({"run_id":run_id,"run_directory":str(run),"workspace":str(work)},indent=2))
if __name__=="__main__":main()
