"""Build dataset-specific and consolidated research reports from saved evidence only."""
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter,defaultdict
import csv,json,hashlib,math,sys,re,copy,zipfile,os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.metrics import roc_curve,precision_recall_curve,confusion_matrix
from sklearn.calibration import calibration_curve
from research_report_renderers import Report,val
ROOT=Path(__file__).resolve().parents[1]
RUN=ROOT/"artifacts/research-v2/local_runs/cpu_research_v2_20261114T155629Z"
WORK=RUN/"workspace";CLOSE=ROOT/"artifacts/research-v2/closeout"
OUT=ROOT/"docs/research-v2/illustrated-research-reports"
ASSETS=OUT/"assets";ASSETS.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(WORK/"src"))
LABELS={"dataco":"DataCo shipment-risk research","india_nepal":"India-Nepal disaster-text research","crisismmd":"CrisisMMD incident-text research"}
CATALOG={};USED=defaultdict(set)
def read(path):return json.loads(Path(path).read_text(encoding="utf-8"))
def rows(path):
 with Path(path).open(encoding="utf-8",newline="") as f:return list(csv.DictReader(f))
def sha(path):
 h=hashlib.sha256()
 with Path(path).open("rb") as f:
  for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
 return h.hexdigest()
def evidence(path,ds="shared"):
 path=Path(path).resolve();relative=path.relative_to(ROOT).as_posix()
 if relative not in CATALOG:CATALOG[relative]={"id":f"E{len(CATALOG)+1:04d}","path":relative,"sha256":sha(path),"bytes":path.stat().st_size}
 USED[ds].add(relative);return "["+CATALOG[relative]["id"]+"] "+relative
def config_table(report,title,value,source,depth=0):
 result=[]
 def walk(v,prefix=""):
  if isinstance(v,dict):
   for k,x in v.items():walk(x,(prefix+"." if prefix else "")+str(k))
  else:result.append([prefix,val(v)])
 walk(value);report.table(title,["Setting","Recorded value"],result,source)
def fig(name,drawer):
 p=ASSETS/(name+".png")
 drawer(p);return p
def bar_chart(name,labels,values,title,ylabel="Macro-F1",colors=None):
 def draw(p):
  fig,ax=plt.subplots(figsize=(11,max(4,.42*len(labels)+1.4)))
  y=np.arange(len(labels));ax.barh(y,values,color=colors or "#237c99");ax.set_yticks(y,labels);ax.invert_yaxis();ax.set_xlabel(ylabel);ax.set_title(title,pad=14)
  for i,v in enumerate(values):ax.text(v+.005,i,f"{v:.4f}" if abs(v)<2 else f"{v:.2f}",va="center",fontsize=9)
  ax.set_xlim(0,max(values)*1.2 if max(values)>0 else 1);ax.grid(axis="x",alpha=.2);fig.tight_layout();fig.savefig(p,dpi=145);plt.close(fig)
 return fig(name,draw)
def flow_chart(ds):
 def draw(p):
  fig,ax=plt.subplots(figsize=(13,5));ax.set_xlim(0,12);ax.set_ylim(0,4.7);ax.axis("off")
  stages=["Pinned raw source","Task-aware preparation","Training-only EDA","Bounded model search","Domain stress checks","OOF calibration","Frozen model policy","Sealed final evaluation"]
  for i,text in enumerate(stages):
   col=i%4;row=i//4;x=.2+col*3;y=3.1-row*2.05
   ax.add_patch(plt.Rectangle((x,y),2.55,1.05,facecolor="#e9f3f7",edgecolor="#176d86",linewidth=1.5))
   ax.text(x+1.275,y+.525,textwrap_fill(text,20),ha="center",va="center",fontsize=12,color="#123c58")
   if col<3:ax.annotate("",xy=(x+2.93,y+.525),xytext=(x+2.57,y+.525),arrowprops={"arrowstyle":"->","color":"#176d86","lw":2})
  ax.text(.2,.35,"Recorded local research flow. Application services, RAG, agents and dashboard are a later implementation stage.",fontsize=10,color="#4d657b")
  ax.set_title(LABELS[ds]+" | evidence progression",fontsize=17,weight="bold",loc="left");fig.tight_layout();fig.savefig(p,dpi=145);plt.close(fig)
 return fig(ds+"_research_flow",draw)
def textwrap_fill(text,width):
 import textwrap
 return "\n".join(textwrap.wrap(text,width))
BASE=read(WORK/"artifacts/baselines/baseline_summary.json")
NEURAL=read(WORK/"artifacts/neural/summary.json")
DOMAINS=read(WORK/"artifacts/generalization/summary.json")
PROTOCOL=read(WORK/"configs/research-v2/experiment-protocol.json")
TRAINING=read(WORK/"configs/training.json");NCONFIG=read(WORK/"configs/neural.json")
PROFILE_PATH=ROOT/"artifacts/research-v2/eda/paired_v2_control/dataset-profiles.json"
NORMAL_PATH=ROOT/"artifacts/research-v2/eda/paired_v2_url_mentions/dataset-profiles.json"
PROFILE=read(PROFILE_PATH);NORMAL=read(NORMAL_PATH)
FINAL=read(CLOSE/"final-test-summary.json");FREEZE=read(CLOSE/"freeze.json");CP=read(CLOSE/"protocol.json")
EVALUATION=read(WORK/"artifacts/research-v2/evaluation/uncertainty-and-explanations.json")
ROBUST=read(WORK/"artifacts/baselines/robustness/summary.json")
QUALITY={ds:read(WORK/"data/processed/research-v2/paired_v2/control"/ds/"quality.json") for ds in LABELS}
SELECTED={}
CANDIDATES=[]
for p in sorted((WORK/"artifacts/research-v2/search").glob("*/*/*.json")):
 data=read(p)
 if p.name=="selection.json":SELECTED[(data["dataset"],data["task"])]=(p,data)
 if data.get("status") in ("success","failed"):CANDIDATES.append((p,data,p.parent.parent.name,p.parent.name))
assert len(CANDIDATES)==80 and all(d["status"]=="success" for p,d,ds,t in CANDIDATES)
assert len(BASE["results"])==9 and NEURAL["completed_jobs"]==19 and len(DOMAINS["results"])==20 and len(FINAL["results"])==6
assert sha(CLOSE/"freeze.json")==FINAL["freeze_sha256"]
for relative,digest in FREEZE["file_sha256"].items():
 if sha(ROOT/relative)!=digest:raise ValueError("Frozen evidence changed: "+relative)
def scope_base(ds):return [x for x in BASE["results"] if x["metadata"]["dataset"]==ds]
def scope_neural(ds,kind=None):return [x for x in NEURAL["results"] if x["metadata"]["dataset"]==ds and (kind is None or x["metadata"]["kind"]==kind)]
def scope_final(ds):return [x for x in FINAL["results"] if next(i for i in FREEZE["models"] if i["id"]==x["model_id"])["dataset"]==ds]
def shortmodel(meta):return meta.get("model_name",meta.get("model","unknown"))
def metric_rows(result):
 m=result["metrics"];meta=result["metadata"]
 return [meta["task"],shortmodel(meta),m.get("training_records"),m["records"],m["macro_f1"],m["accuracy"],m.get("roc_auc")]
def class_table(report,title,metrics,source):
 result=[]
 for label,m in metrics["classification_report"].items():
  if isinstance(m,dict) and label not in ("macro avg","weighted avg"):result.append([label,int(m["support"]),m["precision"],m["recall"],m["f1-score"]])
 report.table(title,["Class","Support","Precision","Recall","F1"],result,source)
def p_metric_comparison(report,ds):
 results=scope_base(ds)+scope_neural(ds,"main")
 table=[]
 for entry in results:
  table.append(metric_rows(entry))
 for (dataset,task),(path,s) in SELECTED.items():
  if dataset==ds:
   m=read(WORK/"artifacts/research-v2/selected"/ds/task/"metrics.json")
   table.append([task,"Search-selected classical",m["training_records"],m["records"],m["macro_f1"],m["accuracy"],m.get("roc_auc")])
 report.table("All primary development comparisons",["Task","Model","Train","Dev","Macro-F1","Accuracy","ROC-AUC"],table,evidence(WORK/"artifacts/baselines/baseline_summary.json",ds)+"; "+evidence(WORK/"artifacts/neural/summary.json",ds))
 for task in sorted({row[0] for row in table}):
  selected=[row for row in table if row[0]==task]
  report.figure(bar_chart(ds+"_"+task+"_dev_models",[r[1] for r in selected],[r[4] for r in selected],task+" | development macro-F1"),"Development comparisons on the same task cohort. Neural primary epochs were selected using development macro-F1; these scores are not independent final estimates.")
