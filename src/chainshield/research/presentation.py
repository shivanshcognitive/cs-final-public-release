"""Illustrated exports using evidence created by the current experiment only."""
from pathlib import Path
import textwrap,html,base64,io
def illustrated_exports(root,markdown):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from docx import Document
    from docx.shared import Inches
    root=Path(root);out=root/".replication/reports"
    figures=sorted((root/"artifacts/research-v2/eda").glob("*/figures_v2/*.png"))+sorted((root/"artifacts/research-v2/evaluation").glob("*.png"))
    sections=[markdown,"## Integrated preparation research"]
    for review in sorted((root/"artifacts/research-v2/eda").glob("*/EDA_Review.md")):
        sections.extend(["### "+review.parent.name,review.read_text(encoding="utf-8")])
    sections.append("## Training-side model selection")
    import json
    for selection in sorted((root/"artifacts/research-v2/search").glob("*/*/selection.json")):
        d=json.loads(selection.read_text());sections.append(d["dataset"]+" / "+d["task"]+": inner macro-F1 "+str(d["inner_macro_f1"])+"; selected "+json.dumps(d["candidate"]))
    evaluation=root/"artifacts/research-v2/evaluation/uncertainty-and-explanations.json"
    if evaluation.exists():
        sections.extend(["## Paired uncertainty and fixed-model explanations",evaluation.read_text(encoding="utf-8")])
    sections.extend(["## Research boundaries","Development data supported selection and research diagnostics. Final-test evaluation, probability calibration, factual verification and operational shipment linkage are not established by these results."])
    markdown="\n\n".join(sections)
    (out/"research-report.md").write_text(markdown,encoding="utf-8")
    document=Document();document.add_heading("ChainShield research evidence",0)
    for line in markdown.splitlines():
        if line.startswith("#"):document.add_heading(line.lstrip("# "),min(3,len(line)-len(line.lstrip("#"))))
        elif line:document.add_paragraph(line)
    cards=[]
    with PdfPages(out/"research-report.pdf") as pdf:
        lines=[]
        for line in markdown.splitlines():lines.extend(textwrap.wrap(line,width=100) or [""])
        for start in range(0,len(lines),52):
            fig=plt.figure(figsize=(8.27,11.69));fig.text(.06,.96,"\n".join(lines[start:start+52]),va="top",fontsize=8,family="monospace");pdf.savefig(fig);plt.close(fig)
        for path in figures:
            relative=path.relative_to(root).as_posix()
            image=plt.imread(path)
            fig,ax=plt.subplots(figsize=(11.69,8.27));ax.imshow(image);ax.axis("off");fig.suptitle(relative,fontsize=8);fig.tight_layout();pdf.savefig(fig);plt.close(fig)
            document.add_heading(relative,2);document.add_picture(str(path),width=Inches(6.3))
            encoded=base64.b64encode(path.read_bytes()).decode()
            cards.append("<section><h2>"+html.escape(relative)+"</h2><img style='width:100%' src='data:image/png;base64,"+encoded+"'></section>")
    document.save(out/"research-report.docx")
    (out/"research-report.html").write_text("<!doctype html><meta charset='utf-8'><title>ChainShield illustrated research</title><main style='max-width:1100px;margin:auto;font:16px/1.6 sans-serif'><pre style='white-space:pre-wrap'>"+html.escape(markdown)+"</pre>"+"".join(cards)+"</main>",encoding="utf-8")
