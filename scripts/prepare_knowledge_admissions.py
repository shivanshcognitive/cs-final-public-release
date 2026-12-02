"""Prepare whole-row research chunk candidates from explicitly admitted PDF rows."""
from __future__ import annotations
import argparse,hashlib,html,json,sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def canonical(row):return hashlib.sha256(json.dumps(row,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def records(path):
    with Path(path).open(encoding="utf-8") as stream:return [json.loads(line) for line in stream if line.strip()]
def contained(root,relative):
    path=(root/relative).resolve()
    if root.resolve() not in path.parents:raise ValueError("Configured path escapes project")
    return path
def validate(root,config,rows):
    if config.get("mode")!="research_admission_and_chunk_candidates_only" or config.get("production_approved") is not False or config.get("network_allowed") is not False:raise ValueError("Unapproved admission mode")
    for path,expected in {**config["input_sha256"],**config["protected_sha256"]}.items():
        if sha(contained(root,path))!=expected:raise ValueError("Pinned input changed: "+path)
    decisions=config["decisions"];by_id={row["row_id"]:row for row in rows}
    if len(rows)!=config["expected_rows"] or len(by_id)!=len(rows) or len(decisions)!=len(rows) or {d["row_id"] for d in decisions}!=set(by_id):raise ValueError("Require exactly one decision per source row")
    admitted=[]
    for d in decisions:
        row=by_id[d["row_id"]]
        if canonical(row)!=d["row_sha256"]:raise ValueError("Row differs from reviewed decision")
        if d["source_flags"]!=row["flags"] or d["pdf_page"]!=row["pdf_page"] or d["row_ordinal"]!=row["row_ordinal"]:raise ValueError("Decision locator/flags mismatch")
        if d["decision"] not in {"research_admitted","retain_hold"}:raise ValueError("Unknown decision")
        if d["production_approved"] is not False:raise ValueError("Production not approved")
        if d["decision"]=="research_admitted":
            if row["flags"] or not row["key_message"].strip() or not row["context_details"].strip():raise ValueError("Ambiguous or incomplete admitted row")
            if row["document_id"]!=config["source_id"] or row["source_sha256"]!=config["input_sha256"][config["source_path"]]:raise ValueError("Source mismatch")
            admitted.append(row)
    if len(admitted)!=config["expected_admitted"]:raise ValueError("Admitted count mismatch")
    return admitted
def validate_fragments(root,config,admitted):
    pages={p["pdf_page"]:p for p in records(contained(root,config["input_pages"]))}
    for row in admitted:
        page=pages[row["pdf_page"]]
        fragments={f["fragment_id"]:f for f in page["fragments"]}
        join=lambda ids:"\n".join(f["text"] for f in sorted([fragments[i] for i in ids],key=lambda f:(-f["y"],f["x"],f["fragment_id"])))
        if join(row["key_fragment_ids"])!=row["key_message"] or join(row["detail_fragment_ids"])!=row["context_details"]:raise ValueError("Row text/fragment association mismatch")
        preview=contained(root,str(Path(config["input_pages"]).parent/page["preview_path"]))
        if sha(preview)!=page["preview_sha256"]:raise ValueError("Reviewed preview changed")
    return pages
def make_chunk(row,config,budget,token_count):
    body="Key message:\n"+row["key_message"]+"\nContext-specific details:\n"+row["context_details"]
    prefix=config["chunking"]["prefix"]+"\n"
    text=prefix+body
    count=token_count(text)
    if count>config["chunking"]["runtime_max_tokens"] or count>budget:
        return None,{"row_id":row["row_id"],"pdf_page":row["pdf_page"],"token_budget":budget,"actual_input_tokens":count,
                     "reason":"COMPLETE_ROW_EXCEEDS_BUDGET","row_split":False,"truncated":False}
    identity=hashlib.sha256(json.dumps([row["row_id"],budget,text],ensure_ascii=False).encode()).hexdigest()[:24]
    return {"schema_version":4,"chunk_id":row["document_id"]+":admitted:"+identity,"row_id":row["row_id"],"document_id":row["document_id"],
            "source_path":row["source_path"],"source_sha256":row["source_sha256"],"source_version":config["source_version"],
            "pdf_page":row["pdf_page"],"page_label":row["page_label"],"source_kind":"public_operational_guidance",
            "scope":row["scope"],"prefix":prefix,"body":body,"embedding_input":text,
            "embedding_input_sha256":hashlib.sha256(text.encode()).hexdigest(),
            "token_budget":budget,"actual_input_tokens":count,"token_count_includes_special_tokens":True,
            "source_fields":[{"field":"key_message","char_start":0,"char_end":len(row["key_message"]),"fragment_ids":row["key_fragment_ids"]},
                             {"field":"context_details","char_start":0,"char_end":len(row["context_details"]),"fragment_ids":row["detail_fragment_ids"]}],
            "context_dependencies":row["context_dependencies"],"context_dependencies_fully_indexed":False,
            "independent_expert_review":False,"research_admission":"explicit_row_manifest",
            "rights_basis":config["rights_basis"],"production_approved":False,"truncated":False,"row_split":False,
            "corpus_embedding_computed":False,"retrieval_index_admission":False},None
def write_json(path,value):path.write_text(json.dumps(value,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
def write_jsonl(path,values):
    with path.open("x",encoding="utf-8") as stream:
        for value in values:stream.write(json.dumps(value,ensure_ascii=False)+"\n")
def prepare(root,config_path):
    config=read(config_path);output=contained(root,config["output_directory"])
    if output.exists():raise FileExistsError("Preserve existing admission outputs; new revision required")
    rows=records(contained(root,config["input_rows"]));admitted=validate(root,config,rows)
    pages=validate_fragments(root,config,admitted)
    from chainshield.knowledge.embeddings import verify_assets,REVISION
    directory,plan,_=verify_assets(root)
    from tokenizers import Tokenizer
    tokenizer=Tokenizer.from_file(str(directory/"tokenizer.json"))
    tokenizer.no_truncation();tokenizer.no_padding()
    if read(directory/"sentence_bert_config.json").get("max_seq_length")!=256:raise ValueError("Encoder limit changed")
    def count(text):return len(tokenizer.encode(text,add_special_tokens=True).ids)
    if count("test")-len(tokenizer.encode("test",add_special_tokens=False).ids)!=2:raise ValueError("Special-token behavior changed")
    chunks={};rejected=[]
    for budget in config["chunking"]["budgets"]:
        chunks[budget]=[]
        for row in admitted:
            chunk,rejection=make_chunk(row,config,budget,count)
            if chunk:chunks[budget].append(chunk)
            else:rejected.append(rejection)
    admitted_records=[]
    for row in admitted:
        page=pages[row["pdf_page"]]
        by_id={f["fragment_id"]:f for f in page["fragments"]}
        admitted_records.append({**row,"research_admission":"admitted_for_chunk_preparation_not_production",
            "reviewer":config["reviewer"],"embedding_eligible":False,
            "source_fragment_records":[by_id[i] for i in row["key_fragment_ids"]+row["detail_fragment_ids"]],
            "preview_path":str(Path(config["input_pages"]).parent/page["preview_path"]),
            "preview_sha256":page["preview_sha256"]})
    validation={"schema_version":4,"decisions":len(rows),"research_admitted_rows":len(admitted),"held_rows":len(rows)-len(admitted),
                "chunks_by_budget":{str(b):len(v) for b,v in chunks.items()},"rejections_by_budget":dict(Counter(str(x["token_budget"]) for x in rejected)),
                "max_actual_tokens_by_budget":{str(b):max([x["actual_input_tokens"] for x in values],default=0) for b,values in chunks.items()},
                "all_admitted_rows_present_as_whole_text":len(admitted_records)==23,
                "no_truncation_or_split":all(not x["truncated"] and not x["row_split"] for values in chunks.values() for x in values),
                "model_revision":REVISION,"tokenizer_only":True,"weights_loaded":False,"new_index_admissions":0,
                "generation_enabled":False,"network_requests":0,"reserved_queries_evaluated":0}
    output.mkdir(parents=True)
    write_json(output/"decisions.json",config["decisions"])
    write_jsonl(output/"admitted-rows.jsonl",admitted_records)
    for budget,values in chunks.items():write_jsonl(output/f"chunks-{budget}.jsonl",values)
    write_json(output/"rejected-chunks.json",rejected);write_json(output/"validation.json",validation)
    report(root,output,config,rows,chunks,rejected,validation)
    completion={"schema_version":4,"created_at_utc":datetime.now(timezone.utc).isoformat(),"config_sha256":sha(config_path),
                "runner_sha256":sha(Path(__file__)),"outputs":{p.name:sha(p) for p in output.iterdir() if p.is_file()},
                "protected_files_unchanged":{p:sha(contained(root,p))==value for p,value in config["protected_sha256"].items()},
                "status":"research_chunk_candidates_prepared_not_indexed"}
    write_json(output/"completion.json",completion)
    return validation
def report(root,output,config,rows,chunks,rejected,validation):
    e=lambda x:html.escape(str(x))
    chunks_by_row={row["row_id"]:{str(b):next((c for c in values if c["row_id"]==row["row_id"]),None) for b,values in chunks.items()} for row in rows}
    decisions={d["row_id"]:d for d in config["decisions"]}
    parts=['<!doctype html><meta charset="utf-8"><title>ChainShield structured admissions</title><style>body{font:16px system-ui;max-width:1300px;margin:35px auto;padding:20px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd;padding:9px;text-align:left;vertical-align:top}pre{white-space:pre-wrap}.notice{background:#fff0cf;padding:20px}details{padding:15px;border-bottom:1px solid #ccc}</style><h1>Structured preparedness admissions and chunk candidates</h1><p class="notice">23 research-admitted source rows; 73 held. Candidates only: no corpus vectors, index update, production approval, independent expert endorsement or generation. General international 2018 guidance, not current jurisdiction-specific instructions.</p><p>Each chunk preserves the complete key message and context-specific details. Prefixes include scope and excerpt limitations. All-hazards/contextualization dependencies remain linked, not fully indexed or substantively validated. A token-budget rejection is not a source-admission reversal.</p><pre>'+e(json.dumps(validation,indent=2))+'</pre><p><a href="validation.json">Numeric checks</a> | <a href="rejected-chunks.json">Budget rejections</a> | <a href="../structured-corpus-v3/review.html">Prior preparation review</a></p><h2>All source-row decisions</h2><table><tr><th>PDF / row</th><th>Message</th><th>Decision</th><th>Reason</th><th>160 / 220 tokens</th></tr>']
    for row in rows:
        d=decisions[row["row_id"]];values=chunks_by_row[row["row_id"]]
        tokens=" / ".join(str(values[str(b)]["actual_input_tokens"]) if values[str(b)] else ("budget rejection" if d["decision"]=="research_admitted" else "held") for b in chunks)
        parts.append('<tr><td>'+e(str(row["pdf_page"])+" / "+str(row["row_ordinal"]))+'</td><td>'+e(row["key_message"])+'</td><td>'+e(d["decision"])+'</td><td>'+e(d["reason"])+'</td><td>'+e(tokens)+'</td></tr>')
    parts.append('</table><h2>Admitted row text and source references</h2>')
    for row in rows:
        if decisions[row["row_id"]]["decision"]!="research_admitted":continue
        preview="../structured-corpus-v3/"+row["preview_path"]
        parts.append('<details><summary>'+e(str(row["pdf_page"])+" | "+row["key_message"].replace("\n"," "))+'</summary><p><a href="'+e(preview)+'">Original PDF page preview</a> | Printed label '+e(row["page_label"])+'</p><pre>'+e(row["context_details"])+'</pre><pre>'+e(json.dumps(row["context_dependencies"],indent=2))+'</pre></details>')
    (output/"index.html").write_text("".join(parts),encoding="utf-8")
def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--config",default="configs/knowledge/structured-admission.v4.json")
    args=parser.parse_args();print(json.dumps(prepare(ROOT,contained(ROOT,args.config)),indent=2))
if __name__=="__main__":main()
