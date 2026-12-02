"""Author a compatible dataset-scoped Colab package; never touch local training."""
from pathlib import Path
import ast,copy,hashlib,json,zipfile
ROOT=Path(__file__).resolve().parents[1]
OLD=ROOT/"notebooks/colab/v3-research-clean"
OUT=ROOT/"notebooks/colab/v3-research-scoped"
OUT.mkdir(parents=True,exist_ok=True)
sha=lambda s:hashlib.sha256(s.encode()).hexdigest()
books={p.name:json.loads(p.read_text(encoding="utf-8")) for p in sorted(OLD.glob("*.ipynb"))}
defs={};owners={}
for name,b in books.items():
 for c in b["cells"]:
  s="".join(c["source"])
  if s.startswith("%%chainshield_file "):
   h,body=s.split("\n",1);p=h.split(" ",1)[1];defs[p]=body.rstrip("\n")+"\n";owners[p]=name.split("_")[0]
original=dict(defs)
def put(p,b,owner):defs[p]=b.rstrip("\n")+"\n";owners[p]=owner
# Specialize dataset branches structurally; preserve algorithm expressions.
class Specialize(ast.NodeTransformer):
 def __init__(self,dataset):self.dataset=dataset
 def visit_Compare(self,n):
  n=self.generic_visit(n)
  if isinstance(n.left,ast.Name) and n.left.id=="dataset" and len(n.ops)==1 and isinstance(n.comparators[0],ast.Constant):
   v=n.comparators[0].value
   if isinstance(n.ops[0],ast.Eq):return ast.Constant(self.dataset==v)
   if isinstance(n.ops[0],ast.NotEq):return ast.Constant(self.dataset!=v)
  return n
 def visit_If(self,n):
  n=self.generic_visit(n)
  return (n.body if n.test.value else n.orelse) if isinstance(n.test,ast.Constant) and isinstance(n.test.value,bool) else n
 def visit_IfExp(self,n):
  n=self.generic_visit(n)
  return (n.body if n.test.value else n.orelse) if isinstance(n.test,ast.Constant) and isinstance(n.test.value,bool) else n
search=defs["src/chainshield/research/experiments.py"]
tree=Specialize("dataco").visit(ast.parse(search))
tree.body=[n for n in tree.body if not isinstance(n,ast.FunctionDef) or n.name!="normalize_texts"]
# Remove imports and unreachable text construction from the DataCo make() branch.
class Trim(ast.NodeTransformer):
 def visit_ImportFrom(self,n):
  if (n.module or "").startswith(("chainshield.nlp","sklearn.feature_extraction.text")):return None
  return n
 def visit_FunctionDef(self,n):
  n=self.generic_visit(n)
  if n.name=="make":
   # specialization makes the DataCo return unconditional; discard trailing text code.
   first=next(i for i,x in enumerate(n.body) if isinstance(x,ast.Return))
   n.body=n.body[:first+1]
  return n
tree=Trim().visit(tree)
for n in ast.walk(tree):
 if isinstance(n,ast.FunctionDef) and n.name=="run_search":
  n.body.insert(0,ast.parse('if dataset != "dataco": raise ValueError("DataCo-only search")').body[0])
