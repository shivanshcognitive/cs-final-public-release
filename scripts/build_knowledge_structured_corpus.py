"""Build auditable PDF table-row candidates; never admit them to a retrieval index."""
from __future__ import annotations
import argparse,hashlib,html,json,math,shutil,subprocess,sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def contained(root,relative):
    path=(root/relative).resolve()
    if root.resolve() not in path.parents:raise ValueError("Path escapes project root")
    return path
def extract_fragments(page):
    fragments=[]
    def visitor(text,cm,tm,font,size):
        if not text.strip():return
        if not all(math.isfinite(float(v)) for v in list(cm)+list(tm)+[size]):raise ValueError("Nonfinite PDF coordinates")
        fragments.append({"fragment_id":len(fragments),"text":text.strip(),"x":float(tm[4]),"y":float(tm[5]),
                          "text_matrix":[float(v) for v in tm],"current_matrix":[float(v) for v in cm],
                          "font":str(font.get("/BaseFont","")) if font else "","font_size_argument":float(size)})
    page.extract_text(visitor_text=visitor)
    return fragments
def is_key(f,rules):
    return rules["key_x_min"]<=f["x"]<rules["key_x_max"] and f["font"].endswith(rules["key_font_suffix"])
def joined(fragments):
    # Preserve source text exactly per fragment; newlines separate line/fragments, no dehyphenation.
    return "\n".join(f["text"] for f in sorted(fragments,key=lambda f:(-f["y"],f["x"],f["fragment_id"])))
def reconstruct(fragments,rules,page_number):
    body=[f for f in fragments if rules["body_y_min"]<f["y"]<rules["body_y_max"]]
    keys=sorted([f for f in body if is_key(f,rules)],key=lambda f:(-f["y"],f["x"]))
    groups=[]
    for f in keys:
        if not groups or groups[-1][-1]["y"]-f["y"]>rules["key_line_max_gap"]:groups.append([f])
        else:groups[-1].append(f)
    right=[f for f in body if rules["detail_x_min"]<=f["x"]<rules["detail_x_max"]]
    headings=[f for f in body if f["x"]<rules["key_x_max"] and
              ("Heavy" in f["font"] or "Key messages" in f["text"]) and not is_key(f,rules)]
    rows=[];assigned=set()
    for i,group in enumerate(groups):
        top=max(f["y"] for f in group)
        bottom=max(f["y"] for f in groups[i+1]) if i+1<len(groups) else rules["body_y_min"]-rules["baseline_tolerance"]
        # Section headers may delimit a preceding table; never fold them into a row.
        intervening=[f["y"] for f in headings if bottom<f["y"]<min(f["y"] for f in group)-2]
        if intervening:bottom=max(intervening)+rules["baseline_tolerance"]
        details=[f for f in right if f["y"]<=top+rules["baseline_tolerance"] and f["y"]>bottom+rules["baseline_tolerance"]]
        flags=[]
        if not details:flags.append("MISSING_DETAILS")
        if any(not ("Roman" in f["font"] or "Bd" in f["font"] or "Md" in f["font"]) for f in details):flags.append("UNEXPECTED_DETAIL_FONT")
        if any(f["y"]<min(k["y"] for k in group)-rules["key_line_max_gap"] and is_key(f,rules) for f in details):flags.append("COLUMN_COLLISION")
        if i==len(groups)-1:flags.append("LAST_ROW_CONTINUATION_NOT_RESOLVED")
        for f in details:
            if f["fragment_id"] in assigned:raise ValueError("Detail fragment assigned twice")
            assigned.add(f["fragment_id"])
        rows.append({"row_ordinal":i+1,"key_message":joined(group),"context_details":joined(details),
                     "key_fragment_ids":[f["fragment_id"] for f in group],
                     "detail_fragment_ids":[f["fragment_id"] for f in details],
                     "bounds":{"key_top_y":top,"lower_assignment_boundary_y":bottom},
                     "flags":flags,"status":"held_ambiguous" if flags else "candidate_requires_visual_review",
                     "embedding_eligible":False,"production_approved":False})
    unmatched=[f["fragment_id"] for f in right if f["fragment_id"] not in assigned]
    return rows,unmatched,{"key_fragments":len(keys),"detail_fragments":len(right),"assigned_detail_fragments":len(assigned),
                           "unmatched_detail_fragments":len(unmatched),"unmatched_policy":"Held as unassigned data; not silently discarded or auto-attached to previous-page key."}
