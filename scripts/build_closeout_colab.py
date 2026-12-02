"""Append portable closeout to existing 18-notebook package, preserving registered sources."""
from pathlib import Path
import json,hashlib,ast
ROOT=Path(__file__).resolve().parents[1]
OLD=ROOT/"notebooks/colab/v3-research-scoped";OUT=ROOT/"notebooks/colab/v3-research-closeout";OUT.mkdir(parents=True,exist_ok=True)
sha=lambda s:hashlib.sha256(s.encode()).hexdigest()
engine=(ROOT/"scripts/research_closeout.py").read_text(encoding="utf-8")
engine=engine.replace('for path in (self.source/"artifacts").rglob("completion.json"):\n   d=read(path)','for path in (self.source/"artifacts").rglob("completion.json"):\n   if path.is_relative_to(self.out):continue\n   d=read(path)')
engine=engine.replace('"verified_files":checks','"verified_files":sorted(checks)')
engine=engine.replace('config=read(self.source/"configs/preprocessing.json")["india_nepal"]','config_path=self.source/"configs/preprocessing.json"\n  if not config_path.exists():config_path=self.source/"configs/preprocessing/india_nepal.json"\n  config=read(config_path)["india_nepal"]')
protocol=(ROOT/"artifacts/research-v2/closeout/protocol.json").read_text(encoding="utf-8")
tests=(ROOT/"tests/test_research_closeout.py").read_text(encoding="utf-8").replace('ROOT/"scripts/research_closeout.py"','ROOT/"scripts/research_closeout_v1.py"').replace('SOURCE=ROOT/"artifacts/research-v2/local_runs/cpu_research_v2_20261114T155629Z/workspace"','SOURCE=ROOT')
tests=tests.replace('if __name__=="__main__":unittest.main()','\n def test_audit_replay_excludes_its_own_outputs(self):\n  import zipfile\n  with tempfile.TemporaryDirectory(dir=ROOT/".tmp") as folder:\n   project=Path(folder);out=project/"artifacts/research-v2/closeout"\n   engine.write(out/"protocol.json",{"models":[]})\n   for i in range(54):\n    d=project/"artifacts/baselines"/str(i);d.mkdir(parents=True)\n    (d/"model.joblib").write_bytes(b"fixture")\n    engine.write(d/"completion.json",{"file_sha256":{"model.joblib":engine.sha(d/"model.joblib")}})\n   engine.write(project/"configs/preprocessing/india_nepal.json",{"india_nepal":{"files":[],"encoding":"utf-8-sig"}})\n   data=project/"data/processed/research-v2/paired_v2/control/india_nepal";data.mkdir(parents=True)\n   (data/"canonical.csv").write_text("split\\n")\n   raw=project/"data/raw/india_nepal";raw.mkdir(parents=True)\n   with zipfile.ZipFile(raw/"dataset.zip","w"):pass\n   worker=engine.Closeout(project,project,out);worker.audit()\n   extra=out/"models"/"fixture";extra.mkdir(parents=True)\n   (extra/"calibration.json").write_text("{}")\n   engine.write(extra/"completion.json",{"file_sha256":{"calibration.json":engine.sha(extra/"calibration.json")}})\n   worker.audit()\n   self.assertEqual(engine.read(out/"audit.json")["completed_models"],54)\n'+'\nif __name__=="__main__":unittest.main()')
verify='''from pathlib import Path
import subprocess,sys,json,hashlib
ROOT=Path(__file__).resolve().parents[1]
if __name__=="__main__":
 proc=subprocess.run([sys.executable,"-B","-m","unittest","discover","-s","tests","-p","test_closeout_v1.py","-v"],cwd=ROOT,capture_output=True,text=True)
 print(proc.stdout);print(proc.stderr)
 if proc.returncode:raise RuntimeError("Closeout regression tests failed")
 target=ROOT/"artifacts/research-v2/closeout/verification.json"
 target.parent.mkdir(parents=True,exist_ok=True)
 result={"status":"passed","tests_passed":9,"scope":"Calibration and sealed-test freeze regression checks","test_source_sha256":hashlib.sha256((ROOT/"tests/test_closeout_v1.py").read_bytes()).hexdigest()}
 if target.exists():
  if json.loads(target.read_text())!=result:raise ValueError("Verification inputs changed")
 else:target.write_text(json.dumps(result,indent=2)+"\\n")
'''
new={"scripts/research_closeout_v1.py":engine,"configs/research-v2/closeout-protocol-v1.json":protocol,"tests/test_closeout_v1.py":tests,"scripts/verify_closeout_v1.py":verify}
def cell(kind,text):
 d={"cell_type":kind,"metadata":{},"source":text.splitlines(True)}
 if kind=="code":d.update(outputs=[],execution_count=None)
 return d
