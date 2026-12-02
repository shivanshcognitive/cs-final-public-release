"""Author the self-contained research Colab notebooks. Does not execute their stages."""
from pathlib import Path
import json,hashlib,re,copy,ast
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
OLD=ROOT/"notebooks/colab/standalone-drive-v3"
OUT=ROOT/"notebooks/colab/v3-research"
def sha(s):return hashlib.sha256(s.encode()).hexdigest()
def text(cell):return "".join(cell["source"])
def cell(kind,source):
    data={"cell_type":kind,"metadata":{},"source":source.splitlines(True)}
    if kind=="code":data.update(execution_count=None,outputs=[])
    return data
books={p.name:json.loads(p.read_text(encoding="utf-8")) for p in sorted(OLD.glob("*.ipynb"))}
files={};owner={}
for name,b in books.items():
    for c in b["cells"]:
        s=text(c)
        if s.startswith("%%chainshield_file "):
            path,body=s.split("\n",1);path=path.split(" ",1)[1].strip()
            files[path]=body.rstrip("\n")+"\n";owner[path]=name[:2]
for path in ["src/chainshield/research/__init__.py","src/chainshield/research/eda.py","src/chainshield/research/plots.py",
             "src/chainshield/research/preparation.py","src/chainshield/research/experiments.py","scripts/research_workflow.py",
             "configs/research-v2/preparation.json","configs/research-v2/reproduction-contract.json","configs/research-v2/feature-groups.json","configs/research-v2/experiment-protocol.json"]:
    files[path]=(ROOT/path).read_text(encoding="utf-8").rstrip("\n")+"\n";owner[path]="02"
for p in sorted((ROOT/"tests").glob("test_research*.py")):
    if "preprocessing_audit" in p.name:continue
    files[p.relative_to(ROOT).as_posix()]=p.read_text(encoding="utf-8").rstrip("\n")+"\n";owner[p.relative_to(ROOT).as_posix()]="13"
# Tokenizer-only assets are needed during preparation, before fitting any model.
owner["src/chainshield/nlp/transformer.py"]="02"
owner["configs/training.json"]="02"
files["src/chainshield/research/evaluation.py"]=(ROOT/"src/chainshield/research/evaluation.py").read_text(encoding="utf-8");owner["src/chainshield/research/evaluation.py"]="10"
files["src/chainshield/research/presentation.py"]=(ROOT/"src/chainshield/research/presentation.py").read_text(encoding="utf-8");owner["src/chainshield/research/presentation.py"]="14"
files["scripts/research_workflow.py"]=files["scripts/research_workflow.py"].replace('"kind":"count"','"kind":"count"')
# Fixed-control baseline, template audit and transfer paths all use the revised control cohort.
for path in ["scripts/train_shipment_baselines.py","scripts/train_text_baselines.py","scripts/audit_text_robustness.py","scripts/evaluate_generalization.py"]:
    source=files[path]
    source=source.replace("ROOT / 'data/processed'","ROOT / 'data/processed/research-v2/paired_v2/control'")
    source=source.replace('ROOT/"data/processed"','ROOT/"data/processed/research-v2/paired_v2/control"')
    files[path]=source
# Primary neural runs use the task-selected normalization; domain stress stays fixed-control.
path="scripts/train_neural.py";source=files[path]
source=source.replace('directory=ROOT/"data/processed"/dataset',
 'directory=ROOT/"data/processed/research-v2/paired_v2/control"/dataset',1)
source=source.replace('parts=load_text_partitions(directory,dataset,name,task.get("view"))',
 'selected_path=ROOT/"artifacts/research-v2/search"/dataset/name/"selection.json"\n        selection=json.loads(selected_path.read_text())\n        variant=selection["candidate"].get("variant","control")\n        main_directory=ROOT/"data/processed/research-v2/paired_v2"/variant/dataset\n        parts=load_text_partitions(main_directory,dataset,name,task.get("view"))')
source=source.replace('"name":"main","train":parts["train"]','"name":"main","preprocessing_variant":variant,"train":parts["train"]')
source=source.replace('for dataset in ("india_nepal","crisismmd"):\n        directory=ROOT/"data/processed"/dataset',
 'for dataset in ("india_nepal","crisismmd"):\n      for variant in ("control","url_mentions"):\n        directory=ROOT/"data/processed/research-v2/paired_v2"/variant/dataset')
