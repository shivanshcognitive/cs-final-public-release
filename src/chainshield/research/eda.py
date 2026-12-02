"""Training-focused exploratory analysis. No model fitting or source mutation."""
from __future__ import annotations
from collections import Counter,defaultdict
from pathlib import Path
from datetime import datetime,timezone
import csv,hashlib,html,json,math,re,statistics,unicodedata,os

DATASETS=("dataco","india_nepal","crisismmd")
STOPWORDS_FOR_DISPLAY={"a","an","the","and","or","is","are","was","were","to","of","in","on","for","with","at","by","from","this","that","it","as","be"}
def digest(path):
    value=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):value.update(block)
    return value.hexdigest()
def truth(value):
    return str(value).strip().casefold() in {"1","true"}
def rows(path):
    with Path(path).open(encoding="utf-8",newline="") as stream:return list(csv.DictReader(stream))
def quantile(values,fraction):
    values=sorted(values)
    if not values:return None
    position=(len(values)-1)*fraction
    lo=math.floor(position);hi=math.ceil(position)
    return float(values[lo]+(values[hi]-values[lo])*(position-lo))
def describe(values):
    values=[float(x) for x in values if x is not None and math.isfinite(float(x))]
    if not values:return {"count":0}
    q1,q3=quantile(values,.25),quantile(values,.75);spread=q3-q1
    return {"count":len(values),"mean":statistics.fmean(values),"std":statistics.pstdev(values),
            "min":min(values),"p25":q1,"median":quantile(values,.5),"p75":q3,
            "p95":quantile(values,.95),"p99":quantile(values,.99),"max":max(values),
            "zeros":sum(x==0 for x in values),"negative":sum(x<0 for x in values),
            "outside_tukey_fences":sum(x<q1-1.5*spread or x>q3+1.5*spread for x in values),
            "outlier_policy":"Descriptive flags only; no rows removed"}
def numeric(value):
    try:
        number=float(value)
        return number if math.isfinite(number) else None
    except (TypeError,ValueError):return None
def label_counts(values):
    counts=Counter(values);total=sum(counts.values())
    return [{"label":name,"count":count,"percent":100*count/total if total else 0}
            for name,count in sorted(counts.items())]
def minimal_clean(text):
    return " ".join(unicodedata.normalize("NFC",html.unescape(str(text or ""))).split())
def redact(text):
    text=re.sub(r"https?://\S+","[URL]",str(text))
    text=re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b","[EMAIL]",text)
    text=re.sub(r"(?<!\w)@\w+","[USER]",text)
    return re.sub(r"\b\d{7,}\b","[LONG_NUMBER]",text)
def verified_bundle(directory):
    quality_path=directory/"quality.json"
    quality=json.loads(quality_path.read_text(encoding="utf-8"))
    for name,expected in quality["output_sha256"].items():
        path=(directory/name).resolve();path.relative_to(directory.resolve())
        if digest(path)!=expected:raise ValueError("Prepared input integrity mismatch: "+str(path))
    return quality
def correlation(a,b):
    pairs=[(x,y) for x,y in zip(a,b) if x is not None and y is not None]
    if len(pairs)<3:return {"records":len(pairs),"pearson_r":None}
    x,y=zip(*pairs);mx,my=statistics.fmean(x),statistics.fmean(y)
    numerator=sum((u-mx)*(v-my) for u,v in pairs)
    denominator=math.sqrt(sum((u-mx)**2 for u in x)*sum((v-my)**2 for v in y))
    return {"records":len(pairs),"pearson_r":numerator/denominator if denominator else None}