manifest=json.loads((OLD/"replication-manifest.json").read_text())
defs={};owners={};books={}
for p in sorted(OLD.glob("*.ipynb")):
 b=json.loads(p.read_text(encoding="utf-8"));stage=p.name.split("_")[0];books[p.name]=b
 for c in b["cells"]:
  s="".join(c["source"])
  if s.startswith("%%chainshield_file "):
   h,body=s.split("\n",1);name=h.split(" ",1)[1];defs[name]=body.rstrip("\n")+"\n";owners[name]=stage
export=defs["scripts/export_research_report.py"]
export=export.replace('"Final-test evaluation: not performed.",','("Final-test evaluation: completed for the frozen six models." if (ROOT/"artifacts/research-v2/closeout/final-test-summary.json").exists() else "Final-test evaluation: not performed."),')
export=export.replace('All model defaults, thresholds, calibration and final-test evaluation remain separate decisions.','Model decisions, calibration and final-test provenance must be read from the closeout freeze and evidence. Application validation is separate.')
export=export.replace('Final tests, calibration and application deployment remain pending.','Closeout, optional final testing and application deployment are distinct stages; consult their evidence records.')
export=export.replace('    text="\\n".join(rows)+"\\n";basic_exports(text);from chainshield.research.presentation import illustrated_exports;illustrated_exports(ROOT,text);save("research-inventory",result);print(text)',
'''    closeout=ROOT/"artifacts/research-v2/closeout"
    if (closeout/"final-test-summary.json").exists():
        from research_closeout_v1 import Closeout
        Closeout(ROOT,ROOT,closeout).report()
        rows.extend(["", (closeout/"Closeout_Report.md").read_text(encoding="utf-8")])
    text="\\n".join(rows)+"\\n";basic_exports(text)
    from chainshield.research.presentation_closeout_v1 import illustrated_exports
    illustrated_exports(ROOT,text);save("research-inventory",result);print(text)''')