shipment_search=ast.unparse(ast.fix_missing_locations(tree))+"\n"
assert "india_nepal" not in shipment_search and "crisismmd" not in shipment_search and "chainshield.nlp" not in shipment_search
shipment_config=json.loads(defs["configs/training.json"]);shipment_config.pop("nlp",None)
put("configs/training_dataco_v2.json",json.dumps(shipment_config,indent=2),"03")
shipment_search=shipment_search.replace("configs/training.json","configs/training_dataco_v2.json")
# Only DataCo grid is visible in 03; original complete protocol arrives in 04.
protocol=json.loads(defs["configs/research-v2/experiment-protocol.json"])
dataco_protocol={k:v for k,v in protocol.items() if k!="text_search"}
put("configs/research-v2/dataco-protocol-v2.json",json.dumps(dataco_protocol,indent=2),"03")
shipment_search=shipment_search.replace("configs/research-v2/experiment-protocol.json","configs/research-v2/dataco-protocol-v2.json")
put("src/chainshield/research/shipment_experiments_v2.py",shipment_search,"03")
entry='from pathlib import Path\nimport sys\nROOT=Path(__file__).resolve().parents[1]\nsys.path.insert(0,str(ROOT/"src"))\nfrom chainshield.research.shipment_experiments_v2 import run_search\nif __name__=="__main__":run_search(ROOT,"dataco")\n'
put("scripts/search_dataco_v2.py",entry,"03")
# Scope shipment control script and report, keeping its actual fitting code.
control=defs["scripts/train_shipment_baselines.py"].replace("configs/training.json","configs/training_dataco_v2.json")
t=ast.parse(control)
report=next(n for n in t.body if isinstance(n,ast.FunctionDef) and n.name=="make_report")
simple='def make_report(results):\n return "# DataCo development baselines\\n\\n"+ "\\n".join(r["metadata"]["model_name"]+": macro-F1="+str(r["metrics"]["macro_f1"]) for r in results)+"\\nFinal tests remain sealed.\\n"\n'
ls=control.splitlines(True);ls[report.lineno-1:report.end_lineno]=[simple]
put("scripts/train_dataco_controls_v2.py","".join(ls),"03")
# Move unchanged historical/shared definitions out of the DataCo notebook.
for p in ("configs/preprocessing.json","scripts/prepare_datasets.py","configs/training.json","src/chainshield/research/experiments.py","scripts/research_workflow.py","configs/research-v2/experiment-protocol.json","scripts/train_shipment_baselines.py"):
 owners[p]="04"
# New text search only imports text partitions; DataCo loader/builders are not needed.
text=search.replace("    from chainshield.ml.features import feature_frame\n","").replace("    from chainshield.ml.train import load_order_partitions,build_risk_models,sha256,train_validate,save_artifact","    from chainshield.ml.train import sha256,train_validate,save_artifact")
text=text.replace("    root=Path(root).resolve()",'    if dataset not in ("india_nepal","crisismmd"):raise ValueError("Text datasets only")\n    root=Path(root).resolve()')
put("src/chainshield/research/text_experiments_v2.py",text,"04")
put("scripts/search_text_v2.py",entry.replace("shipment_experiments_v2","text_experiments_v2").replace('run_search(ROOT,"dataco")','\n for dataset in ("india_nepal","crisismmd"):run_search(ROOT,dataset)'),"04")
# Preserve immutable original helpers, use new generic-helper versions in text stages.
for path,owner in [("src/chainshield/data/robustness.py","05"),("src/chainshield/nlp/generalization.py","06")]:
 newpath=path.replace(".py","_v2.py")
 body=defs[path].replace("from .india_nepal import clean_text,text_key","from .text_utils import clean_text,text_key").replace("from chainshield.data.india_nepal import text_key","from chainshield.data.text_utils import text_key")
 put(newpath,body,owner)
# Shared trainers/configuration belong to the cross-dataset stage, not CrisisMMD-only 07.
for p in ("configs/neural.json","src/chainshield/nlp/neural_train.py","scripts/train_neural.py"):owners[p]="06"
# Shared evaluation workflow is supplied at 10, not in DataCo.
owners["scripts/research_workflow.py"]="10"
# Eliminate dead legacy preparation script/config from displayed stage payloads.
del defs["scripts/prepare_datasets.py"];del owners["scripts/prepare_datasets.py"]
del defs["configs/preprocessing.json"];del owners["configs/preprocessing.json"]
# A new merge validates independent dataset configs, rather than requiring identical full config bytes.
merge=defs["scripts/merge_baseline_results.py"]
merge=merge.replace('    if settings[0]!=settings[1]:\n        raise ValueError("Baseline stages used different settings")',
'''    if settings[0][0]!=settings[1][0]:
        raise ValueError("Baseline experiment identifiers differ")
    full=json.loads((ROOT/"configs/training.json").read_text())
    scoped=json.loads((ROOT/"configs/training_dataco_v2.json").read_text())
    expected=dict(full);expected.pop("nlp",None)
    if scoped!=expected:raise ValueError("DataCo settings differ from declared shared settings")
    accepted={digest(ROOT/"configs/training.json"),digest(ROOT/"configs/training_dataco_v2.json")}
    if any(value[1] not in accepted for value in settings):raise ValueError("Unrecognized baseline settings")
    for item in items:
        if item["metadata"]["dataset"]=="dataco" and item["metadata"].get("training_config")!=full["ml"]:
            raise ValueError("Shipment settings differ")''')