def dataco_profile(canonical,feature_spec):
    train=[r for r in canonical if r["split"]=="train" and truth(r["eligible"])]
    if not train:raise ValueError("No eligible DataCo training orders")
    numbers={name:[numeric(r.get(name)) for r in train] for name in feature_spec["numeric_features"]}
    numeric_summary={name:dict(describe(values),missing_or_invalid=len(values)-sum(x is not None for x in values))
                     for name,values in numbers.items()}
    categorical={};rates=[]
    for name in feature_spec["categorical_features"]:
        groups=defaultdict(list)
        for row in train:groups[row.get(name) or "[MISSING]"].append(int(row["label"]))
        categorical[name]={"cardinality":len(groups),
            "top_counts":[{"value":value,"count":len(labels)} for value,labels in
                          sorted(groups.items(),key=lambda pair:(-len(pair[1]),pair[0]))[:20]]}
        for value,labels in sorted(groups.items()):
            rates.append({"feature":name,"value":value,"orders":len(labels),"late_orders":sum(labels),
                          "late_rate":sum(labels)/len(labels),"small_support":len(labels)<30})
    relationships=[]
    names=list(numbers)
    for index,name in enumerate(names):
        for other in names[index+1:]:
            relationships.append({"feature_a":name,"feature_b":other,**correlation(numbers[name],numbers[other])})
    periods=defaultdict(list)
    for row in train:periods[row["order_date"][:7]].append(int(row["label"]))
    return {"partition":"train","unit":"order","records":len(train),
            "class_balance":label_counts(r["label"] for r in train),
            "numeric_summary":numeric_summary,"categorical_summary":categorical,"categorical_late_rates":rates,
            "numeric_correlations":relationships,
            "monthly":[{"month":key,"orders":len(value),"late_rate":sum(value)/len(value)} for key,value in sorted(periods.items())],
            "interpretation":"Training associations and descriptive outliers do not establish causal effects or justify automatic feature/row removal."}
