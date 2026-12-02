"""Explain every cell in current notebooks 00-04, without executing or modifying them."""
from pathlib import Path
from datetime import datetime,timezone
import ast,json,hashlib,html
ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/"notebooks/colab/v3-research-clean"
OUT=ROOT/"docs/research-v2/notebook-cell-guides"
OUT.mkdir(parents=True,exist_ok=True)
MODULES=json.loads((OUT/"module-explanations.json").read_text())
ACTIONS=json.loads((OUT/"action-explanations.json").read_text())
STAGES={"00":"Environment and shared infrastructure","01":"Dataset acquisition","02A":"DataCo preparation and EDA","02B":"India-Nepal preparation and EDA","02C":"CrisisMMD preparation and EDA","02D":"Cross-dataset validation and handoff","03":"DataCo shipment-risk modeling","04":"India-Nepal and CrisisMMD text modeling"}
METHODS={"environment":"Create/reuse the managed CPU environment and verify its freeze.","restore":"Restore committed files and valid checkpoint pairs from Drive.","sync":"Publish verified committed bytes and update the workspace index.","collect_committed":"Select complete artifact bundles and registered source definitions for persistence.","execute":"Run the isolated worker with logs, resource sampling and periodic synchronization.","finish_stage":"Verify required outputs, synchronize evidence and record completion.","require_stage":"Require an earlier persisted stage completion record.","install_sources":"Write verified stage definitions without replacing conflicting source bindings.","verify_stage_outputs":"Validate the requested stage's terminal artifacts/counts.","resource_sample":"Read the Colab/Linux worker's process CPU and memory evidence.","verify_archive":"Check archive file hashes and optional checkpoint pairs.","writer":"Enforce single-writer access to the experiment.","clear_stale_lock":"Clear the writer lock only after explicit no-other-writer confirmation.","prepare_research":"Regenerate verified inputs and enforce cohort/class/test-preservation rules.","build_profiles":"Select eligible training data and dispatch its dataset-specific profile.","export_profiles":"Write statistical JSON/CSV/Markdown evidence and completion hashes.","render":"Render figures and the integrated review after checking profile sources.","dataco_profile":"Calculate training-only order/feature/target summaries.","text_profile":"Calculate training-only text/class/source/length/vocabulary evidence.","inner_indices":"Construct chronological/group-based inner validation and check class coverage.","candidates":"Enumerate the bounded comparison settings.","winner":"Select by macro-F1 with the declared convergence/tie/simplicity policy.","run_search":"Execute inner-validation comparisons and the locked selected refit; see the dependency finding.","prepare_baseline":"Prepare only the selected raw dataset and write its baseline/readiness evidence.","prepare_dataset":"Build/verify the selected dataset's revised prepared bundles.","eda_dataset":"Build/render the selected dataset's EDA variants.","assemble":"Validate the three completed preparations and copy verified files into the modeling layout.","load_order_partitions":"Load eligible verified training/development orders.","load_text_partitions":"Load the selected text task/view with identity and group isolation.","build_risk_models":"Construct the four fixed DataCo controls.","build_text_baseline":"Construct the fixed training-fitted TF-IDF/Logistic Regression pipeline.","train_validate":"Fit training data, evaluate development predictions and record timing/warnings.","evaluate_predictions":"Calculate classification and applicable probability metrics/curves.","save_artifact":"Serialize a trusted model and verify reloaded predictions against the full development batch.","main":"Worker entry point: parse arguments and execute the requested action; registration does not call it."}
def title(s):
    return next((x.strip().lstrip("#").strip().replace(" ? "," | ")[:140] for x in s.splitlines() if x.strip()),"Empty cell")
def inventory(body):
    result=[]
    for node in ast.parse(body).body:
        nodes=[node]+[n for n in node.body if isinstance(n,ast.FunctionDef)] if isinstance(node,ast.ClassDef) else [node]
        for n in nodes:
            if not isinstance(n,(ast.FunctionDef,ast.ClassDef)):continue
            name=(node.name+"."+n.name) if n is not node else n.name
            doc=ast.get_docstring(n)
            note=METHODS.get(n.name,doc.splitlines()[0] if doc else "Defines this module/component operation; it is not invoked by registration.")
            result.append((name,note))
    return result
