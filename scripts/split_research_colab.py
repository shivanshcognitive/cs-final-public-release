"""Author dataset-focused Colab notebooks; preserve the previous package unchanged."""
from pathlib import Path
import json,hashlib,re
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
OLD=ROOT/"notebooks/colab/v3-research"
OUT=ROOT/"notebooks/colab/v3-research-dataset-split"
EXPERIMENT="colab-cpu-v3-research-datasets"
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def text(c):return "".join(c["source"])
def cell(kind,s):
    c={"cell_type":kind,"metadata":{},"source":s.splitlines(True)}
    if kind=="code":c.update(execution_count=None,outputs=[])
    return c
books={p.name:json.loads(p.read_text(encoding="utf-8")) for p in sorted(OLD.glob("*.ipynb"))}
definitions={};owners={}
for name,book in books.items():
    for c in book["cells"]:
        s=text(c)
        if s.startswith("%%chainshield_file "):
            h,b=s.split("\n",1);path=h.split(" ",1)[1];definitions[path]=b.rstrip("\n")+"\n";owners[path]="02A" if name.startswith("02_") else name[:2]
for path in ("src/chainshield/research/eda.py","src/chainshield/research/plots.py","src/chainshield/research/preparation.py"):
    definitions[path]=(ROOT/path).read_text(encoding="utf-8").rstrip("\n")+"\n"
path="scripts/dataset_research_workflow.py"
definitions[path]=(ROOT/path).read_text(encoding="utf-8").rstrip("\n")+"\n";owners[path]="02A"
owners["src/chainshield/nlp/transformer.py"]="02B"
path="tests/test_research_dataset_split.py"
definitions[path]=(ROOT/path).read_text(encoding="utf-8");owners[path]="13"
controller=definitions[".replication/controller.py"]
controller=controller.replace('        preparation_report = self.root / "docs/dataset-readiness.md"',
'''        for quality in quality_paths:
            if quality.is_file() and (self.root/"docs"/("dataset-readiness-"+quality.parent.name+".md")).is_file():
                record=read_json(quality)
                for name,expected in record["output_sha256"].items():add(quality.parent/safe_relative(name),expected)
                add(quality)
        preparation_report = self.root / "docs/dataset-readiness.md"''')
start=controller.index('        revised=self.root/"data/processed/research-v2/paired_v2"')
end=controller.index('        research=self.root/"artifacts/research-v2"',start)
controller=controller[:start]+'''        revised_paths=[self.root/"data/processed/research-v2/paired_v2"]+list((self.root/"data/processed/research-v2/dataset_stages").glob("*"))
        for revised in revised_paths:
            if (revised/"completion.json").exists():
                marker=read_json(revised/"completion.json")
                add(revised/"preparation-manifest.json",marker["manifest_sha256"])
                record=read_json(revised/"preparation-manifest.json")
                for name,expected in record["file_sha256"].items():add(revised/safe_relative(name),expected)
                add(revised/"completion.json")
'''+controller[end:]
needle='        if number=="00":'
assert needle in controller
controller=controller.replace(needle,'''        if number in ("02A","02B","02C"):
            dataset={"02A":"dataco","02B":"india_nepal","02C":"crisismmd"}[number]
            required=["data/processed/"+dataset+"/quality.json","data/processed/research-v2/dataset_stages/"+dataset+"/completion.json"]
            for variant in (("control","url_mentions") if dataset=="crisismmd" else ("control",)):
                required.append("artifacts/research-v2/eda/"+dataset+"_"+variant+"/visualization-completion-v2.json")
            if number=="02C":required+=["data/processed/research-v2/paired_v2/completion.json","docs/dataset-readiness.md"]
            self.require(*required)
            committed=self.collect_committed()
            if any(name not in committed for name in required):raise RuntimeError("Dataset stage evidence is not committed")
            return
'''+needle)
definitions[".replication/controller.py"]=controller;controller_sha=digest(controller)
def adapt(s):
    if s.startswith("EXPERIMENT_ID =") and "MPLBACKEND" not in s:s += '\n# Isolated plotting workers must not inherit the Colab inline backend.\nif RUN_STAGE:\n    import os\n    os.environ["MPLBACKEND"] = "Agg"\n'
    s=s.replace("colab-cpu-v3-research",EXPERIMENT)
    s=re.sub(r"CONTROLLER_SHA = '[a-f0-9]{64}'","CONTROLLER_SHA = "+repr(controller_sha),s)
    if "rt.require_stage('02')" in s:s=s.replace("rt.require_stage('02')","rt.require_stage('02A')\n    rt.require_stage('02B')\n    rt.require_stage('02C')")
    return s
