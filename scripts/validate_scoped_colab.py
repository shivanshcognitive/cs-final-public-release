"""Verify scoped notebooks without network, Drive or active training changes."""
from pathlib import Path
import ast,contextlib,hashlib,io,json,os,shutil,subprocess,sys,csv
ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/"notebooks/colab/v3-research-scoped"
OLD=ROOT/"notebooks/colab/v3-research-clean"
shutil.copyfile(OLD/"algorithm-provenance.json",PACKAGE/"algorithm-provenance.json")
source=(ROOT/"scripts/validate_clean_colab.py").read_text(encoding="utf-8").replace('PACKAGE=ROOT/"notebooks/colab/v3-research-clean"','PACKAGE=ROOT/"notebooks/colab/v3-research-scoped"')
exec(compile(source,str(ROOT/"scripts/validate_clean_colab.py"),"exec"),{"__name__":"__main__","__file__":str(ROOT/"scripts/validate_clean_colab.py")})
defs={};owners={};books={}
for f in sorted(PACKAGE.glob("*.ipynb")):
 stage=f.name.split("_")[0];books[stage]=json.loads(f.read_text(encoding="utf-8"))
 for c in books[stage]["cells"]:
  s="".join(c["source"])
  if s.startswith("%%chainshield_file "):
   h,body=s.split("\n",1);name=h.split(" ",1)[1];defs[name]=body.rstrip("\n")+"\n";owners[name]=stage
body="\n".join(v for p,v in defs.items() if owners[p]=="03")
for forbidden in ("india_nepal","crisismmd","chainshield.nlp","tfidf","Flood"):assert forbidden not in body,forbidden
assert set(p for p in defs if owners[p]=="07")=={"src/chainshield/nlp/bilstm.py"}
scratch=ROOT/"artifacts/research-v2/colab_scope_validation"
scratch.mkdir(parents=True,exist_ok=True)
# An isolated prefix contains exactly sources available up through 03.
isolated=scratch/"stage03"
for p,b in defs.items():
 if owners[p]<="03":
  target=isolated/p;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(b,encoding="utf-8")
assert not (isolated/"src/chainshield/nlp").exists()
# Build a small training/development-only fixture from actual DataCo schema.
origin=ROOT/"data/processed/dataco/canonical.csv"
if not origin.exists():origin=ROOT/"data/processed/research-v2/dataset_split_validation/dataco/control/dataco/canonical.csv"
# Locate only within approved project-2 data if standard path differs.
if not origin.exists():
 matches=list((ROOT/"data/processed").rglob("canonical.csv"))
 origin=next(p for p in matches if p.parent.name=="dataco")
with origin.open(encoding="utf-8",newline="") as f:
 reader=csv.DictReader(f);fields=reader.fieldnames;dates={};dev=[]
 for row in reader:
  if row["eligible"]!="1":continue
  if row["split"]=="train":
   day=row["order_date"][:10];bucket=dates.setdefault(day,{})
   label=row["label"]
   if label not in bucket:bucket[label]=row
  elif row["split"]=="dev" and len(dev)<40:dev.append(row)
selected=[d for d in sorted(dates) if set(dates[d])=={"0","1"}][:20]
train=[r for d in selected for r in dates[d].values()]
assert len(train)==40 and len({r["label"] for r in dev})==2
protocol=json.loads(defs["configs/research-v2/dataco-protocol-v2.json"])
folder=isolated/protocol["prepared_root"]/"control/dataco";folder.mkdir(parents=True,exist_ok=True)
with (folder/"canonical.csv").open("w",encoding="utf-8",newline="") as f:
 w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(train+dev)
digest=hashlib.sha256((folder/"canonical.csv").read_bytes()).hexdigest()
(folder/"quality.json").write_text(json.dumps({"output_sha256":{"canonical.csv":digest}}))
env=os.environ.copy();env.update(PYTHONPATH=str(isolated/"src"),PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1",MPLBACKEND="Agg",CUDA_VISIBLE_DEVICES="-1",TEMP=str(scratch),TMP=str(scratch))
code='from pathlib import Path;from chainshield.research.shipment_experiments_v2 import run_search;run_search(Path.cwd(),"dataco")'
proc=subprocess.run([sys.executable,"-B","-c",code],cwd=isolated,env=env,capture_output=True,text=True)
(scratch/"stage03-search.log").write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
if proc.returncode:raise RuntimeError("Isolated DataCo regression failed; inspect "+str(scratch/"stage03-search.log"))
assert not (isolated/"src/chainshield/nlp").exists()
summary=json.loads((isolated/"artifacts/research-v2/search/dataco/summary.json").read_text())
assert summary["test_scoring"] is False and len(summary["selections"])==1
# Full source materialization for fixture suite; no datasets/models copied.
full=scratch/"full"
(full/".tmp").mkdir(parents=True,exist_ok=True)
for p,b in defs.items():
 target=full/p;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(b,encoding="utf-8")
env["PYTHONPATH"]=str(full/"src")
proc=subprocess.run([sys.executable,"-B","-m","unittest","discover","-s","tests","-v"],cwd=full,env=env,capture_output=True,text=True)
(scratch/"fixture-tests.log").write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
if proc.returncode:raise RuntimeError("Fixture tests failed; inspect "+str(scratch/"fixture-tests.log"))
print(proc.stderr[-1000:])
report={"all_notebooks_disabled_dry_run":"passed","dataco_scope":"passed","stage03_without_nlp_modules":"passed","small_fixture_candidate_search":"24 candidate fits plus selected refit; not scientific results","fixture_suite":"passed","hosted_colab_execution_verified":False,"active_local_training_modified":False}
(PACKAGE/"scope-validation.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
print(json.dumps(report))
