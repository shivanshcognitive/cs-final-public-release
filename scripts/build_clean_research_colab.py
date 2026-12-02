"""Build fresh, strictly dataset-owned Colab notebooks with a separate 02D handoff."""
from pathlib import Path
import ast,json,hashlib,re,copy
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
OLD=ROOT/"notebooks/colab/v3-research-dataset-split"
OUT=ROOT/"notebooks/colab/v3-research-clean"
EXPERIMENT="colab-cpu-v3-clean"
def sha(s):return hashlib.sha256(s.encode()).hexdigest()
def txt(c):return "".join(c["source"])
def cell(kind,s):
    c={"cell_type":kind,"metadata":{},"source":s.splitlines(True)}
    if kind=="code":c.update(outputs=[],execution_count=None)
    return c
def function(s,name):
    node=next(n for n in ast.parse(s).body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==name)
    return ast.get_source_segment(s,node)
def remove_functions(s,names):
    lines=s.splitlines(True);spans=[(n.lineno-1,n.end_lineno) for n in ast.parse(s).body if isinstance(n,ast.FunctionDef) and n.name in names]
    for start,end in sorted(spans,reverse=True):del lines[start:end]
    return "".join(lines)
books={p.name:json.loads(p.read_text(encoding="utf-8")) for p in sorted(OLD.glob("*.ipynb"))}
defs={};owners={};origins=[]
for name,b in books.items():
    stage=name.split("_",1)[0]
    for c in b["cells"]:
        s=txt(c)
        if s.startswith("%%chainshield_file "):
            h,body=s.split("\n",1);p=h.split(" ",1)[1];defs[p]=body.rstrip("\n")+"\n";owners[p]=stage
def put(path,body,stage):defs[path]=body.rstrip("\n")+"\n";owners[path]=stage
def moved(oldpath,newpath,names):
    original=defs[oldpath]
    for name in names:origins.append({"function":name,"original":oldpath,"new":newpath,"function_ast_sha256":sha(ast.dump(ast.parse(function(original,name)),include_attributes=False))})
# Generic shared text functions remove the CrisisMMD dependency on the India-Nepal reader.
india=defs["src/chainshield/data/india_nepal.py"]
put("src/chainshield/data/text_utils.py","import hashlib,html,unicodedata\n\n"+function(india,"clean_text")+"\n\n"+function(india,"text_key"),"00")
moved("src/chainshield/data/india_nepal.py","src/chainshield/data/text_utils.py",["clean_text","text_key"])
put("src/chainshield/data/india_nepal.py",remove_functions(india,["clean_text","text_key"])+"\nfrom .text_utils import clean_text,text_key\n","02B")
put("src/chainshield/data/crisismmd.py",defs["src/chainshield/data/crisismmd.py"].replace("from .india_nepal import clean_text, text_key","from .text_utils import clean_text, text_key"),"02C")
owners["src/chainshield/data/dataco.py"]="02A"
# Scope schema/configuration to the owning dataset.
full=json.loads(defs["configs/preprocessing.json"])
for dataset,stage in [("dataco","02A"),("india_nepal","02B"),("crisismmd","02C")]:
    scoped={k:v for k,v in full.items() if k not in ("dataco","india_nepal","crisismmd")}
    scoped[dataset]=full[dataset]
    put("configs/preprocessing/"+dataset+".json",json.dumps(scoped,indent=2),stage)
