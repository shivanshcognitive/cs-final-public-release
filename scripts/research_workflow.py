"""Colab/local research actions. No Windows paths or local-project imports."""
from pathlib import Path
import argparse,json,sys,hashlib
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("x",encoding="utf-8") as f:json.dump(data,f,indent=2);f.write("\n")
def commit(folder):
    save(folder/"completion.json",{"file_sha256":{p.relative_to(folder).as_posix():sha(p) for p in folder.rglob("*") if p.is_file() and p.name!="completion.json"}})
def main():
    p=argparse.ArgumentParser();p.add_argument("action",choices=["tokenizer","prepare","eda","search-shipment","search-text","evaluation"])
    args=p.parse_args()
    if args.action=="tokenizer":
        from chainshield.nlp import transformer
        transformer.FILES={k:v for k,v in transformer.FILES.items() if k!="model.safetensors"}
        transformer.ensure_pretrained(ROOT/"artifacts/research-v2/tokenizer/distilbert")
        return
    if args.action=="prepare":
        from chainshield.research.preparation import prepare_research
        path=ROOT/"data/processed/research-v2/paired_v2"
        if (path/"completion.json").exists():
            m=json.loads((path/"preparation-manifest.json").read_text())
            for name,digest in m["file_sha256"].items():
                if sha(path/name)!=digest:raise ValueError("Prepared evidence changed")
            print("Reused verified matched preparation");return
        contract=json.loads((ROOT/"configs/research-v2/reproduction-contract.json").read_text())["reference"]
        prepare_research(ROOT,path,expected_reference=contract);return
    if args.action=="eda":
        from chainshield.research.eda import build_profiles,export_profiles
        from chainshield.research.plots import render
        for variant in ("control","url_mentions"):
            path=ROOT/"artifacts/research-v2/eda"/("paired_v2_"+variant)
            if not (path/"completion.json").exists():
                profile=build_profiles(ROOT,ROOT/"artifacts/research-v2/tokenizer/distilbert",False,ROOT/"data/processed/research-v2/paired_v2"/variant)
                export_profiles(profile,path)
            if not (path/"visualization-completion-v2.json").exists():render(ROOT,path)
            print("EDA ready:",variant,flush=True)
        return
    if args.action.startswith("search"):
        from chainshield.research.experiments import run_search
        for dataset in (["dataco"] if args.action=="search-shipment" else ["india_nepal","crisismmd"]):run_search(ROOT,dataset)
        return
    if args.action=="evaluation":
        import os
        os.environ["MPLCONFIGDIR"]=str(ROOT/".tmp/matplotlib")
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import numpy as np
        output=ROOT/"artifacts/research-v2/evaluation"
        if (output/"completion.json").exists():print("Evaluation figures already committed");return
        output.mkdir(parents=True,exist_ok=True)
        inventory=[]
        folders=list((ROOT/"artifacts/baselines").glob("*/*/*/metrics.json"))+list((ROOT/"artifacts/research-v2/selected").glob("*/*/metrics.json"))+list((ROOT/"artifacts/neural/main").glob("*/*/metrics.json"))
        for index,path in enumerate(folders):
            marker=path.parent/"completion.json"
            if not marker.exists():raise ValueError("Incomplete model evidence")
            for name,digest in json.loads(marker.read_text())["file_sha256"].items():
                if sha(path.parent/name)!=digest:raise ValueError("Model artifact changed")
            m=json.loads(path.read_text());meta=json.loads((path.parent/"metadata.json").read_text())
            title=path.parent.relative_to(ROOT).as_posix()
            if m.get("test_evaluated"):raise ValueError("Unexpected final-test evidence")
            matrix=m.get("confusion_matrix")
            if matrix is not None:
                fig,ax=plt.subplots(figsize=(10,7));im=ax.imshow(matrix,cmap="Blues")
                labels=m.get("classes",meta["classes"])
                ax.set_xticks(range(len(labels)),labels,rotation=65,ha="right");ax.set_yticks(range(len(labels)),labels)
                ax.set_xlabel("Predicted");ax.set_ylabel("Actual");ax.set_title(title+" | development confusion")
                for i in range(len(labels)):
                    for j in range(len(labels)):ax.text(j,i,str(matrix[i][j]),ha="center",va="center",fontsize=8)
                fig.colorbar(im,ax=ax);fig.tight_layout();fig.savefig(output/f"{index:02d}_confusion.png",dpi=150);plt.close(fig)
            for key,x,y in [("roc_curve","fpr","tpr"),("precision_recall_curve","recall","precision"),("calibration_curve","mean_probability","observed_fraction")]:
                if key in m:
                    fig,ax=plt.subplots();ax.plot(m[key][x],m[key][y],marker="." if key=="calibration_curve" else None)
                    if key!="precision_recall_curve":ax.plot([0,1],[0,1],"--",color="gray")
                    ax.set(xlabel=x,ylabel=y,title=title+" | "+key);fig.tight_layout();fig.savefig(output/f"{index:02d}_{key}.png",dpi=150);plt.close(fig)
            history_path=path.parent/"history.json"
            history=json.loads(history_path.read_text()) if history_path.exists() else m.get("history",m.get("training",{}).get("history",[]))
            if history:
                fig,axes=plt.subplots(1,2,figsize=(11,4))
                axes[0].plot([x["epoch"] for x in history],[x["mean_batch_loss"] for x in history],label="Mean weighted training batch loss")
                if all("development_log_loss" in x for x in history):axes[0].plot([x["epoch"] for x in history],[x["development_log_loss"] for x in history],label="Unweighted dev log loss")
                axes[0].legend()
                if all("development_macro_f1" in x for x in history):axes[1].plot([x["epoch"] for x in history],[x["development_macro_f1"] for x in history])
                axes[1].set_ylabel("Development macro-F1");fig.suptitle(title);fig.tight_layout();fig.savefig(output/f"{index:02d}_history.png",dpi=150);plt.close(fig)
            inventory.append({"artifact":title,"macro_f1":m.get("macro_f1"),"preprocessing":meta.get("preprocessing_variant","control"),"partition":"development"})
        from chainshield.research.evaluation import analyze
        save(output/"uncertainty-and-explanations.json",analyze(ROOT,folders))
        save(output/"inventory.json",{"results":inventory,"interpretation":"Control, selected and neural variants are identified separately; development includes selection and is not final evaluation."})
        commit(output)
if __name__=="__main__":main()
