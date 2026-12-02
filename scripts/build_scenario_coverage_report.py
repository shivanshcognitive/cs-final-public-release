"""Generate proposal traceability and scenario-coverage reports without inference or scoring."""
from __future__ import annotations
import csv,hashlib,html,json,os,re,sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
CONFIG=ROOT/"configs/knowledge/scenario-coverage.v1.json"
def read(path):return json.loads(path.read_text(encoding="utf-8-sig"))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def relative(path,folder):return os.path.relpath(path,folder).replace("\\","/")
def link(path,folder,label=None):
    target=ROOT/path
    return '<a href="'+html.escape(relative(target,folder),quote=True)+'">'+html.escape(label or path)+'</a>'
def validate(data):
    if len(data["objectives"])!=8 or len(data["workstreams"])!=5 or len(data["scenarios"])!=22:raise ValueError("Coverage inventory mismatch")
    obj={x["id"] for x in data["objectives"]};ev=set(data["evidence"]);case_ids={x["id"] for x in data["scenarios"]};gap_ids={x["id"] for x in data["gaps"]}
    if len(case_ids)!=22 or len(gap_ids)!=len(data["gaps"]):raise ValueError("Duplicate identity")
    if any(sha(ROOT/s["path"])!=s["sha256"] for s in data["sources"]):raise ValueError("Proposal changed")
    if any(sha(ROOT/v["path"])!=v["sha256"] for v in data["evidence"].values()):raise ValueError("Evidence snapshot changed")
    for p,h in data["protected_sha256"].items():
        if sha(ROOT/p)!=h:raise ValueError("Protected research/index/evaluation changed")
    for case in data["scenarios"]:
        if set(case["objective_ids"])-obj or set(case["evidence_ids"])-ev:raise ValueError("Unresolved coverage reference")
        if case["executed_as_end_to_end_case"] is not False:raise ValueError("Matrix is not execution evidence")
        if not case["exposure_rule"] or not case["acceptance_criteria"]:raise ValueError("Missing validity/acceptance boundary")
    for gap in data["gaps"]:
        if set(gap["scenario_ids"])-case_ids or set(gap["depends_on"])-gap_ids:raise ValueError("Unresolved gap dependency")
    if any(x["end_to_end_complete"] for x in data["objectives"]):raise ValueError("No integrated completion claim authorized")
    return {"proposal_hashes":True,"evidence_hashes":True,"protected_files":True,"identities_and_references":True,
            "all_scenarios_have_acceptance_and_exposure":True,"no_unexecuted_case_claimed_passed":True}
def markdown(data):
    lines=["# ChainShield proposal and scenario coverage","", "This is an inspection snapshot. Component verification is separate from complete application acceptance; no new inference, retrieval benchmark or operational case was executed.","","## Assessment",""]
    lines += ["- "+x for x in data["interpretation"]]
    lines += ["","## Eight submitted capabilities","", "| ID | Capability | Workstreams | Component status | Existing evidence | Remaining work |","|---|---|---|---|---|---|"]
    for x in data["objectives"]:lines.append("| "+" | ".join([x["id"],x["title"],", ".join(x["workstreams"]),x["component_status"],x["existing"],x["remaining"]])+" |")
    lines+=["","## Five workstreams","","| ID | Workstream | Status | Remaining |","|---|---|---|---|"]
    for x in data["workstreams"]:lines.append("| "+" | ".join([x["id"],x["title"],x["status"],x["remaining"]])+" |")
    lines+=["","## Scenario acceptance matrix","","The first five entries are the submitted business use cases. The remaining seventeen are proposed acceptance variants. None is labelled a completed integrated test.",""]
    for c in data["scenarios"]:
        lines += ["### "+c["id"]+" - "+c["title"],"",
          "**Datasets:** "+", ".join(c["datasets"])+". **Coverage:** "+c["current_coverage"]+".",
          "**Models:** "+(", ".join(c["model_ids"]) or "No classifier required for this boundary case")+".",
          "**Services:** "+", ".join(c["services"])+".",
          "**Knowledge:** "+c["required_knowledge"],
          "**Exposure/assumptions:** "+c["exposure_rule"],
          "**Missing:** "+c["missing_work"],
          "**Acceptance:** "+c["acceptance_criteria"],
          "**Traceability:** "+", ".join(c["objective_ids"])+"; submitted PDF pages "+str(c["submitted_pages"])+"; illustrated PDF pages "+str(c["illustrated_pages"])+"; evidence "+", ".join(c["evidence_ids"])+".",""]
    lines+=["## Evidence register",""]
    for key,e in data["evidence"].items():lines+=["- "+key+": "+e["meaning"]+" - "+e["path"]]
    lines+=["","## Source review",""]
    for s in data["sources"]:lines+=["- "+s["path"]+": "+s["review"]]
    return "\n".join(lines)+"\n"