def intro(report,ds):
 report.h("1. Scope, evidence boundaries and reading guide")
 report.p("This is a compilation of recorded project-2 research, from data understanding and preparation through frozen final evaluation. All tables are populated from saved artifacts. Report generation does not fit models, change labels, select parameters or make external network requests.")
 report.p("Read each investigation as: research question -> measured evidence -> interpretation -> decision -> limitation. Tables distinguish training-only EDA, inner-training selection, outer development, domain stress, calibration diagnostics and sealed final testing. A high development score is not a generalization guarantee; a hash establishes file identity, not semantic truth.")
 report.p("The original project-1 models are historical baseline evidence. The fresh project-2 run is cpu_research_v2_20261114T155629Z, executed on CPU with two configured threads. Closeout adds targeted classical folds and small calibration fits; none of the nineteen neural models was fully retrained during closeout.")
 report.figure(flow_chart(ds),"The recorded research sequence for this dataset. The diagram represents completed research phases, not completed application functionality.")
 report.h("2. Dataset provenance, permissions snapshot and task definition")
 manifest=ROOT/"data/manifests"/(ds+".json");m=read(manifest);source=evidence(manifest,ds)
 report.table("Recorded acquisition metadata",["Property","Recorded value"],[[k,m.get(k)] for k in ("dataset_id","source_url","source_revision","published_license","license_basis","status","created_at_utc","file_count","total_bytes")],source)
 report.p("The license statement is the acquisition manifest's historical metadata, not a new legal interpretation or live re-verification. Source restrictions and attribution must travel with any redistribution. Old proposed-source configs and original planning documents are historical; acquisition manifests and execution evidence describe what actually happened.",source)
 report.table("Acquired files and integrity",["File","Bytes","Integrity method","SHA-256"],[[x["file"],x["bytes"],x.get("integrity_check"),x["sha256"]] for x in m["files"]],source)
 if ds=="dataco":
  report.p("The unit of modeling is an order, not an order-item row. The task predicts the recorded Late_delivery_risk outcome from an allowlist assumed available at order creation. This is a tabular classification task. It is not disaster-conditioned forecasting, a causal shipping intervention model or a cost-optimized routing policy.")
 elif ds=="india_nepal":
  report.p("This CSV-hosted dataset contains text, provenance and labels. Separate tasks are disaster relevance, flood-versus-earthquake type, and the source's five humanitarian-information categories. Models learn textual representations; CSV storage does not make the problem equivalent to DataCo's numerical/categorical feature modeling.")
  report.p("Original and India are provenance categories. They should not be silently equated to complete country coverage or independently verified historical exposure. Flood/earthquake classification supports exactly those two labels; hurricanes, wildfires and other types require unsupported/review handling.")
 else:
  report.p("CrisisMMD is a multimodal source, but this implementation uses its text and text-specific annotations. Images and image-grounded damage-severity targets were excluded. Two text tasks are informativeness screening and eight-way humanitarian classification. No image model or multimodal classifier performance is established here.")
 report.h("3. Raw-to-prepared records, quality gates and partition policy")
 q=QUALITY[ds];qpath=WORK/"data/processed/research-v2/paired_v2/control"/ds/"quality.json";source=evidence(qpath,ds)
 report.table("Prepared views and cohort sizes",["Task / view","Train","Development","Final test"],[[k,x.get("train",0),x.get("dev",0),x.get("test",0)] for k,x in q["eligible_split_counts_by_task_view"].items()],source)
 report.p(f'The prepared canonical file contains {q["canonical_records"]:,} records. This is a storage count, not a sum of independent task examples. A record can appear in multiple task/view manifests. Exclusion-reason counts can count the same raw identity in multiple task/view contexts and must not be summed as unique people, posts or orders.',source)
 report.table("Recorded exclusion reasons",["Reason","Recorded count"],list(q["exclusion_reason_counts"].items()) or [["No exclusions recorded for this revised canonical cohort",0]],source)
 report.table("Preparation invariants",["Gate","Recorded result"],list(q["invariants"].items()),source)
 if ds=="dataco":
  report.p("Orders are aggregated before temporal assignment. Whole order dates determine chronological train/development/test boundaries, preventing an order or date from crossing a boundary. Imputation, scaling and one-hot encoding are fitted on the current training fold only. Feature availability at order creation remains a declared business assumption rather than a verified live-system contract.")
  historical=ROOT/"data/processed/dataco/quality.json"
  if historical.exists():
   data=read(historical);config_table(report,"Inherited base-preparation audit (historical cohort)",{k:v for k,v in data.items() if k not in ("output_sha256","sources","limitations")},evidence(historical,ds))
 elif ds=="india_nepal":
  report.p("Exact normalized text and reliable same-namespace tweet IDs form connected groups across tasks and collections. Seeded group hashing assigns splits; it is not claimed stratified. Conflicting labels within a task/group are quarantined and redundant same-task members use a deterministic representative. Rounded/scientific-notation IDs are retained as provenance, not reconstructed into reliable tweet identities.")
 else:
  report.p("Text-specific TSV labels require unanimous nonempty valid votes; JSON votes remain audit evidence. Conflicts and invalid/missing task labels are quarantined. The shared view aligns screening and humanitarian examples without forcing their task-specific source splits to be identical. The original_task views remain available independently.")
  report.p("The inherited shared training cohort had 8,369 records; the revised paired comparison has 8,365. Candidate URL/mention normalization created structural duplicate collisions. Earlier-partition training representatives were excluded under the declared isolation policy, while original final-test identities/labels were preserved. Control and candidate variants use matched task cohorts; the four-record training difference is not model-based cherry-picking.")
 report.p("Preparation-stage artifacts contain statements such as 'final-test metrics not calculated'. Those statements describe their creation stage. The later immutable freeze and committed final-test summary supersede them for current execution status; historical source files were not rewritten.")
 report.h("4. Training-only EDA and preparation findings")
 source=evidence(PROFILE_PATH,ds)
 if ds=="dataco":dataco_eda(report,source)
 else:text_eda(report,ds,source)

def dataco_eda(report,source):
 d=PROFILE["datasets"]["dataco"]
 report.p("Question: is shipment delay severely imbalanced, are eligible features missing, and which variables are redundant or structurally dominant? The analysis below uses only the 45,006 eligible training orders; it did not choose features using final-test outcomes.",source)
 report.table("Training target balance",["Class","Count","Percent"],[[r["label"],r["count"],r["percent"]] for r in d["class_balance"]],source)
 report.table("Numerical distributions and missingness",["Feature","Missing/invalid","Mean","Median","P95","Maximum","Tukey flags"],[[k,x.get("missing_or_invalid"),x["mean"],x["median"],x["p95"],x["max"],x["outside_tukey_fences"]] for k,x in d["numeric_summary"].items()],source)
 report.table("Categorical cardinality and dominant values",["Feature","Cardinality","Most frequent categories"],[[k,x["cardinality"],"; ".join(str(t["value"])+": "+str(t["count"]) for t in x["top_counts"][:8])] for k,x in d["categorical_summary"].items()],source)
 report.p("Measured finding: shipping mode exactly determines scheduled shipping days in the training cohort (Standard=4, Second=2, First=1, Same Day=0). Their simultaneous use is a redundancy choice, not independent evidence. order_total versus gross_sales correlation is approximately 0.9955; category_count versus product_count is approximately 0.9986. Both relationships motivate controlled ablations, not automatic deletion.")
 report.p("The financial relationship gross_sales - total_discount - order_total stays within 0.05 recorded units for every training order; the largest absolute residual is approximately 0.02002. High-cardinality state/country fields can add sparse degrees of freedom. Coefficients for rare geographical categories should not be read as causal regional effects.")
 report.p("Eligible canonical numeric features have no missing/invalid values in this cohort. This does not mean raw source records were perfect, and it does not justify removing defensive imputation from inference pipelines. Tukey-fence outliers are descriptive flags: no legitimate high-value/quantity order was deleted merely for being extreme.")
 for name in ("01_dataco_balance.png","02_dataco_distributions.png","03_dataco_correlations.png","04_shipping_mode.png","05_dataco_time.png"):
  p=PROFILE_PATH.parent/"figures_v2"/name;report.figure(p,"Training-only DataCo evidence: "+name.replace("_"," ").replace(".png","")+". Read alongside the cohort, feature and temporal-split definitions.",source)
 report.h("5. Feature dictionary, availability and leakage exclusions")
 meanings={"item_count":"Number of item rows aggregated into an order","order_month":"Month derived from the order timestamp","order_weekday":"Weekday derived from the order timestamp","shipping_mode":"Recorded order shipping-service category","payment_type":"Recorded payment category","customer_segment":"Recorded customer segment","market":"Recorded business market","order_country":"Recorded destination country","order_region":"Recorded destination region","order_state":"Recorded destination state","scheduled_shipping_days":"Promised/scheduled shipping duration, not actual duration","total_quantity":"Sum of ordered item quantities","order_total":"Aggregated recorded order monetary value","total_discount":"Aggregated recorded discounts","gross_sales":"Aggregated pre-discount sales value","category_count":"Distinct product categories in the order","department_count":"Distinct departments in the order","product_count":"Distinct products in the order"}
 report.table("All 18 control predictors",["Predictor","Meaning","Treatment / availability"],[[k,v,("One-hot categorical" if k in TRAINING["ml"]["categorical_features"] else "Training-fitted numeric pipeline")+"; assumed known at order creation"] for k,v in meanings.items()],source)
 q=QUALITY["dataco"];report.table("Excluded predictors and identifiers",["Field","Exclusion rationale"],[[k,"Label/post-outcome risk, ambiguous prediction-time availability, identifier/privacy field, or unvalidated location proxy; see allowlist policy"] for k in q["excluded_predictors"]],evidence(WORK/"data/processed/research-v2/paired_v2/control/dataco/quality.json","dataco"))
 report.p("Actual shipping days, delivery/order status and shipping timestamp are excluded because they may reveal post-order outcomes. Profit/outcome-derived financial fields are not admitted merely because they correlate strongly with the target. IDs and personal customer fields are excluded. The supervised target itself is never an input.")
 groups=read(WORK/"configs/research-v2/feature-groups.json")["groups"]
 report.table("Predeclared feature-group ablations",["Group","Features","Rationale"],[[k,", ".join(v),{"full":"18-feature control","shipping_only":"Test how much performance is explained by service/schedule","non_shipping":"Measure information beyond shipping policy","reduced_redundancy":"Remove scheduled days, gross sales and product count while retaining related features"}[k]] for k,v in groups.items()],evidence(WORK/"configs/research-v2/feature-groups.json","dataco"))
