"""Semantic+lexical rank fusion, explicit source roles and bounded context diversity."""
from __future__ import annotations
import hashlib,json,re
from copy import deepcopy
from .schemas import IngestionError,contained
from .retrieval import rank
CONFIG="configs/knowledge/retrieval-improvement.v1.json"
STRATEGIES={"fusion":{"scope_routing":False,"max_per_context":0},
            "fusion_diverse":{"scope_routing":False,"max_per_context":2},
            "scoped_fusion":{"scope_routing":True,"max_per_context":0},
            "scoped_diverse":{"scope_routing":True,"max_per_context":2}}
STRATEGIES.update({
    "scoped_dense2":{"scope_routing":True,"max_per_context":0,"dense_weight":2.0},
    "scoped_dense4":{"scope_routing":True,"max_per_context":0,"dense_weight":4.0},
    "scoped_dense6":{"scope_routing":True,"max_per_context":0,"dense_weight":6.0},
    "scoped_dense4_diverse3":{"scope_routing":True,"max_per_context":3,"dense_weight":4.0}
})
SCOPES={"auto","mixed","project_policy","operational_guidance"}
def load_config(root):
    raw=contained(root,CONFIG).read_bytes();config=json.loads(raw.decode("utf-8"))
    if config.get("mode")!="explicit_hybrid_retrieval_repair" or config.get("strategies")!=STRATEGIES or config.get("candidate_pool_per_branch")!=40 or config.get("rrf_constant")!=60:raise IngestionError("HYBRID_CONFIG","Unexpected reviewed hybrid configuration")
    if config.get("generation_enabled") is not False or config.get("network_allowed") is not False:raise IngestionError("HYBRID_CONFIG","Hybrid retrieval is offline research only")
    if config.get("selected_strategy") not in {None,*STRATEGIES}:raise IngestionError("HYBRID_CONFIG","Unknown selected strategy")
    if hashlib.sha256(contained(root,"artifacts/knowledge/retrieval-v2/release.json").read_bytes()).hexdigest()!=config["release_sha256"]:raise IngestionError("HYBRID_RELEASE","Expanded release binding differs")
    return config,hashlib.sha256(raw).hexdigest()
def infer_scope(query):
    text=query.lower()
    operational=bool(re.search(r"\b(flood|earthquake|preparedness|warehouse|warehousing|inventory|transport|carrier|procurement|stock|evacuation)\b",text))
    technical=bool(re.search(r"\b(dataco|crisismmd|classifier|calibrat\w*|logistic|xgboost|bilstm|distilbert|model|confidence|threshold|argmax|prediction|citation|chunk)\b",text))
    domain_policy=bool(re.search(r"eligib|supported|label",text) and re.search(r"disaster|classif|type",text))
    if technical or domain_policy:
        return "project_policy","model_or_domain_policy_vocabulary"
    if "shipment" in text and re.search(r"risk|score|probability|affect|exposure|caus",text):
        return "project_policy","shipment_model_or_exposure_boundary"
    if re.search(r"order|knowledge\s*base",text) and re.search(r"calculat|predict|probability|risk",text):
        return "project_policy","prediction_service_boundary"
    if re.search(r"\bproject\b",text):
        return ("mixed","mixed_project_and_operational_context") if operational else ("project_policy","project_procedure_context")
    if operational:
        return "operational_guidance","operational_guidance_vocabulary"
    return "mixed","ambiguous_no_hard_role_preference"
def role_filters(filters,scope):
    result={k:set(v) for k,v in filters.items()}
    role={"project_policy":{"project_record","project_design"},"operational_guidance":{"public_operational_guidance"}}.get(scope)
    if role is not None:result["source_kind"]=result.get("source_kind",role)&role
    return result
def context_group(chunk):
    page=chunk.get("pdf_page")
    return chunk["document_id"]+("#pdf"+str(page) if page is not None else "")
def hazard_context(chunk):
    page=chunk.get("pdf_page")
    sections=(chunk.get("context_dependencies") or {}).get("hazard_sections",{})
    return {name for name,pages in sections.items() if page in pages}

def context_candidates(chunks,query,filters,enabled):
    hazards={word for word in ("earthquake","flood") if re.search(r"\b"+word+r"s?\b",query.lower())}
    if not enabled or len(hazards)!=1:return filters,set(),{"hazard_context_filter":False}
    wanted=next(iter(hazards))
    compatible={c["chunk_id"] for c in chunks if not hazard_context(c) or wanted in hazard_context(c)}
    updated={k:set(v) for k,v in filters.items()}
    updated["chunk_id"]=updated.get("chunk_id",compatible)&compatible
    prefer=bool(re.search(r"prepar|household|evacuat|flood\s+risks|earthquake\s+safety",query.lower()))
    preferred={i for i,c in enumerate(chunks) if wanted in hazard_context(c)} if prefer else set()
    return updated,preferred,{"hazard_context_filter":True,"requested_hazard":wanted,
                             "contradictory_section_chunks_excluded":len(chunks)-len(compatible),
                             "specialized_preparedness_context_preferred":prefer,
                             "hazard_inference_is_verified":False}