training=json.loads(defs["configs/training.json"])
put("configs/eda/dataco.json",json.dumps({"ml":{k:training["ml"][k] for k in ("numeric_features","categorical_features")}},indent=2),"02A")
for path in ["configs/preprocessing.json","configs/training.json","configs/research-v2/feature-groups.json","configs/research-v2/experiment-protocol.json","src/chainshield/research/experiments.py","scripts/research_workflow.py","scripts/prepare_datasets.py"]:owners[path]="03"
for path in ["src/chainshield/data/__init__.py","src/chainshield/data/audit.py","src/chainshield/data/manifest.py","src/chainshield/research/__init__.py","configs/research-v2/preparation.json","configs/research-v2/reproduction-contract.json"]:owners[path]="00"
# Preserve the exact CrisisMMD comparison functions, but show them only in 02C.
prep=defs["src/chainshield/research/preparation.py"];crisis_names=["comparison_cohort","apply_variant"]
moved("src/chainshield/research/preparation.py","src/chainshield/research/preparation_crisismmd.py",crisis_names)
imports="from collections import defaultdict,Counter\nfrom copy import deepcopy\nimport json,re\nfrom .preparation import sha,yes,clean,normalize_urls_mentions,key,csv_rows,canonical_scalar,records_digest,manifest_key,frozen_test_digest,exclude,validate_partition_groups,write_csv\n"
put("src/chainshield/research/preparation_crisismmd.py",imports+"\n\n"+"\n\n".join(function(prep,n) for n in crisis_names),"02C")
prep=remove_functions(prep,crisis_names).replace("from chainshield.data import dataco,india_nepal,crisismmd","from importlib import import_module")
prep=prep.replace("expected_reference=None,datasets=None):","expected_reference=None,datasets=None,config_path=None):")
prep=prep.replace('config_path=root/"configs/preprocessing.json"','config_path=Path(config_path) if config_path else root/"configs/preprocessing.json"')
prep=prep.replace('modules={"dataco":dataco,"india_nepal":india_nepal,"crisismmd":crisismmd}','modules={name:None for name in ("dataco","india_nepal","crisismmd")}')
prep=prep.replace('modules={name:modules[name] for name in selected}','modules={name:import_module("chainshield.data."+name) for name in selected}')
prep=prep.replace('    cohort=comparison_cohort(', '    if "crisismmd" in base:\n        from .preparation_crisismmd import comparison_cohort,apply_variant\n    cohort=comparison_cohort(')
prep+='\ndef __getattr__(name):\n    if name in ("comparison_cohort","apply_variant"):\n        return getattr(import_module("chainshield.research.preparation_crisismmd"),name)\n    raise AttributeError(name)\n'
put("src/chainshield/research/preparation.py",prep,"00")
# Dataset-owned EDA implementations; generic profiling remains reusable infrastructure.
eda=defs["src/chainshield/research/eda.py"]
moved("src/chainshield/research/eda.py","src/chainshield/research/eda_dataco.py",["dataco_profile"])
dataco_fn=function(eda,"dataco_profile")
put("src/chainshield/research/eda_dataco.py","from collections import Counter,defaultdict\nimport math,statistics,re,json\nfrom .eda import truth,numeric,describe,label_counts,correlation\n\n"+dataco_fn+'\n\ndef add_profiles(profile,canonical,prepared,tokenizer,include_examples,root,inherited,config):\n    profile["datasets"]["dataco"]=dataco_profile(canonical["dataco"],config["ml"])\n',"02A")
india_start=eda.index('    india=[r')
crisis_start=eda.index('    crisis={r',india_start)
profile_end=eda.index('    profile["preparation_controls"]',crisis_start)
india_body=eda[india_start:crisis_start];crisis_body=eda[crisis_start:profile_end]
header='def add_profiles(profile,canonical,prepared,tokenizer,include_examples,root,inherited,config):\n'
put("src/chainshield/research/eda_india_nepal.py","from .eda import truth,text_profile\n\n"+header+india_body,"02B")
put("src/chainshield/research/eda_crisismmd.py","import json\nfrom .eda import truth,text_profile,rows,digest\n\n"+header+'    source=profile["source_sha256"]\n'+crisis_body,"02C")
start=eda.index('    if "dataco" in canonical:profile')
eda=eda[:start]+'    from importlib import import_module\n    for dataset in selected:\n        import_module("chainshield.research.eda_"+dataset).add_profiles(profile,canonical,prepared,tokenizer,include_examples,root,inherited,config)\n'+eda[profile_end:]
eda=remove_functions(eda,["dataco_profile"])
eda=eda.replace('    config=json.loads((root/"configs/training.json").read_text())','    config={"ml":{}}\n    if "dataco" in selected:\n        config_file=root/"configs/eda/dataco.json"\n        if not config_file.exists():config_file=root/"configs/training.json"\n        config=json.loads(config_file.read_text())')
eda+='\ndef __getattr__(name):\n    if name=="dataco_profile":\n        from .eda_dataco import dataco_profile\n        return dataco_profile\n    raise AttributeError(name)\n'
put("src/chainshield/research/eda.py",eda,"00")
# DataCo plotting belongs in 02A; generic text plots and document layout are shared.
plots=defs["src/chainshield/research/plots.py"].replace(".read_text()",'.read_text(encoding="utf-8")')
start=plots.index('    if "dataco" in data["datasets"]:')
end=plots.index('    for index,(task,r) in enumerate',start)
block=plots[start:end].splitlines()[1:]
block="\n".join(line[4:] for line in block)+"\n"
put("src/chainshield/research/plots_dataco.py",'import math\nfrom .eda import rows,truth\n\ndef render_panels(data,root,save,plt,np):\n'+block,"02A")
plots=plots[:start]+'    if "dataco" in data["datasets"]:\n        from .plots_dataco import render_panels\n        render_panels(data,root,save,plt,np)\n'+plots[end:]
plots=plots.replace('    import matplotlib\n','    os.environ["MPLBACKEND"]="Agg"\n    import matplotlib\n')
put("src/chainshield/research/plots.py",plots,"00")
# Reusable readiness checks do not import dataset readers.
legacy=defs["scripts/prepare_datasets.py"]
put("src/chainshield/research/readiness.py","import csv\n\n"+function(legacy,"validate_bundle")+"\n\n"+function(legacy,"write_csv"),"00")
workflow=defs["scripts/dataset_research_workflow.py"]
assemble=function(workflow,"assemble");verify=function(workflow,"verify_stage")
put("scripts/cross_dataset_handoff.py",'from pathlib import Path\nimport json,shutil,sys\nROOT=Path(__file__).resolve().parents[1]\nsys.path.insert(0,str(ROOT/"src"))\nfrom chainshield.research.preparation import sha\nDATASETS=("dataco","india_nepal","crisismmd")\n\n'+verify+"\n\n"+assemble+'\n\nif __name__=="__main__":assemble()\n',"02D")
workflow=remove_functions(workflow,["assemble","main"])
a=workflow.index('    spec=importlib.util.spec_from_file_location')
b=workflow.index('    config_path=',a)
workflow=workflow[:a]+'    from chainshield.research import readiness as helpers\n    from importlib import import_module\n    module=import_module("chainshield.data."+dataset)\n'+workflow[b:]
workflow=workflow.replace('config_path=ROOT/"configs/preprocessing.json"','config_path=ROOT/"configs/preprocessing"/(dataset+".json")').replace('bundle=modules[dataset].prepare(','bundle=module.prepare(')
workflow=workflow.replace('datasets=(dataset,))','datasets=(dataset,),config_path=ROOT/"configs/preprocessing"/(dataset+".json"))',1)
workflow=workflow.replace('if __name__=="__main__":main()','')
workflow+='\ndef main():\n    p=argparse.ArgumentParser();p.add_argument("action",choices=("prepare","eda"));p.add_argument("--dataset",required=True,choices=DATASETS);a=p.parse_args()\n    if a.action=="prepare":prepare_dataset(a.dataset)\n    else:eda_dataset(a.dataset)\nif __name__=="__main__":main()\n'
put("scripts/dataset_research_workflow.py",workflow,"00")
# Tokenizer acquisition contains no classifier model code.
transformer=defs["src/chainshield/nlp/transformer.py"];tree=ast.parse(transformer)
assignments=[]
for n in tree.body:
    if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ("REPOSITORY","REVISION","FILES") for t in n.targets):assignments.append(ast.get_source_segment(transformer,n))
