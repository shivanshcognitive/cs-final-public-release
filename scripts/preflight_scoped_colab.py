"""Check entrypoint imports with only stage-available sources, then package."""
from pathlib import Path
import ast,json,os,subprocess,sys,zipfile,hashlib
ROOT=Path(__file__).resolve().parents[1];PACKAGE=ROOT/"notebooks/colab/v3-research-scoped"
scratch=ROOT/"artifacts/research-v2/colab_scope_validation/prefix"
scratch.mkdir(parents=True,exist_ok=True);checks=[]
actions={"03":["scripts/train_dataco_controls_v2.py","scripts/search_dataco_v2.py","scripts/verify_dataco_controls_v2.py"],
"04":["scripts/train_text_baselines.py","scripts/search_text_v2.py","scripts/merge_baseline_results_v2.py"],
"05":["scripts/audit_text_robustness.py"],"06":["scripts/evaluate_generalization.py"],
"07":["scripts/train_neural.py"],"08":["scripts/train_neural.py"],"09":["scripts/train_neural.py"],
"10":["scripts/compare_results.py","scripts/research_evaluation_v2.py"],
"11":["scripts/run_inference_examples.py"],"12":["scripts/analyze_errors.py"],
"14":["scripts/export_research_report.py"]}
env=os.environ.copy();env.update(PYTHONPATH=str(scratch/"src"),PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1",MPLBACKEND="Agg",TEMP=str(scratch),TMP=str(scratch))
for f in sorted(PACKAGE.glob("*.ipynb")):
 stage=f.name.split("_")[0]
 for c in json.loads(f.read_text(encoding="utf-8"))["cells"]:
  s="".join(c["source"])
  if s.startswith("%%chainshield_file "):
   h,body=s.split("\n",1);p=h.split(" ",1)[1];target=scratch/p;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(body,encoding="utf-8")
 for entry in actions.get(stage,[]):
  code="import runpy;runpy.run_path("+repr(entry)+",run_name='_import_preflight')"
  proc=subprocess.run([sys.executable,"-B","-c",code],cwd=scratch,env=env,capture_output=True,text=True)
  if proc.returncode:
   (scratch/"failure.log").write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
   raise RuntimeError(stage+" entrypoint import failed: "+entry+"; "+proc.stderr[-1000:])
  checks.append({"stage":stage,"entrypoint":entry,"result":"passed"})
  print(stage,entry,"imports passed",flush=True)
(PACKAGE/"entrypoint-validation.json").write_text(json.dumps({"checks":checks,"scope":"Stage-prefix imports only; no training or network","hosted_execution_verified":False},indent=2)+"\n",encoding="utf-8")
print("Stage-prefix entrypoint checks passed",len(checks))