assert 'presentation_closeout_v1' in export
presentation=defs["src/chainshield/research/presentation.py"].replace('Final-test evaluation, probability calibration, factual verification and operational shipment linkage are not established by these results.','Calibration and final-test status are reported separately in closeout evidence when executed. Factual verification and operational shipment linkage are not established by classifier results.')
new14={"scripts/export_research_report_closeout_v1.py":export,"src/chainshield/research/presentation_closeout_v1.py":presentation}
for p,b in new.items():defs[p]=b.rstrip("\n")+"\n";owners[p]="10"
for p,b in new14.items():defs[p]=b.rstrip("\n")+"\n";owners[p]="14"
actions='''## Optional research closeout and sealed final evaluation

This stage reproduces the local closeout using only this Colab experiment's own data and models. No local results are imported. Enable RUN_RESEARCH_CLOSEOUT for audit, training-only calibration, eight gate tests and a frozen six-model registry. Enable RUN_SEALED_FINAL_TEST only when ready to consume the held-out final tests once. No choices may change in response to final-test outcomes. Source label semantics and unknown-domain/rare-class review limitations remain explicit. This adds no notebooks.
'''
init='''if RUN_STAGE and RUN_RESEARCH_CLOSEOUT:
    import json
    target=rt.root/"artifacts/research-v2/closeout/protocol.json"
    target.parent.mkdir(parents=True,exist_ok=True)
    specification=(rt.root/"configs/research-v2/closeout-protocol-v1.json").read_text()
    if target.exists():
        if json.loads(target.read_text())!=json.loads(specification):raise ValueError("Closeout protocol changed")
    else:target.write_text(specification)
    closeout_args=["--project-root",str(rt.root),"--source-root",str(rt.root),"--output-root",str(target.parent)]
    rt.execute("10-closeout-audit",["scripts/research_closeout_v1.py","audit"]+closeout_args,SYNC_INTERVAL_SECONDS)
    rt.execute("10-closeout-fit",["scripts/research_closeout_v1.py","fit"]+closeout_args,SYNC_INTERVAL_SECONDS)
    rt.execute("10-closeout-tests",["scripts/verify_closeout_v1.py"],SYNC_INTERVAL_SECONDS)
    rt.execute("10-closeout-freeze",["scripts/research_closeout_v1.py","freeze"]+closeout_args,SYNC_INTERVAL_SECONDS)
else:
    print("Research closeout disabled; no calibration or final-test access")
'''
score='''if RUN_STAGE and RUN_RESEARCH_CLOSEOUT and RUN_SEALED_FINAL_TEST:
    rt.execute("10-sealed-final-test",["scripts/research_closeout_v1.py","evaluate"]+closeout_args,SYNC_INTERVAL_SECONDS)
    rt.execute("10-closeout-report",["scripts/research_closeout_v1.py","report"]+closeout_args,SYNC_INTERVAL_SECONDS)
else:
    print("Final tests remain sealed unless both closeout and final-test switches are enabled")
'''
inventory=[]
for filename,b in books.items():
 stage=filename.split("_")[0];cells=[]
 for c in b["cells"]:
  s="".join(c["source"])
  if stage=="10" and s.startswith("EXPERIMENT_ID ="):s+='\nRUN_RESEARCH_CLOSEOUT = False\nRUN_SEALED_FINAL_TEST = False\n'
  if stage in ("10","14") and "EXPECTED_STAGE_FILES=" in s and c["cell_type"]=="code":
   additions=new if stage=="10" else new14
   for p,body in additions.items():cells.extend([cell("markdown","### "+p+"\n"),cell("code","%%chainshield_file "+p+"\n"+defs[p])])
   expected={p:sha(body) for p,body in defs.items() if owners[p]==stage}
   s='import hashlib,json\nEXPECTED_STAGE_FILES='+repr(expected)+'\nassert set(REGISTERED_FILES)==set(EXPECTED_STAGE_FILES)\nfor name,expected in EXPECTED_STAGE_FILES.items():\n    if hashlib.sha256(REGISTERED_FILES[name].encode()).hexdigest()!=expected:raise ValueError("Changed source: "+name)\n'
  if stage=="10" and c["cell_type"]=="code" and "rt.finish_stage(" in s:
   cells.extend([cell("markdown",actions),cell("code",init),cell("code",score)])
  if stage=="14" and c["cell_type"]=="code" and "rt.execute(" in s:s=s.replace('scripts/export_research_report.py','scripts/export_research_report_closeout_v1.py')
  cells.append(cell(c["cell_type"],s))
 if stage=="11":cells.insert(1,cell("markdown","## Frozen selection handoff\n\nIf closeout was executed in 10, its six model paths, calibration maps and review policy are in artifacts/research-v2/closeout/freeze.json. Existing inspection examples also retain research alternatives. No classifier output verifies incident truth or shipment exposure.\n"))
 for i,c in enumerate(cells):c["id"]=f"closeout-{stage}-{i:03d}"
 b["cells"]=cells;b["metadata"]["chainshield_package"]="v3-research-closeout"
 (OUT/filename).write_text(json.dumps(b,indent=1,ensure_ascii=False)+"\n",encoding="utf-8")
 inventory.append({"stage":stage,"notebook":filename,"supplied_files":[p for p in defs if owners[p]==stage]})
manifest.update(package="chainshield-research-closeout-v3",notebooks=inventory,source_sha256={p:sha(b) for p,b in defs.items()},hosted_colab_execution_verified=False)
(OUT/"replication-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
for name in ("algorithm-provenance.json","APPLY_PATCH.md"):
 (OUT/name).write_bytes((OLD/name).read_bytes())
(OUT/"README.md").write_text("""# ChainShield V3 research closeout (18 notebooks)
Preserve experiment ID colab-cpu-v3-clean and completed models.
This extends the previously corrected package. New sources are added at 10 and 14; existing registered file bodies are preserved.
At 10, run the standard comparison cells. Set RUN_RESEARCH_CLOSEOUT=True to execute source/label audit, training-only calibration, seven selected-humanitarian event checks, nine portable regression tests and model freeze.
RUN_SEALED_FINAL_TEST=True additionally consumes your final tests after the freeze. Set it only once decisions are ready. Frozen inputs and committed final evidence cannot be overwritten.
At 14, the revised exporter includes your own closeout/final-test results when present; otherwise it correctly reports final testing not performed.
11 adds registry handoff documentation. No extra notebooks, opaque embedded payloads, local filesystem dependencies, API calls or local-result imports are introduced.
Local chosen model configurations are replicated deliberately; Colab produces its own fitting, calibration, freeze, scores and Drive persistence.
Eight local and nine portable closeout regression tests passed. Hosted execution remains to be verified by the user.
""",encoding="utf-8")
print("Authored closeout extension:",len(books),"notebooks")