def save_json(path,data):path.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
def build(root,config_path,render=True):
    config=read(config_path)
    if config.get("mode")!="structured_review_candidates_only":raise ValueError("Unsupported mode")
    output=contained(root,config["output_directory"])
    if (output/"completion.json").exists() or (output/"rows.jsonl").exists():raise FileExistsError("Refusing to replace structured candidates")
    source=contained(root,config["source_path"])
    if sha(source)!=config["source_sha256"]:raise ValueError("Source hash mismatch")
    if any(sha(contained(root,p))!=value for p,value in config["protected_sha256"].items()):raise ValueError("Protected input changed")
    if render:
        shell=shutil.which("powershell.exe")
        if not shell:raise RuntimeError("Windows PowerShell required for approved built-in PDF renderer")
        relative=str(config_path.resolve().relative_to(root.resolve()))
        subprocess.run([shell,"-NoProfile","-File",str(root/"scripts/render_knowledge_pages.ps1"),
                        "-ProjectRoot",str(root),"-ConfigPath",relative],cwd=root,check=True)
    manifest=read(output/"preview-manifest.json")
    expected={(s["document_id"],p) for s in config["render_sources"] for p in s["pages"]}
    if {(p["document_id"],p["pdf_page"]) for p in manifest}!=expected:raise ValueError("Preview page set mismatch")
    for p in manifest:
        if p["source_sha256"]!=config["source_sha256"] or sha(contained(root,str(Path(config["output_directory"])/p["preview_path"])))!=p["preview_sha256"]:raise ValueError("Preview/source mismatch")
    from pypdf import PdfReader
    reader=PdfReader(source);pages=[];all_rows=[]
    for preview in manifest:
        number=preview["pdf_page"];page=reader.pages[number-1];fragments=extract_fragments(page)
        record={"document_id":config["source_id"],"pdf_page":number,"page_label":reader.page_labels[number-1],
                "source_path":config["source_path"],"source_sha256":config["source_sha256"],
                "preview_path":preview["preview_path"],"preview_sha256":preview["preview_sha256"],
                "page_size":[float(page.mediabox.width),float(page.mediabox.height)],"fragments":fragments,
                "page_role":"table" if number in config["table_pages"] else "context_dependency",
                "plain_extraction":page.extract_text(),"embedding_eligible":False}
        if number in config["table_pages"]:
            reconstructed,unmatched,diagnostics=reconstruct(fragments,config["rules"],number)
            record.update(unmatched_fragment_ids=unmatched,diagnostics=diagnostics)
            for row in reconstructed:
                identity=json.dumps([config["source_sha256"],number,row["key_fragment_ids"],row["detail_fragment_ids"]],sort_keys=True).encode()
                row.update(row_id=config["source_id"]+":row:"+hashlib.sha256(identity).hexdigest()[:24],
                           document_id=config["source_id"],pdf_page=number,page_label=record["page_label"],
                           source_sha256=config["source_sha256"],source_path=config["source_path"],
                           preview_path=preview["preview_path"],context_dependencies=config["context_dependencies"],
                           scope="General international household preparedness; jurisdiction not independently established",
                           text_normalization="Fragment strings stripped at boundaries, joined with newlines; hyphenation preserved.")
                all_rows.append(row)
        pages.append(record)
    for name,records in [("pages.jsonl",pages),("rows.jsonl",all_rows)]:
        with (output/name).open("x",encoding="utf-8") as stream:
            for record in records:stream.write(json.dumps(record,ensure_ascii=False)+"\n")
    diagnostics={"schema_version":3,"pages":len(pages),"table_pages":len(config["table_pages"]),"rows":len(all_rows),
                 "row_status_counts":dict(Counter(row["status"] for row in all_rows)),
                 "flags":dict(Counter(flag for row in all_rows for flag in row["flags"])),
                 "unmatched_detail_fragments":sum(p.get("diagnostics",{}).get("unmatched_detail_fragments",0) for p in pages),
                 "page_diagnostics":[{"pdf_page":p["pdf_page"],**p["diagnostics"]} for p in pages if "diagnostics" in p],
                 "new_index_admissions":0,"network_requests":0,"reserved_queries_evaluated":0,
                 "visual_review_complete":False,"all_rows_embedding_ineligible":all(not row["embedding_eligible"] for row in all_rows)}
    save_json(output/"validation.json",diagnostics)
    report(output,config,pages,all_rows,diagnostics)
    completion={"schema_version":3,"created_at_utc":datetime.now(timezone.utc).isoformat(),"config_sha256":sha(config_path),
                "builder_sha256":sha(Path(__file__)),"renderer_sha256":sha(root/"scripts/render_knowledge_pages.ps1"),
                "outputs":{p.name:sha(p) for p in output.iterdir() if p.is_file()},
                "protected_files_unchanged":{p:sha(contained(root,p))==value for p,value in config["protected_sha256"].items()},
                "status":"unreviewed_structured_candidates_no_index_admissions"}
    save_json(output/"completion.json",completion)
    return diagnostics