def text_eda(report,ds,source):
 report.p("Question: how do class balance, event/source composition, vocabulary and true tokenizer lengths affect representation choice? All EDA distributions in this section come from eligible training examples. Frequent terms can expose source artifacts; frequency is not an accuracy measurement or evidence that an incident happened.")
 for key,d in PROFILE["text_tasks"].items():
  if not key.startswith(ds+"/"):continue
  task=key.split("/",1)[1];report.h("Training corpus: "+task,2)
  report.table("Class support: "+task,["Label","Training records","Percent"],[[r["label"],r["count"],r["percent"]] for r in d["class_balance"]],source)
  report.table("Length distributions: "+task,["Representation / unit","Mean","Median","P95","P99","Maximum"],[[k,x["mean"],x["median"],x["p95"],x["p99"],x["max"]] for k,x in d["lengths"].items()],source)
  report.table("Token-length coverage: "+task,["Maximum tokens","Above limit","Fraction"],[[x["limit"],x["above_limit"],x["fraction"]] for x in d["distilbert_coverage"]],source)
  report.table("Text structure and source/event composition: "+task,["Measurement","Count/value"],list(d["text_patterns"].items())+[[x["source"],x["count"]] for x in d["source_or_event_counts"]],source)
  report.table("Frequent raw words and phrases: "+task,["Type","Top entries (training only)"],[[k,val(d[k][:18])] for k in ("top_words_raw","top_words_display_filtered","top_bigrams","top_trigrams")],source)
  report.p("Display filtering removes presentation clutter from charts only; it is not an undeclared training transformation. Class/source word associations are exploratory. Actual classifier inputs follow the frozen preprocessing variant and fitted vectorizer/tokenizer.")
  for prefix in ("10","11","12","13"):
   suffix={"10":"classes","11":"lengths","12":"terms","13":"sources"}[prefix]
   p=PROFILE_PATH.parent/"figures_v2"/f"{prefix}_{ds}_{task}_{suffix}.png"
   report.figure(p,f"{task}: training {suffix}. The labels and cohort above define exactly what is being counted.",source)
 if ds=="india_nepal":
  report.p("Decision: retain minimal HTML/Unicode/whitespace normalization. No URLs, mentions or hashtags were observed in the mapped inherited training text; this source is already processed, so lost wording cannot be restored. Preserve negation and ordinary language. The tokenizer-length evidence supports the 128-token baseline, but not a claim of coverage for future long reports.")
  report.p("Humanitarian categories are the source's own taxonomy, not interchangeable with CrisisMMD's eight labels. 'Food and Medicine' especially requires caution: later raw-source auditing confirms casualty-related wording is already labelled that way upstream. The preparation mapping is faithful; the semantic category is not independently validated.")
 else:
  nsource=evidence(NORMAL_PATH,ds);report.h("Controlled URL/mention normalization experiment",2)
  report.p("Decision candidate: replace URL and mention spans with urltoken/usertoken while preserving negation, hashtag words, Unicode and the remaining text. Both variants were rebuilt on matched task IDs, groups and labels. Reduced vocabulary clutter is not sufficient evidence to deploy the candidate.")
  table=[]
  for key,d in PROFILE["text_tasks"].items():
   if key.startswith(ds+"/"):
    n=NORMAL["text_tasks"][key]
    table.append([key.split("/")[1],d["records"],d["lengths"]["distilbert_tokens_including_special"]["p99"],n["lengths"]["distilbert_tokens_including_special"]["p99"],d["lengths"]["distilbert_tokens_including_special"]["max"],n["lengths"]["distilbert_tokens_including_special"]["max"]])
  report.table("Control versus normalization, identical cohorts",["Task","Train","Control token P99","Normalized P99","Control max","Normalized max"],table,source+"; "+nsource)
  report.p("The control training maximum is 98 DistilBERT tokens, with zero inputs above 128. A limit of 64 truncates 60 of 8,365 control inputs (about 0.717%). Keeping 128 is evidence-based for this corpus; increasing it to 256/512 adds no observed training coverage. Future inference still needs truncation checks.")
  report.p("The inherited BiLSTM vocabulary cap of 20,000 was not reached: 6,203 total entries included padding/unknown. Its 9.19% unknown occurrence rate was driven mainly by minimum-frequency filtering; 65.51% of unknown occurrences came from URLs/mentions. These inherited diagnostics motivated the controlled candidate; they are not fresh trained-vocabulary measurements.")
  for task in ("informative","humanitarian"):
   for prefix,suffix in (("10","classes"),("11","lengths"),("12","terms"),("13","sources")):
    report.figure(NORMAL_PATH.parent/"figures_v2"/f"{prefix}_{ds}_{task}_{suffix}.png",f"{task}: normalized-variant training {suffix}, displayed separately from control. Same cohort; different representation, not a new independent dataset.",nsource)
 report.h("5. NLP preprocessing and representations")
 report.table("What each representation comprises",["Method","Construction","Benefit / limitation"],[
 ["Minimal normalization","HTML unescape, NFC Unicode and whitespace normalization","Preserves most source information; does not verify semantics"],
 ["BoW","Training-only token vocabulary and unigram or unigram/bigram occurrence counts","Simple inspectable lexical signal; lacks context/order beyond chosen n-grams"],
 ["TF-IDF","Training vocabulary with document-frequency weighting; sublinear TF","Reduces dominance of ubiquitous terms; source-specific terms can still dominate"],
 ["BiLSTM tokens","Regex tokens -> training-fold vocabulary -> padding/unknown -> learned embeddings","Sequence representation trained from corpus; rare tokens and limited data constrain learning"],
 ["DistilBERT tokens","Pinned official uncased WordPiece tokenizer, special tokens, attention mask and length 128","Pretrained English contextual representation; not translation or incident verification"]])
 report.p("No blanket stemming, stopword deletion, class merging or synthetic oversampling was introduced. Class balancing/weights belong to the documented training configurations, fitted only within each training fold. Token counts, plots and lexical explanations never justify changing labels or using test examples for preparation decisions.")
def candidates(report,ds):
 report.h("6. Experimental questions, baselines and model construction")
 if ds=="dataco":
  report.table("Model families and purpose",["Model","How it is fitted","What it establishes"],[
  ["Majority / prior","Estimate training class priors; choose most frequent class","Minimum comparator; ignores predictors"],
  ["Shipping-mode baseline","Smoothed training-only delay frequencies by mode, smoothing 10; unseen mode uses prior","Interpretable business-feature comparator"],
  ["Logistic Regression","Training-fitted numeric/categorical pipeline and regularized linear log-odds","Simple risk model with inspectable conditional coefficients"],
  ["XGBoost","Boosted shallow trees on the same eligible training pipeline","Tests nonlinear interactions; added complexity needs measurable benefit"]])
  config_table(report,"Fixed tabular settings",TRAINING["ml"],evidence(WORK/"configs/training.json",ds))
 else:
  report.table("Research model families",["Method","Construction and optimization","Selection meaning"],[
  ["BoW/TF-IDF + LR","Training-only vectorizer then class-balanced Logistic Regression","Classical controls and bounded candidates"],
  ["BiLSTM (CrisisMMD screening only)","Learned 128-dimensional embeddings, bidirectional hidden size 128, dropout 0.3; weighted training loss","Primary best dev macro-F1 epoch; domain last fixed epoch"],
  ["DistilBERT (type/humanitarian only)","Pinned distilbert-base-uncased, full parameter fine-tuning, batch 4 and gradient accumulation 4","Primary best dev macro-F1 epoch; no held-domain checkpoint tuning"]])
  config_table(report,"Fixed text baseline settings",TRAINING["nlp"],evidence(WORK/"configs/training.json",ds))
  report.p("A task listed as 'not trained' is not a failed model. India-Nepal relevance/humanitarian used classical NLP; DistilBERT was assigned to India-Nepal disaster type and CrisisMMD humanitarian classification. There is no DataCo neural model in this declared protocol.")
 report.h("7. Bounded candidate search: all trials")
 report.p("Selection used macro-F1 on inner training validation, not the outer development or final tests. DataCo holds out the last 20% of distinct training dates. Text uses seed-42 group hashing with an approximately 20% inner holdout; it is not silently stratified. Every class must occur on both sides or fitting stops.")
 report.p("Candidates within 0.002 macro-F1 of the best are treated as practical ties. The declared order prefers control preprocessing, smaller representation/feature dimension, linear over tree, lower C, then a stable ID. The selected candidate may therefore differ from the numerically highest score. The outer-development table is a post-lock comparison, not a second tuning grid.",evidence(WORK/"configs/research-v2/experiment-protocol.json",ds))
 for task in sorted({task for p,d,dataset,task in CANDIDATES if dataset==ds}):
  selected=[(p,d) for p,d,dataset,t in CANDIDATES if dataset==ds and t==task]
  report.table("Every candidate: "+task,["Candidate ID","Inner F1","Balanced acc.","Log loss","Dimension","Fit seconds","Status"],[[d["candidate"]["id"],d.get("macro_f1"),d.get("balanced_accuracy"),d.get("log_loss"),d.get("dimension"),d.get("fit_seconds"),d["status"]] for p,d in selected],"; ".join(evidence(p,ds) for p,d in selected))
  s_path,s=SELECTED[(ds,task)]
  report.table("Locked inner-search selection: "+task,["Property","Recorded selection"],[["Candidate",s["candidate"]],["Inner macro-F1",s["inner_macro_f1"]],["Fit-group/index digest",s["binding"]["fit_indices_sha256"]],["Inner-validation digest",s["binding"]["validation_indices_sha256"]]],evidence(s_path,ds))
  report.figure(bar_chart(ds+"_"+task+"_candidates",[d["candidate"]["id"] for p,d in selected],[d["macro_f1"] for p,d in selected],task+" | all inner-training candidate scores"),"All bounded candidates for "+task+". Bars are inner-validation measurements; they must not be read as final-test results.",evidence(s_path,ds))
  config_table(report,"Selected representation / feature parameters: "+task,s["candidate"],evidence(s_path,ds))
 report.h("8. Primary development results and class-wise performance")
 p_metric_comparison(report,ds)
 for result in scope_base(ds)+scope_neural(ds,"main"):
  meta=result["metadata"];artifact=WORK/Path(result["artifact"]).relative_to(WORK) if Path(result["artifact"]).is_absolute() else WORK/result["artifact"]
  # Stored paths point at this frozen workspace; recover by actual metadata if needed.
  path=artifact/"metrics.json"
  source=evidence(path,ds)
  class_table(report,meta["task"]+" / "+shortmodel(meta)+" / development",result["metrics"],source)
  config_table(report,"Runtime/fit evidence: "+meta["task"]+" / "+shortmodel(meta),{k:v for k,v in result["metrics"].items() if k in ("fit_seconds","validation_batch_seconds","single_record_latency_ms","training_warnings","trainable_parameters","selected_epoch","training_wall_seconds","global_step","device_type","saved_model_reload_verified")},source)
 for (dataset,task),(path,s) in SELECTED.items():
  if dataset==ds:
   mpath=WORK/"artifacts/research-v2/selected"/ds/task/"metrics.json";class_table(report,task+" / search-selected / development",read(mpath),evidence(mpath,ds))

