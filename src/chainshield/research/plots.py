"""Render integrated EDA evidence with matplotlib; no models or network use."""
from pathlib import Path
import json,os,html,math,re
def render(root,run):
    root=Path(root).resolve();run=Path(run).resolve()
    run.relative_to((root/"artifacts/research-v2/eda").resolve())
    data=json.loads((run/"dataset-profiles.json").read_text())
    os.environ["MPLCONFIGDIR"]=str(root/".tmp/matplotlib")
    Path(os.environ["MPLCONFIGDIR"]).mkdir(parents=True,exist_ok=True)
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    import numpy as np
    from chainshield.research.eda import digest,rows,truth
    for name,expected in data["source_sha256"].items():
        if digest(root/name)!=expected:raise ValueError("EDA source changed: "+name)
    figures=run/"figures_v2"
    if figures.exists():raise FileExistsError("Do not overwrite rendered EDA evidence")
    figures.mkdir()
    plt.rcParams.update({"font.size":10,"axes.spines.top":False,"axes.spines.right":False,
                         "figure.facecolor":"#f7fafc","axes.facecolor":"white","savefig.facecolor":"#f7fafc"})
    panels=[]
    def save(fig,name,title,observation,decision):
        fig.text(.01,.005,"Training only | "+data.get("prepared_root","data/processed")+" | no final-test scoring",fontsize=8,color="#526477")
        fig.tight_layout(rect=(0,.035,1,.96))
        fig.savefig(figures/(name+".png"),dpi=160,bbox_inches="tight")
        fig.savefig(figures/(name+".svg"),bbox_inches="tight")
        plt.close(fig);panels.append({"name":name,"title":title,"observation":observation,"decision":decision})
    if "dataco" in data["datasets"]:
        d=data["datasets"]["dataco"]
        fig,ax=plt.subplots(figsize=(8,4));counts=d["class_balance"]
        bars=ax.bar(["On time / other (0)","Recorded late risk (1)"],[r["count"] for r in counts],color=["#2b8cbe","#e58b45"])
        ax.bar_label(bars,labels=[f'{r["count"]:,}\n{r["percent"]:.2f}%' for r in counts],padding=3)
        ax.set_ylim(0,max(r["count"] for r in counts)*1.2);ax.set_ylabel("Training orders");ax.set_title(f'DataCo target distribution | n={d["records"]:,}')
        save(fig,"01_dataco_balance","DataCo target balance",
             f'The training target is {counts[1]["percent"]:.2f}% positive.',
             "Keep the natural class distribution. Class weighting is a candidate decision, not an automatic requirement.")
        prepared=(root/data.get("prepared_root","data/processed")).resolve()
        prepared.relative_to(root)
        orders=[r for r in rows(prepared/"dataco/canonical.csv") if r["split"]=="train" and truth(r["eligible"])]
        names=list(d["numeric_summary"]);fig,axes=plt.subplots(3,4,figsize=(16,10))
        for ax,name in zip(axes.flat,names):
            values=[float(r[name]) for r in orders if str(r.get(name,"")).strip()]
            ax.hist(values,bins=30,color="#2b8cbe",edgecolor="white")
            ax.set_title(name.replace("_"," "));ax.set_ylabel("Training orders")
            ax.axvline(d["numeric_summary"][name]["median"],color="#d95f0e",linestyle="--",linewidth=1)
        for ax in list(axes.flat)[len(names):]:ax.axis("off")
        fig.suptitle(f'DataCo numerical distributions | n={len(orders):,}; dashed line = median',fontsize=15)
        save(fig,"02_dataco_distributions","Eligible feature distributions",
             "Distributions are measured after canonical eligibility checks; they do not imply the raw dataset had no missing values.",
             "Retain legitimate extremes initially. Evaluate any transformation as a documented train-only candidate.")
        matrix=np.eye(len(names))
        for pair in d["numeric_correlations"]:
            i,j=names.index(pair["feature_a"]),names.index(pair["feature_b"])
            matrix[i,j]=matrix[j,i]=pair["pearson_r"] if pair["pearson_r"] is not None else np.nan
        fig,ax=plt.subplots(figsize=(12,10));im=ax.imshow(matrix,vmin=-1,vmax=1,cmap="coolwarm")
        ax.set_xticks(range(len(names)),[n.replace("_"," ") for n in names],rotation=65,ha="right")
        ax.set_yticks(range(len(names)),[n.replace("_"," ") for n in names])
        for i in range(len(names)):
            for j in range(len(names)):
                if math.isfinite(matrix[i,j]) and abs(matrix[i,j])>.7:ax.text(j,i,f"{matrix[i,j]:.3f}",ha="center",va="center",fontsize=8,color="black")
        fig.colorbar(im,ax=ax,label="Training Pearson correlation")
        ax.set_title(f'DataCo numerical relationships | n={d["records"]:,}')
        save(fig,"03_dataco_correlations","Correlated feature groups",
             "Financial totals and product/category counts have very strong correlations.",
             "Run bounded feature-group ablations. Correlation alone does not prove a feature is useless or establish causality.")
        modes=[r for r in d["categorical_late_rates"] if r["feature"]=="shipping_mode"]
        fig,ax=plt.subplots(figsize=(9,4));bars=ax.bar([r["value"] for r in modes],[100*r["late_rate"] for r in modes],color="#4878a8")
        ax.bar_label(bars,labels=[f'{100*r["late_rate"]:.1f}%\nn={r["orders"]:,}' for r in modes],padding=3)
        ax.set_ylim(0,115);ax.set_ylabel("Recorded late-risk percentage");ax.set_title("DataCo training association by shipping mode")
        save(fig,"04_shipping_mode","Shipping-mode association",
             "Recorded target rates vary substantially by mode and its promised schedule.",
             "Use shipping-only, non-shipping and full-feature comparisons. These are associations, not evidence that changing mode causes a benefit.")
        fig,axes=plt.subplots(2,1,figsize=(13,6),sharex=True);monthly=d["monthly"];x=list(range(len(monthly)))
        axes[0].bar(x,[r["orders"] for r in monthly],color="#2b8cbe");axes[0].set_ylabel("Training orders")
        axes[1].plot(x,[100*r["late_rate"] for r in monthly],marker="o",color="#d95f0e")
        axes[1].set_ylabel("Late-risk %");axes[1].set_ylim(0,100)
        axes[1].set_xticks(x,[r["month"] for r in monthly],rotation=70,ha="right");axes[0].set_title("DataCo training-period volume and recorded risk")
        save(fig,"05_dataco_time","Training-period composition",
             "These observations cover only the historical training period.",
             "Preserve chronological evaluation; do not infer disaster exposure or seasonality from these lines alone.")
    for index,(task,r) in enumerate(data["text_tasks"].items(),1):
        slug=task.replace("/","_");title=task.replace("_"," ")
        balance=r["class_balance"];fig,ax=plt.subplots(figsize=(12,max(4,len(balance)*.55)))
        bars=ax.barh([x["label"].replace("_"," ") for x in balance],[x["count"] for x in balance],color="#4878a8")
        ax.bar_label(bars,labels=[f'{x["count"]:,} ({x["percent"]:.2f}%)' for x in balance],padding=4,fontsize=9)
        ax.set_xlim(0,max(x["count"] for x in balance)*1.35);ax.invert_yaxis();ax.set_xlabel("Training records")
        ax.set_title(f'{title} | class support, n={r["records"]:,}')
        save(fig,"10_"+slug+"_classes",task+" class support",
             "Class support is reported per task; India-Nepal and CrisisMMD taxonomies remain separate.",
             "Retain rare labels, use macro/per-class metrics, and document support limitations instead of dropping difficult categories.")
        fig,ax=plt.subplots(figsize=(10,4))
        for representation,color in [("whitespace_words","#2b8cbe"),("distilbert_tokens_including_special","#e58b45")]:
            values=r.get("length_histograms",{}).get(representation)
            if not values:raise ValueError("Rerun EDA with length-frequency diagnostics before rendering")
            if values:
                ax.step([x["value"] for x in values],[x["count"] for x in values],where="mid",label=representation.replace("_"," "),color=color)
        ax.axvline(128,color="#a50f15",linestyle="--",label="Baseline limit 128")
        ax.set_xlabel("Words or tokenizer tokens per training record");ax.set_ylabel("Records")
        ax.set_title(f'{title} | actual length frequencies, n={r["records"]:,}');ax.legend()
        coverage=next(x for x in r["distilbert_coverage"] if x["limit"]==128)
        save(fig,"11_"+slug+"_lengths",task+" representation lengths",
             f'{coverage["above_limit"]:,}/{r["records"]:,} training records exceed 128 DistilBERT tokens.',
             "Keep 128 as the baseline when it covers the measured cohort. A longer context is not justified by these training lengths alone.")
        words=r["top_words_display_filtered"][:15];fig,ax=plt.subplots(figsize=(10,6))
        ax.barh([w for w,c in words],[c for w,c in words],color="#2b8cbe");ax.invert_yaxis();ax.set_xlabel("Training occurrences")
        ax.set_title(title+" | frequent terms; display-only stopword filter")
        save(fig,"12_"+slug+"_terms",task+" vocabulary inspection",
             "Frequent terms can reflect event names, URL fragments or source-specific wording.",
             "Inspect artifact sensitivity and compare conservative normalization. Display filtering is not the model preprocessing policy.")
        sources=r["source_or_event_counts"];fig,ax=plt.subplots(figsize=(11,4))
        bars=ax.barh([x["source"].replace("_"," ") for x in sources],[x["count"] for x in sources],color="#4878a8")
        ax.bar_label(bars,padding=3);ax.set_xlim(0,max(x["count"] for x in sources)*1.2);ax.invert_yaxis()
        ax.set_xlabel("Training records");ax.set_title(title+" | source/event composition")
        save(fig,"13_"+slug+"_sources",task+" source composition",
             "Source/event proportions are uneven; a mixed-source score can conceal transfer failures.",
             "Keep the source/event-held-out experiments and show class support alongside their scores.")
    cards=[]
    for panel in panels:
        cards.append("<section><h2>"+html.escape(panel["title"])+"</h2><img loading='lazy' src='figures_v2/"+panel["name"]+".png'>"
            +"<p><b>Observation:</b> "+html.escape(panel["observation"])+"</p><p><b>Decision:</b> "+html.escape(panel["decision"])+"</p></section>")
    content="<!doctype html><meta charset='utf-8'><title>ChainShield integrated data preparation review</title><style>body{font:16px/1.6 system-ui;color:#18354d;background:#edf3f8;margin:0}main{max-width:1150px;margin:30px auto;padding:20px}section{background:white;padding:25px;margin:25px 0;border-radius:12px}img{max-width:100%;height:auto}h1,h2{line-height:1.2}</style><main><h1>Data understanding | preparation decisions</h1><p>"+html.escape(data["analysis_kind"])+". Prepared input: "+html.escape(data.get("prepared_root","data/processed"))+". Training-only evidence; no final-test scoring or model fitting.</p>"+"".join(cards)+"</main>"
    (run/"Integrated_Data_Preparation_Review_v2.html").write_text(content,encoding="utf-8")
    record={"kind":"eda_visualizations","model_training":False,"test_scoring":False,"panels":panels,
            "source_profile_sha256":digest(run/"dataset-profiles.json"),
            "render_code_sha256":digest(root/"src/chainshield/research/plots.py"),
            "file_sha256":{p.relative_to(run).as_posix():digest(p) for p in figures.iterdir()}}
    record["file_sha256"]["Integrated_Data_Preparation_Review_v2.html"]=digest(run/"Integrated_Data_Preparation_Review_v2.html")
    (run/"visualization-completion-v2.json").write_text(json.dumps(record,indent=2)+"\n",encoding="utf-8")
    return len(panels)