def text_profile(records,task,tokenizer=None,vocabulary=None,include_examples=False):
    if not records:raise ValueError("No eligible training records for "+task)
    if any(row.get("split")!="train" for row in records):raise ValueError("Text EDA accepts training records only")
    texts=[r["text"] for r in records]
    word_counts=[len(t.split()) for t in texts]
    regex_tokens=[re.findall(r"\w+|[^\w\s]",minimal_clean(t).casefold(),flags=re.UNICODE) for t in texts]
    lengths=[len(t) for t in regex_tokens]
    all_words=Counter();bigrams=Counter();trigrams=Counter();per_class=defaultdict(Counter)
    for row in records:
        words=re.findall(r"\b\w+\b",row["text"].casefold(),flags=re.UNICODE)
        all_words.update(words);per_class[row["label"]].update(words)
        bigrams.update(" ".join(words[i:i+2]) for i in range(max(0,len(words)-1)))
        trigrams.update(" ".join(words[i:i+3]) for i in range(max(0,len(words)-2)))
    source_counts=Counter(r["source"] for r in records)
    source_labels=Counter((r["source"],r["label"]) for r in records)
    result={"partition":"train","records":len(records),"groups":len({r["group_id"] for r in records}),
       "class_balance":label_counts(r["label"] for r in records),
       "source_or_event_counts":[{"source":k,"count":v} for k,v in sorted(source_counts.items())],
       "source_label_counts":[{"source":source,"label":label,"count":count} for (source,label),count in sorted(source_labels.items())],
       "lengths":{"characters":describe(map(len,texts)),"whitespace_words":describe(word_counts),"bilstm_regex_tokens":describe(lengths)},
       "length_histograms":{
           "characters":[{"value":key,"count":value} for key,value in sorted(Counter(map(len,texts)).items())],
           "whitespace_words":[{"value":key,"count":value} for key,value in sorted(Counter(word_counts).items())],
           "bilstm_regex_tokens":[{"value":key,"count":value} for key,value in sorted(Counter(lengths).items())]},
       "regex_length_coverage":[{"limit":limit,"above_limit":sum(x>limit for x in lengths),"fraction":sum(x>limit for x in lengths)/len(lengths)} for limit in (64,128,256)],
       "text_patterns":{"documents_with_url":sum(bool(re.search(r"https?://",t)) for t in texts),
                        "documents_with_mention":sum(bool(re.search(r"(?<!\w)@\w+",t)) for t in texts),
                        "documents_with_hashtag":sum("#" in t for t in texts),
                        "retweet_prefix":sum(bool(re.match(r"\s*RT\b",t)) for t in texts),
                        "non_ascii_documents":sum(any(ord(c)>127 for c in t) for t in texts)},
       "vocabulary_types_for_display":len(all_words),
       "top_words_raw":all_words.most_common(30),
       "top_words_display_filtered":[(w,c) for w,c in all_words.most_common() if w not in STOPWORDS_FOR_DISPLAY][:30],
       "top_bigrams":bigrams.most_common(30),"top_trigrams":trigrams.most_common(30),
       "top_words_by_class":{label:count.most_common(15) for label,count in sorted(per_class.items())},
       "display_filter_policy":"A small stopword list is used for comparative display only; it does not change the training pipeline and retains negations.",
       "interpretation":"Common terms may reflect event/source artifacts. Token/length summaries describe training inputs, not classifier quality."}
    if vocabulary is not None:
        total=sum(len(t) for t in regex_tokens);unknown=sum(token not in vocabulary for text in regex_tokens for token in text)
        result["inherited_bilstm_vocabulary"]={"size":len(vocabulary),"tokens":total,"unknown_tokens":unknown,
            "unknown_fraction":unknown/total if total else 0,
            "interpretation":"Retrospective coverage of the copied project-1 screening vocabulary; not a newly fitted vocabulary"}
    if tokenizer is not None:
        token_lengths=[]
        for start in range(0,len(texts),256):
            batch=tokenizer(texts[start:start+256],truncation=False,padding=False,add_special_tokens=True,return_attention_mask=False)
            token_lengths.extend(len(ids) for ids in batch["input_ids"])
        result["lengths"]["distilbert_tokens_including_special"]=describe(token_lengths)
        result["length_histograms"]["distilbert_tokens_including_special"]=[{"value":key,"count":value} for key,value in sorted(Counter(token_lengths).items())]
        result["distilbert_coverage"]=[{"limit":limit,"above_limit":sum(x>limit for x in token_lengths),
            "fraction":sum(x>limit for x in token_lengths)/len(token_lengths)} for limit in (64,128,256,512)]
        result["distilbert_truncation_by_class"]=[{"label":label,"records":sum(r["label"]==label for r in records),
            "above_128":sum(n>128 and r["label"]==label for r,n in zip(records,token_lengths))}
            for label in sorted({r["label"] for r in records})]
    if include_examples:
        chosen=sorted(records,key=lambda r:hashlib.sha256(r["record_id"].encode()).hexdigest())[:5]
        result["private_redacted_examples"]=[{"record_ref":hashlib.sha256(r["record_id"].encode()).hexdigest()[:16],
            "label":r["label"],"source":r["source"],"canonical_text":redact(r["text"][:600])} for r in chosen]
        result["example_warning"]="Automatic redaction is incomplete; manually review before sharing."
    return result
def write_csv(path,items):
    items=list(items)
    if not items:return
    with path.open("x",encoding="utf-8",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(items[0]));writer.writeheader();writer.writerows(items)