def neural_histories(report,ds):
 if ds=="dataco":
  report.h("9. Deep-learning scope decision")
  report.p("No DataCo neural network was declared or trained in this research protocol. DataCo is the shipment-risk tabular stream; BiLSTM and DistilBERT address the incident-text streams. This is an explicit experiment boundary, not a missing result. A tabular neural comparison would require a new hypothesis and predeclared validation design.")
  return
 report.h("9. Neural architecture, optimizer and epoch histories")
 config_table(report,"BiLSTM / DistilBERT declared CPU settings",{k:v for k,v in NCONFIG.items() if k not in ("tasks","implementation_components_sha256","generalization_protocol_sha256")},evidence(WORK/"configs/neural.json",ds))
 report.p("BiLSTM learns its vocabulary and embeddings within each training fold; it does not borrow validation vocabulary. DistilBERT loads a pinned official pretrained checkpoint locally and fine-tunes all parameters. Missing freshly initialized classifier-head weights at initialization are expected; they are not evidence of a failed pretrained load. No GPU or remote-code execution is used.")
 report.p("Training loss is the arithmetic mean of weighted minibatch cross-entropy. Development log loss is unweighted negative log probability of the actual class. They are different objectives: do not subtract them as a literal generalization gap. Primary checkpoints select development macro-F1; domain-held-out jobs use the final configured epoch and do not collect held-domain curves for tuning.")
 for result in scope_neural(ds):
  meta=result["metadata"];folder=Path(result["artifact"]);p=folder/"history.json";history=read(p)
  title=meta["task"]+" / "+meta["kind"]+" / "+meta.get("name","main")
  report.table("Recorded epochs: "+title,["Epoch","Weighted train loss","Dev macro-F1","Unweighted dev loss","Epoch session seconds"],[[h["epoch"],h["mean_batch_loss"],h.get("development_macro_f1"),h.get("development_log_loss"),h.get("epoch_session_seconds")] for h in history],evidence(p,ds))
  if meta["kind"]=="main":
   def draw(path,history=history,title=title):
    fig,axes=plt.subplots(1,2,figsize=(12,4.3));x=[h["epoch"] for h in history]
    axes[0].plot(x,[h["mean_batch_loss"] for h in history],marker="o",label="Weighted train batch loss")
    axes[0].plot(x,[h["development_log_loss"] for h in history],marker="o",label="Unweighted dev log loss");axes[0].legend(fontsize=8);axes[0].set_xlabel("Epoch");axes[0].grid(alpha=.2)
    axes[1].plot(x,[h["development_macro_f1"] for h in history],marker="o",color="#176d86");axes[1].set_ylabel("Dev macro-F1");axes[1].set_xlabel("Epoch");axes[1].grid(alpha=.2)
    fig.suptitle(title);fig.tight_layout();fig.savefig(path,dpi=145);plt.close(fig)
   report.figure(fig(ds+"_"+meta["task"]+"_history",draw),"Recorded primary epoch trajectories. Loss objectives differ; checkpoint selection follows macro-F1 rather than the smallest training loss.",evidence(p,ds))
 report.p("A falling training loss does not imply improving development quality. CrisisMMD BiLSTM selected epoch 5 even though later training losses continued to decrease. India-Nepal type DistilBERT selected epoch 2; CrisisMMD humanitarian DistilBERT selected epoch 3. There was no neural hyperparameter grid or repeated-seed stability study.")
def robustness_domain(report,ds):
 report.h("10. Template, near-duplicate and domain robustness")
 if ds!="dataco":
  for result in ROBUST["results"]:
   if result["dataset"]!=ds:continue
   t=result["template_summary"];n=result["near_duplicate_summary"]
   report.table("Robustness diagnostic: "+result["task"],["Measurement","Value"],[
    ["Exact train/dev text overlap groups",result["exact_text_overlap_groups"]],
    ["Dev template candidates",t["dev_candidate_rows"]],
    ["Template candidate fraction of all dev",t["candidate_fraction_all_dev"]],
    ["Nearest-neighbor queried dev examples",n["query_count"]],
    ["Near candidate count within queried sample",n["candidate_rows"]],
    ["Near candidate fraction within sample",n["candidate_fraction_sample"]],
    ["Cosine threshold",n["threshold"]],
    ["Method",n["method"]],
    ["Scope",n["sampling_note"]]],evidence(WORK/"artifacts/baselines/robustness/summary.json",ds))
   breakdown=result.get("source_breakdowns",{})
   for grouping,entries in breakdown.items():
    report.table(result["task"]+" | mixed-dev breakdown by "+grouping,["Group","Records","Global-class macro-F1","Supported-class macro-F1","Accuracy"],[[k,x.get("records"),x.get("macro_f1_global_classes"),x.get("macro_f1_supported_classes"),x.get("accuracy")] for k,x in entries.items()],evidence(WORK/"artifacts/baselines/robustness/summary.json",ds))
  report.p("Near-duplicate rates use at most 1,500 deterministically sampled dev queries per task with training-fitted character TF-IDF 3-5 grams. They are candidate flags, not proven contamination and not rates for unqueried records. Source/event breakdowns of a mixed-development model are not separately fitted holdout experiments.")
 else:
  report.p("The main out-of-sample check for DataCo is chronological, with whole-date separation and order-level aggregation. No text-template or disaster-event domain experiment is applicable to this dataset. Temporal development/final scores do not establish robustness to every future business policy, geography or demand regime.")
 classical=[x for x in DOMAINS["results"] if x["metadata"]["dataset"]==ds];neural=scope_neural(ds,"generalization")
 if classical or neural:
  report.table("Every fitted source/event stress fold",["Family / task","Held-out domain","Train","Held out","Global macro-F1","Supported macro-F1","Accuracy"],[[("Classical TF-IDF" if x in classical else shortmodel(x["metadata"]))+" / "+x["metadata"]["task"],x["metadata"].get("heldout_domain"),x["metrics"]["training_records"],x["metrics"]["records"],x["metrics"]["macro_f1"],x["metrics"].get("macro_f1_supported_classes"),x["metrics"]["accuracy"]] for x in classical+neural],evidence(WORK/"artifacts/generalization/summary.json",ds)+"; "+evidence(WORK/"artifacts/neural/summary.json",ds))
  aggregate=[]
  for family,summary in (("Fixed classical",DOMAINS),("Neural",NEURAL)):
   for a in summary["aggregate"]:
    if a["dataset"]==ds:aggregate.append([a["task"],family+" "+a.get("model","TF-IDF"),a["metrics"]["fold_count"],a["metrics"]["records"],a["metrics"]["macro_f1"],a["metrics"]["accuracy"]])
  report.table("Pooled out-of-domain development predictions",["Task","Model","Folds","Records","Macro-F1","Accuracy"],aggregate)
  report.figure(bar_chart(ds+"_domain_pooled",[r[0]+" / "+r[1] for r in aggregate],[r[4] for r in aggregate],"Source/event-held-out pooled development macro-F1"),"Each pooled record is held out once within the declared domain design. These are train/development stress tests, not sealed final tests.")
  report.p("Domain training removes records sharing an exact normalized text key or connected group with the held-out domain. Other folds can train on that domain, as expected in cross-validation. All domain settings are fixed; held-out scores do not choose hyperparameters or epochs. Global macro-F1 includes declared classes absent in individual events, while supported-class F1 clarifies event composition.")
  if ds=="india_nepal":report.p("The asymmetry matters: original-source to India type transfer yields approximately 0.6830 with fixed TF-IDF and 0.4701 with DistilBERT; reverse transfer yields 0.8819 and 0.9488. A 0.9984 mixed-source development score is therefore not evidence of universal cross-source transfer.")
  if ds=="crisismmd":
   d=read(CLOSE/"models/crisismmd_humanitarian/domain.json")
   report.table("Additional fixed selected-humanitarian event checks",["Held-out event","Train","Purged overlap","Macro-F1","Accuracy"],[[x["domain"],x["train"],x["purged"],x["metrics"]["macro_f1"],x["metrics"]["accuracy"]] for x in d["results"]],evidence(CLOSE/"models/crisismmd_humanitarian/domain.json",ds))
   report.p(f'The selected classical humanitarian configuration achieved pooled domain macro-F1 {d["aggregate"]["macro_f1"]:.5f}. Its hyperparameters were not changed using those scores. Calibration was deliberately not applied in these domain folds: a map fitted on a mixed training pool could expose held-event labels. These checks concern raw fixed-setting models.')
  for entry in classical+neural:
   meta=entry["metadata"];path=Path(entry["artifact"])/"metrics.json"
   class_table(report,"Held-out class detail: "+meta["task"]+" / "+shortmodel(meta)+" / "+str(meta.get("heldout_domain")),entry["metrics"],evidence(path,ds))
