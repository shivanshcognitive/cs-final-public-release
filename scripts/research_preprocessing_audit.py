"""Compare preparation candidates on training text; structural overlap checks use hashes only."""
from pathlib import Path
from collections import Counter,defaultdict
from urllib.parse import urlsplit
import csv,json,re,sys,statistics,hashlib,zipfile,io
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from chainshield.research.eda import rows,truth,minimal_clean,digest,quantile
URL=re.compile(r"https?://\S+",re.IGNORECASE)
MENTION=re.compile(r"(?<!\w)@\w+")
TOKEN=re.compile(r"\w+|[^\w\s]",re.UNICODE)
def normalize_candidate(text):
    text=URL.sub(" urltoken ",minimal_clean(text))
    return " ".join(MENTION.sub(" usertoken ",text).split())
def token_counts(texts):
    result=Counter()
    for text in texts:result.update(TOKEN.findall(minimal_clean(text).casefold()))
    return result
def vocabulary_summary(counts):
    total=sum(counts.values());singletons=sum(value==1 for value in counts.values())
    return {"token_occurrences":total,"unique_tokens":len(counts),"singleton_types":singletons,
            "singleton_occurrence_fraction":singletons/total if total else 0,
            "types_meeting_min_frequency_2":sum(value>=2 for value in counts.values()),
            "note":"Frequency diagnostics only; no embedding or classifier fitted"}
def overlaps(entries,transform):
    groups=defaultdict(list)
    for row in entries:
        key=hashlib.sha256(transform(row["text"]).casefold().encode()).hexdigest()
        groups[key].append(row)
    crossing=[group for group in groups.values() if len({r["split"] for r in group})>1]
    return {"groups_crossing_partitions":len(crossing),
            "training_rows_sharing_text_with_development_or_test":sum(r["split"]=="train" for group in crossing for r in group if any(x["split"]!="train" for x in group)),
            "development_rows_sharing_text_with_test":sum(r["split"]=="dev" for group in crossing for r in group if any(x["split"]=="test" for x in group)),
            "scope":"Text hashes and membership only; no held-out labels or score analysis"}
