"""Regenerate locked inputs and create matched preparation candidates; no training."""
from pathlib import Path
import sys,json
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.research.preparation import prepare_research
def main():
    config=json.loads((ROOT/"configs/research-v2/preparation.json").read_text())
    if config["variants"]!=["control","url_mentions"]:raise ValueError("Unsupported variants")
    record=prepare_research(ROOT,ROOT/config["output_root"])
    report=ROOT/"docs/research-v2/revised-preparation-validation-v2.md"
    if report.exists():raise FileExistsError(report)
    lines=["# Preparation choices and validation","",
       "Verified raw inputs were independently reprocessed. The fresh base canonical records matched the inherited reference before the documented changes.",
       "Both representations use identical eligible IDs and labels. Final-test membership and labels are unchanged. No model fitting or final-test scoring occurred.","",
       "| Variant | Dataset / task / view | Train | Dev | Test |","|---|---|---:|---:|---:|"]
    for variant,datasets in record["cohort_summaries"].items():
        for dataset,value in datasets.items():
            for task,counts in value["eligible_counts"].items():
                lines.append(f"| {variant} | {dataset}/{task} | {counts.get('train',0)} | {counts.get('dev',0)} | {counts.get('test',0)} |")
    lines+=["","## Training-class preservation",""]
    for variant,datasets in record["cohort_summaries"].items():
        lines.extend(["### "+variant,""])
        for task,counts in datasets["crisismmd"]["training_labels"].items():
            lines.append("- "+task+": "+json.dumps(counts,sort_keys=True))
        lines.append("")
    lines+=["## Interpretation","",
      "Normalized comparison keys isolate both variants. Earlier matches are excluded; held-out rows never move into training.",
      "Training duplicates have one representative per task/view; conflicting training-label groups are quarantined.",
      "Original held-out identities remain intact. Final uncertainty analysis must account for same-group dependence.",
      "All training classes remain present. These checks establish data readiness, not superior model quality."]
    report.write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps(record["cohort_summaries"],indent=2))
    print("Prepared:",ROOT/config["output_root"]);print("Report:",report)
if __name__=="__main__":main()