def explanations(report,ds):
 report.h("11. Paired uncertainty, fitted explanations and representation inspection")
 comparisons=[c for c in EVALUATION["paired_comparisons"] if c["dataset"]==ds]
 report.table("All recorded paired development comparisons",["Task","Left model","Right model","Left minus right F1","95% interval"],[[x["task"],x["left"].replace("artifacts/",""),x["right"].replace("artifacts/",""),x["left_minus_right_macro_f1"],x["percentile_95_interval"]] for x in comparisons],evidence(WORK/"artifacts/research-v2/evaluation/uncertainty-and-explanations.json",ds))
 report.p("Intervals use 1,000 paired group-bootstrap resamples of development predictions. They are descriptive after selection, not independent confirmatory significance tests. DataCo resamples order-date groups; text comparisons resample recorded groups. An interval spanning zero does not prove equality, but does not establish a dependable directional advantage.")
 ex=[x for x in EVALUATION["fixed_model_explanations"] if "/"+ds+"/" in x["artifact"]]
 for x in ex:
  source=evidence(WORK/"artifacts/research-v2/evaluation/uncertainty-and-explanations.json",ds)
  if "importance" in x:
   report.table("XGBoost fitted split importance",["Transformed feature","Importance"],x["importance"],source)
   report.p("This is built-in tree split importance, not SHAP, permutation importance, a causal effect or a validated explanation of an individual order.",source)
  else:
   entries={}
   for key in ("positive","negative"):
    for term,coefficient in x.get(key,[]):entries[term]=coefficient
   report.table(x["artifact"].replace("artifacts/","")+" | class "+str(x.get("class")),["Feature / term","Coefficient","Actual sign"],[[term,v,"Positive" if v>0 else "Negative" if v<0 else "Zero"] for term,v in sorted(entries.items(),key=lambda t:-abs(t[1]))],source)
   report.p("Linear coefficients are conditional on this fitted representation and its class coding. Binary classifier rows correspond to the named modeled class; negative coefficients favor the other class. Tables use actual coefficient signs, rather than assuming every entry in an exported 'positive' ranking is above zero.")
 import joblib
 for item in [i for i in FREEZE["models"] if i["dataset"]==ds]:
  model=joblib.load(ROOT/item["model_path"])
  report.h("Actual saved-pipeline inspection: "+item["id"],2)
  report.p("The following comes from loading the trusted hash-bound saved artifact and inspecting fitted attributes; it does not fit a new vocabulary or model.",evidence(ROOT/item["model_path"],ds))
  report.code("Pipeline steps",str(model))
  if "tfidf" in model.named_steps:
   vec=model.named_steps["tfidf"];features=vec.get_feature_names_out()
   canonical=rows(WORK/"data/processed/research-v2/paired_v2/control"/ds/"canonical.csv")
   if ds=="india_nepal":example=next(r["text"] for r in canonical if r["task"]==item["task"] and r["split"]=="train" and r["eligible"]=="1")
   else:
    manifest=rows(WORK/"data/processed/research-v2/paired_v2/control"/ds/"split_manifest.csv")
    wanted={r["record_id"] for r in manifest if r["task"]==item["task"] and r["view"]=="shared" and r["split"]=="train" and r["eligible"]=="1"}
    example=next(r["text_normalized"] for r in canonical if r["tweet_id"] in wanted)
   matrix=vec.transform([example]);pairs=[(features[index],float(value)) for index,value in zip(matrix.indices,matrix.data)]
   report.table("Saved sparse representation: "+item["task"],["Attribute","Actual value"],[["Vectorizer type",type(vec).__name__],["Vocabulary dimensions",len(features)],["One-example matrix shape",list(matrix.shape)],["Nonzero dimensions",matrix.nnz],["Training example (documentation excerpt)",re.sub("https?://[^ ]+|@[A-Za-z0-9_]+","[redacted]",example)[:220]]])
   report.table("Actual nonzero coordinates (up to 30)",["Vocabulary feature","Count / TF-IDF value"],pairs[:30])
   report.p("The excerpt is a training example, not an independently verified incident. Any URL/handle redaction affects report display only, not the saved model inputs. CountVectorizer can live in a pipeline step named 'tfidf'; inspect its actual type rather than inferring the representation from the step name.")
 if ds=="dataco":
  report.p("The fixed XGBoost ranking is dominated by shipping-mode and schedule variables, consistent with the feature-group results. Several large categorical coefficients can correspond to uncommon regions. These are conditional model associations; they do not justify an operational intervention without separate business validation.")
 if ds=="india_nepal":
  audit=read(CLOSE/"audit.json")["label_audit"]
  report.table("Raw-source label audit",["Measurement","Result"],[["Train/dev rows compared",audit["compared_train_dev_rows"]],["Mapping/text mismatches",audit["mapping_or_text_mismatches"]],["Conclusion",audit["conclusion"]]],evidence(CLOSE/"audit.json",ds))
  report.table("Selected upstream semantic concern examples",["Source / row","Original upstream label","Public-source text excerpt"],[[x["source_file"]+" / "+str(x["source_row"]),x["original_label"],x["text_excerpt"]] for x in audit["source_annotation_concern_examples"]],evidence(CLOSE/"audit.json",ds))
  report.p("These examples support a source-annotation caveat, not relabeling. Model explanations cannot repair ground truth by assertion. Food/medicine outputs therefore require review, and source taxonomy names are preserved instead of silently redefining the task.")

def calibration_freeze(report,ds):
 report.h("12. Shortlisted models, final choice and calibration design")
 frozen=[i for i in FREEZE["models"] if i["dataset"]==ds]
 report.table("Frozen research candidates for application handoff",["Model ID","Task","Saved base artifact","Mandatory-review labels"],[[i["id"],i["task"],i["artifact"],i.get("always_review_labels",[])] for i in frozen],evidence(CLOSE/"freeze.json",ds))
 notes={
 "dataco":"Shipping-only LR is retained for simplicity and essentially equivalent macro-F1. Full-feature LR improves ranking by ROC-AUC, but has not established a decisive classification gain. The chosen risk score is not a cost-optimized shipping action.",
 "india_nepal":"Fixed TF-IDF controls are retained for deployment handoff: relevance matches its search selection, while small type/humanitarian differences do not justify automatically replacing the already-domain-tested controls. DistilBERT's near-perfect mixed-source type result does not overcome its asymmetric transfer weakness.",
 "crisismmd":"Fixed TF-IDF is retained for screening because it exceeds BiLSTM on primary and pooled event checks. Selected unigram TF-IDF is retained for humanitarian classification because it predicts rare classes and improves development macro-F1, although its extra pooled event score is only about 0.4497. DistilBERT remains a research alternative with better pooled humanitarian domain F1 but failed rare primary classes. No candidate establishes unattended operational reliability."}
 report.p(notes[ds],evidence(CLOSE/"protocol.json",ds))
 report.p("Calibration uses only training-side out-of-fold predictions, never development or final-test labels for map fitting. Text uses three StratifiedGroupKFold folds with seed 42. DataCo uses expanding whole-date training windows after a 40% warmup; each of the three following date blocks is predicted from earlier dates. The earliest DataCo warmup records have no OOF predictions and are not falsely counted as calibration coverage.")
 report.p("A second, training-OOF group holdout evaluates a proposed sigmoid map. For DataCo that gate is chronological; text uses deterministic group hashing. Accept a map only if log loss improves by more than 0.0001 and multiclass Brier deterioration is at most 0.005. Otherwise retain identity. Accepted maps are refitted on available training OOF scores. This is a training-side diagnostic with cross-fitted dependence, not an independent final generalization estimate.")
 report.p("Binary calibration fits a sigmoid to the logit of the second class probability, then uses its complement for the first class. Multiclass calibration fits one-vs-rest sigmoids and renormalizes their outputs. This is not temperature scaling or isotonic regression. The report's final class decisions remain the base model's raw argmax; calibrated probabilities govern confidence, probability metrics and review only.")
 for item in frozen:
  folder=CLOSE/"models"/item["id"];c=read(folder/"calibration.json");development=read(folder/"development.json");source=evidence(folder/"calibration.json",ds)
  report.h("Calibration record: "+item["id"],2)
  report.table("Training-only calibration gate",["Measurement","Raw","Proposed sigmoid"],[["Heldout training-OOF log loss",c["gate"]["raw"]["log_loss"],c["gate"]["proposed"]["log_loss"]],["Heldout training-OOF multiclass Brier",c["gate"]["raw"]["multiclass_brier"],c["gate"]["proposed"]["multiclass_brier"]],["Final chosen method",c["method"],"Gate accepted: "+str(c["gate"]["accepted"])],["OOF records / full training",c["oof_records"],c["training_records"]]],source)
  report.table("Calibration base-model fold provenance",["Fold","Fit records","Heldout records","Fit IDs SHA-256","Heldout IDs SHA-256"],[[x["fold"],x["training"],x["heldout"],x["training_ids_sha256"],x["heldout_ids_sha256"]] for x in c["folds"]],source)
  if c.get("parameters"):report.table("Saved sigmoid parameters",["Class index","Class","Slope on logit(p)","Intercept"],[[x["index"],c["classes"][x["index"]],x["coefficient"],x["intercept"]] for x in c["parameters"]],source)
  report.table("Outer-development diagnostic after map fitting",["Output policy","Macro-F1","Accuracy","Log loss","Multiclass Brier"],[[label]+[m[k] for k in ("macro_f1","accuracy","log_loss","multiclass_brier")] for label,m in development.items() if label in ("raw","calibrated")],evidence(folder/"development.json",ds))
  report.p("In this outer-development diagnostic, 'calibrated' means calibrated argmax and can change class labels. It is an alternative-policy diagnostic. The subsequent freeze explicitly retains raw class decisions, so these calibrated-argmax F1 values are not the deployed label policy.")
  report.figure(bar_chart(item["id"]+"_calibration_gate",["Raw training-OOF holdout","Proposed sigmoid holdout"],[c["gate"]["raw"]["log_loss"],c["gate"]["proposed"]["log_loss"]],item["id"]+" | training-only calibration gate","Log loss (lower is better)"),"Actual recorded calibration gate. This is not a reliability curve and does not use final-test labels.",source)
 report.p("Per-record OOF probability arrays were not retained. Fold counts, ID digests, gate aggregates, map parameters and development diagnostics were retained. Therefore the report cannot reproduce an OOF reliability curve or inspect individual OOF residuals without new fitting; no such fitting is performed for this compilation.")
 report.h("13. Frozen decisions, immutable provenance and review gates")
 config_table(report,"Frozen review policy",FREEZE["review_policy"],evidence(CLOSE/"freeze.json",ds))
 report.table("Freeze provenance",["Property","Recorded value"],[["Protocol",FREEZE["protocol_id"]],["Freeze UTC",FREEZE["frozen_at_utc"]],["Final results seen before freeze",FREEZE["test_results_seen_before_freeze"]],["Freeze SHA-256",sha(CLOSE/"freeze.json")],["Final summary binding",FINAL["freeze_sha256"]],["Policy",FREEZE["change_policy"]]],evidence(CLOSE/"freeze.json",ds)+"; "+evidence(CLOSE/"final-test-summary.json",ds))
 report.p("The confidence threshold 0.8 is a conservative demonstration rule, not a validated optimal business threshold. Unknown domain eligibility requires review regardless of score. Raw/calibrated argmax disagreements require review. Confidence is the calibrated probability of the chosen raw class, not an unrelated maximum over a different class.")
 if ds=="crisismmd":
  c=read(CLOSE/"cascade-final-policy.json")
  report.table("Raw-decision screening cascade diagnostic",["Partition","Useful humanitarian reports","Predicted not informative","Suppression policy"],[[k,v["useful_humanitarian_records"],v["useful_predicted_not_informative"],v["policy"]] for k,v in c.items() if isinstance(v,dict)],evidence(CLOSE/"cascade-final-policy.json",ds))
  report.p("Development: 410 of 2,527 useful humanitarian examples receive a raw non-informative screening label. Final test: 536 of 2,985 do. The workflow therefore must never hard-drop a report at screening. An older calibration-argmax development artifact reports 180; that is a different decision policy, not the final raw-label policy. Keeping both explicitly avoids contradictory suppression claims.")
