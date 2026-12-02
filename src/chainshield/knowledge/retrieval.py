"""Validated filtered ranking over a verified release; no fallback backend."""
from __future__ import annotations
import numpy as np
from .schemas import IngestionError

def validate_request(query,backend,variant,top_k,filters,known_documents):
    if not isinstance(query,str) or not query.strip() or len(query)>2000:
        raise IngestionError("INPUT_QUERY","Query must be nonempty text of at most 2000 characters")
    if any(ord(c)<32 and c not in "\r\n\t" for c in query):
        raise IngestionError("INPUT_QUERY","Query contains unsupported control characters")
    if backend not in ("dense","lexical","hybrid"):
        raise IngestionError("INPUT_BACKEND","Choose dense, lexical or hybrid explicitly")
    if type(variant) is not int or variant not in (160,220):
        raise IngestionError("INPUT_VARIANT","Choose the 160 or 220 research candidate")
    if type(top_k) is not int or not 1<=top_k<=10:
        raise IngestionError("INPUT_TOP_K","top_k must be an integer from 1 to 10")
    filters={} if filters is None else filters
    if not isinstance(filters,dict) or set(filters)-{"document_id","source_kind"}:
        raise IngestionError("INPUT_FILTER","Only document_id/source_kind filters are supported")
    normalized={}
    for key,value in filters.items():
        values=[value] if isinstance(value,str) else value
        if not isinstance(values,list) or not values or any(not isinstance(v,str) or not v for v in values):
            raise IngestionError("INPUT_FILTER","Filter values must be nonempty strings or lists of strings")
        allowed=set(known_documents) if key=="document_id" else {"project_record","project_design","public_operational_guidance"}
        if set(values)-allowed:
            raise IngestionError("INPUT_FILTER","Filter value is not in this release")
        normalized[key]=set(values)
    return query.strip(),normalized

def rank(bundle,query,backend,top_k,filters,encoder=None):
    chunks=bundle["chunks"]
    eligible=[i for i,c in enumerate(chunks) if all(c[k] in values for k,values in filters.items())]
    if not eligible:return [],"no_matching_documents"
    if backend=="dense":
        if encoder is None:raise IngestionError("RETRIEVAL_ENCODER","Dense retrieval needs the pinned encoder")
        if callable(encoder):encoder=encoder()
        # LocalEmbeddingModel checks token length before forwarding to the model.
        if encoder.token_count(query)>encoder.max_tokens:
            raise IngestionError("INPUT_QUERY_TOKENS","Dense query exceeds 256 tokens; no truncation")
        vector=encoder.encode([query])
        scores,ids=bundle["index"].search(vector,len(chunks))
        by_row={int(i):float(s) for i,s in zip(ids[0],scores[0]) if int(i)>=0}
    else:
        q=bundle["vectorizer"].transform([query])
        if not q.nnz:return [],"no_lexical_match"
        scores=(bundle["lexical_matrix"]@q.T).toarray().ravel()
        by_row={int(i):float(s) for i,s in enumerate(scores)}
        eligible=[i for i in eligible if by_row[i]>0]
    ordered=sorted(eligible,key=lambda i:(-by_row[i],chunks[i]["chunk_id"]))[:top_k]
    if any(not np.isfinite(by_row[i]) for i in ordered):
        raise IngestionError("RETRIEVAL_SCORE","Nonfinite retrieval score")
    return [(i,by_row[i]) for i in ordered],"candidate_evidence" if ordered else "no_lexical_match"