def build_profiles(root,tokenizer_dir=None,include_examples=False,prepared_root=None,datasets=None):
    root=Path(root).resolve()
    prepared=Path(prepared_root).resolve() if prepared_root else root/"data/processed"
    prepared.relative_to(root)
    inherited=prepared==(root/"data/processed")
    selected=tuple(datasets) if datasets is not None else DATASETS
    if not selected or len(set(selected))!=len(selected) or set(selected)-set(DATASETS):raise ValueError("Invalid dataset selection")
    config=json.loads((root/"configs/training.json").read_text())
    source={};quality={};canonical={}
    for dataset in selected:
        directory=prepared/dataset;quality[dataset]=verified_bundle(directory);canonical[dataset]=rows(directory/"canonical.csv")
        for name in ["canonical.csv","quality.json","split_manifest.csv","label_map.json"]:
            path=directory/name;source[path.relative_to(root).as_posix()]=digest(path)
    tokenizer=None
    if tokenizer_dir:
        tokenizer_dir=Path(tokenizer_dir).resolve();tokenizer_dir.relative_to(root)
        manifest=json.loads((tokenizer_dir/"manifest.json").read_text())
        if manifest["revision"]!="12040accade4e8a0f71eabdb258fecc2e7e948be":raise ValueError("Unexpected tokenizer revision")
        for item in manifest["files"]:
            if item["file"] in {"config.json","tokenizer.json","tokenizer_config.json","vocab.txt"} and digest(tokenizer_dir/item["file"])!=item["sha256"]:
                raise ValueError("Tokenizer asset integrity mismatch")
        os.environ["HF_HUB_OFFLINE"]="1";os.environ["TRANSFORMERS_OFFLINE"]="1";os.environ["HF_HUB_DISABLE_TELEMETRY"]="1"
        os.environ["HF_HOME"]=str(root/".tmp/huggingface")
        from transformers import AutoTokenizer
        tokenizer=AutoTokenizer.from_pretrained(str(tokenizer_dir),local_files_only=True,trust_remote_code=False)
        source[(tokenizer_dir/"manifest.json").relative_to(root).as_posix()]=digest(tokenizer_dir/"manifest.json")
    profile={"schema_version":1,"created_at_utc":datetime.now(timezone.utc).isoformat(),
             "analysis_kind":("Retrospective EDA of inherited prepared inputs" if inherited else "Prospective EDA of revised prepared inputs before model fitting"),
             "prepared_root":prepared.relative_to(root).as_posix(),
             "model_decision_partition":"eligible training records only",
             "source_sha256":source,"datasets":{},"text_tasks":{}}
    if "dataco" in canonical:profile["datasets"]["dataco"]=dataco_profile(canonical["dataco"],config["ml"])
    india=[r for r in canonical.get("india_nepal",[]) if r["split"]=="train" and truth(r["eligible"])]
    for task in sorted({r["task"] for r in india}):
        records=[{"record_id":r["record_id"],"group_id":r["group_id"],"split":"train","text":r["text"],"label":r["label"],"source":r["collection"]} for r in india if r["task"]==task]
        profile["text_tasks"]["india_nepal/"+task]=text_profile(records,task,tokenizer,include_examples=include_examples)
    crisis={r["tweet_id"]:r for r in canonical.get("crisismmd",[])}
    manifest=rows(prepared/"crisismmd/split_manifest.csv") if "crisismmd" in canonical else []
    vocab_path=root/"artifacts/neural/main/screening/main/vocabulary.json"
    vocabulary=json.loads(vocab_path.read_text()) if inherited and vocab_path.exists() else None
    if vocabulary is not None:source[vocab_path.relative_to(root).as_posix()]=digest(vocab_path)
    for task in (("informative","humanitarian") if "crisismmd" in canonical else ()):
        entries=[r for r in manifest if r["task"]==task and r["view"]=="shared" and r["split"]=="train" and truth(r["eligible"])]
        if len({r["record_id"] for r in entries})!=len(entries):raise ValueError("Repeated shared-view training IDs")
        records=[{"record_id":r["record_id"],"group_id":r["group_id"],"split":"train","text":crisis[r["record_id"]]["text_normalized"],
                  "label":r["label"],"source":crisis[r["record_id"]]["event_name"]} for r in entries]
        profile["text_tasks"]["crisismmd/"+task]=text_profile(records,task,tokenizer,vocabulary if task=="informative" else None,include_examples)
    profile["preparation_controls"]={dataset:{"pipeline_version":quality[dataset].get("pipeline_version"),
          "invariants":quality[dataset].get("invariants"),"limitations":quality[dataset].get("limitations")}
          for dataset in selected}
    profile["normalization_demonstration"]={"kind":"synthetic, not an observed corpus record",
         "raw":"  Flood &amp; rescue\n assistance   is NOT available.  ","normalized":minimal_clean("  Flood &amp; rescue\n assistance   is NOT available.  ")}
    return profile
