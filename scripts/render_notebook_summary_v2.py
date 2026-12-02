"""Render the notebook summary as exact-text PNG tables; no model/network calls."""
from pathlib import Path
import json
from PIL import Image,ImageDraw,ImageFont
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"docs/research-v2/notebook-summary-images/dataset-labeled-v2"
OUT.mkdir(parents=True,exist_ok=True)
ROWS=json.loads('[["00 - Environment and persistence", "Establish a reproducible CPU environment with persistent Google Drive storage.", "Install and verify dependencies; record package versions; configure shared helpers, logging and recovery.", "Verified environment; package freeze; shared utilities; Drive folders; completion record."], ["01 - Dataset acquisition", "Obtain and verify all three original datasets.", "Download pinned versions; verify sizes and hashes; record sources and licensing information.", "Raw datasets; three acquisition/provenance manifests."], ["02A - DataCo preparation and EDA", "Prepare and understand shipment data before modeling.", "Aggregate items into orders; inspect missingness, distributions, correlations and shipping-mode associations; validate features and chronological splits.", "Canonical orders; feature/label metadata; splits; readiness report; 5 EDA panels."], ["02B - India-Nepal preparation and EDA", "Prepare and analyze three disaster-text tasks.", "Normalize text; inspect identifiers and related-record groups; analyze class/source balance, frequent terms and tokenizer lengths.", "Task-specific data; label mappings; group splits; readiness report; 12 EDA panels."], ["02C - CrisisMMD preparation and EDA", "Prepare screening and humanitarian classification data.", "Reconcile annotations; quarantine conflicts; inspect event/class support; create matched minimal-cleaning and URL/mention-normalized variants.", "Prepared variants; annotation provenance; task/shared splits; readiness report; 16 EDA panels."], ["02D - Cross-dataset validation and handoff", "Verify the three completed preparations and make them available for modeling.", "Check completion and integrity; validate preparation evidence; assemble verified files in standard folders while preserving separate datasets and labels.", "Validated modeling folders; consolidated preparation manifest; readiness report."], ["03 - DataCo shipment-risk models", "Compare classical approaches for shipment delay risk.", "Fit four controls; run 24 feature/model candidates using inner chronological validation; select/refit one supervised configuration; inspect features.", "Four controls; candidate results; one selected model; development predictions and metrics."], ["04 - India-Nepal + CrisisMMD text classification", "Select representations and preprocessing for five text tasks.", "Fit five controls; compare BoW/TF-IDF, n-grams and normalization through 56 candidates; inspect sparse vectors; refit five selections.", "Five controls; candidate results; five selected models; vocabularies; predictions; metrics."], ["05 - India-Nepal + CrisisMMD text robustness", "Investigate textual artifacts that could inflate performance.", "Audit exact/template similarities; inspect candidate examples; measure sampling coverage and document limitations.", "Five task-level robustness audits; similarity/template evidence; summary reports."], ["06 - India-Nepal + CrisisMMD classical generalization", "Measure transfer across sources and events.", "Train 20 fixed-setting source/event models; check isolation and class support; evaluate held-out domains.", "Fold models; manifests; predictions; per-fold metrics; pooled transfer results."], ["07 - CrisisMMD BiLSTM screening", "Train and investigate neural screening of informative reports.", "Build the training vocabulary; encode text; train BiLSTM; select a development checkpoint; inspect unknown tokens and history.", "Vocabulary; weights; checkpoints; parameter counts; histories; predictions; metrics."], ["08 - India-Nepal + CrisisMMD DistilBERT classification", "Fine-tune disaster-type and humanitarian classifiers.", "Acquire pinned weights; inspect tokens, IDs and masks; fine-tune India-Nepal disaster-type and CrisisMMD humanitarian models.", "Verified pretrained assets; two models; checkpoints; histories; predictions; metrics."], ["09 - India-Nepal + CrisisMMD neural generalization", "Test neural transfer to held-out sources and events.", "Train 16 domain models with fixed settings and epochs; evaluate without using held-out domains for checkpoint selection.", "Domain weights; checkpoints; fold predictions/metrics; combined 19-job neural summary."], ["10 - Results and explanations", "Compare performance and explain model-choice evidence.", "Generate confusion, ROC/PR, reliability and learning curves; calculate paired group-bootstrap intervals; inspect coefficients and tree importance.", "Comparison tables; evaluation figures; uncertainty estimates; explanation records."], ["11 - Saved-model inference", "Demonstrate predictions from verified saved models.", "Reload control, selected and neural models; process examples; demonstrate confidence and domain-review states.", "Structured inference examples; model/version details; review decisions."], ["12 - Error and cascade analysis", "Understand classification failures and screening consequences.", "Examine class mistakes; analyze screening errors; measure humanitarian reports suppressed on shared CrisisMMD records.", "Error examples; class-level findings; screening-suppression reports."], ["13 - Verification and recovery", "Check correctness, resources and persistence.", "Run fixture tests; review CPU/RAM logs; optionally verify the full archive and checkpoint pairs.", "Test results; resource summaries; persistence checks; execution logs."], ["14 - Research report and export", "Assemble research evidence into readable deliverables.", "Compile preparation findings, selections, metrics, explanations, figures and limitations; export and bundle evidence.", "Illustrated HTML/PDF/Word; Markdown; structured inventory; evidence ZIP."]]')
FONT_DIR=ROOT/".venv-analysis/Lib/site-packages/matplotlib/mpl-data/fonts/ttf"
regular=ImageFont.truetype(str(FONT_DIR/"DejaVuSans.ttf"),30)
bold=ImageFont.truetype(str(FONT_DIR/"DejaVuSans-Bold.ttf"),30)
title=ImageFont.truetype(str(FONT_DIR/"DejaVuSans-Bold.ttf"),49)
subtitle=ImageFont.truetype(str(FONT_DIR/"DejaVuSans.ttf"),28)
widths=[410,620,1010,760];W=sum(widths)+100
probe=ImageDraw.Draw(Image.new("RGB",(1,1)))
def wrap(text,font,width):
    lines=[];line=""
    for word in text.split():
        candidate=(line+" "+word).strip()
        if probe.textbbox((0,0),candidate,font=font)[2]>width and line:lines.append(line);line=word
        else:line=candidate
    if line:lines.append(line)
    return lines