def describe(stage,number,c):
    s="".join(c["source"]);key=stage+":"+str(number)
    if c["cell_type"]=="markdown":
        if s.startswith("### ") and any(p in s for p in MODULES):
            p=next(p for p in MODULES if p in s)
            return ["File label: "+p,"Identifies the file registered by the following implementation cell.","Rendering this text reads/writes no project files.","Match this path to the source-definition explanation below.",[]]
        if "Inputs and outputs" in s or "Prerequisites and outputs" in s:
            note="The executable require_stage call performs the real prerequisite check."
            if stage=="02B":note="Stale text says complete 02A; actual cell 16 requires 01. B is independently executable."
            if stage=="02C":note="Stale text says complete 02B; actual cell 18 requires 01. C is independently executable and can acquire missing tokenizer assets."
            return [title(s),"States the intended incoming evidence and saved outputs.","This text does not verify prerequisites or create outputs.",note,[]]
        if "Recovery and boundaries" in s:return [title(s),"Explains single-writer operation, interruption recovery and prediction boundaries.","Instructional text only.","A kernel restart can leave partial /content files. A clean temporary runtime restores verified Drive evidence; preserve the archive and do not force stage markers.",[]]
        if "Configuration" in s:return [title(s),"Introduces the experiment identity and opt-in execution permissions.","Edit the following configuration code cell before running actions.","Keep the clean experiment ID/folder consistent across the package; default False means no requested action executes.",[]]
        if "definitions" in s.lower() or "Readable stage implementation" in s:return [title(s),"Explains the visible source-definition mechanism and stage ownership.","Definitions are first registered in memory, then installed by a later action.","Registering source is different from importing it, acquiring data or fitting a model.",[]]
        if "Attach" in s:return [title(s),"Introduces Drive attachment/restoration and stage checks.","The following code cells perform actual runtime/file operations.","Drive/bootstrap must be enabled and the controller hash must match this experiment.",[]]
        if "Persist" in s or "hand over" in s:return [title(s),"Introduces final verification and synchronization for this notebook.","The following completion action checks outputs and writes a completion record.","Run it only after all earlier actions succeed; do not bypass an error by fabricating completion.",[]]
        if "Pinned tokenizer" in s:return [title(s),"Separates actual tokenizer-length measurement from classifier training.","The next action acquires/verifies tokenizer-only files if necessary.","B/C may reuse the same assets. No classifier weights are downloaded in these EDA actions.",[]]
        if "Data understanding" in s:return [title(s),"States the selected dataset's preparation questions, class/split safeguards and analysis boundaries.","The next worker action performs preparation; this Markdown does not.","Structural whole-file integrity checks are permitted; training-only EDA and sealed final-test performance remain separate.",[]]
        if "Results" in s or "Measured EDA" in s:return [title(s),"Explains how to interpret the following saved measurements.","Reading this text does not produce measurements.","Preparation charts and development scores do not establish final-test performance, causal effects or factual incident truth.",[]]
        return [title(s),"Introduces the notebook or the next action and its intended scope.","Markdown is explanatory text; it does not run code.","Use the following executable cell and the review findings to distinguish intended wording from actual behavior.",[]]
    if s.startswith("%%chainshield_file "):
        h,body=s.split("\n",1);path=h.split(" ",1)[1].strip()
        if path not in MODULES:raise ValueError("Missing explanation for "+path)
        note=MODULES[path]
        details=inventory(body) if path.endswith(".py") else [("Configuration keys",", ".join(json.loads(body).keys()))]
        return [note[0]+" ["+path+"]",note[1],"Registers text in REGISTERED_FILES, not an executed module. "+note[2],note[3],details]
    if key in ACTIONS:return ACTIONS[key]+[[]]
    if s.startswith("EXPERIMENT_ID ="):return ["Configure this notebook","Sets experiment/folder, run/install/download switches, recovery controls and sync interval.","Changes kernel variables; RUN_STAGE=True also sets worker MPLBACKEND=Agg. It does not yet mount Drive, prepare data or fit models.","Enable Drive/bootstrap/RUN_STAGE for real work. A fresh temporary environment may need package-install permission again.",[]]
    if "def register_stage_file(" in s:return ["Register the readable-source cell magic","Creates/reset REGISTERED_FILES and registers %%chainshield_file with IPython.","Only notebook memory changes; no source files are written yet.","Rerunning this cell clears earlier registered definitions. Rerun all source-definition cells before checksum verification.",[]]
    if "EXPECTED_STAGE_FILES" in s:return ["Verify all registered source definitions","Checks expected file names and SHA-256 fingerprints of the registered UTF-8 source text.","In-memory integrity checks run and a count is printed only if successful.","Hashes check consistency, not correctness or scientific validity. Do not change the expected hashes to force acceptance.",[]]
    if s.startswith("# Connect the Colab experiment"):
        origin="registered controller text" if stage=="00" else "00's persisted controller from Drive"
        return ["Attach Drive and instantiate the runtime","Verifies and loads "+origin+", then constructs rt, the Replica runtime object.","With bootstrap enabled, mounts Drive, opens/creates the experiment and restores verified committed files. Optional lock recovery is separately gated.","This performs real Drive/filesystem operations. Disabled bootstrap leaves rt=None; do not mix package/controller versions.",[]]
    if "rt.install_sources(REGISTERED_FILES)" in s:
        required=[]
        for node in ast.walk(ast.parse(s)):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=="require_stage" and node.args and isinstance(node.args[0],ast.Constant):required.append(str(node.args[0].value))
        return ["Check prerequisites and install stage files","Requires completion of "+(", ".join(required) or "the earlier documented setup")+", then commits the registered definitions.","Writes/verifies stage files and runs the managed-environment check where called; it does not itself fit a model.","If the runtime environment is temporary/new, ALLOW_PACKAGE_INSTALL may need to be True even when 00 completed on Drive earlier.",[]]
    if "rt.finish_stage(" in s:return ["Verify, persist and complete this notebook","Checks the terminal evidence required for stage "+stage+" and synchronizes committed outputs.","Writes control/notebooks/"+stage+".json after its checks succeed.","This is workflow/integrity evidence, not a claim of final predictive quality. Stop after earlier errors instead of forcing completion.",[]]
    raise ValueError("Unexplained code cell "+key+" "+title(s))