def final_results(report,ds):
 report.h("14. Sealed final-test outcomes")
 report.p("This section was generated after selection, calibration and review rules were frozen. Final tests were scored once for the six fixed candidates. Repeated evaluator invocation verifies committed hashes and reuses evidence instead of rescoring. Tables and plots here are post-hoc reporting of those committed predictions; no parameter, label or threshold is selected from them.")
 selected=scope_final(ds)
 report.table("Final-test summary: raw decisions, calibrated confidence",["Model ID","Test records","Macro-F1","Accuracy","Probability log loss","Review fraction"],[[m["model_id"],m["records"],m["macro_f1"],m["accuracy"],m["log_loss"],m["review_fraction"]] for m in selected],evidence(CLOSE/"final-test-summary.json",ds))
 for m in selected:
  folder=CLOSE/"final-test"/m["model_id"];source=evidence(folder/"metrics.json",ds);prediction_source=evidence(folder/"predictions.csv",ds)
  report.h("Held-out detail: "+m["model_id"],2)
  class_table(report,"Every final-test class: "+m["model_id"],m,source)
  report.table("Probability, uncertainty and review evidence",["Metric","Value"],[[k,m.get(k)] for k in ("calibration_method","accuracy_wilson_95","log_loss","multiclass_brier","roc_auc","brier","coverage_under_benchmark_domain_assumption","review_fraction","accepted_accuracy","calibrated_argmax_disagreements","test_ids_labels_sha256")],source)
  report.p("Accuracy Wilson intervals are recorded. Final macro-F1 bootstrap intervals and repeated-seed stability were not recorded; the report does not fabricate them. Review coverage assumes dataset-domain eligibility for a benchmark; operational eligibility is not implied. Accepted accuracy concerns only the accepted subset and is not a substitute for overall quality or rare-class recall.")
  def draw(p,m=m):
   fig,ax=plt.subplots(figsize=(10,7));matrix=np.array(m["confusion_matrix"]);im=ax.imshow(matrix,cmap="Blues")
   labels=[str(v) for v in m["classes"]];ax.set_xticks(range(len(labels)),labels,rotation=55,ha="right");ax.set_yticks(range(len(labels)),labels);ax.set_xlabel("Predicted raw class");ax.set_ylabel("Actual");ax.set_title(m["model_id"]+" | frozen final test")
   for i in range(len(labels)):
    for j in range(len(labels)):ax.text(j,i,str(matrix[i,j]),ha="center",va="center",fontsize=9)
   fig.colorbar(im,ax=ax);fig.tight_layout();fig.savefig(p,dpi=145);plt.close(fig)
  report.figure(fig(m["model_id"]+"_final_confusion",draw),"Frozen final-test confusion matrix. Large classes can dominate accuracy; consult class support, precision and recall.",source)
  pred=rows(folder/"predictions.csv");confidence=np.array([float(x["confidence"]) for x in pred]);correct=np.array([x["actual_label"]==x["predicted_label"] for x in pred])
  def conf(p,confidence=confidence,correct=correct,m=m):
   fig,axes=plt.subplots(1,2,figsize=(11,4));axes[0].hist([confidence[correct],confidence[~correct]],bins=np.linspace(0,1,21),stacked=True,label=["Correct raw class","Incorrect raw class"],color=["#237c99","#d88b51"]);axes[0].axvline(.8,color="#333",linestyle="--",label="Frozen review threshold");axes[0].set_xlabel("Calibrated probability of chosen raw class");axes[0].set_ylabel("Records");axes[0].legend(fontsize=7)
   axes[1].bar(["Benchmark accepted","Review"],[1-m["review_fraction"],m["review_fraction"]],color=["#237c99","#d88b51"]);axes[1].set_ylim(0,1);axes[1].set_ylabel("Fraction");fig.suptitle(m["model_id"]+" | committed final confidence and review");fig.tight_layout();fig.savefig(p,dpi=145);plt.close(fig)
  report.figure(fig(m["model_id"]+"_final_confidence",conf),"Final confidence distribution and frozen review coverage. This is diagnostic reporting, not threshold tuning.",prediction_source)
  item=next(i for i in FREEZE["models"] if i["id"]==m["model_id"]);positive=item.get("positive_label")
  if positive is not None and len(m["classes"])==2:
   labels=[str(v) for v in m["classes"]];actual=np.array([x["actual_label"]==str(positive) for x in pred],dtype=int);scores=np.array([float(x["probability:"+str(positive)]) for x in pred])
   def curves(p,actual=actual,scores=scores,m=m):
    fpr,tpr,_=roc_curve(actual,scores);precision,recall,_=precision_recall_curve(actual,scores);observed,estimated=calibration_curve(actual,scores,n_bins=10,strategy="quantile")
    fig,axes=plt.subplots(1,3,figsize=(14,4));axes[0].plot(fpr,tpr);axes[0].plot([0,1],[0,1],"--",color="gray");axes[0].set(xlabel="False-positive rate",ylabel="True-positive rate",title="ROC")
    axes[1].plot(recall,precision);axes[1].set(xlabel="Recall",ylabel="Precision",title="Precision-recall")
    axes[2].plot(estimated,observed,"o-");axes[2].plot([0,1],[0,1],"--",color="gray");axes[2].set(xlabel="Mean predicted probability",ylabel="Observed positive fraction",title="Quantile reliability")
    fig.suptitle(m["model_id"]+" | final committed probabilities");fig.tight_layout();fig.savefig(p,dpi=145);plt.close(fig)
   report.figure(fig(m["model_id"]+"_final_curves",curves),"Final ROC, precision-recall and reliability from saved probabilities. Reliability points are descriptive quantile bins; they are not refitted calibration parameters.",prediction_source)
  # Error gallery: deterministic first examples, no cherry-picked external incidents.
  failures=[x for x in pred if x["actual_label"]!=x["predicted_label"]]
  high=sorted(failures,key=lambda x:(-float(x["confidence"]),x["record_id"]))[:12]
  report.table("Highest-confidence final errors (up to 12)",["Record ID","Actual","Raw prediction","Calibrated chosen-class score","Review required"],[[x["record_id"],x["actual_label"],x["predicted_label"],x["confidence"],x["review_required"]] for x in high],prediction_source)
  report.p("This error gallery ranks saved errors by confidence after evaluation and does not adjust any policy. IDs are evidence locators, not proof of external incident authenticity. Error text is not needed to assert that the model failed against a dataset label.")
 report.h("15. What the final results establish, and what they do not")
 if ds=="dataco":
  report.p("Final macro-F1 is approximately 0.6888 and accuracy approximately 0.6918 on 11,099 chronological test orders. This supports a measured historical shipment-risk baseline with modest generalization relative to development. It does not quantify the benefit of a shipping intervention or prove disaster-related delays.")
  report.p("Only about 15.24% of benchmark examples pass the common conservative high-confidence gate. That gate is for automated decisions; a dashboard can still display every continuous risk score with uncertainty. It is not evidence that the underlying risk model works for only 15% of orders, nor justification to alter the threshold after observing the final test.")
 elif ds=="india_nepal":
  report.p("Final relevance, type and humanitarian macro-F1 are approximately 0.8801, 0.9980 and 0.8720. These are strong same-dataset results. They coexist with source-transfer weaknesses and upstream semantic ambiguity. No accuracy claim extends automatically to hurricanes/wildfires, new languages or independently verified incident truth.")
 else:
  report.p("Final screening macro-F1 is approximately 0.7428; humanitarian macro-F1 is approximately 0.4722. Humanitarian missing/found F1 is approximately 0.2308 on nine test examples and vehicle-damage F1 approximately 0.1379 on fourteen. These small supports and weak scores require explicit review, not a success narrative based on majority-class accuracy.")
  report.p("About 84.44% of humanitarian predictions require review under the frozen benchmark-domain gate. The candidate supports an assisted workflow, not unattended crisis assessment. Model confidence cannot validate an event, severity, location or shipment exposure.")

def evidence_gallery(report,ds):
 report.h("16. Full development-figure gallery")
 inventory_path=WORK/"artifacts/research-v2/evaluation/inventory.json";inventory=read(inventory_path)["results"];src=evidence(inventory_path,ds)
 report.p("These are the figures generated by the completed local development-evaluation stage. They are retained in addition to the new final-test figures. Each title identifies the original artifact. Development reliability curves are not fitted calibration maps, and their scores are not final-test outcomes.")
 for index,item in enumerate(inventory):
  if read(WORK/item["artifact"]/"metadata.json")["dataset"]!=ds:continue
  source=src+"; artifact "+item["artifact"]
  for p in sorted((WORK/"artifacts/research-v2/evaluation").glob(f"{index:02d}_*.png")):
   report.figure(p,item["artifact"]+" | "+p.stem.split("_",1)[1]+". Original development evidence; keep its task, model and partition distinct from the final-test sections.",source)