def check_code(stage):
    expected={p:digest(b) for p,b in definitions.items() if owners[p]==stage}
    return 'import hashlib,json\nEXPECTED_STAGE_FILES='+repr(expected)+'\nassert set(REGISTERED_FILES)==set(EXPECTED_STAGE_FILES)\nfor name,expected in EXPECTED_STAGE_FILES.items():\n    if hashlib.sha256(REGISTERED_FILES[name].encode()).hexdigest()!=expected:raise ValueError("Changed source: "+name)\n'
def action(code):
    return cell("code","if RUN_STAGE:\n"+"".join("    "+line+"\n" for line in code.splitlines())+'else:\n    print("Stage execution disabled")\n')
OUT.mkdir(parents=True,exist_ok=True);inventory=[]
for name,book in books.items():
    if name.startswith("02_"):continue
    stage=name[:2];cells=[]
    for c in book["cells"]:
        s=text(c)
        if s.startswith("%%chainshield_file "):
            h,_=s.split("\n",1);path=h.split(" ",1)[1]
            if owners[path]!=stage:continue
            s=h+"\n"+definitions[path]
        elif "EXPECTED_STAGE_FILES =" in s or "EXPECTED_STAGE_FILES=" in s:
            supplied={text(c).split("\n",1)[0].split(" ",1)[1] for c in book["cells"] if text(c).startswith("%%chainshield_file ")}
            for path,body in definitions.items():
                if owners[path]==stage and path not in supplied:
                    cells.append(cell("markdown","### "+path+"\n"));cells.append(cell("code","%%chainshield_file "+path+"\n"+body))
            s=check_code(stage)
        cells.append(cell(c["cell_type"],adapt(s)))
    if stage=="03":cells.insert(0,cell("markdown","Complete 02A, 02B and 02C first. All three dataset completion records are required; no stage can silently substitute for another.\n"))
    book["cells"]=cells
    for i,c in enumerate(cells):c["id"]=f"split-{stage}-{i:03d}"
    (OUT/name).write_text(json.dumps(book,indent=1,ensure_ascii=False)+"\n",encoding="utf-8")
    inventory.append({"notebook":name,"stage":stage,"supplied_files":[p for p in definitions if owners[p]==stage]})