def export_profiles(profile,output):
    output=Path(output)
    if output.exists():raise FileExistsError("Do not overwrite an EDA run: "+str(output))
    output.mkdir(parents=True)
    (output/"dataset-profiles.json").write_text(json.dumps(profile,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    data=profile["datasets"].get("dataco")
    balance=[]
    if data is not None:
        write_csv(output/"dataco-numeric-summary.csv",({"feature":k,**v} for k,v in data["numeric_summary"].items()))
        write_csv(output/"dataco-categorical-late-rates.csv",data["categorical_late_rates"])
        write_csv(output/"dataco-numeric-correlations.csv",data["numeric_correlations"])
        balance=[{"task":"dataco/shipment_late_risk",**r} for r in data["class_balance"]]
    for task,result in profile["text_tasks"].items():balance.extend({"task":task,**r} for r in result["class_balance"])
    write_csv(output/"training-class-balance.csv",balance)
    length=[{"task":task,"representation":representation,**stats}
            for task,result in profile["text_tasks"].items() for representation,stats in result["lengths"].items()]
    write_csv(output/"text-length-summary.csv",length)
    lines=["# Dataset EDA: data understanding and preparation","",profile["analysis_kind"],
           "Prepared input: "+profile.get("prepared_root","data/processed"),"Partition: eligible training records only.",
           "No models were fitted and no final-test scores were computed.",""]
    if data is not None:
        lines += ["## DataCo",f"Eligible training orders: {data['records']}.",
                  "Outliers are descriptive flags; no automatic removal.","",
                  "| Feature | Count | Median | p95 | Missing/invalid | Tukey flags |",
                  "|---|---:|---:|---:|---:|---:|"]
        for feature,stats in data["numeric_summary"].items():
            lines.append(f"| {feature} | {stats['count']} | {stats.get('median')} | {stats.get('p95')} | {stats['missing_or_invalid']} | {stats.get('outside_tukey_fences')} |")
    lines+=["","## Text tasks",""]
    for task,result in profile["text_tasks"].items():
        lines.extend(["### "+task,f"Eligible training rows: {result['records']}; groups: {result['groups']}.","",
            "| Label | Count | Percent |","|---|---:|---:|"])
        for row in result["class_balance"]:lines.append(f"| {row['label']} | {row['count']} | {row['percent']:.2f} |")
        for name,stats in result["lengths"].items():lines.append(f"- {name}: median {stats.get('median')}, p95 {stats.get('p95')}, p99 {stats.get('p99')}, max {stats.get('max')}.")
        for row in result.get("distilbert_coverage",[]):lines.append(f"- True DistilBERT length > {row['limit']}: {row['above_limit']} ({100*row['fraction']:.2f}%).")
        if "inherited_bilstm_vocabulary" in result:lines.append("- Existing BiLSTM vocabulary coverage is retrospective; see JSON.")
        lines.append("")
    lines+=["## Decisions pending","",
      "Review prediction-time feature availability, correlated feature groups, rare-class support, source/event effects and token coverage.",
      "Do not declare settings optimal, remove difficult labels or change final-test membership from these summaries alone.",
      "A revised preprocessing protocol and bounded comparisons require review before fresh training.","",
      "Charts are generated by the separate plotting step once its isolated dependencies are approved."]
    (output/"EDA_Review.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    (output/"completion.json").write_text(json.dumps({"created_at_utc":datetime.now(timezone.utc).isoformat(),
         "kind":"eda_statistics_only","model_training":False,"test_scoring":False,
         "file_sha256":{p.name:digest(p) for p in output.iterdir() if p.is_file()}},indent=2)+"\n",encoding="utf-8")
