"""Bounded train/development text diagnostics; candidates are not deduplication decisions."""
from __future__ import annotations
from collections import Counter,defaultdict
import hashlib
import re
import numpy as np
from sklearn import config_context
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score,classification_report,f1_score
from sklearn.neighbors import NearestNeighbors
from .india_nepal import clean_text,text_key


def template_signature(text,minimum_lexical_tokens=5):
    """Normalize mechanical variation, preserving all lexical place/event words."""
    value=clean_text(text).casefold()
    value=re.sub(r"^rt\s+","",value)
    value=re.sub(r"https?://\S+|www\.\S+"," <url> ",value)
    value=re.sub(r"(?<!\w)@\w+"," <user> ",value)
    value=re.sub(r"(?<!\w)\d+(?:[.,]\d+)*(?!\w)"," <number> ",value)
    value=" ".join(value.split())
    lexical=re.findall(r"[^\W\d_]+",re.sub(r"<(?:url|user|number)>","",value),flags=re.UNICODE)
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if len(lexical)>=minimum_lexical_tokens else ""


def deterministic_sample_indexes(identifiers,maximum=1500,seed=42):
    if maximum<1 or len(identifiers)!=len(set(identifiers)):
        raise ValueError("A positive cap and unique record IDs are required")
    ranked=sorted(range(len(identifiers)),
                  key=lambda i:hashlib.sha256(f"{seed}:{identifiers[i]}".encode()).hexdigest())
    return ranked[:maximum]


def template_candidates(train,dev):
    groups=defaultdict(list)
    for i,text in enumerate(train["texts"]):
        signature=template_signature(text)
        if signature:
            groups[signature].append(i)
    candidates=[]
    eligible_dev=0
    for i,text in enumerate(dev["texts"]):
        signature=template_signature(text)
        if signature:
            eligible_dev+=1
        matches=groups.get(signature,[])
        if not matches:
            continue
        # Exact matches are reported separately; this detector targets mechanical variants.
        variants=[j for j in matches if text_key(train["texts"][j])!=text_key(text)]
        if variants:
            first=min(variants,key=lambda j:train["ids"][j])
            candidates.append({
                "dev_record_id":dev["ids"][i],"train_record_id":train["ids"][first],
                "signature_sha256":signature,"training_group_size":len(matches),
                "distinct_text_training_matches":len(variants),
                "dev_label":dev["labels"][i],"train_label":train["labels"][first],
                "labels_agree":dev["labels"][i]==train["labels"][first],
            })
    return candidates,{
        "training_template_eligible_rows":sum(len(v) for v in groups.values()),
        "training_signature_groups":len(groups),
        "training_repeated_signature_groups":sum(len(v)>1 for v in groups.values()),
        "training_rows_in_repeated_signature_groups":sum(len(v) for v in groups.values() if len(v)>1),
        "dev_template_eligible_rows":eligible_dev,"dev_candidate_rows":len(candidates),
        "candidate_fraction_all_dev":len(candidates)/len(dev["ids"]) if dev["ids"] else None,
    }