template=books["02_dataset_preparation.ipynb"]
config=next(text(c) for c in template["cells"] if text(c).startswith("EXPERIMENT_ID ="))
registration=next(text(c) for c in template["cells"] if "def register_stage_file(" in text(c))
bootstrap=next(text(c) for c in template["cells"] if text(c).startswith("# Connect the Colab experiment"))
descriptions={
"dataco":("02A","DataCo","shipment_preparation_and_eda",
"Inspect the historical order outcome and prediction-time feature availability; aggregate item rows into orders; visualize target balance, numerical distributions, correlation, shipping-mode association and training-period composition. Keep legitimate extremes; never infer disaster exposure from these associations.",
"Five DataCo chart panels; feature and leakage decisions; independently validated DataCo preparation. No tokenizer or classifier downloads."),
"india_nepal":("02B","India-Nepal","disaster_text_preparation_and_eda",
"Inspect disaster relevance, flood/earthquake type and humanitarian-information tasks separately. Analyze class/source composition, frequent terms, word/token lengths and related-record grouping. Preserve distinct labels, negations and protected splits.",
"Twelve task-specific chart panels; label/source support; actual tokenizer-length coverage; independently validated India-Nepal preparation."),
"crisismmd":("02C","CrisisMMD","screening_humanitarian_preparation_and_eda",
"Reconcile text annotations, quarantine conflicts and inspect screening/humanitarian classes by event. Compare minimal cleaning and URL/mention normalization on matched shared-task cohorts. Preserve rare classes and held-out membership; explain exclusions and token-length differences.",
"Eight panels per variant (sixteen total), matched cohort evidence and verified assembly of all three datasets for modeling.")
}
for dataset,(stage,title,slug,description,outputs) in descriptions.items():
    prerequisite={"02A":"01","02B":"02A","02C":"02B"}[stage]
    cells=[cell("markdown",f"# {stage} ? {title}: data understanding, preparation and EDA\n\n{description}\n\nNo predictive models are trained here. This notebook processes only {title}.\n"),
           cell("markdown",f"## Inputs and outputs\n\nComplete notebook {prerequisite}. Inputs are this experiment's public acquisition manifests and raw {title} files, restored from Google Drive.\n\nOutputs: {outputs}\n"),
           cell("markdown","## Configuration\n\nEnable Drive, bootstrap and stage execution. Keep the experiment ID unchanged across the package. All actions default disabled.\n"),
           cell("code",adapt(config)),cell("markdown","## Shared definitions\n\nReadable code is supplied once by its owning stage and persisted in Drive. Register these definitions before attaching; registration alone performs no preparation.\n"),
           cell("code",registration)]
    for path,body in definitions.items():
        if owners[path]==stage:cells.extend([cell("markdown","### "+path+"\n"),cell("code","%%chainshield_file "+path+"\n"+body)])
    cells.extend([cell("code",check_code(stage)),cell("markdown","## Attach and verify prerequisites\n"),cell("code",adapt(bootstrap)),
                  action('if rt is None:raise RuntimeError("Enable Drive/bootstrap first")\nrt.require_stage('+repr(prerequisite)+')\nrt.install_sources(REGISTERED_FILES)\nrt.environment(allow_install=ALLOW_PACKAGE_INSTALL)'),
                  cell("markdown","## Data understanding and preparation choices\n\n"+description+"\n\nPreparation verifies public input hashes and expected semantic/test-membership digests. All analysis below uses eligible training records; final-test labels never select settings.\n"),
                  action('rt.execute("'+stage+'-prepare",["scripts/dataset_research_workflow.py","prepare","--dataset","'+dataset+'"],SYNC_INTERVAL_SECONDS)')])
    if dataset!="dataco":
        cells.extend([cell("markdown","## Pinned tokenizer for measured text lengths\n\nTokenizer assets are independent of classifier fine-tuning. India-Nepal acquires them once; CrisisMMD reuses the same verified assets. No model weights are downloaded here.\n"),
        action('path=rt.root/"artifacts/research-v2/tokenizer/distilbert/manifest.json"\nif not path.exists():\n    if not ALLOW_PRETRAINED_DOWNLOADS:raise PermissionError("Enable pinned tokenizer acquisition with ALLOW_PRETRAINED_DOWNLOADS=True")\n    rt.execute("'+stage+'-tokenizer",["scripts/research_workflow.py","tokenizer"],SYNC_INTERVAL_SECONDS)')])
    cells.extend([cell("markdown","## Measured EDA, interpretation and decisions\n\nRead the observation and preparation implication for every chart. Coverage and correlation do not prove a model will perform better.\n"),
                  action('rt.execute("'+stage+'-eda",["scripts/dataset_research_workflow.py","eda","--dataset","'+dataset+'"],SYNC_INTERVAL_SECONDS)')])
    cells.append(action('print(json.dumps(read_json(rt.root/"data/processed/"/"'+dataset+'"/"quality.json"),indent=2))'))
    variants=("control","url_mentions") if dataset=="crisismmd" else ("control",)
    display='from IPython.display import display,Image,Markdown\nfor variant in '+repr(variants)+':\n    folder=rt.root/"artifacts/research-v2/eda"/("'+dataset+'_"+variant)\n    display(Markdown("### '+title+' ? "+variant))\n    display(Markdown((folder/"EDA_Review.md").read_text()))\n    for image in sorted((folder/"figures_v2").glob("*.png")):display(Image(filename=str(image)))\n    summary=read_json(folder/"dataset-profiles.json")\n    print("Preparation safeguards:",json.dumps(summary["preparation_controls"],indent=2))'
    cells.append(action(display))
    if dataset=="crisismmd":
        cells.extend([cell("markdown","## Common validation and handoff to modeling\n\nVerify all three independently completed preparations and their EDA hashes, then assemble byte-identical outputs at the modeling input path. This does not reprocess other datasets or change splits. Notebook 03 also checks all three completion records.\n"),
                      action('rt.require_stage("02A")\nrt.require_stage("02B")\nrt.execute("02C-common-validation",["scripts/dataset_research_workflow.py","assemble"],SYNC_INTERVAL_SECONDS)')])
    cells.extend([cell("markdown","## Persist and complete\n\nFinish only after preparation and charts succeed. A restart of the Python kernel alone may retain partial scratch files; use a clean temporary Colab runtime for archive restoration when needed. Preserve Drive evidence.\n"),action('rt.finish_stage("'+stage+'")')])
    for c in cells:c["source"]="".join(c["source"]).replace(" ? "," | ").splitlines(True)
    filename=stage+"_"+slug+".ipynb"
    for i,c in enumerate(cells):c["id"]=f"split-{stage}-{i:03d}"
    book={"nbformat":4,"nbformat_minor":5,"metadata":{**template["metadata"],"chainshield_package":"v3-research-dataset-split","hosted_execution_verified":False},"cells":cells}
    (OUT/filename).write_text(json.dumps(book,indent=1,ensure_ascii=False)+"\n",encoding="utf-8")
    inventory.append({"notebook":filename,"stage":stage,"dataset":dataset,"prerequisites":[prerequisite],"supplied_files":[p for p in definitions if owners[p]==stage]})