# Protect selection records and all prepared variants before binding the neural jobs.
needle='binding={"config_sha256":sha256(config_path)'
source=source.replace(needle,'for selected_path in (ROOT/"artifacts/research-v2/search").glob("*/*/selection.json"):\n        protected[selected_path.relative_to(ROOT).as_posix()]=sha256(selected_path)\n    '+needle)
source=source.replace('"test_evaluated":False,"positive_label":job["positive_label"]',
 '"preprocessing_variant":job.get("preprocessing_variant","control"),"test_evaluated":False,"positive_label":job["positive_label"]')
source=source.replace('device=torch.device("cuda" if torch.cuda.is_available() else "cpu")','device=torch.device("cpu")')
files[path]=source
# New histories contain real prospective diagnostics; domain folds still have no epoch-heldout inspection.
path="src/chainshield/nlp/neural_train.py";source=files[path]
source=source.replace('record["development_macro_f1"]=metrics["macro_f1"]',
 'record["development_macro_f1"]=metrics["macro_f1"]\n            indexes=[classes.index(y) for y in validation["labels"]]\n            record["development_log_loss"]=float(-np.log(np.clip(dev_probs[np.arange(len(indexes)),indexes],1e-15,1)).mean())\n            record["loss_definitions"]={"train":"Arithmetic mean of weighted cross-entropy minibatch losses","development":"Unweighted mean negative log probability of true labels; not the same objective as weighted training loss"}')
source=source.replace('return {"completed":True,"history":state["history"],',
 'return {"completed":True,"history":state["history"],\n        "trainable_parameters":sum(p.numel() for p in model.parameters() if p.requires_grad),')
# Apply recorded normalization to raw text at inference, not just prepared training rows.
pos=source.find('def predict_text(')
if pos>=0:
    before,tail=source[:pos],source[pos:]
    anchor='probabilities('
    # Insert before encoding, using actual variable names checked during validation.
    tail=tail.replace('encoded=encode([text])','from chainshield.research.preparation import normalize_urls_mentions\n    if metadata.get("preprocessing_variant")=="url_mentions":text=normalize_urls_mentions(text)\n    encoded=encode([text])')
    tail=tail.replace('probs=probabilities(model,encode([text]),torch.device("cpu"),1)[0]', 'from chainshield.research.preparation import normalize_urls_mentions\n    if metadata.get("preprocessing_variant")=="url_mentions":text=normalize_urls_mentions(text)\n    probs=probabilities(model,encode([text]),torch.device("cpu"),1)[0]')
    source=before+tail
files[path]=source
# Fix existing example eligibility representation.
files["scripts/run_inference_examples.py"]=files["scripts/run_inference_examples.py"].replace('r["eligible"].lower()=="true"','r["eligible"].lower() in {"true","1"}')
# Environment includes scientific plotting; never install into the Colab host interpreter.
controller=files[".replication/controller.py"]
controller=controller.replace('"safetensors>=0.4,<1"]','"safetensors>=0.4,<1", "matplotlib>=3.9,<4"]')
# Persist revised preparation, tokenizer assets, individual candidate results and all figure bundles.
extra='''        revised=self.root/"data/processed/research-v2/paired_v2"
        if (revised/"completion.json").exists():
            marker=read_json(revised/"completion.json")
            add(revised/"preparation-manifest.json",marker["manifest_sha256"])
            record=read_json(revised/"preparation-manifest.json")
            for name,digest in record["file_sha256"].items():add(revised/safe_relative(name),digest)
            add(revised/"completion.json")
        research=self.root/"artifacts/research-v2"
        token=research/"tokenizer/distilbert"
        if (token/"manifest.json").exists():
            for item in read_json(token/"manifest.json")["files"]:add(token/safe_relative(item["file"]),item["sha256"])
            add(token/"manifest.json")
        for marker in (research/"eda").glob("*/completion.json"):committed_bundle(marker)
        for marker in (research/"eda").glob("*/visualization-completion-v2.json"):committed_bundle(marker)
        for path in (research/"search").glob("**/*.json"):add(path)
        for marker in (research/"selected").glob("**/completion.json"):committed_bundle(marker)
        for marker in (research/"evaluation").glob("completion.json"):committed_bundle(marker)
'''
assert '        return selected\n' in controller
controller=controller.replace('        return selected\n',extra+'        return selected\n')
controller=controller.replace('self.require(*terminals[number])',
 '''extras={"02":["data/processed/research-v2/paired_v2/completion.json"]+["artifacts/research-v2/eda/paired_v2_"+v+"/visualization-completion-v2.json" for v in ("control","url_mentions")],
                    "03":["artifacts/research-v2/search/dataco/summary.json"],
                    "04":["artifacts/research-v2/search/"+d+"/summary.json" for d in ("india_nepal","crisismmd")],
                    "10":["artifacts/research-v2/evaluation/completion.json"]}
            self.require(*(terminals[number]+extras.get(number,[])))''')