def gap_markdown(data):
    lines=["# Gap-resolution and implementation sequence","",
      "This plan does not modify submitted scope, replace datasets or authorize downloads/provider calls. F6/F7 remain requested work despite their extension designation in the proposal.","",
      "## Recommended sequence",""]
    for s in data["implementation_sequence"]:
        lines += [str(s["stage"])+". "+s["title"]+" ("+", ".join(s["gap_ids"])+"). "+s["parallel_independent_work"]]
    lines+=["","## Prioritized gaps",""]
    for g in data["gaps"]:
        lines += ["### "+g["id"]+" - "+g["title"],"",
          "**Priority/category:** "+g["priority"]+" / "+g["category"]+".",
          "**Action:** "+g["action"],
          "**Closure evidence:** "+g["acceptance"],
          "**Dependencies:** "+(", ".join(g["depends_on"]) or "No hard prerequisite for beginning this work")+".",
          "**Cases:** "+", ".join(g["scenario_ids"])+".",""]
    lines += ["## Scope and claim controls","",
      "- Preserve raw dates, labels, frozen classifiers and final-test results.",
      "- Keep dataset label systems separate; do not use CrisisMMD event names as support for an India-Nepal type prediction.",
      "- Distinguish research model families from deployed candidates and prediction confidence from verified truth.",
      "- Do not translate generic preparedness text into verified bridge condition, shipment exposure, company policy or mitigation effectiveness.",
      "- Original root-level requirements/progress documents include stale historical status. This dated matrix and current work register provide the present snapshot; publication cleanup is tracked separately.",
      "- This report is not a final deployment go/no-go decision and does not establish causal disaster impact or real-world optimization.",""]
    return "\n".join(lines)