put("scripts/merge_baseline_results_v2.py",merge,"04")

# The user is stopped at 03: later stage files have not been registered.
# Retain original later-stage paths to preserve their internal component contracts.
for path in ("src/chainshield/data/robustness.py","src/chainshield/nlp/generalization.py","src/chainshield/nlp/bilstm.py"):
 defs[path]=defs[path].replace("from .india_nepal import clean_text,text_key","from .text_utils import clean_text,text_key").replace("from .india_nepal import clean_text","from .text_utils import clean_text").replace("from chainshield.data.india_nepal import text_key","from chainshield.data.text_utils import text_key")
for path in ("src/chainshield/data/robustness_v2.py","src/chainshield/nlp/generalization_v2.py"):
 del defs[path];del owners[path]
defs["scripts/audit_text_robustness.py"]=defs["scripts/audit_text_robustness.py"].replace("from chainshield.data.india_nepal import text_key","from chainshield.data.text_utils import text_key")
# Deferred import allows shared training infrastructure to be supplied before 07.
# Keep neural_train bytes unchanged: 06 never imports it; 07 installs BiLSTM first.
neural=json.loads(defs["configs/neural.json"])
neural["implementation_components_sha256"]={p:sha(defs[p]) for p in neural["implementation_components_sha256"]}
defs["configs/neural.json"]=json.dumps(neural,indent=2)+"\n"
# Original experiment module is a compatibility fixture at 13, not text implementation at 04.
owners["src/chainshield/research/experiments.py"]="13"
# Text-only baseline script: remove dead shipment implementation using branch pruning.
text_control=defs["scripts/train_text_baselines.py"]
class TextControl(ast.NodeTransformer):
 def visit_If(self,n):
  n=self.generic_visit(n)
  if isinstance(n.test,ast.Compare) and isinstance(n.test.left,ast.Constant) and n.test.left.value=="dataco":
   return n.orelse
  return n
 def visit_ImportFrom(self,n):
  if n.module=="chainshield.ml.features":return None
  if n.module=="chainshield.ml.train":
   n.names=[a for a in n.names if a.name not in ("build_risk_models","load_order_partitions")]
  return n
tc=TextControl().visit(ast.parse(text_control))
defs["scripts/train_text_baselines.py"]=ast.unparse(ast.fix_missing_locations(tc))+"\n"
# Strip dead DataCo branches from text search while preserving the India/Crisis distinction.
class TextOnly(Specialize):
 def visit_Compare(self,n):
  n=ast.NodeTransformer.generic_visit(self,n)
  if isinstance(n.left,ast.Name) and n.left.id=="dataset" and len(n.ops)==1 and isinstance(n.comparators[0],ast.Constant) and n.comparators[0].value=="dataco":
   return ast.Constant(isinstance(n.ops[0],ast.NotEq))
  return n
text_tree=TextOnly(None).visit(ast.parse(defs["src/chainshield/research/text_experiments_v2.py"]))
defs["src/chainshield/research/text_experiments_v2.py"]=ast.unparse(ast.fix_missing_locations(text_tree))+"\n"