tokenizer='import hashlib,json\nfrom pathlib import Path\nfrom urllib.request import Request,urlopen\n'+"\n".join(assignments)+'\nFILES={k:v for k,v in FILES.items() if k!="model.safetensors"}\n\n'+function(transformer,"inspect_file")+"\n\n"+function(transformer,"ensure_pretrained")
put("src/chainshield/data/tokenizer_assets.py",tokenizer,"00")
put("scripts/acquire_tokenizer_assets.py",'from pathlib import Path\nimport sys\nROOT=Path(__file__).resolve().parents[1]\nsys.path.insert(0,str(ROOT/"src"))\nfrom chainshield.data.tokenizer_assets import ensure_pretrained\nif __name__=="__main__":ensure_pretrained(ROOT/"artifacts/research-v2/tokenizer/distilbert")\n',"00")
owners["src/chainshield/nlp/transformer.py"]="08"
# Add a separate D completion gate; C no longer assembles sibling datasets.
controller=defs[".replication/controller.py"]
controller=controller.replace('            if number=="02C":required+=["data/processed/research-v2/paired_v2/completion.json","docs/dataset-readiness.md"]','')
needle='        if number in ("02A","02B","02C"):'
controller=controller.replace(needle,'        if number=="02D":\n            self.require("data/processed/research-v2/paired_v2/completion.json","docs/dataset-readiness.md")\n            committed=self.collect_committed()\n            if "data/processed/research-v2/paired_v2/completion.json" not in committed:raise RuntimeError("Handoff is not committed")\n            return\n'+needle)
put(".replication/controller.py",controller,"00")
# Component bindings follow actual module bytes; algorithms/weights are unchanged.
neural=json.loads(defs["configs/neural.json"])
neural["implementation_components_sha256"]={p:sha(defs[p]) for p in neural["implementation_components_sha256"]}
put("configs/neural.json",json.dumps(neural,indent=2),"07")
controller_sha=sha(controller)
def check(stage):
    expected={p:sha(b) for p,b in defs.items() if owners[p]==stage}
    return 'import hashlib,json\nEXPECTED_STAGE_FILES='+repr(expected)+'\nassert set(REGISTERED_FILES)==set(EXPECTED_STAGE_FILES)\nfor name,expected in EXPECTED_STAGE_FILES.items():\n    if hashlib.sha256(REGISTERED_FILES[name].encode()).hexdigest()!=expected:raise ValueError("Changed source: "+name)\n'