def make_html(data,folder):
    e=lambda x:html.escape(str(x))
    parts=['<!doctype html><html><head><meta charset="utf-8"><title>ChainShield scenario coverage</title><style>body{font:16px system-ui;color:#1c2e40;background:#f5f8fc;margin:0}main{max-width:1450px;margin:auto;padding:30px}h1,h2{color:#163c65}.notice{background:#fff1d0;border-left:5px solid #bb7a00;padding:20px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px}.card,article,details{background:white;padding:18px;border:1px solid #d7e0ea;border-radius:8px;margin:12px 0}table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid #d3dce6;padding:10px;vertical-align:top;text-align:left}th{background:#e3edf7}.scroll{overflow:auto}input,select{font:inherit;padding:10px;margin:5px;max-width:90%}pre{white-space:pre-wrap;font-size:13px}img{max-width:100%}summary{cursor:pointer;font-weight:600}.muted{color:#526375}@media print{input,select{display:none}details{break-inside:avoid}body{background:white}}</style></head><body><main><h1>ChainShield: proposal-to-scenario coverage</h1><p class="notice">Inspection snapshot, not an executed acceptance suite. Underlying services and research are verified to their recorded scope; complete UI/agent journeys remain open. No completion percentage is inferred from overlapping cases.</p><div class="cards"><div class="card"><b>3 datasets</b><br>Separate models and taxonomies</div><div class="card"><b>8 capabilities / 5 workstreams</b><br>Submitted scope mapped</div><div class="card"><b>22 proposed cases</b><br>5 business use cases +17 variants</div><div class="card"><b>12 tracked gaps</b><br>Integration, evidence and validation</div></div>']
    parts.append('<p><a href="scenario-coverage.md">Detailed Markdown</a> | <a href="scenario-coverage.csv">CSV matrix</a> | <a href="gap-resolution-plan.md">Gap-resolution plan</a> | '+link("configs/knowledge/scenario-coverage.v1.json",folder,"Structured coverage JSON")+' | '+link("artifacts/knowledge/scenario-coverage-v1/verification.json",folder,"Verification")+'</p><h2>Overall assessment</h2><ul>')
    parts.extend('<li>'+e(x)+'</li>' for x in data["interpretation"]);parts.append('</ul><h2>Submitted capabilities</h2><div class="scroll"><table><tr><th>ID</th><th>Capability / stream</th><th>Existing</th><th>Remaining</th></tr>')
    for x in data["objectives"]:
        parts.append('<tr><td>'+e(x["id"]+" / "+x["feature_id"])+'</td><td>'+e(x["title"])+'<br><b>'+e(x["component_status"])+'</b><br>'+e(", ".join(x["workstreams"]))+('<br>Proposal extension; user-requested scope' if x["proposal_extension"] else '')+'</td><td>'+e(x["existing"])+'</td><td>'+e(x["remaining"])+'</td></tr>')
    parts.append('</table></div><h2>Workstreams</h2>')
    for x in data["workstreams"]:parts.append('<article><b>'+e(x["id"]+" - "+x["title"])+'</b><p>'+e(x["status"])+'</p><p>'+e(x["remaining"])+'</p></article>')
    parts.append('<h2>Scenario coverage</h2><p>Search by dataset, service, objective or scenario. Partial means components exist but the full user journey is unverified. Missing means the required scenario behavior is not implemented, even if boundary notes exist.</p><input id="search" placeholder="Search scenarios" aria-label="Search scenarios"><select id="dataset" aria-label="Dataset"><option value="">All datasets</option value="dataco">DataCo</option value="india_nepal">India-Nepal</option value="crisismmd">CrisisMMD</option></select><select id="status" aria-label="Coverage"><option value="">All coverage states</option><option value="partial">Partial</option><option value="missing">Missing</option></select><p id="count"></p><div id="cases">')
    for c in data["scenarios"]:
        searchable=" ".join(str(v) for v in c.values()).lower()
        parts.append('<details class="scenario" data-search="'+e(searchable)+'" data-datasets="'+e(" ".join(c["datasets"]))+'" data-status="'+e(c["current_coverage"])+'"><summary>'+e(c["id"]+" - "+c["title"]+" | "+c["current_coverage"])+'</summary>')
        values=[("Origin",c["case_type"]),("Datasets",", ".join(c["datasets"])),("Models",", ".join(c["model_ids"]) or "No classifier required for this case"),("Services",", ".join(c["services"])),("Required knowledge",c["required_knowledge"]),("Exposure and assumptions",c["exposure_rule"]),("Missing work",c["missing_work"]),("Acceptance evidence",c["acceptance_criteria"]),("Objective mapping",", ".join(c["objective_ids"])),("Proposal pages","Submitted "+str(c["submitted_pages"])+"; illustrated "+str(c["illustrated_pages"]))]
        for k,v in values:parts.append('<p><b>'+e(k)+':</b> '+e(v)+'</p>')
        parts.append('<p><b>Recorded evidence:</b> '+" | ".join(link(data["evidence"][key]["path"],folder,key) for key in c["evidence_ids"])+'</p><p class="muted">Not executed as a complete end-to-end acceptance case.</p></details>')
    parts.append('</div><h2>Implementation sequence</h2><ol>')
    for s in data["implementation_sequence"]:parts.append('<li><b>'+e(s["title"])+'</b> ('+e(", ".join(s["gap_ids"]))+'). '+e(s["parallel_independent_work"])+'</li>')
    parts.append('</ol><h2>Gap-resolution plan</h2>')
    for g in data["gaps"]:
        parts.append('<details><summary>'+e(g["id"]+" - "+g["title"]+" | "+g["priority"])+'</summary><p>'+e(g["action"])+'</p><p><b>Closure:</b> '+e(g["acceptance"])+'</p><p><b>Dependencies:</b> '+e(", ".join(g["depends_on"]) or "Can begin independently")+'</p><p><b>Cases:</b> '+e(", ".join(g["scenario_ids"]))+'</p></details>')
    parts.append('<h2>Evidence register</h2><ul>')
    for key,v in data["evidence"].items():parts.append('<li>'+link(v["path"],folder,key+" - "+v["meaning"])+'</li>')
    parts.append('</ul><h2>Proposal architecture and scope</h2><p>The images below are proposal designs and illustrative values, not completed implementation evidence.</p>')
    for n,label in [(16,"Section8.1: target architecture"),(35,"Validation requirements and proposed evaluation cases"),(39,"Synthetic action costs and scenario workflow")]:
        path=f"artifacts/knowledge/scenario-coverage-v1/previews/ILLUSTRATED-page-{n}.png"
        url=relative(ROOT/path,folder)
        parts.append('<details><summary>'+e(label)+f' (PDF page{n})</summary><a href="'+e(url)+'"><img loading="lazy" src="'+e(url)+'"></a></details>')
    parts.append('<h2>Source review limits</h2>')
    for source in data["sources"]:parts.append('<p>'+link(source["path"],folder,source["id"])+' - '+e(source["review"])+'</p>')
    parts.append('<p>'+link("artifacts/knowledge/scenario-coverage-v1/source-review.json",folder,"Source-review record")+'</p><p class="muted">Research metrics describe historical task performance. They do not establish incident truth, shipment exposure, successful application completion or effective mitigation. Root-level historical status documents may be stale; see this dated snapshot and the current work register.</p></main><script>const cases=[...document.querySelectorAll(".scenario")];function filter(){const q=document.getElementById("search").value.toLowerCase();const d=document.getElementById("dataset").value;const s=document.getElementById("status").value;let n=0;for(const c of cases){const show=c.dataset.search.includes(q)&&(!d||c.dataset.datasets.split(" ").includes(d))&&(!s||c.dataset.status===s);c.hidden=!show;if(show)n++;}document.getElementById("count").textContent=n+" of "+cases.length+" proposed cases shown";}for(const id of ["search","dataset","status"])document.getElementById(id).addEventListener("input",filter);filter();</script></body></html>')
    return "".join(parts)