files[".replication/controller.py"]=controller
# Rebind hashes after authoring adaptations; old immutable packages and experiments are untouched.
training=json.loads(files["configs/training.json"]);training["experiment_id"]="research-v2-fixed-control"
files["configs/training.json"]=json.dumps(training,indent=2)+"\n"
general=json.loads(files["configs/generalization.json"]);general["training_config_sha256"]=sha(files["configs/training.json"])
files["configs/generalization.json"]=json.dumps(general,indent=2)+"\n"
neural=json.loads(files["configs/neural.json"]);neural["experiment_id"]="research-v2-neural"
neural["generalization_protocol_sha256"]=sha(files["configs/generalization.json"])
neural["implementation_components_sha256"]={p:sha(files[p]) for p in neural["implementation_components_sha256"]}
files["configs/neural.json"]=json.dumps(neural,indent=2)+"\n"
controller=controller.replace('"matplotlib>=3.9,<4"]','"matplotlib>=3.9,<4", "python-docx>=1.1,<2"]')
files[".replication/controller.py"]=controller
report=files["scripts/export_research_report.py"]
assert '    text="\\n".join(rows)' in report
report=report.replace('    text="\\n".join(rows)','    rows += ["", "## Revised research scope", "Training-only integrated EDA and matched preprocessing variants precede modeling. Bounded searches select on inner training validation; fixed controls and selected refits remain separate. Final tests, calibration and application deployment remain pending."]\n    text="\\n".join(rows)')
report=report.replace(';basic_exports(text);save(',';basic_exports(text);from chainshield.research.presentation import illustrated_exports;illustrated_exports(ROOT,text);save(')
files["scripts/export_research_report.py"]=report
controller_sha=sha(controller)
notes={
"00":("Environment and persistence","Create an isolated CPU environment, capture package versions and verify Drive recovery. A successful local syntax check is not evidence of a successful hosted Colab run."),
"01":("Dataset provenance and suitability","Inspect the acquisition manifests and schemas. DataCo supplies historical order outcomes; India-Nepal and CrisisMMD provide distinct incident-label tasks. Dataset coexistence does not establish shipment exposure."),
"02":("Data understanding and preparation","Prepare the original baseline independently from public raw data, then build matched control/normalization cohorts. Inspect balance, dates, missingness, correlations, terms and true tokenizer lengths before interpreting preparation decisions. Every plot uses eligible training records only."),
"03":("Shipment features and classical research","Run the four fixed controls, then the 24 declared DataCo candidates on inner chronological validation. Select one supervised configuration, refit once on full training and report development performance. Shipping-mode associations are not causal effects."),
"04":("Text representation and NLP research","Inspect real BoW and TF-IDF values, sparsity and vocabulary. Run 56 declared candidates across the five tasks and paired CrisisMMD variants. Keep original taxonomies distinct. Select within training-side group validation and refit five selected models."),
"05":("Templates and text robustness","Read exact/template candidate examples with source support. Similarity is an audit signal, not proof of leakage. Distinguish sampled coverage from a complete corpus claim."),
"06":("Classical source/event transfer","Run 20 fixed-control source/event stress models from scratch. Do not use pooled-domain candidate winners for held-out-domain tuning. Report class support and source differences alongside scores."),
"07":("BiLSTM neural screening","Inspect the freshly built vocabulary, unknown-token coverage and model size. Primary training uses selected task preprocessing; validation checkpoint selection is declared. Report measured losses and development F1 without inventing missing history."),
"08":("DistilBERT classification","Inspect actual WordPiece tokens, IDs and masks. Fine-tune the two declared tasks using pinned weights and selected task preprocessing. Length 128 is supported by training coverage, not a universal optimum."),
"09":("Neural source/event transfer","Run 16 fixed-control domain folds at fixed final epochs. Their held-out domains cannot select epochs. Treat primary selected-preprocessing results and fixed-control stress results as separate experiments."),
"10":("Comparison and scientific interpretation","Regenerate confusion matrices, ROC/PR, reliability and measured learning curves from this experiment. Inspect fixed controls and selected models separately. No final-test conclusions or promised accuracy gains."),
"11":("Saved-model inference","Demonstrate model reload and raw-input prediction. Keep domain eligibility, confidence, incident truth and shipment exposure distinct. These helper demonstrations are not the completed agent workflow."),
"12":("Errors and screening cascade","Inspect class-specific errors and the humanitarian records suppressed by screening. Shared CrisisMMD IDs enable a valid cascade analysis; labels across unrelated datasets cannot be joined as equivalent events."),
"13":("Verification and resource evidence","Execute the actual environment checks, inspect CPU/RAM peaks and verify the Drive index/checkpoint pairs. A historical peak absent from a log cannot be reconstructed."),
"14":("Research report and export","Export the evidence produced by this Colab experiment. Include preparation and evaluation figures in the downloadable research bundle. Final interpretations need a later refresh after actual results exist; calibration, final-test evaluation and application delivery remain separately gated.")
}
def action(code):return cell("code",'if RUN_STAGE:\n'+''.join('    '+line+'\n' for line in code.splitlines())+'else:\n    print("Stage execution disabled")\n')
additions={
"02":[action('rt.execute("02-tokenizer",["scripts/research_workflow.py","tokenizer"],SYNC_INTERVAL_SECONDS)') ,
       action('rt.execute("02-revised-preparation",["scripts/research_workflow.py","prepare"],SYNC_INTERVAL_SECONDS)'),
       action('rt.execute("02-integrated-eda",["scripts/research_workflow.py","eda"],SYNC_INTERVAL_SECONDS)')],
"03":[action('rt.execute("03-candidates",["scripts/research_workflow.py","search-shipment"],SYNC_INTERVAL_SECONDS)')],
"04":[action('rt.execute("04-candidates",["scripts/research_workflow.py","search-text"],SYNC_INTERVAL_SECONDS)')],
"10":[action('rt.execute("10-evaluation-figures",["scripts/research_workflow.py","evaluation"],SYNC_INTERVAL_SECONDS)')]
}
# Tokenizer network access is explicit and gated in the notebook, never at import.
additions["02"][0]=action('token=rt.root/"artifacts/research-v2/tokenizer/distilbert/manifest.json"\nif not token.exists():\n    if not ALLOW_PRETRAINED_DOWNLOADS:raise PermissionError("Set ALLOW_PRETRAINED_DOWNLOADS=True to acquire the pinned tokenizer assets (no model weights)")\n    rt.execute("02-tokenizer",["scripts/research_workflow.py","tokenizer"],SYNC_INTERVAL_SECONDS)')
OUT.mkdir(parents=True,exist_ok=True)
inventory=[]
for name,b in books.items():
    number=name[:2];new=[];inserted=False
    for c in b["cells"]:
        s=text(c)
        if s.startswith("%%chainshield_file "):continue
        if c["cell_type"]=="markdown" and s.startswith("### ") and any(p in s for p in owner):continue
        if "EXPECTED_STAGE_FILES =" in s:
            stage_files={p:body for p,body in files.items() if owner[p]==number}
            for p,body in stage_files.items():
                new.append(cell("markdown","### Readable implementation: "+p+"\n\nThis definition is registered here; execution happens only in the action cells.\n"))
                new.append(cell("code","%%chainshield_file "+p+"\n"+body))
            check='import hashlib,json\nEXPECTED_STAGE_FILES = '+repr({p:sha(body) for p,body in stage_files.items()})+'\nassert set(REGISTERED_FILES)==set(EXPECTED_STAGE_FILES)\nfor name,expected in EXPECTED_STAGE_FILES.items():\n    if hashlib.sha256(REGISTERED_FILES[name].encode()).hexdigest()!=expected:raise ValueError("Stage definition changed: "+name)\nprint("Stage definitions verified:",len(REGISTERED_FILES))\n'
            new.append(cell("code",check));continue
        if "rt.finish_stage(" in s and not inserted:
            for added in additions.get(number,[]):new.append(added)
            if number=="02":
                new.append(cell("code",'if RUN_STAGE:\n    from IPython.display import display,Image,Markdown\n    for variant in ("control","url_mentions"):\n        folder=rt.root/"artifacts/research-v2/eda"/("paired_v2_"+variant)\n        display(Markdown("### "+variant+" ? measured training data"))\n        display(Markdown((folder/"EDA_Review.md").read_text()))\n        for image in sorted((folder/"figures_v2").glob("*.png")):display(Image(filename=str(image)))\n'))
            if number=="10":
                new.append(cell("code",'if RUN_STAGE:\n    from IPython.display import display,Image\n    for image in sorted((rt.root/"artifacts/research-v2/evaluation").glob("*.png")):display(Image(filename=str(image)))\n'))
            inserted=True
        s=s.replace('colab-cpu-v3','colab-cpu-v3-research')
        s=s.replace("restart the Colab runtime", "disconnect and delete the Colab runtime, reconnect")
        s=s.replace("restart runtime to restore", "disconnect/delete the runtime, reconnect to restore")
        s=re.sub(r"CONTROLLER_SHA = '[a-f0-9]{64}'","CONTROLLER_SHA = "+repr(controller_sha),s)
        if "DOWNLOAD_REPORT_ZIP" in s and "zipfile.ZipFile" in s:
            s=s.replace('        rt.sync()','            for base in ("artifacts/research-v2/eda","artifacts/research-v2/evaluation","artifacts/research-v2/search","artifacts/research-v2/selected"):\n                for path in (rt.root/base).rglob("*"):\n                    if path.is_file() and path.suffix in {".json",".csv",".md",".html",".png",".svg"}:bundle.write(path,path.relative_to(rt.root))\n        rt.sync()')
        if c["cell_type"]=="code":new.append(cell("code",s))
        else:new.append(cell("markdown",s))
    title,explanation=notes[number]
    new.insert(0,cell("markdown",f"# Research Version 3 ? {number}: {title}\n\n{explanation}\n\nThis notebook runs only in Colab and Google Drive. No Windows checkout, local datasets, local model files or replication-manifest file are required. Use the new experiment ID; do not mix this package with an older cpu-v3 archive.\n"))
    if number in ("03","04"):
        pos=next(i for i,c in enumerate(new) if "rt.finish_stage(" in text(c))
        code='if RUN_STAGE:\n    import subprocess\n    inspect_code="""import sys,json;sys.path.insert(0,\'src\');from pathlib import Path;import joblib\nfor p in Path(\'artifacts/research-v2/selected\').glob(\'*/*/model.joblib\'):\n model=joblib.load(p);print(p.parent,model)\n if \'tfidf\' in model.named_steps:\n  vec=model.named_steps[\'tfidf\'];matrix=vec.transform([\'Flood rescue assistance is not available\']);print(\'vocabulary\',len(vec.vocabulary_),\'shape\',matrix.shape,\'nonzero\',matrix.nnz);print(list(zip(vec.get_feature_names_out()[matrix.indices],matrix.data))[:20])\n"""\n    rt.execute("'+number+'-inspect",["-c",inspect_code],SYNC_INTERVAL_SECONDS)\n'
        new.insert(pos,cell("code",code))
    if number=="11":
        diagnostic="""import sys,json,csv;from pathlib import Path;sys.path.insert(0,'src')
from chainshield.ml.inference import predict_order,predict_text
results=[]
with Path('data/processed/research-v2/paired_v2/control/dataco/canonical.csv').open(encoding='utf-8',newline='') as f:order=next(r for r in csv.DictReader(f) if r['split']=='dev' and r['eligible'] in ('1','true','True'))
for folder in Path('artifacts/research-v2/selected').glob('*/*'):
 if not (folder/'completion.json').exists():continue
 meta=json.loads((folder/'metadata.json').read_text());result=predict_order(order,folder) if meta['dataset']=='dataco' else predict_text('Flood rescue assistance is not available. https://t.co/example',folder,domain_eligible=False)
 results.append({'artifact':str(folder),'result':result})
Path('.replication/reports/selected-inference.json').write_text(json.dumps(results,indent=2));print(json.dumps(results,indent=2))
"""
        pos=next(i for i,c in enumerate(new) if "rt.finish_stage(" in text(c))
        new.insert(pos,action('rt.execute("11-selected-inference",'+repr(["-c",diagnostic])+',SYNC_INTERVAL_SECONDS)'))
    if number=="10":
        pos=next(i for i,c in enumerate(new) if "rt.finish_stage(" in text(c))
        new.insert(pos,cell("code",'if RUN_STAGE:\n    import pandas as pd\n    from IPython.display import display\n    report=read_json(rt.root/"artifacts/research-v2/evaluation/uncertainty-and-explanations.json")\n    display(pd.DataFrame(report["paired_comparisons"])[["dataset","task","left","right","left_minus_right_macro_f1","percentile_95_interval"]])\n    for explanation in report["fixed_model_explanations"]:print(json.dumps(explanation,indent=2))\n'))
    if number=="07":
        diagnostic="""import sys,json;from pathlib import Path;sys.path.insert(0,'src')
from chainshield.nlp.bilstm import tokens,encode_texts
from chainshield.nlp.baseline import load_text_partitions
folder=Path('artifacts/neural/main/screening/main');meta=json.loads((folder/'metadata.json').read_text());vocab=json.loads((folder/'vocabulary.json').read_text())
variant=meta.get('preprocessing_variant','control');data=load_text_partitions(Path('data/processed/research-v2/paired_v2')/variant/'crisismmd','crisismmd','informative','shared')['train']
counts=[tokens(t) for t in data['texts']];total=sum(map(len,counts));unknown=sum(t not in vocab for ts in counts for t in ts)
print('Fresh vocabulary size',len(vocab),'training unknown-token fraction',unknown/total,'variant',variant);print('Vocabulary sample',list(vocab.items())[:20]);print(encode_texts(['Flood rescue assistance is not available'],vocab,128))
"""
        pos=next(i for i,c in enumerate(new) if "rt.finish_stage(" in text(c))
        new.insert(pos,action('rt.execute("07-fresh-vocabulary",'+repr(["-c",diagnostic])+',SYNC_INTERVAL_SECONDS)'))
    if number=="08":
        diagnostic="""import sys;from pathlib import Path;sys.path.insert(0,'src')
from chainshield.nlp.transformer import make_tokenizer
tokenizer=make_tokenizer(Path('artifacts/neural/pretrained/distilbert'));sample='Flood rescue assistance is not available.'
encoded=tokenizer(sample,max_length=128,padding='max_length',truncation=True);print('Input:',sample);print('Tokens:',tokenizer.tokenize(sample));print('IDs:',encoded['input_ids']);print('Attention mask:',encoded['attention_mask'])
"""
        pos=next(i for i,c in enumerate(new) if "rt.finish_stage(" in text(c))
        new.insert(pos,action('rt.execute("08-tokenizer-inspection",'+repr(["-c",diagnostic])+',SYNC_INTERVAL_SECONDS)'))
    if number in ("07","08"):
        pos=next(i for i,c in enumerate(new) if "rt.finish_stage(" in text(c))
        new.insert(pos,cell("code",'if RUN_STAGE:\n    for path in sorted((rt.root/"artifacts/neural/main").glob("*/*/metrics.json")):\n        result=read_json(path)\n        print(path.parent, json.dumps(result,indent=2))\n'))
    b["cells"]=new;b["metadata"].update({"chainshield_package":"v3-research-pretraining","validation":"Authoring and local checks only; hosted execution required"})
    b["nbformat"]=4;b["nbformat_minor"]=5
    for i,c in enumerate(new):c["id"]=f"research-{number}-{i:03d}"
    (OUT/name).write_text(json.dumps(b,indent=1,ensure_ascii=False)+"\n",encoding="utf-8")
    inventory.append({"notebook":name,"stage":number,"supplied_files":[p for p in files if owner[p]==number],"cells":len(new)})
manifest={"package":"chainshield-colab-v3-research","created_at_utc":datetime.now(timezone.utc).isoformat(),"role":"Descriptive inventory only; notebooks never read this manifest",
 "default_experiment_id":"colab-cpu-v3-research","controller_sha256":controller_sha,"notebooks":inventory,
 "source_sha256":{p:sha(body) for p,body in files.items()},"hosted_execution_verified":False,"local_training_started":False}
(OUT/"replication-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
print("Authored",len(inventory),"notebooks and",len(files),"visible stage-owned files:",OUT)