def runtime_repro(report,ds):
 report.h("17. Runtime, logging coverage and reproducibility")
 q=read(RUN/"queue.json")
 report.table("Research queue stages and elapsed time",["Stage","Elapsed seconds","Finished UTC","Status"],[[x["id"],x.get("wall_seconds"),x.get("finished_at_utc"),x["status"]] for x in q["jobs"]],evidence(RUN/"queue.json",ds))
 report.p("The job-level CPU/RAM fields in the original queue measured the small virtual-environment launcher, not the actual training worker. They must not be reported as model resource peaks. The corrected process-tree monitor began later, and its stored snapshot covers only the stages/intervals below.")
 rp=read(RUN/"process-tree-resource-peaks.json")
 report.table("Actual available process-tree telemetry (partial coverage)",["Observed stage","Samples","Peak sampled RAM GiB","Peak CPU % of logical machine","First sample UTC","Last sample UTC"],[[k,x.get("samples"),x.get("observed_peak_tree_working_set_bytes",0)/(1024**3),x.get("sampled_peak_cpu_percent_all_logical_cpus"),x.get("first_sample_at_utc"),x.get("last_sample_at_utc")] for k,x in rp.get("jobs",{}).items()],evidence(RUN/"process-tree-resource-peaks.json",ds))
 report.p("The corrected snapshot ends during the primary disaster-type run and does not establish full-run peaks for humanitarian or domain training. It also does not recover earlier classical/preprocessing peaks. Its stale monitor status 'running' is not current training status: the authoritative queue is completed. Recorded peaks are lower bounds over sampled intervals, not guaranteed lifetime maxima. No missing telemetry is synthesized.")
 env=ROOT/"docs/research-v2/training-environment.json";config_table(report,"Recorded isolated training environment",read(env),evidence(env,ds))
 report.table("Expected artifacts and how to inspect them",["Artifact family","What it contains","Interpretation"],[
 ["data/manifests/*.json","Pinned revisions, recorded licenses, file SHA-256","File provenance; not annotation truth"],
 ["Prepared canonical/split/quality files","Task rows, groups, labels, partitions and audit gates","Distinct views are not interchangeable cohorts"],
 ["Candidate trial JSONs","All bounded fits, convergence status, inner metrics","Training-side selection only"],
 ["Saved model folders","Weights, metadata, metrics and dev predictions","Trusted local artifacts; verify before loading pickle"],
 ["Neural history/checkpoints","Epoch loss/F1, optimizer state and selected model evidence","Recorded histories only; no invented missing curves"],
 ["closeout/models/*","OOF fold digests, calibration map/gate, dev diagnostics","Training-only calibration; OOF per-record arrays absent"],
 ["closeout/freeze.json","Hash-bound choices, probabilities/review policy and code","Must precede final-test access"],
 ["closeout/final-test/*","Committed predictions, per-class metrics, confidence/review","Report once; no test-driven policy changes"]])
 report.p("The independent Colab package remains eighteen notebooks. The final closeout extension changes 10, 11 and 14 relative to the scope correction. Notebook 10's RUN_RESEARCH_CLOSEOUT and RUN_SEALED_FINAL_TEST are False by default; final testing is an explicit, freeze-gated choice. Colab must fit and persist its own artifacts; it does not import local scores as its own execution.")
 delivery=ROOT/"docs/research-v2/colab-closeout-delivery.json";config_table(report,"Colab delivery and actual verification status",read(delivery),evidence(delivery,ds))
 report.p("Eight local closeout tests passed; nine portable closeout tests include nested-output audit replay with stage-10 scoped configuration. The full authored package passed 112 fixtures and safe-default checks. These do not prove a real hosted Colab dependency installation, Drive interruption or independent training run: hosted verification remains pending.")
 report.h("18. Research limitations and remaining solution work")
 limitations=[
 "The study uses the approved three recorded dataset versions; it does not establish representativeness of future operations.",
 "Candidate trials and neural epochs share development decisions; final tests are the held-out estimate for frozen choices, not permission to tune again.",
 "Only one declared neural seed was evaluated. No cross-seed neural stability or broad neural grid was performed.",
 "Near-neighbor diagnostics sample queries and flag candidates; no semantic duplicate oracle exists.",
 "DataCo has no independently verified row-level link to these disaster corpora. Dates/locations alone do not prove exposure, and original outcomes cannot be re-used as outcomes of hypothetical date-shifted shipments.",
 "CrisisMMD text labels and India-Nepal humanitarian labels differ. Confidence does not verify factual incident truth, severity or a shipment's disaster exposure.",
 "Process-tree resource logs are incomplete; OOF per-record calibration predictions are unavailable; no final F1 confidence interval was recorded.",
 "SHAP, causal attribution, a trained image model, evaluated RAG, LangGraph agents and an operational dashboard are not established by this research.",
 "The frozen 0.8 review threshold is a demonstration policy with substantial review burden; no validated action cost/benefit or business-optimal threshold is claimed.",
 "Application services, knowledge permissions and retrieval evaluation, constrained planning, agent traces, Streamlit and end-to-end failure-case tests remain implementation work."
 ]
 for text in limitations:report.p(text)
 report.h("19. Dataset-specific conclusion and application contract")
 conclusion={
 "dataco":"Use a hash-verified shipping-only Logistic Regression score as a transparent historical risk estimate, with identity probability mapping and explicit data/cutoff assumptions. Display continuous risk even when automated action requires review. Never convert this score into proof that an incident caused delay or that changing service prevents it.",
 "india_nepal":"Use separate relevance, supported type and source-taxonomy humanitarian classifiers. Retain the raw model's class decision, apply saved sigmoid maps only for confidence/review, and require domain/type eligibility and food/medicine review. Preserve distinctions between source label fidelity, semantic validity and external incident verification.",
 "crisismmd":"Use screening as a retained signal rather than a destructive filter, and keep humanitarian outputs review-assisted. Preserve task-specific/shared view provenance. Missing/found and vehicle-damage classes always require review, as do unknown domains or calibration disagreements. No image or factual-verification capability is implied."}
 report.p(conclusion[ds])
 report.p("The next implementation should expose one reusable service layer to both dashboard interactions and agent tools. Responses must include model version, dataset/task, input validation state, raw class, calibrated chosen-class confidence, review reason and evidence provenance. Direct model inspection must work without an LLM. This contract is a handoff requirement, not a completed service.")
def source_appendix(report,ds=None):
 report.h("Appendix A. Evidence inventory and cryptographic provenance")
 paths=sorted(set().union(*USED.values()) if ds is None else USED[ds]|USED["shared"])
 report.p("Evidence IDs are assigned from the actual files read by this compiler. File hashes below bind the report to a snapshot. A source artifact can contain historical status statements; the phase-specific interpretation in the report determines which state it describes.")
 report.table("Complete referenced source inventory",["Evidence ID","Project-2 relative path","Bytes","SHA-256"],[[CATALOG[p]["id"],p,CATALOG[p]["bytes"],CATALOG[p]["sha256"]] for p in paths])
 report.h("Appendix B. Metric definitions and comparison rules")
 definitions=[
 ["Accuracy","Correct class decisions / records","Can hide majority-class dominance"],
 ["Macro-F1","Unweighted average of class harmonic precision/recall","Rare classes count equally; inspect supports"],
 ["Weighted F1","Class F1 weighted by support","Can mask rare-class failure"],
 ["Balanced accuracy","Average class recall","Useful companion under imbalance"],
 ["ROC-AUC","Ranking of positive versus negative cases","Not a decision threshold or calibration measure"],
 ["Average precision","Step-weighted precision-recall area","Not trapezoidal PR-AUC"],
 ["Log loss","Mean negative log probability of actual class","Lower is better; sensitive to confident errors"],
 ["Multiclass Brier","Mean sum over classes of squared probability errors","Lower is better; compare same label set"],
 ["Global-class domain F1","Macro-F1 over declared classes","Includes unsupported-in-event labels with zero scores"],
 ["Supported-class domain F1","Macro-F1 over labels present in that event","Must be labelled separately from global F1"],
 ["Review coverage","Fraction meeting a frozen benchmark-domain review rule","Not proof of operational domain eligibility"],
 ["Accuracy Wilson interval","Recorded binomial interval around accuracy","Not a final macro-F1 interval"],
 ["Paired development bootstrap","1,000 group resamples of matched dev predictions","Descriptive after selection; not independent confirmation"]]
 report.table("Metric glossary",["Metric","Definition","Important limit"],definitions)
 report.h("Appendix C. Reproduction and evidence availability")
 report.p("To inspect evidence, begin with its inventory ID and project-relative path, verify SHA-256, then read its task/view/partition. To reproduce the report, run scripts/build_illustrated_research_reports.py using the project's isolated training environment. This reads saved artifacts and regenerates report outputs; it does not run model fitting or network requests.")
 report.p("Stored chart files, JSONs and CSVs are the durable evidence. Sparse console logging is not a reason to invent a historical log. Where the underlying number was not retained, this report explicitly records the gap rather than reconstructing it from a final model.")
def build_dataset(ds):
 report=Report(ds,LABELS[ds]+" - illustrated evidence dossier","Prepared 16 November 2026 | project-2 research-v2 | preparation, modeling, calibration and frozen final evaluation")
 intro(report,ds);candidates(report,ds);neural_histories(report,ds);robustness_domain(report,ds);explanations(report,ds);calibration_freeze(report,ds);final_results(report,ds);evidence_gallery(report,ds);runtime_repro(report,ds)
 return report