books=[]
for path in sorted(PACKAGE.glob("*.ipynb")):
    stage=path.name.split("_",1)[0]
    if stage not in STAGES:continue
    b=json.loads(path.read_text(encoding="utf-8"));cells=[]
    for n,c in enumerate(b["cells"],1):
        heading,explanation,execution,review,details=describe(stage,n,c)
        cells.append({"number":n,"cell_id":c.get("id"),"type":c["cell_type"],"title":heading,"explanation":explanation,"execution":execution,"review":review,"details":details})
    books.append({"stage":stage,"title":STAGES[stage],"filename":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"cells":cells})
assert len(books)==8 and sum(len(b["cells"]) for b in books)==235
intro=[
"Numbers are 1-based positions from the top, including Markdown cells. They are not execution counters such as [7]. Extra user-added cells shift positions; use headings/file names and the recorded cell IDs to match.",
"This guide documents the current distributed clean dataset-labeled package, using colab-cpu-v3-clean. Creating it does not execute or modify notebook sources or the frozen local training runtime.",
"Lifecycle: configure -> register source text -> verify hashes -> attach/restore -> install definitions -> run workers -> inspect evidence -> verify/persist completion.",
"Temporary work is under /content/chainshield_colab/colab-cpu-v3-clean. Persistent work is under My Drive/ChainShield-Colab/experiments/colab-cpu-v3-clean. The temporary environment may need rebuilding from its saved package freeze.",
"00 provides reusable infrastructure; 01 acquires data; A/B/C prepare their own datasets; D validates/assembles files; 03/04 fit controls and selected development-research models.",
"Integrity checks may hash whole files and protect final-test identities. EDA/model selection use their declared partitions; final-test performance is not calculated here."
]
findings=[
("03 candidate-stage dependency issue","03 cell 16 defines run_search with an unconditional import of chainshield.nlp.baseline.load_text_partitions. That module is first supplied by 04, while 04 requires 03 to finish. Therefore fresh sequential 03 cell 40 can fail before candidate fitting. The fully materialized local training runtime already has the module and is unaffected."),
("Proposed correction, not applied in this explanation task","Move that import inside an if dataset != 'dataco' guard. Release the source/checksum correction coherently, taking existing archive bindings into account; do not hand-edit a hash or run 04 first to bypass stage order."),
("Stale preparation prerequisite text","02B cell 2 says complete 02A and 02C cell 2 says complete 02B. Their executable prerequisite cells require 01. A/B/C are independently executable; recommended review order remains A, B, C, D."),
("Shared/legacy modeling payloads","03 registers a complete preparation config, a legacy preparation script and shared modeling helpers. Its normal actions execute DataCo modeling. Registering a file does not run all its branches. 04 combines result records, not raw datasets."),
("Representation inspection limits","03 cell 41 primarily prints the selected DataCo pipeline, not SHAP/permutation importance. In 04 cell 28 the named tfidf slot can contain CountVectorizer or TfidfVectorizer. Its synthetic direct-vectorizer example is not an end-to-end prediction."),
("What verification proves","Source hashes, manifests, fixture tests and preparation checks are different from full hosted sequential execution and scientifically useful final-test performance. The findings here come from reading the actual current cells.")
]
md=["# Cell-by-cell guide: notebooks 00 through 04","","8 notebooks / all 235 cells, including 02A-02D.",""]
for p in intro:md.extend([p,""])
md.extend(["## Review findings",""])
for title,body in findings:md.extend(["### "+title,"",body,""])
md.extend(["## Notebook index","","| Notebook | Cells | Filename |","|---|---:|---|"])
for b in books:md.append("| "+b["stage"]+" - "+b["title"]+" | "+str(len(b["cells"]))+" | "+b["filename"]+" |")
md.append("");sections=[];nav=[]
for b in books:
    sid="nb-"+b["stage"];nav.append('<a href="#'+sid+'">'+html.escape(b["stage"]+" - "+b["title"])+'</a>')
    md.extend(["## "+b["stage"]+" - "+b["title"],"",b["filename"]+"; "+str(len(b["cells"]))+" cells.",""]);cards=[]
    for c in b["cells"]:
        heading="Cell "+str(c["number"]).zfill(2)+" - "+c["title"]
        md.extend(["### "+heading,"","Type: "+c["type"]+"; cell ID: "+str(c["cell_id"])+".","",c["explanation"],"","**When this cell runs:** "+c["execution"],"","**Review / expected result:** "+c["review"],""])
        detail=""
        if c["details"]:
            md.extend(["Defined components / configuration keys:",""])
            for name,body in c["details"]:md.append("- "+name+": "+body)
            md.append("")
            detail='<details><summary>Defined components / configuration keys</summary><ul>'+''.join('<li><code>'+html.escape(name)+'</code>: '+html.escape(body)+'</li>' for name,body in c["details"])+'</ul></details>'
        cards.append('<article class="cell" id="'+sid+'-'+str(c["number"])+'"><h3>'+html.escape(heading)+'</h3><span class="badge">'+c["type"]+'</span><p>'+html.escape(c["explanation"])+'</p><p><b>When this cell runs:</b> '+html.escape(c["execution"])+'</p><p><b>Review / expected result:</b> '+html.escape(c["review"])+'</p>'+detail+'<p class="meta">Cell ID: '+html.escape(str(c["cell_id"]))+'</p></article>')
    sections.append('<section id="'+sid+'"><h2>'+html.escape(b["stage"]+" - "+b["title"])+'</h2><p><code>'+html.escape(b["filename"])+'</code> | '+str(len(b["cells"]))+' cells</p>'+''.join(cards)+'</section>')