def panel(rows,heading,name):
    layout=[];height=250
    for row in rows:
        cells=[wrap(value,bold if i==0 else regular,widths[i]-42) for i,value in enumerate(row)]
        h=max(len(c) for c in cells)*43+48;layout.append((cells,h));height+=h
    height+=125
    im=Image.new("RGB",(W,height),"#f0f4f8");d=ImageDraw.Draw(im)
    d.rectangle((0,0,W,160),fill="#12304a");d.text((50,28),"CHAINSHIELD | DATASET-LABELED NOTEBOOK GUIDE",font=title,fill="white")
    d.text((52,106),heading,font=subtitle,fill="#cbe5f5")
    y=185;x=50
    for text,w in zip(["NOTEBOOK","ONE-LINE PURPOSE","MAIN ACTIVITIES","OUTPUTS"],widths):
        d.rectangle((x,y,x+w,y+65),fill="#146e86");d.text((x+20,y+14),text,font=bold,fill="white");x+=w
    y+=65
    for index,(cells,h) in enumerate(layout):
        x=50;bg="white" if index%2==0 else "#e6eef5"
        for i,(lines,w) in enumerate(zip(cells,widths)):
            d.rectangle((x,y,x+w,y+h),fill=bg,outline="#c9d6e2",width=2)
            for j,line in enumerate(lines):d.text((x+20,y+22+j*43),line,font=bold if i==0 else regular,fill="#17344d")
            x+=w
        y+=h
    foot="Expected outputs after successful execution. Development evaluation; final tests remain sealed."
    d.text((52,y+32),foot,font=subtitle,fill="#425f76")
    path=OUT/name
    if path.exists():raise FileExistsError(path)
    im.save(path);return im
parts=[panel(ROWS[:6],"PART 1 / 3 - ENVIRONMENT, DATA AND PREPARATION","01_preparation.png"),
       panel(ROWS[6:13],"PART 2 / 3 - CLASSICAL AND NEURAL MODELING","02_modeling.png"),
       panel(ROWS[13:],"PART 3 / 3 - EVALUATION, VERIFICATION AND REPORTING","03_evaluation.png")]
canvas=Image.new("RGB",(W,sum(p.height for p in parts)+80),"#f0f4f8");y=0
for im in parts:canvas.paste(im,(0,y));y+=im.height
draw=ImageDraw.Draw(canvas)
draw.text((50,y+12),"Later implementation: calibration/final tests, RAG, LangGraph agents, scenarios and Streamlit.",font=subtitle,fill="#425f76")
target=OUT/"ChainShield_18_Notebooks_Dataset_Labeled_Table.png"
if target.exists():raise FileExistsError(target)
canvas.save(target)
print(target)
print("Size:",canvas.size)
