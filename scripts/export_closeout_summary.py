"""Export current committed closeout evidence as Word and PDF, without extra packages."""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from xml.etree.ElementTree import Element,SubElement,tostring,fromstring
import json,textwrap,os
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/"artifacts/research-v2/closeout";DOCS=ROOT/"docs/research-v2"
summary=json.loads((OUT/"final-test-summary.json").read_text());protocol=json.loads((OUT/"protocol.json").read_text());audit=json.loads((OUT/"audit.json").read_text())
text=(OUT/"Closeout_Report.md").read_text(encoding="utf-8")
text+="\n## Closeout execution and acceptance\n\n54 original saved models and 363 artifact files verified; 86,595 source/prepared training-development label/text comparisons matched. Calibration used 18 training-side base-model fold fits, with seven additional fixed humanitarian event fits (25 additional base-model fits), plus small sigmoid-map fits. No neural model was retrained.\n\nEight new local regression tests passed. The independent Colab package has 18 safe-default notebook checks, preserved registered sources and 112 passing fixture tests, including nine portable closeout checks. Hosted Colab/Drive execution is still awaiting user confirmation.\n\n## Frozen selections and rationale\n\n"
for note in protocol["selection_notes"]:text+="- "+note+"\n"
text+="\n## Probability and decision policy\n\n"+protocol["review_policy"]["decision_policy"]+" A confidence threshold of 0.8 is a conservative demonstration rule, not a validated operational cost optimum. There is no hard screening discard. Food/medicine, missing/found people and vehicle-damage outputs have task-specific mandatory review. Continuous DataCo risk remains inspectable; these review rules govern automated decisions.\n"
text+="\n## Final class-specific limitations\n\n"
human=next(r for r in summary["results"] if r["model_id"]=="crisismmd_humanitarian")
for label in ("missing_or_found_people","vehicle_damage"):
 m=human["classification_report"][label];text+=f'- {label}: final-test support {int(m["support"])}, F1 {m["f1-score"]:.4f}, recall {m["recall"]:.4f}.\n'
text+="\nCrisisMMD humanitarian final macro-F1 is 0.4722. Under the conservative benchmark-domain policy, about 84% of its predictions require review. This supports an assisted workflow, not unattended operational classification. Unknown real-world domain eligibility always triggers review regardless of benchmark coverage.\n"
text+="\n## Audit conclusion\n\n"+audit["label_audit"]["conclusion"]+"\n\n## Application implementation handoff\n\nUse artifacts/research-v2/closeout/freeze.json as the six-model registry. Load each saved model only after hash verification; use its calibration map for confidence, retain raw class decisions, and enforce review rules. Reuse one service layer for dashboard controls and agent tools. Keep incident truth, shipment exposure and scenario assumptions separate.\n\nImplement inference services, evaluated knowledge retrieval/RAG, deterministic scenario constraints, LangGraph orchestration, Streamlit and end-to-end/failure-case tests. No external LLM, embedding download, package installation or network access occurred in this closeout.\n"
(DOCS/"Research_Closeout_and_Application_Handoff.md").write_text(text,encoding="utf-8")
w="http://schemas.openxmlformats.org/wordprocessingml/2006/main";tag=lambda s:"{"+w+"}"+s
doc=Element(tag("document"));body=SubElement(doc,tag("body"))
def para(value,style=None):
 p=SubElement(body,tag("p"))
 if style:
  pr=SubElement(p,tag("pPr"));SubElement(pr,tag("pStyle"),{tag("val"):style})
 SubElement(SubElement(p,tag("r")),tag("t")).text=value