def policy_context_preference(chunks,query,scope):
    text=query.lower()
    if scope!="project_policy":return set(),{"policy_context_preference":False}
    linkage=bool(re.search(r"shipment|order|disaster|incident|report",text) and re.search(r"caus|exposure|matching|affect|link",text))
    capability=bool(re.search(r"order|prediction|knowledge\s*base|retrieved",text) and re.search(r"calculat|replace",text))
    if not linkage and not capability:return set(),{"policy_context_preference":False}
    titles=r"no invented numbers|outcomes|factual boundary|support and exposure" if linkage else r"no invented numbers|failure behavior|planned service layers"
    preferred={i for i,c in enumerate(chunks) if c["source_kind"] in {"project_record","project_design"} and re.search(titles," / ".join(c.get("section_path",[])).lower())}
    return preferred,{"policy_context_preference":True,"policy_context_type":"linkage_boundary" if linkage else "prediction_service_boundary",
                      "policy_sections_in_corpus":len(preferred),"policy_selection_is_semantic_proof":False}

def fuse(dense,lexical,chunks,constant=60,max_per_context=0,top_k=5,dense_weight=1.0,preferred_rows=None):
    values={};components={}
    for name,branch in [("dense",dense),("lexical",lexical)]:
        for position,(row,score) in enumerate(branch,1):
            values[row]=values.get(row,0.)+(dense_weight if name=="dense" else 1.0)/(constant+position)
            components.setdefault(row,{})[name]={"rank":position,"raw_score":score}
    preferred_rows=set() if preferred_rows is None else set(preferred_rows)
    ordered=sorted(values,key=lambda i:(i not in preferred_rows,-values[i],chunks[i]["chunk_id"]))
    selected=[];counts={};excluded=[]
    for row in ordered:
        group=context_group(chunks[row])
        if max_per_context and counts.get(group,0)>=max_per_context:
            excluded.append(row);continue
        selected.append((row,values[row]));counts[group]=counts.get(group,0)+1
        if len(selected)>=top_k:break
    return selected,components,excluded
def hybrid_rank(bundle,query,top_k,filters,encoder,config,*,strategy=None,source_scope="auto"):
    if not isinstance(source_scope,str) or source_scope not in SCOPES:raise IngestionError("INPUT_SOURCE_SCOPE","Choose auto, mixed, project_policy or operational_guidance")
    strategy=config.get("selected_strategy") if strategy is None else strategy
    if not isinstance(strategy,str) or strategy not in STRATEGIES:raise IngestionError("INPUT_HYBRID_STRATEGY","No development-accepted hybrid strategy selected; specify a reviewed experiment strategy")
    rules=STRATEGIES[strategy]
    inferred,reason=infer_scope(query)
    # Explicit caller scope always applies; automatic routing only in scoped candidates.
    effective=(inferred if rules["scope_routing"] else "mixed") if source_scope=="auto" else source_scope
    scoped=role_filters(filters,effective)
    count=sum(all(c[k] in values for k,values in scoped.items()) for c in bundle["chunks"])
    metadata={"strategy":strategy,"requested_source_scope":source_scope,"effective_source_scope":effective,
              "scope_selection":"heuristic" if source_scope=="auto" else "caller_explicit",
              "scope_reason":reason if source_scope=="auto" else "explicit_role_intersected_with_filters",
              "scope_is_semantic_verification":False,"eligible_chunks":count,"candidate_pool_per_branch":40,
              "rrf_constant":60,"max_per_context":rules["max_per_context"],"dense_weight":rules.get("dense_weight",1.0),
              "no_factual_support_probability":True,"fallback_backend_used":False}
    if not count:return [],"no_matching_documents",metadata,{}
    scoped,preferred,context_meta=context_candidates(bundle["chunks"],query,scoped,
        rules["scope_routing"] and effective=="operational_guidance")
    metadata.update(context_meta)
    policy_preferred,policy_meta=policy_context_preference(bundle["chunks"],query,effective)
    if rules["scope_routing"]:
        preferred=preferred|policy_preferred
        metadata.update(policy_meta)
    metadata["eligible_chunks"]=sum(all(c[k] in values for k,values in scoped.items()) for c in bundle["chunks"])
    dense,dstate=rank(bundle,query,"dense",40,scoped,encoder)
    lexical,lstate=rank(bundle,query,"lexical",40,scoped,None)
    if preferred:
        dense=sorted(dense,key=lambda value:value[0] not in preferred)
        lexical=sorted(lexical,key=lambda value:value[0] not in preferred)
    selected,components,excluded=fuse(dense,lexical,bundle["chunks"],max_per_context=rules["max_per_context"],top_k=top_k,dense_weight=rules.get("dense_weight",1.0),preferred_rows=preferred)
    metadata.update(metadata_context_priority_before_fused_score=bool(preferred),dense_candidates=len(dense),lexical_candidates=len(lexical),lexical_state=lstate,
                    diversity_candidates_skipped=len(excluded),both_branches_explicit=True)
    return selected,"candidate_evidence" if selected else "no_candidate_evidence",metadata,components