def report(output,config,pages,rows,diagnostics):
    e=lambda value:html.escape(str(value))
    content=['<!doctype html><meta charset="utf-8"><title>Structured hazard corpus candidates</title><style>body{font:16px system-ui;max-width:1450px;margin:30px auto;padding:20px}section{border-top:2px solid #789;padding:20px 0}.columns{display:grid;grid-template-columns:1fr 1fr;gap:20px}img{width:100%;position:sticky;top:10px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd;padding:10px;vertical-align:top;white-space:pre-wrap}.held{background:#fff0cf}pre{white-space:pre-wrap}summary{cursor:pointer}</style><h1>Structured hazard guidance: review candidates</h1><p class="held">No rows are approved for embedding or operational use. Coordinates are document-specific heuristics, not a general PDF table parser. No changes to the existing index or benchmark.</p><p>Compare key-message/context-detail associations with each original page. Images, screenshots and forms are not converted into guidance. Context dependencies include adaptation guidance and all-hazards pages; references do not mean those dependencies have been validated.</p><pre>'+e(json.dumps(diagnostics,indent=2))+'</pre>']
    for page in pages:
        number=page["pdf_page"];selected=[row for row in rows if row["pdf_page"]==number]
        content.append('<section id="page-'+str(number)+'"><h2>PDF '+str(number)+' / printed label '+e(page["page_label"])+' ? '+e(page["page_role"])+'</h2><div class="columns"><a href="'+e(page["preview_path"])+'"><img loading="lazy" src="'+e(page["preview_path"])+'"></a><div>')
        if selected:
            content.append('<table><tr><th>Key message</th><th>Context-specific details</th><th>Review status</th></tr>')
            for row in selected:
                content.append('<tr class="'+('held' if row['flags'] else '')+'"><td>'+e(row['key_message'])+'</td><td>'+e(row['context_details'])+'</td><td>'+e(row['status'])+'<br>'+e(', '.join(row['flags']))+'<br>'+e(row['row_id'])+'</td></tr>')
            content.append('</table>')
            ids=set(page.get("unmatched_fragment_ids",[]))
            unmatched=[f for f in page["fragments"] if f["fragment_id"] in ids]
            content.append('<details><summary>Unassigned detail fragments (held)</summary><pre>'+e(json.dumps(unmatched,indent=2,ensure_ascii=False))+'</pre></details>')
        else:content.append('<p>Context/reference page retained whole for review. No automatic row assignment or operational instruction extracted.</p>')
        content.append('<details><summary>Plain extracted page text</summary><pre>'+e(page["plain_extraction"])+'</pre></details></div></div></section>')
    (output/"index.html").write_text("".join(content),encoding="utf-8")
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",default="configs/knowledge/structured-corpus.v3.json")
    parser.add_argument("--reuse-previews",action="store_true",help="Verify already rendered previews after a failed preparation; never overwrite outputs.")
    args=parser.parse_args()
    print(json.dumps(build(ROOT,contained(ROOT,args.config),render=not args.reuse_previews),indent=2))
if __name__=="__main__":main()
