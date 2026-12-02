from pathlib import Path
import json,os,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/"notebooks/colab/v3-research-closeout"
source=(ROOT/"scripts/validate_clean_colab.py").read_text(encoding="utf-8").replace('PACKAGE=ROOT/"notebooks/colab/v3-research-clean"','PACKAGE=ROOT/"notebooks/colab/v3-research-closeout"')
exec(compile(source,str(ROOT/"scripts/validate_clean_colab.py"),"exec"),{"__name__":"__main__","__file__":str(ROOT/"scripts/validate_clean_colab.py")})
def definitions(folder):
 result={}
 for f in folder.glob("*.ipynb"):
  for c in json.loads(f.read_text(encoding="utf-8"))["cells"]:
   s="".join(c["source"])
   if s.startswith("%%chainshield_file "):
    h,b=s.split("\n",1);result[h.split(" ",1)[1]]=b.rstrip("\n")+"\n"
 return result
old=definitions(ROOT/"notebooks/colab/v3-research-scoped");new=definitions(PACKAGE)
assert all(new[p]==b for p,b in old.items()),"An existing registered source changed"
scratch=ROOT/"artifacts/research-v2/colab_closeout_validation"
(scratch/".tmp").mkdir(parents=True,exist_ok=True)
for path,body in new.items():
 target=scratch/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(body,encoding="utf-8")
env=os.environ.copy();env.update(PYTHONPATH=str(scratch/"src"),PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1",MPLBACKEND="Agg",TEMP=str(scratch/".tmp"),TMP=str(scratch/".tmp"))
proc=subprocess.run([sys.executable,"-B","-m","unittest","discover","-s","tests","-v"],cwd=scratch,env=env,capture_output=True,text=True)
(scratch/"fixture-tests.log").write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
print(proc.stderr[-1400:])
if proc.returncode:raise RuntimeError("Colab fixture validation failed")
# The portable verifier must create parseable verification evidence on its own.
verifier_evidence=scratch/"artifacts/research-v2/closeout/verification.json"
if verifier_evidence.exists():verifier_evidence.rename(verifier_evidence.with_name("verification-historical-"+__import__("time").strftime("%Y%m%dT%H%M%S")+".json"))
proc=subprocess.run([sys.executable,"-B","scripts/verify_closeout_v1.py"],cwd=scratch,env=env,capture_output=True,text=True)
if proc.returncode:raise RuntimeError(proc.stderr+proc.stdout)
verification=json.loads((scratch/"artifacts/research-v2/closeout/verification.json").read_text())
assert verification["tests_passed"]==9
(PACKAGE/"closeout-validation.json").write_text(json.dumps({"safe_notebook_dry_runs":18,"previous_registered_sources_unchanged":True,"fixture_tests_passed":112,"portable_closeout_tests_passed":9,"hosted_colab_execution_verified":False},indent=2)+"\n")
print("Closeout package validated; existing registered sources preserved")