def adapt(s,stage):
    s=s.replace("colab-cpu-v3-research-datasets",EXPERIMENT)
    s=re.sub(r"CONTROLLER_SHA = '[a-f0-9]{64}'","CONTROLLER_SHA = "+repr(controller_sha),s)
    s=s.replace('["scripts/research_workflow.py","tokenizer"]','["scripts/acquire_tokenizer_assets.py"]')
    if "rt.install_sources(REGISTERED_FILES)" in s:
        s=re.sub(r"^    rt.require_stage\([^\n]+\)\n","",s,flags=re.M)
        required=["01"] if stage in ("02A","02B","02C") else ["02D"] if stage=="03" else []
        if required:
            s=s.replace('    rt.install_sources(REGISTERED_FILES)',"".join('    rt.require_stage('+repr(x)+')\n' for x in required)+'    rt.install_sources(REGISTERED_FILES)')
        else:
            # Preserve original prerequisites for all other stages.
            original=next((txt(c) for c in books[next(n for n in books if n.split("_",1)[0]==stage)]["cells"] if "rt.install_sources(REGISTERED_FILES)" in txt(c)),s)
            req=re.findall(r"^    rt.require_stage\([^\n]+\)\n",original,flags=re.M)
            s=s.replace('    rt.install_sources(REGISTERED_FILES)',"".join(req)+'    rt.install_sources(REGISTERED_FILES)')
    return s
