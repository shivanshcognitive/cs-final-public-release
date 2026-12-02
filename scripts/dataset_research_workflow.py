"""Dataset-focused preparation/EDA stages; assembly verifies all three before modeling."""
from pathlib import Path
from datetime import datetime,timezone
import argparse,json,sys,shutil,importlib.util
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.research.preparation import prepare_research,sha,write_csv
DATASETS=("dataco","india_nepal","crisismmd")
def verify_stage(path):
    marker=json.loads((path/"completion.json").read_text())
    if sha(path/"preparation-manifest.json")!=marker["manifest_sha256"]:raise ValueError("Preparation manifest changed")
    record=json.loads((path/"preparation-manifest.json").read_text())
    for name,expected in record["file_sha256"].items():
        source=(path/name).resolve();source.relative_to(path.resolve())
        if sha(source)!=expected:raise ValueError("Prepared file changed")
    return record
def prepare_baseline(dataset):
    directory=ROOT/"data/processed"/dataset
    if (directory/"quality.json").exists():
        if not (ROOT/"docs"/("dataset-readiness-"+dataset+".md")).exists():raise ValueError("Partial baseline report; restore clean temporary runtime")
        quality=json.loads((directory/"quality.json").read_text())
        for name,digest in quality["output_sha256"].items():
            if sha(directory/name)!=digest:raise ValueError("Baseline preparation changed")
        return
    if directory.exists():raise FileExistsError("Partial baseline: restore a clean temporary runtime")
    spec=importlib.util.spec_from_file_location("preparation_helpers",ROOT/"scripts/prepare_datasets.py")
    helpers=importlib.util.module_from_spec(spec);spec.loader.exec_module(helpers)
    from chainshield.data import dataco,india_nepal,crisismmd
    modules={"dataco":dataco,"india_nepal":india_nepal,"crisismmd":crisismmd}
    config_path=ROOT/"configs/preprocessing.json";config=json.loads(config_path.read_text())
    manifest_path=ROOT/"data/manifests"/(dataset+".json");manifest=json.loads(manifest_path.read_text())
    if manifest["status"]!="downloaded_and_integrity_verified":raise ValueError("Raw acquisition incomplete")
    for item in manifest["files"]:
        source=(ROOT/item["file"]).resolve();source.relative_to((ROOT/"data/raw"/dataset).resolve())
        if source.stat().st_size!=item["bytes"] or sha(source)!=item["sha256"]:raise ValueError("Raw integrity mismatch")
    bundle=modules[dataset].prepare(ROOT/"data/raw"/dataset,config)
    checks=helpers.validate_bundle(dataset,bundle)
    bundle["quality"].update({"pipeline_version":config["pipeline_version"],"preprocessing_config_sha256":sha(config_path),
        "source":{k:manifest[k] for k in ("source_revision","published_license")},"invariants":checks,
        "prepared_at_utc":datetime.now(timezone.utc).isoformat()})
    bundle["quality"]["source"]["manifest_sha256"]=sha(manifest_path)
    directory.mkdir(parents=True)
    for name,key in (("canonical.csv","canonical"),("split_manifest.csv","split_manifest"),("provenance.csv","provenance")):
        if key in bundle:helpers.write_csv(directory/name,bundle[key])
    (directory/"label_map.json").write_text(json.dumps(bundle["label_map"],indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    bundle["quality"]["output_sha256"]={p.name:sha(p) for p in directory.iterdir() if p.is_file()}
    (directory/"quality.json").write_text(json.dumps(bundle["quality"],indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    report=ROOT/"docs"/("dataset-readiness-"+dataset+".md");report.parent.mkdir(parents=True,exist_ok=True)
    report.write_text("# "+dataset+" readiness\n\nPrepared only this dataset from its verified public raw inputs.\n\n```json\n"+json.dumps(bundle["quality"],indent=2,ensure_ascii=False)+"\n```\n\nThese checks establish structural readiness, not predictive performance.\n\nModel training must fit transformations only on training data; final test partitions stay sealed.\n",encoding="utf-8")
def prepare_dataset(dataset):
    prepare_baseline(dataset)
    path=ROOT/"data/processed/research-v2/dataset_stages"/dataset
    if (path/"completion.json").exists():verify_stage(path);return
    contract=json.loads((ROOT/"configs/research-v2/reproduction-contract.json").read_text())["reference"]
    prepare_research(ROOT,path,expected_reference={dataset:contract[dataset]},datasets=(dataset,))
def eda_dataset(dataset):
    from chainshield.research.eda import build_profiles,export_profiles
    from chainshield.research.plots import render
    tokenizer=None if dataset=="dataco" else ROOT/"artifacts/research-v2/tokenizer/distilbert"
    for variant in (("control","url_mentions") if dataset=="crisismmd" else ("control",)):
        output=ROOT/"artifacts/research-v2/eda"/(dataset+"_"+variant)
        prepared=ROOT/"data/processed/research-v2/dataset_stages"/dataset/variant
        if not (output/"completion.json").exists():
            export_profiles(build_profiles(ROOT,tokenizer,False,prepared,datasets=(dataset,)),output)
        if not (output/"visualization-completion-v2.json").exists():render(ROOT,output)
        print("Dataset EDA:",dataset,variant,flush=True)
def assemble():
    stages=ROOT/"data/processed/research-v2/dataset_stages"
    records={}
    for dataset in DATASETS:
        records[dataset]=verify_stage(stages/dataset)
        for variant in (("control","url_mentions") if dataset=="crisismmd" else ("control",)):
            folder=ROOT/"artifacts/research-v2/eda"/(dataset+"_"+variant)
            for marker_name in ("completion.json","visualization-completion-v2.json"):
                record=json.loads((folder/marker_name).read_text())
                for name,digest in record["file_sha256"].items():
                    if sha(folder/name)!=digest:raise ValueError("Dataset EDA changed")
    output=ROOT/"data/processed/research-v2/paired_v2"
    if (output/"completion.json").exists():verify_stage(output);return
    if output.exists():raise FileExistsError("Partial aggregate: restore clean temporary runtime")
    output.mkdir(parents=True)
    for variant in ("control","url_mentions"):
        for dataset in DATASETS:shutil.copytree(stages/dataset/variant/dataset,output/variant/dataset)
    record={k:v for k,v in records["dataco"].items() if k not in ("file_sha256","reference","sources","cohort_summaries")}
    record.update(reference={d:records[d]["reference"][d] for d in DATASETS},
                  sources={d:records[d]["sources"][d] for d in DATASETS},
                  cohort_summaries={v:{d:records[d]["cohort_summaries"][v][d] for d in DATASETS} for v in ("control","url_mentions")},
                  file_sha256={p.relative_to(output).as_posix():sha(p) for p in output.rglob("*") if p.is_file()},
                  assembly_policy="Byte-copy independently validated dataset outputs; no reprocessing or split changes")
    (output/"preparation-manifest.json").write_text(json.dumps(record,indent=2)+"\n")
    report=ROOT/"docs/dataset-readiness.md"
    report.write_text("\n\n".join((ROOT/"docs"/("dataset-readiness-"+d+".md")).read_text() for d in DATASETS))
    (output/"completion.json").write_text(json.dumps({"manifest_sha256":sha(output/"preparation-manifest.json"),"model_training":False,"test_scoring":False})+"\n")
    verify_stage(output);print("All three datasets and EDA verified; modeling inputs assembled.",flush=True)
def main():
    p=argparse.ArgumentParser();p.add_argument("action",choices=("prepare","eda","assemble"));p.add_argument("--dataset",choices=DATASETS);a=p.parse_args()
    if a.action=="assemble":assemble()
    elif not a.dataset:raise ValueError("--dataset is required")
    elif a.action=="prepare":prepare_dataset(a.dataset)
    else:eda_dataset(a.dataset)
if __name__=="__main__":main()