# Additional scope corrections applied before notebook assembly.
del defs["scripts/train_shipment_baselines.py"];del owners["scripts/train_shipment_baselines.py"]
del defs["scripts/research_workflow.py"];del owners["scripts/research_workflow.py"]
put("scripts/research_evaluation_v2.py",'from pathlib import Path\nimport sys\nROOT=Path(__file__).resolve().parents[1]\nsys.path.insert(0,str(ROOT/"src"))\nfrom chainshield.research.evaluation import analyze\nif __name__=="__main__":analyze(ROOT)\n',"10")
defs["src/chainshield/nlp/bilstm.py"]=defs["src/chainshield/nlp/bilstm.py"].replace("from chainshield.data.india_nepal import clean_text","from chainshield.data.text_utils import clean_text")
neural=json.loads(defs["configs/neural.json"])
neural["implementation_components_sha256"]={p:sha(defs[p]) for p in neural["implementation_components_sha256"]}
defs["configs/neural.json"]=json.dumps(neural,indent=2)+"\n"
verify='''from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.ml.train import sha256
def main():
 config=json.loads((ROOT/"configs/training_dataco_v2.json").read_text())
 data=json.loads((ROOT/"artifacts/baselines/shipment_summary.json").read_text())
 if data.get("test_evaluated") or len(data["results"])!=4:raise ValueError("Invalid shipment summary")
 if {r["metadata"]["model_name"] for r in data["results"]}!=set(config["ml"]["models"]):raise ValueError("Shipment model set differs")
 for r in data["results"]:
  meta=r["metadata"];folder=Path(r["artifact"]);folder.resolve().relative_to(ROOT)
  if meta["dataset"]!="dataco" or meta.get("training_config")!=config["ml"] or meta["seed"]!=config["seed"]:raise ValueError("Shipment settings differ")
  if meta["source_quality_sha256"]!=sha256(ROOT/"data/processed/dataco/quality.json"):raise ValueError("Shipment data differs")
  if meta.get("test_evaluated") or not r["metrics"].get("saved_model_reload_verified"):raise ValueError("Shipment evidence invalid")
  marker=json.loads((folder/"completion.json").read_text())
  for name,digest in marker["file_sha256"].items():
   if sha256(folder/name)!=digest:raise ValueError("Shipment artifact changed")
 print("Verified four shipment controls; no retraining")
if __name__=="__main__":main()
'''
put("scripts/verify_dataco_controls_v2.py",verify,"03")


put("configs/preprocessing.json",original["configs/preprocessing.json"],"13")
class EvaluationOnly(ast.NodeTransformer):
 def visit_Attribute(self,n):
  if isinstance(n.value,ast.Name) and n.value.id=="args" and n.attr=="action":return ast.copy_location(ast.Constant("evaluation"),n)
  return self.generic_visit(n)
 def visit_If(self,n):
  n=self.generic_visit(n)
  try:
   # Only evaluate tests whose names are all constants (no paths, data or environment).
   if any(isinstance(x,(ast.Name,ast.Subscript)) for x in ast.walk(n.test)):return n
   value=eval(compile(ast.fix_missing_locations(ast.Expression(n.test)),"<scope>","eval"),{"__builtins__":{}})
   return n.body if value else n.orelse
  except Exception:return n
workflow=EvaluationOnly().visit(ast.parse(original["scripts/research_workflow.py"]))
put("scripts/research_evaluation_v2.py",ast.unparse(ast.fix_missing_locations(workflow))+"\n","10")
# Remove dead text bookkeeping from DataCo control code.
control=defs["scripts/train_dataco_controls_v2.py"]
control=control.replace("    tasks = []\n    jobs.extend(((task['dataset'], task['task'], 'tfidf_logistic_regression') for task in tasks))\n","")
defs["scripts/train_dataco_controls_v2.py"]=control

put("scripts/prepare_datasets.py",original["scripts/prepare_datasets.py"],"13")
def cell(kind,s):
 c={"cell_type":kind,"metadata":{},"source":s.splitlines(True)}
 if kind=="code":c.update(outputs=[],execution_count=None)
 return c