manifest={"package":"chainshield-colab-v3-research-dataset-split","created_at_utc":datetime.now(timezone.utc).isoformat(),
 "role":"Descriptive inventory only; notebooks do not read this file","default_experiment_id":EXPERIMENT,"notebooks":sorted(inventory,key=lambda x:x["stage"]),
 "source_sha256":{p:digest(b) for p,b in definitions.items()},"controller_sha256":controller_sha,"hosted_execution_verified":False,"local_training_started":False,
 "execution_order":"00 -> 01 -> 02A -> 02B -> 02C -> 03 -> ... -> 14"}
(OUT/"replication-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
readme=(OLD/"README.md").read_text(encoding="utf-8").replace("fifteen","seventeen").replace("Fifteen","Seventeen").replace("colab-cpu-v3-research",EXPERIMENT)
readme=readme.replace("| 02 | Independently", "| 02 | Independently")
lines=readme.splitlines()
for i,line in enumerate(lines):
    if line.startswith("| 02 |"):
        lines[i]="| 02A | DataCo-only preparation and EDA: five panels; no tokenizer download |\n| 02B | India-Nepal-only preparation and EDA: three tasks, twelve panels and tokenizer coverage |\n| 02C | CrisisMMD-only preparation and EDA: sixteen panels across two variants, then common validation/assembly |"
readme="\n".join(lines)+"\n"
readme=readme.replace(" ? "," | ").replace("02A?02C","02A-02C").replace(chr(0x2013),"-")
readme=readme.replace("In 02 also set","In 02B also set").replace("Notebook 02 displays","Notebooks 02A?02C display")
readme="## Dataset split update\n\nNotebook 02 has been replaced by 02A, 02B and 02C. Execute all three in order. The package now has 17 notebooks. This is a separate package and experiment; preserve the earlier fifteen-notebook package and its Drive archive. Modeling methods and the maximum 134-fit budget are unchanged.\n\n"+readme
readme=readme.replace("workspace/artifacts/research-v2/eda:","workspace/data/processed/research-v2/dataset_stages: independent per-dataset preparation bundles.\n- workspace/artifacts/research-v2/eda:")
(OUT/"README.md").write_text(readme,encoding="utf-8")
print("Authored seventeen notebooks with dataset-specific 02A/02B/02C:",OUT)