def near_candidates(train,dev,*,maximum_queries=1500,seed=42,threshold=0.9,
                    maximum_features=30000,batch_size=32,maximum_chars=2000):
    """Training-fitted char TF-IDF; nearest query batches bound distance-matrix size."""
    if not train["texts"] or not dev["texts"] or not 0<=threshold<=1:
        raise ValueError("Nonempty partitions and a valid threshold are required")
    if batch_size<1 or maximum_features<1 or maximum_chars<1:
        raise ValueError("Resource bounds must be positive")
    selected=deterministic_sample_indexes(dev["ids"],maximum_queries,seed)
    vectorizer=TfidfVectorizer(analyzer="char_wb",ngram_range=(3,5),min_df=2,
                              max_features=maximum_features,dtype=np.float32,norm="l2")
    training=[text[:maximum_chars] for text in train["texts"]]
    queries=[dev["texts"][i][:maximum_chars] for i in selected]
    try:
        matrix=vectorizer.fit_transform(training)
    except ValueError as error:
        raise ValueError("Character vocabulary could not be fitted on training data") from error
    engine=NearestNeighbors(n_neighbors=1,metric="cosine",algorithm="brute",n_jobs=2).fit(matrix)
    neighbors=[]
    with config_context(working_memory=128):
        for start in range(0,len(selected),batch_size):
            query=vectorizer.transform(queries[start:start+batch_size])
            distances,indexes=engine.kneighbors(query)
            for offset,(distance,index) in enumerate(zip(distances[:,0],indexes[:,0])):
                i=selected[start+offset]
                j=int(index)
                similarity=float(np.clip(1-float(distance),0,1))
                neighbors.append({
                    "dev_record_id":dev["ids"][i],"train_record_id":train["ids"][j],
                    "cosine_similarity":similarity,"candidate":similarity>=threshold,
                    "exact_normalized_text":text_key(dev["texts"][i])==text_key(train["texts"][j]),
                    "dev_label":dev["labels"][i],"train_label":train["labels"][j],
                    "labels_agree":dev["labels"][i]==train["labels"][j],
                })
    similarities=np.array([row["cosine_similarity"] for row in neighbors])
    candidates=[row for row in neighbors if row["candidate"]]
    summary={
        "method":"training-fitted char_wb TF-IDF 3-5 grams, cosine nearest neighbor",
        "threshold":threshold,"seed":seed,"query_cap":maximum_queries,
        "query_count":len(neighbors),"training_rows":len(train["ids"]),
        "candidate_rows":len(candidates),
        "candidate_fraction_sample":len(candidates)/len(neighbors),
        "exact_match_rows_sample":sum(row["exact_normalized_text"] for row in neighbors),
        "nearest_cosine_median":float(np.median(similarities)),
        "nearest_cosine_p95":float(np.percentile(similarities,95)),
        "vocabulary_features":len(vectorizer.vocabulary_),
        "maximum_features":maximum_features,"batch_size":batch_size,"maximum_chars":maximum_chars,
        "training_rows_truncated":sum(len(t)>maximum_chars for t in train["texts"]),
        "query_rows_truncated":sum(len(t)>maximum_chars for t in
                                    (dev["texts"][i] for i in selected)),
        "csr_matrix_storage_bytes":matrix.data.nbytes+matrix.indices.nbytes+matrix.indptr.nbytes,
        "storage_note":"CSR storage only; excludes vocabulary, solver workspace, and process memory",
        "sampling_note":"Deterministic hash sample; candidate rate is diagnostic, not an independent-generalization estimate",
    }
    return neighbors,summary


def prediction_metrics(predictions,classes):
    if not predictions:
        return {"records":0,"accuracy":None,"macro_f1_global_classes":None,
                "macro_f1_supported_classes":None,"label_counts":{}}
    actual=[row["actual_label"] for row in predictions]
    predicted=[row["predicted_label"] for row in predictions]
    supported=sorted(set(actual))
    return {
        "records":len(predictions),"accuracy":float(accuracy_score(actual,predicted)),
        "macro_f1_global_classes":float(f1_score(actual,predicted,labels=classes,
                                                average="macro",zero_division=0)),
        "macro_f1_supported_classes":float(f1_score(actual,predicted,labels=supported,
                                                   average="macro",zero_division=0)),
        "label_counts":dict(Counter(actual)),
        "classification_report":classification_report(actual,predicted,labels=classes,
                                                      output_dict=True,zero_division=0),
        "interpretation":"Saved validation predictions only; no model retraining or domain-held-out claim",
    }


def grouped_prediction_metrics(predictions,metadata,field,classes):
    groups=defaultdict(list)
    for row in predictions:
        if row["record_id"] not in metadata:
            raise ValueError("Prediction record is missing source metadata")
        groups[str(metadata[row["record_id"]].get(field,"UNKNOWN"))].append(row)
    return {name:prediction_metrics(rows,classes) for name,rows in sorted(groups.items())}


def subset_prediction_metrics(predictions,template_rows,neighbors,classes):
    template_ids={r["dev_record_id"] for r in template_rows}
    sampled_ids={r["dev_record_id"] for r in neighbors}
    near_ids={r["dev_record_id"] for r in neighbors if r["candidate"]}
    subsets={
        "all_validation":predictions,
        "template_candidates":[r for r in predictions if r["record_id"] in template_ids],
        "no_template_candidate_detected":[r for r in predictions if r["record_id"] not in template_ids],
        "sampled_near_candidates":[r for r in predictions if r["record_id"] in near_ids],
        "sampled_no_near_candidate_detected":[r for r in predictions
                 if r["record_id"] in sampled_ids-near_ids],
        "sampled_neither_detector_flagged":[r for r in predictions
                 if r["record_id"] in sampled_ids-near_ids-template_ids],
    }
    return {name:prediction_metrics(rows,classes) for name,rows in subsets.items()}