def main():
    output=ROOT/"artifacts/research-v2/eda/preparation_candidate_audit_v2.json"
    if output.exists():raise FileExistsError(output)
    data=rows(ROOT/"data/processed/crisismmd/canonical.csv")
    by_id={r["tweet_id"]:r for r in data}
    manifest=rows(ROOT/"data/processed/crisismmd/split_manifest.csv")
    info=[r for r in manifest if r["task"]=="informative" and r["view"]=="shared" and truth(r["eligible"])]
    train=[by_id[r["record_id"]] for r in info if r["split"]=="train"]
    texts=[r["text_normalized"] for r in train]
    original_counts=token_counts(texts);candidate_counts=token_counts(normalize_candidate(t) for t in texts)
    vocab=json.loads((ROOT/"artifacts/neural/main/screening/main/vocabulary.json").read_text())
    url_occurrences=[];unknown=Counter();domains=Counter()
    for original_text in texts:
        for match in URL.finditer(original_text):
            url_occurrences.append(match.group());domains[urlsplit(match.group()).netloc.casefold()]+=1
        # Match the exact NFC/whitespace/casefold sequence used by the BiLSTM tokenizer.
        text=minimal_clean(original_text).casefold()
        spans=[(m.start(),m.end(),"url") for m in URL.finditer(text)]
        spans.extend((m.start(),m.end(),"mention") for m in MENTION.finditer(text))
        for token in TOKEN.finditer(text):
            if token.group() in vocab:continue
            category=next((kind for lo,hi,kind in spans if lo<=token.start()<hi),"other")
            unknown[category]+=1
    expected_unknown=sum(count for token,count in original_counts.items() if token not in vocab)
    if sum(unknown.values())!=expected_unknown:
        raise ValueError("Unknown-token attribution differs from the actual tokenizer")
    task_overlap={}
    for task in ("informative","humanitarian"):
        entries=[{"text":by_id[r["record_id"]]["text_normalized"],"split":r["split"]} for r in manifest
                 if r["task"]==task and r["view"]=="shared" and truth(r["eligible"])]
        task_overlap[task]={"current":overlaps(entries,minimal_clean),"url_mention_candidate":overlaps(entries,normalize_candidate)}
    train_conflicts=defaultdict(set)
    for r in info:
        if r["split"]=="train":
            key=hashlib.sha256(normalize_candidate(by_id[r["record_id"]]["text_normalized"]).casefold().encode()).hexdigest()
            train_conflicts[key].add(r["label"])
    # Confirm the upstream India-Nepal training text's characteristics.
    india=[r for r in rows(ROOT/"data/processed/india_nepal/canonical.csv") if truth(r["eligible"]) and r["split"]=="train"]
    wanted=defaultdict(set)
    for r in india:wanted[r["source_file"]].add(int(r["source_row"]))
    upstream={"training_rows":0,"rows_with_url":0,"rows_with_mention":0,"rows_with_hashtag":0,"changed_by_current_minimal_normalization":0}
    with zipfile.ZipFile(ROOT/"data/raw/india_nepal/dataset.zip") as archive:
        for filename,numbers in wanted.items():
            reader=csv.DictReader(io.StringIO(archive.read(filename).decode("utf-8-sig")))
            for line,row in enumerate(reader,2):
                if line not in numbers:continue
                text=row["Tweet_text"];upstream["training_rows"]+=1
                upstream["rows_with_url"]+=bool(URL.search(text))
                upstream["rows_with_mention"]+=bool(MENTION.search(text))
                upstream["rows_with_hashtag"]+="#" in text
                upstream["changed_by_current_minimal_normalization"]+=text!=minimal_clean(text)
    # Planned shipping schedule redundancy and numerical identity.
    orders=[r for r in rows(ROOT/"data/processed/dataco/canonical.csv") if r["split"]=="train" and truth(r["eligible"])]
    mapping=defaultdict(Counter);residuals=[]
    for row in orders:
        mapping[row["shipping_mode"]][row["scheduled_shipping_days"]]+=1
        residuals.append(float(row["gross_sales"])-float(row["total_discount"])-float(row["order_total"]))
    result={"schema_version":2,"supersedes":"v1 unknown-origin attribution; align casing before token boundaries","model_training":False,"test_scoring":False,
      "training_analysis":"Only eligible training text and orders; structural collision checks hash other partitions without reading their labels",
      "crisismmd":{"training_records":len(train),"url_occurrences":len(url_occurrences),"distinct_url_strings":len(set(url_occurrences)),
         "url_domains":[{"domain":key,"count":value} for key,value in domains.most_common(10)],
         "unknown_occurrences_by_origin":dict(unknown),
         "original_frequency_profile":vocabulary_summary(original_counts),
         "candidate_frequency_profile":vocabulary_summary(candidate_counts),
         "candidate_normalization":"Replace URLs and mentions with urltoken/usertoken; retain negations, hashtags, Unicode and other text",
         "training_informativeness_conflict_groups_after_candidate":sum(len(labels)>1 for labels in train_conflicts.values()),
         "structural_overlap":task_overlap},
      "india_nepal_upstream_training":upstream,
      "dataco":{"training_orders":len(orders),"shipping_mode_to_scheduled_days":{mode:dict(counts) for mode,counts in mapping.items()},
         "gross_minus_discount_minus_total":{"median_residual":quantile(residuals,.5),
             "max_absolute_residual":max(abs(x) for x in residuals),"within_005":sum(abs(x)<=.05 for x in residuals)},
         "note":"Redundancy motivates ablations, not automatic deletion or causal claims"},
      "source_sha256":{name:digest(ROOT/name) for name in (
          "data/processed/crisismmd/canonical.csv","data/processed/crisismmd/split_manifest.csv",
          "data/processed/india_nepal/canonical.csv","data/raw/india_nepal/dataset.zip",
          "data/processed/dataco/canonical.csv","scripts/research_preprocessing_audit.py")},
      "decisions":{"sequence_length":"Retain 128 baseline pending complete EDA visualization; no measured baseline truncation",
          "url_mention_normalization":"Candidate comparison only; cross-partition collisions must be addressed before fitting",
          "final_test_membership":"Do not move held-out records into training; preserve original final-test identities",
          "feature_selection":"Compare shipping-only, non-shipping, full and a documented reduced-redundancy feature set",
          "rare_labels":"Retain and report supports; no automatic dropping/oversampling"},
      "next_step":"Integrate findings/figures into data preparation and freeze a prospective revised-preprocessing experiment before model fitting"}
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k not in ["source_sha256"]},indent=2))
    print("Evidence:",output)
if __name__=="__main__":main()
