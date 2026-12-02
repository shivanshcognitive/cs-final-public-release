"""Validate authored notebooks without executing training, downloads or Drive access."""
from pathlib import Path
import ast,contextlib,hashlib,io,json,sys
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/"notebooks/colab/v3-research-clean"
def main():
    manifest=json.loads((PACKAGE/"replication-manifest.json").read_text())
    definitions={};seen=set();checks=[]
    for path in sorted(PACKAGE.glob("*.ipynb")):
        book=json.loads(path.read_text(encoding="utf-8"));registered={}
        class Shell:
            def register_magic_function(self,fn,*args):registered["magic"]=fn
        ns={"__name__":"notebook_safety_check","get_ipython":lambda:Shell()}
        count=0
        with contextlib.redirect_stdout(io.StringIO()):
            for index,c in enumerate(book["cells"]):
                if c["cell_type"]!="code":continue
                source="".join(c["source"]);count+=1
                if source.startswith("%%chainshield_file "):
                    header,body=source.split("\n",1);name=header.split(" ",1)[1].strip()
                    if name in definitions:raise ValueError("Repeated source ownership: "+name)
                    definitions[name]=body.rstrip("\n")+"\n"
                    if name.endswith(".py"):ast.parse(body)
                    if name.endswith(".json"):json.loads(body)
                    registered["magic"](name,body)
                else:
                    ast.parse(source)
                    # Safety switches remain False, so only in-memory definitions/checks run.
                    exec(compile(source,str(path.name)+":"+str(index),"exec"),ns)
        for flag in ("ENABLE_DRIVE","BOOTSTRAP_EXPERIMENT","RUN_STAGE","ALLOW_PACKAGE_INSTALL","ALLOW_DATA_DOWNLOADS","ALLOW_PRETRAINED_DOWNLOADS"):
            if ns.get(flag) is not False:raise ValueError("Unsafe default "+flag)
        if ns.get("EXPERIMENT_ID")!="colab-cpu-v3-clean":raise ValueError("Mixed package IDs")
        config=next("".join(c["source"]) for c in book["cells"] if "".join(c["source"]).startswith("EXPERIMENT_ID ="))
        assert 'os.environ["MPLBACKEND"] = "Agg"' in config
        checks.append({"notebook":path.name,"code_cells":count,"default_disabled_execution":"passed","sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
    if len(checks)!=18:raise ValueError("Expected eighteen notebooks")
    for name,body in definitions.items():
        if hashlib.sha256(body.encode()).hexdigest()!=manifest["source_sha256"][name]:raise ValueError("Definition/manifest mismatch")
        if re_search_windows(body):raise ValueError("Windows runtime dependency: "+name)
    # Configuration/code bindings must reference the new embedded bytes, not inherited hashes.
    digest=lambda name:hashlib.sha256(definitions[name].encode()).hexdigest()
    general=json.loads(definitions["configs/generalization.json"])
    neural=json.loads(definitions["configs/neural.json"])
    assert general["training_config_sha256"]==digest("configs/training.json")
    assert neural["generalization_protocol_sha256"]==digest("configs/generalization.json")
    for name,expected in neural["implementation_components_sha256"].items():assert digest(name)==expected
    scopes={"02A":("dataco",("india_nepal","crisismmd")),"02B":("india_nepal",("dataco","crisismmd")),"02C":("crisismmd",("dataco","india_nepal"))}
    for stage,(dataset,forbidden) in scopes.items():
        item=next(x for x in manifest["notebooks"] if x["stage"]==stage)
        assert "src/chainshield/data/"+dataset+".py" in item["supplied_files"]
        body="\n".join(definitions[name] for name in item["supplied_files"])
        for name in forbidden:assert name not in body,(stage,"Contains another dataset's code",name)
    assert "scripts/cross_dataset_handoff.py" in next(x for x in manifest["notebooks"] if x["stage"]=="02D")["supplied_files"]
    origins=json.loads((PACKAGE/"algorithm-provenance.json").read_text())
    for item in origins:
        nodes=ast.parse(definitions[item["new"]]).body
        node=next(n for n in nodes if isinstance(n,ast.FunctionDef) and n.name==item["function"])
        actual=hashlib.sha256(ast.dump(ast.Module(body=[node],type_ignores=[]),include_attributes=False).encode()).hexdigest()
        assert actual==item["function_ast_sha256"],item
    assert "Run from the approved project checkout" not in definitions["scripts/acquire_colab_datasets.py"]
    assert "illustrated_exports(ROOT,text)" in definitions["scripts/export_research_report.py"]
    result={"verified_at_utc":datetime.now(timezone.utc).isoformat(),"notebooks":checks,"visible_source_files":len(definitions),
            "syntax_json_source_and_config_hash_checks":"passed","default_disabled_execution":"passed",
            "hosted_colab_execution_verified":False,"training_executed":False,"network_requests":False,
            "limits":["Does not prove package installation in Colab","Does not replace real hosted training or Drive interruption testing","Fresh model outputs and scientific conclusions remain pending"]}
    target=PACKAGE/"validation-report.json";target.write_text(json.dumps(result,indent=2)+"\n")
    print("Validated eighteen notebooks; all disabled-action dry runs passed; hosted execution remains unverified.")
def re_search_windows(text):
    import re
    return bool(re.search(r"[A-Za-z]:[\\/](?:DevTools|Users)|project-[12]/(?:src|data|artifacts)",text))
if __name__=="__main__":main()