OUT.mkdir(parents=True,exist_ok=True);inventory=[]
for name,book in books.items():
    stage=name.split("_",1)[0];cells=[]
    for c in book["cells"]:
        s=txt(c)
        if s.startswith("%%chainshield_file "):continue
        if c["cell_type"]=="markdown" and s.startswith("### ") and any(p in s for p in defs):continue
        if stage=="02C" and ("02C-common-validation" in s or s.startswith("## Common validation")):continue
        if "EXPECTED_STAGE_FILES" in s and c["cell_type"]=="code":
            for p,body in defs.items():
                if owners[p]==stage:cells.extend([cell("markdown","### "+p+"\n"),cell("code","%%chainshield_file "+p+"\n"+body)])
            s=check(stage)
        if stage=="03" and c["cell_type"]=="markdown" and s.startswith("Complete 02A"):s="Complete 02D before modeling. 02D verifies the three dataset stages.\n"
        if stage=="02C" and c["cell_type"]=="markdown":
            s=s.replace("plus final common validation","").replace("then common validation/assembly","").replace("and verified assembly of all three datasets for modeling","")
        cells.append(cell(c["cell_type"],adapt(s,stage)))
    for i,c in enumerate(cells):c["id"]=f"clean-{stage}-{i:03d}"
    book["cells"]=cells;book["metadata"]["chainshield_package"]="v3-clean-dataset-owned"
    dataset_labels={'03': 'dataco', '04': 'india_nepal_crisismmd', '05': 'india_nepal_crisismmd', '06': 'india_nepal_crisismmd', '07': 'crisismmd', '08': 'india_nepal_crisismmd', '09': 'india_nepal_crisismmd'}
    output_name=stage+"_"+dataset_labels[stage]+"_"+name.split("_",1)[1] if stage in dataset_labels else name
    (OUT/output_name).write_text(json.dumps(book,indent=1,ensure_ascii=False)+"\n",encoding="utf-8")
    inventory.append({"stage":stage,"notebook":output_name,"supplied_files":[p for p in defs if owners[p]==stage]})
# D contains only validation/assembly and explicitly requires all three completion markers.
template=next(b for n,b in books.items() if n.startswith("02C"))
config=next(txt(c) for c in template["cells"] if txt(c).startswith("EXPERIMENT_ID ="))
registration=next(txt(c) for c in template["cells"] if "def register_stage_file(" in txt(c))
bootstrap=next(txt(c) for c in template["cells"] if txt(c).startswith("# Connect the Colab experiment"))
d=[cell("markdown","# 02D - Cross-dataset validation and modeling handoff\n\nVerify the completed A/B/C outputs, preserve distinct datasets and labels, and assemble their verified files at the paths used by modeling. This does not join records or establish disaster/shipment linkage. No dataset is reprocessed here.\n"),cell("code",adapt(config,"02D")),cell("code",registration)]
for p,b in defs.items():
    if owners[p]=="02D":d.extend([cell("markdown","### "+p+"\n"),cell("code","%%chainshield_file "+p+"\n"+b)])
d.extend([cell("code",check("02D")),cell("code",adapt(bootstrap,"02D")),
 cell("code",'if RUN_STAGE:\n    if rt is None:raise RuntimeError("Enable Drive/bootstrap")\n    for stage in ("02A","02B","02C"):rt.require_stage(stage)\n    rt.install_sources(REGISTERED_FILES)\n    rt.environment(allow_install=ALLOW_PACKAGE_INSTALL)\n    rt.execute("02D-handoff",["scripts/cross_dataset_handoff.py"],SYNC_INTERVAL_SECONDS)\n    rt.finish_stage("02D")\n')])
for i,c in enumerate(d):c["id"]=f"clean-02D-{i:03d}"
name="02D_cross_dataset_validation_and_handoff.ipynb"
(OUT/name).write_text(json.dumps({"nbformat":4,"nbformat_minor":5,"metadata":template["metadata"],"cells":d},indent=1)+"\n")
inventory.append({"stage":"02D","notebook":name,"supplied_files":[p for p in defs if owners[p]=="02D"]})
manifest={"package":"chainshield-clean-v3","created_at_utc":datetime.now(timezone.utc).isoformat(),"default_experiment_id":EXPERIMENT,
 "notebooks":sorted(inventory,key=lambda x:x["stage"]),"controller_sha256":controller_sha,"source_sha256":{p:sha(b) for p,b in defs.items()},
 "role":"Descriptive authoring inventory; notebooks do not read it","hosted_colab_execution_verified":False,"fresh_start_required":True}
(OUT/"replication-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
(OUT/"algorithm-provenance.json").write_text(json.dumps(origins,indent=2)+"\n")
print("Authored clean 18-notebook package:",OUT)