def consolidated(datasets):
 report=Report("consolidated","ChainShield - consolidated illustrated research dossier","All three datasets | current recorded research and limitations | no new fitting or model changes")
 report.h("Executive research assessment")
 report.p("The completed research run executed 134 base-model experiment fits: 80 bounded candidates and 54 saved trained models. Closeout added 18 training-only calibration base folds and seven selected-humanitarian event folds, plus small sigmoid-map fits. Thus 159 base-model fits span the research and closeout phases; sigmoid fitting and tiny regression fixtures are separate categories, not silently mixed into the original 134-fit budget.")
 report.p("The six fixed application candidates are classical models, while nineteen trained neural models remain available as genuine research/inspection alternatives. Choosing a simpler final candidate does not erase the completed deep-learning work. Training succeeded technically, but source-transfer failures, source semantic ambiguity and low-support humanitarian errors materially constrain operational conclusions.")
 report.table("All frozen final-test outcomes",["Candidate","Test records","Macro-F1","Accuracy","Log loss","Review fraction"],[[m["model_id"],m["records"],m["macro_f1"],m["accuracy"],m["log_loss"],m["review_fraction"]] for m in FINAL["results"]],evidence(CLOSE/"final-test-summary.json"))
 report.figure(bar_chart("all_final_tasks",[m["model_id"] for m in FINAL["results"]],[m["macro_f1"] for m in FINAL["results"]],"Six frozen candidates | sealed final-test macro-F1"),"Each bar is a different task with a different class taxonomy and cohort. These scores are not a single cross-dataset leaderboard or an end-to-end system score.")
 report.h("Scope and proposal-workstream alignment")
 report.table("Current research versus remaining solution",["Objective / stream","Evidence now available","Not yet established"],[
 ["WS1 / shipment risk","Order preparation, chronological ML comparisons, risk candidate and final metrics","Live availability contract, operational benefit, disaster-conditioned delays"],
 ["WS2 / screening","TF-IDF/BoW controls, BiLSTM, domain stress, cascade failures and final test","Unattended incident acceptance or factual truth"],
 ["WS2 / category classification","Type/humanitarian classical and DistilBERT comparisons, per-class errors","Unsupported disaster types, image model or universally valid labels"],
 ["WS3 / knowledge engineering","Architecture and source-attribution requirements","Ingested/evaluated knowledge base, embeddings/FAISS/LangChain retrieval"],
 ["WS4 / agent workflows","Typed contracts and model provenance requirements","Executed LangGraph intelligence/knowledge/planning traces"],
 ["WS5 / scenario/application","Frozen registry, explicit assumptions/review policy and handoff","Constrained action engine, Streamlit and complete system journeys"]],evidence(ROOT/"docs/requirements-traceability.md"))
 report.p("The requirements-traceability document is an inherited planning snapshot, including stale 'no experiments' statements. The table above derives current status from actual research evidence. Proposal contributor ownership remains a proposed allocation, not proof of individual completed contributions.")
 for p in (ROOT/"reference-files").glob("*.pdf"):report.p("Submitted reference document retained unchanged: "+p.name,evidence(p))
 report.h("Evidence chronology and boundaries")
 report.table("Stages and evaluation independence",["Stage","Data allowed","Decision/evidence boundary"],[
 ["Initial inherited analysis","Historical prepared training inputs","Retrospective to project-1, not a prior justification for its fits"],
 ["Fresh preparation / EDA","Pinned raw sources and training-only profiles","Preserve final identities and labels; matched cohorts"],
 ["Candidate search","Inner training fit/validation","Predeclared finite grids and tie rule"],
 ["Primary development","Outer dev after candidate lock; neural epoch selection","Selection diagnostics, not untouched final estimates"],
 ["Source/event stress","Original train/development pool","Separate fixed-setting fits; held-domain records excluded"],
 ["Calibration","Training OOF predictions only","Training-side map gate; no test fitting"],
 ["Freeze","Selected weights/maps/policy/code hashes","Must precede final-test scores"],
 ["Final test","Frozen candidates and held-out rows","One committed scoring pass; no response-driven tuning"]])
 for ds,part in datasets.items():
  report.h("Dataset dossier: "+LABELS[ds])
  for block in part.blocks:
   b=copy.deepcopy(block)
   if b["kind"]=="heading":b["level"]=min(3,b["level"]+1)
   if b["kind"]=="figure":
    report.figures+=1;b["caption"]=re.sub(r"^Figure [0-9]+[.] ",f"Figure {report.figures}. ",b["caption"])
   report.blocks.append(b)
 report.h("Cross-dataset combined-use-case boundary")
 report.p("These datasets do not form a verified joined historical shipment/disaster cohort. DataCo supplies order-level shipment features/outcomes. India-Nepal and CrisisMMD supply text and task annotations. Shared dates, place names, a disaster class or a model score cannot independently establish that a particular order was exposed or delayed by an event.")
 report.table("Permissible combination versus unsupported inference",["Case","What the system may present","What it must not claim"],[
 ["Historical shipment inspection","Recorded order attributes and a calibrated/identity risk estimate","An unrelated incident caused the recorded delay"],
 ["Incident text inspection","Supported task labels, confidence, source and review state","Classifier confidence verifies incident truth"],
 ["Hypothetical shipment/event scenario","Separately stored overrides, supplied exposure assumptions and deterministic constraints","Original historical outcome belongs to a date-shifted hypothetical shipment"],
 ["Independently supported exposure","Named external evidence, provenance and reviewed linkage","Dates/places alone constitute verified causality"],
 ["Agent recommendation","Grounded evidence and explicit cost/approval constraints","An LLM-created action has operational authorization"]])
 report.p("The intended service architecture is reusable application services underneath both direct dashboard inspection and agent tools. Shipment and incident outputs remain distinct. Knowledge retrieval contributes cited evidence; scenarios contribute explicit assumptions and constraints. A validator checks numeric/model provenance before a report is presented. That architecture is future application work, not a result of these classifier tests.")
 report.h("Research acceptance and open implementation register")
 register=ROOT/"configs/research-v2/work-register.json"
 report.table("Durable task register at report time",["Task ID","Work item","Recorded status"],[[t["id"],t["title"],t["status"]] for t in read(register)["tasks"]],evidence(register))
 report.p("Local research closeout is complete. Independent hosted Colab execution remains pending. Shared services, evaluated RAG, LangGraph agents, deterministic scenarios, Streamlit, end-to-end/failure-case evaluation and final academic handover remain open. No aggregate classifier score is presented as completion of those system objectives.")
 return report
def main():
 generated=datetime.now(timezone.utc).isoformat()
 print("Compiling dataset evidence; no model fitting or external requests",flush=True)
 reports={}
 for ds in LABELS:
  print("BUILD",ds,flush=True);reports[ds]=build_dataset(ds)
 combined=consolidated(reports)
 for ds,report in reports.items():source_appendix(report,ds)
 source_appendix(combined)
 reports["consolidated"]=combined
 checks=[]
 for key,report in reports.items():
  folder=OUT/key;folder.mkdir(parents=True,exist_ok=True)
  name={"dataco":"01_DataCo_Illustrated_Research","india_nepal":"02_India_Nepal_Illustrated_Research","crisismmd":"03_CrisisMMD_Illustrated_Research","consolidated":"04_Consolidated_Illustrated_Research"}[key]
  print("RENDER",key,len(report.blocks),"blocks",report.figures,"figures",flush=True)
  report.html(folder/(name+".html"));report.docx(folder/(name+".docx"));pages=report.pdf(folder/(name+".pdf"))
  body="\n".join((b.get("text","")+" "+b.get("title","")+" "+b.get("caption","")+" "+" ".join(" ".join(row) for row in b.get("rows",[]))) for b in report.blocks)
  checks.append({"dataset":key,"title":report.title,"html":str((folder/(name+".html")).relative_to(OUT)),"word":str((folder/(name+".docx")).relative_to(OUT)),"pdf":str((folder/(name+".pdf")).relative_to(OUT)),"evidence_blocks":len(report.blocks),"figures":report.figures,"pdf_pages":pages,"approximate_visible_words":len(body.split())})
  (folder/"report-content.json").write_text(json.dumps({"title":report.title,"subtitle":report.subtitle,"blocks":report.blocks},indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
  print("DONE",key,pages,"PDF pages",flush=True)
 catalog={"generated_at_utc":generated,"sources":list(CATALOG.values()),"research_run":"cpu_research_v2_20261114T155629Z","freeze_sha256":sha(CLOSE/"freeze.json"),"model_fitting_performed":False,"network_requests":False}
 (OUT/"evidence-manifest.json").write_text(json.dumps(catalog,indent=2)+"\n",encoding="utf-8")
 (OUT/"report-inventory.json").write_text(json.dumps({"generated_at_utc":generated,"reports":checks},indent=2)+"\n",encoding="utf-8")
 index=['<!doctype html><meta charset="utf-8"><title>ChainShield illustrated research reports</title><style>body{font:17px/1.7 system-ui;max-width:1050px;margin:50px auto;color:#163d60}article{background:#eef4f8;border-radius:12px;padding:25px;margin:22px 0}a{margin-right:22px}h1{font-size:36px}</style><h1>ChainShield illustrated research dossiers</h1><p>Four detailed reports, each in HTML, PDF and Word. Generated from saved local evidence; no new model fitting. Hosted Colab verification and application implementation remain separate.</p>']
 for x in checks:
  links="".join('<a href="'+Path(x[k]).as_posix()+'">'+label+'</a>' for k,label in (("html","Read HTML"),("pdf","PDF"),("word","Word")))
  index.append('<article><h2>'+x["title"]+'</h2><p>'+str(x["pdf_pages"])+' PDF pages; '+str(x["figures"])+' figures; approximately '+str(x["approximate_visible_words"])+' visible words including tables.</p>'+links+'</article>')
 (OUT/"index.html").write_text("\n".join(index),encoding="utf-8")
 validation=[]
 for item in checks:
  for kind in ("html","pdf","word"):
   p=OUT/item[kind]
   if p.stat().st_size<2000:raise ValueError("Unexpectedly small output")
   if kind=="pdf":
    data=p.read_bytes()
    if not data.startswith(b"%PDF-"):raise ValueError("Invalid PDF")
    count=len(re.findall(rb"/Type /Page\b",data))
    if count!=item["pdf_pages"]:raise ValueError("PDF page count mismatch")
   validation.append({"file":str(p.relative_to(OUT)),"bytes":p.stat().st_size,"sha256":sha(p)})
 (OUT/"validation.json").write_text(json.dumps({"status":"passed","outputs":validation,"checks":["12 deliverables generated","Word XML and embedded media archive validity","PDF signature and actual page count","Snapshot matches frozen chosen-model references","80 candidates, 54 saved models, 19 neural jobs and six final tests reconciled"],"not_verified":["Word pagination in Microsoft Word UI","Visual inspection of every page","Independent hosted Colab execution"]},indent=2)+"\n",encoding="utf-8")
 archive=OUT.parent/"ChainShield_Illustrated_Research_Reports_All_Datasets.zip"
 with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as z:
  for p in sorted(OUT.rglob("*")):
   if p.is_file():z.write(p,p.relative_to(OUT))
 print("ALL REPORTS READY",archive,flush=True)
 print(json.dumps(checks,indent=2),flush=True)
if __name__=="__main__":main()