def main():
    data=read(CONFIG);checks=validate(data)
    docs=ROOT/"docs/knowledge/scenario-coverage-v1";artifacts=ROOT/"artifacts/knowledge/scenario-coverage-v1"
    if docs.exists():raise FileExistsError("Preserve existing coverage report; new revision required")
    manifest=read(artifacts/"preview-manifest.json")
    if len(manifest)!=52 or {p["pdf_page"] for p in manifest}!=set(range(1,53)):raise ValueError("Illustrated preview set incomplete")
    for p in manifest:
        if sha(artifacts/p["preview_path"])!=p["preview_sha256"] or p["source_sha256"]!=data["sources"][1]["sha256"]:raise ValueError("Preview provenance mismatch")
    checks["52_preview_hashes"]=True
    from pypdf import PdfReader
    reader=PdfReader(ROOT/data["sources"][0]["path"])
    submitted=[{"pdf_page":i+1,"normalized_text":" ".join((page.extract_text() or "").split())} for i,page in enumerate(reader.pages)]
    source_review={"sources":data["sources"],"submitted_page_text":submitted,
                   "illustrated_full_resolution_pages":[15,16,31,35,38,39,49],
                   "illustrated_overview_pages":list(range(1,53)),"ocr_performed":False,
                   "interpretation":"Submitted five-page proposal is primary scope; illustrated design supplies detail and illustrative assumptions. Scope changes require explicit review; none made here."}
    (artifacts/"source-review.json").write_text(json.dumps(source_review,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    docs.mkdir(parents=True)
    (docs/"scenario-coverage.md").write_text(markdown(data),encoding="utf-8")
    (docs/"gap-resolution-plan.md").write_text(gap_markdown(data),encoding="utf-8")
    (docs/"index.html").write_text(make_html(data,docs),encoding="utf-8")
    fields=list(data["scenarios"][0])
    with (docs/"scenario-coverage.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for case in data["scenarios"]:writer.writerow({k:"; ".join(str(x) for x in v) if isinstance(v,list) else v for k,v in case.items()})
    # Validate local report links after all report files exist. verification.json is written below.
    links=re.findall(r'(?:href|src)="([^"]+)"',(docs/"index.html").read_text(encoding="utf-8"))
    missing=[target for target in links if not target.startswith(("http:","https:","#")) and not (docs/target).exists() and not target.endswith("verification.json")]
    if missing:raise ValueError("Broken report links: "+repr(missing))
    checks["report_links_except_pending_verification"]=True
    verification={"schema_version":1,"created_at_utc":datetime.now(timezone.utc).isoformat(),"checks":checks,"all_checks_passed":all(checks.values()),
                  "counts":{"objectives":8,"workstreams":5,"submitted_use_cases":5,"proposed_acceptance_cases":22,"gaps":12,"illustrated_previews":52},
                  "scenario_coverage_states":dict(Counter(c["current_coverage"] for c in data["scenarios"])),
                  "executed_end_to_end_cases_in_this_batch":0,"inference_or_scoring_runs":0,"network_requests":0,
                  "config_sha256":sha(CONFIG),"runner_sha256":sha(Path(__file__)),
                  "report_sha256":{p.name:sha(p) for p in docs.iterdir() if p.is_file()},
                  "source_review_sha256":sha(artifacts/"source-review.json"),
                  "protected_files_unchanged":{p:sha(ROOT/p)==h for p,h in data["protected_sha256"].items()}}
    (artifacts/"verification.json").write_text(json.dumps(verification,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"all_checks_passed":verification["all_checks_passed"],"counts":verification["counts"],"coverage":verification["scenario_coverage_states"]},indent=2))
if __name__=="__main__":main()