lines=text.splitlines();i=0
while i<len(lines):
 line=lines[i]
 if line.startswith("|") and i+1<len(lines) and lines[i+1].startswith("|---"):
  table=SubElement(body,tag("tbl"));pr=SubElement(table,tag("tblPr"));SubElement(pr,tag("tblStyle"),{tag("val"):"TableGrid"})
  first=True
  while i<len(lines) and lines[i].startswith("|"):
   if "---" not in lines[i]:
    tr=SubElement(table,tag("tr"))
    for value in lines[i].strip("|").split("|"):
     tc=SubElement(tr,tag("tc"));p=SubElement(tc,tag("p"));r=SubElement(p,tag("r"))
     if first:SubElement(SubElement(r,tag("rPr")),tag("b"))
     SubElement(r,tag("t")).text=value.strip()
    first=False
   i+=1
  continue
 if line.startswith("#"):para(line.lstrip("# "), "Title" if line.startswith("# ") else "Heading1")
 elif line:para(line)
 i+=1
styles=Element(tag("styles"))
for name,size in (("Normal",21),("Title",34),("Heading1",26)):
 st=SubElement(styles,tag("style"),{tag("type"):"paragraph",tag("styleId"):name});SubElement(st,tag("name"),{tag("val"):name});r=SubElement(st,tag("rPr"));SubElement(r,tag("rFonts"),{tag("ascii"):"Calibri",tag("hAnsi"):"Calibri"});SubElement(r,tag("sz"),{tag("val"):str(size)})
 if name!="Normal":
  SubElement(r,tag("b"));SubElement(r,tag("color"),{tag("val"):"163D60"});SubElement(SubElement(st,tag("pPr")),tag("keepNext"))
st=SubElement(styles,tag("style"),{tag("type"):"table",tag("styleId"):"TableGrid"});SubElement(st,tag("name"),{tag("val"):"Table Grid"});b=SubElement(SubElement(st,tag("tblPr")),tag("tblBorders"))
for edge in ("top","left","bottom","right","insideH","insideV"):SubElement(b,tag(edge),{tag("val"):"single",tag("sz"):"4",tag("color"):"CED8E3"})
sect=SubElement(body,tag("sectPr"));SubElement(sect,tag("pgSz"),{tag("w"):"11906",tag("h"):"16838"});SubElement(sect,tag("pgMar"),{tag("top"):"1000",tag("bottom"):"1000",tag("left"):"1000",tag("right"):"1000"})
ct='<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>'
rel='<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
dr='<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>'
path=DOCS/"ChainShield_Research_Closeout_and_Application_Handoff.docx"
with ZipFile(path,"w",ZIP_DEFLATED) as z:
 for name,value in (("[Content_Types].xml",ct),("_rels/.rels",rel),("word/document.xml",tostring(doc,encoding="utf-8",xml_declaration=True)),("word/styles.xml",tostring(styles,encoding="utf-8",xml_declaration=True)),("word/_rels/document.xml.rels",dr)):z.writestr(name,value)
with ZipFile(path) as z:
 assert z.testzip() is None
 for name in z.namelist():fromstring(z.read(name))
os.environ["MPLBACKEND"]="Agg"
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
wrapped=[]
for line in text.splitlines():wrapped.extend(textwrap.wrap(line,width=98) or [""])
with PdfPages(DOCS/"ChainShield_Research_Closeout_and_Application_Handoff.pdf") as pdf:
 for start in range(0,len(wrapped),56):
  fig=plt.figure(figsize=(8.27,11.69));fig.text(.06,.96,"\n".join(wrapped[start:start+56]),va="top",fontsize=8,family="monospace");pdf.savefig(fig);plt.close(fig)
 for result in summary["results"]:
  fig,ax=plt.subplots(figsize=(10,7));im=ax.imshow(result["confusion_matrix"],cmap="Blues")
  labels=[str(v) for v in result["classes"]];ax.set_xticks(range(len(labels)),labels,rotation=55,ha="right");ax.set_yticks(range(len(labels)),labels);ax.set_xlabel("Predicted");ax.set_ylabel("Actual");ax.set_title(result["model_id"]+" | sealed final test")
  for i,row in enumerate(result["confusion_matrix"]):
   for j,value in enumerate(row):ax.text(j,i,str(value),ha="center",va="center",fontsize=8)
  fig.colorbar(im,ax=ax);fig.tight_layout();pdf.savefig(fig);plt.close(fig)
print("Exported Word, PDF and Markdown application handoff")