md.extend(['## Proposed import correction', '', 'Inside run_search:', '', '    if dataset != "dataco":', '        from chainshield.nlp.baseline import load_text_partitions', '', 'This is a proposed correction only. Notebook sources and registered hashes were not changed by generating this guide.', ''])
(OUT/"Notebook_00_to_04_Cell_by_Cell_Guide.md").write_text("\n".join(md),encoding="utf-8")
style="body{margin:0;background:#edf3f8;color:#16324a;font:16px/1.65 system-ui}header{background:#12314c;color:white;padding:28px}main{max-width:1150px;margin:20px auto;padding:15px}nav{display:flex;flex-wrap:wrap;gap:8px}nav a{background:#dcebf6;color:#16324a;padding:7px 12px;border-radius:7px;text-decoration:none}.cell,.intro,.findings{background:white;padding:22px;margin:16px 0;border-radius:10px;border:1px solid #d2dfeb}h2{padding-top:20px}h3{line-height:1.35}.badge{background:#dceef1;color:#0c6072;padding:3px 10px;border-radius:5px}.meta{font-size:12px;color:#617487}code{font-size:13px;overflow-wrap:anywhere}details{border-top:1px solid #d2dfeb;padding-top:10px}input{padding:12px;width:95%;font:inherit;margin-top:14px}.findings{border-left:6px solid #bd7e27}@media print{nav,input{display:none}.cell{break-inside:avoid}body{background:white}header{color:black;background:white}}"
script="document.getElementById('search').addEventListener('input',e=>{const q=e.target.value.toLowerCase();document.querySelectorAll('.cell').forEach(c=>c.style.display=c.textContent.toLowerCase().includes(q)?'':'none')});"
document='<!doctype html><html><head><meta charset="utf-8"><title>ChainShield cell-by-cell guide 00-04</title><style>'+style+'</style></head><body><header><h1>ChainShield: notebooks 00 through 04</h1><p>Detailed explanation of 8 notebooks and all 235 cells</p></header><main><nav>'+''.join(nav)+'</nav><input id="search" placeholder="Search by cell, file, concept or action"><div class="intro">'+''.join('<p>'+html.escape(p)+'</p>' for p in intro)+'</div><div class="findings"><h2>Current-code review findings</h2>'+''.join('<h3>'+html.escape(t)+'</h3><p>'+html.escape(p)+'</p>' for t,p in findings)+'</div>'+''.join(sections)+'</main><script>'+script+'</script></body></html>'
(OUT/"Notebook_00_to_04_Cell_by_Cell_Guide.html").write_text(document,encoding="utf-8")
(OUT/"cell-guide-index.json").write_text(json.dumps({"created_at_utc":datetime.now(timezone.utc).isoformat(),"notebooks":books,"findings":findings,"notebook_source_modified":False,"research_model_training":False},indent=2)+"\n",encoding="utf-8")
print("Guide complete:",len(books),"notebooks;",sum(len(b["cells"]) for b in books),"cells.")
print(OUT/"Notebook_00_to_04_Cell_by_Cell_Guide.html")