inventory=[]
for filename,b in books.items():
 stage=filename.split("_")[0];cells=[]
 for c in b["cells"]:
  s="".join(c["source"])
  if s.startswith("%%chainshield_file "):continue
  if c["cell_type"]=="markdown" and s.startswith("### ") and s.strip()[4:] in original:continue
  if c["cell_type"]=="code" and "EXPECTED_STAGE_FILES=" in s:
   for path,body in defs.items():
    if owners[path]==stage:cells.extend([cell("markdown","### "+path+"\n"),cell("code","%%chainshield_file "+path+"\n"+body)])
   expected={p:sha(body) for p,body in defs.items() if owners[p]==stage}
   s='import hashlib,json\nEXPECTED_STAGE_FILES='+repr(expected)+'\nassert set(REGISTERED_FILES)==set(EXPECTED_STAGE_FILES)\nfor name,expected in EXPECTED_STAGE_FILES.items():\n    if hashlib.sha256(REGISTERED_FILES[name].encode()).hexdigest()!=expected:raise ValueError("Changed source: "+name)\n'
  if stage=="03":
   s=s.replace("scripts/train_shipment_baselines.py","scripts/train_dataco_controls_v2.py")
   s=s.replace('["scripts/research_workflow.py","search-shipment"]','["scripts/search_dataco_v2.py"]')
   if 'rt.execute("03-candidates"' in s:s='if RUN_STAGE:\n    rt.execute("03-verify-controls",["scripts/verify_dataco_controls_v2.py"],SYNC_INTERVAL_SECONDS)\n'+s.split("\n",1)[1]
   if 'rt.execute("03-inspect"' in s:s='if RUN_STAGE:\n    rt.execute("03-inspect",["-c", "import sys;sys.path.insert(0,\'src\');from pathlib import Path;import joblib;folder=Path(\'artifacts/research-v2/selected/dataco/shipment_late_risk\');print(joblib.load(folder/\'model.joblib\'))"],SYNC_INTERVAL_SECONDS)\n'
  if stage=="10":s=s.replace('["scripts/research_workflow.py","evaluation"]','["scripts/research_evaluation_v2.py","evaluation"]')
  if stage=="04" and "rt.execute(" in s:
   s=s.replace('["scripts/research_workflow.py","search-text"]','["scripts/search_text_v2.py"]')
   s=s.replace("scripts/merge_baseline_results.py","scripts/merge_baseline_results_v2.py")
  if stage=="07" and c["cell_type"]=="markdown":
   s=s.replace("configs/neural.json","shared neural configuration supplied by 06")
  cells.append(cell(c["cell_type"],s))
 # Stage ownership explanation, not fake execution evidence.
 if stage in ("03","04","05","06","07","08","09","10","13"):
  notes={"03":"DataCo-only controls and candidate search. Existing verified shipment outputs are reused; new search files avoid registered-source conflicts.",
   "04":"Text baselines and candidate searches for India-Nepal and CrisisMMD. The full historical configuration is supplied here for provenance and fixed baseline compatibility.",
   "05":"Text robustness for both text datasets; text normalization helpers come from dataset-independent text_utils.",
   "06":"Classical domain evaluation plus registration of shared neural infrastructure for 07-09. Registration does not train neural models.",
   "07":"CrisisMMD BiLSTM screening only. Shared neural training code and configuration were supplied in 06.",
   "08":"India-Nepal disaster-type and CrisisMMD humanitarian DistilBERT training, using the shared trainer from 06.",
   "09":"Cross-dataset neural domain evaluation, using shared infrastructure supplied in 06 and model modules supplied in 07-08.",
   "10":"Cross-dataset evaluation and figures. Its evaluation workflow is supplied here, independent of DataCo notebook 03.",
   "13":"Cross-dataset verification. The historical experiment module is retained here only to validate original protocol helper behavior."}
  cells.insert(1,cell("markdown","## Scope and compatibility patch\n\n"+notes[stage]+"\n"))
 for i,c in enumerate(cells):c["id"]=f"scoped-{stage}-{i:03d}"
 b["cells"]=cells;b["metadata"]["chainshield_package"]="v3-scoped-compatibility-1"
 (OUT/filename).write_text(json.dumps(b,indent=1,ensure_ascii=False)+"\n",encoding="utf-8")
 inventory.append({"stage":stage,"notebook":filename,"supplied_files":[p for p in defs if owners[p]==stage]})
manifest=json.loads((OLD/"replication-manifest.json").read_text())
manifest.update(package="chainshield-scoped-v3-patch1",notebooks=inventory,source_sha256={p:sha(s) for p,s in defs.items()},fresh_start_required=False,hosted_colab_execution_verified=False)
(OUT/"replication-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
(OUT/"README.md").write_text("""# ChainShield V3 dataset-scope patch
Keep EXPERIMENT_ID=colab-cpu-v3-clean and your existing ChainShield-Colab Drive folder.
For the reported failure at 03, upload revised 03 and run it top to bottom with your existing switches enabled. Source registration adds new DataCo-specific files. The four completed controls are reused, then candidate search resumes.
Use revised 04-10 and 13 subsequently; 00-02D,11,12,14 retain their execution behavior.
This patch supports the reported stopping point at notebook 03. If later stages were already executed, do not overwrite registered files or delete archives: request a migration review first.
Sources registered previously by old 03 remain in Drive for provenance; they are not executed by new 03.
No datasets, recorded labels, model hyperparameters, final-test policy, or active local training files are changed.
Validation is local; Google Colab/Drive execution still needs user confirmation.
Cell numbers changed. Use section headings. Earlier cell-by-cell guides describe the prior package.
""",encoding="utf-8")
print("Authored",len(books),"notebooks",len(defs),"sources",OUT)
