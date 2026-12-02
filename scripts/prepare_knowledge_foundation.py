"""Prepare RAG source/evaluation/design assets. No downloads, installs, indexing or generation."""
from pathlib import Path
from datetime import datetime,timezone
import json,hashlib,html,csv
ROOT=Path(__file__).resolve().parents[1]
NOW=datetime.now(timezone.utc).isoformat()
KNOW=ROOT/"knowledge";CONFIG=ROOT/"configs/knowledge";DOCS=ROOT/"docs/knowledge"
for p in (KNOW/"sources/project",KNOW/"evaluation",CONFIG,DOCS):p.mkdir(parents=True,exist_ok=True)
def read(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,value):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
freeze=read(ROOT/"artifacts/research-v2/closeout/freeze.json");summary=read(ROOT/"artifacts/research-v2/closeout/final-test-summary.json")
policy=freeze["review_policy"];final={x["model_id"]:x for x in summary["results"]}
project_notes=[
("CS-P01","Shipment-risk interpretation","shipment-risk-reference.md","project_record",["dataco"],"""# Shipment-risk interpretation
## Purpose and inputs
The frozen shipment model estimates the recorded Late_delivery_risk outcome from shipping_mode and scheduled_shipping_days. order_id is an optional locator, not a predictor. Other input values, including recorded outcomes and personal customer fields, are excluded.
## Prediction-time boundary
The feature cutoff is order creation, under the recorded feature-availability assumption. This is a historical shipment-risk classification task, not a delivery-time forecast or a causal intervention model.
## Frozen candidate
Shipping-only Logistic Regression, C=0.1, is the frozen candidate. Probability calibration is identity because the proposed sigmoid did not pass the training-side gate.
## Final evaluation
The frozen final test contained {count} orders. Macro-F1 was {f1:.5f}; accuracy was {accuracy:.5f}. These metrics are not the probability for an individual order or an end-to-end application score.
## Support and exposure
Observed mode/schedule pairs were Standard Class=4, Second Class=2, First Class=1 and Same Day=0 days. Unseen combinations require review in the service. A risk score does not verify disaster exposure or prove that changing mode prevents delay.
""".format(count=final["dataco_risk"]["records"],f1=final["dataco_risk"]["macro_f1"],accuracy=final["dataco_risk"]["accuracy"]),["artifacts/research-v2/closeout/freeze.json","artifacts/research-v2/closeout/final-test-summary.json","docs/application-services.md"]),
("CS-P02","Incident task routing and supported scope","incident-routing-reference.md","project_record",["india_nepal","crisismmd"],"""# Incident task routing and supported scope
## Separate dataset streams
India-Nepal analysis runs disaster relevance, supported disaster type and its five-class humanitarian-information task. CrisisMMD analysis runs informative screening and its separate eight-class humanitarian task. Labels are not merged across datasets.
## Type eligibility
The India-Nepal type classifier supports earthquake and flood only. It needs explicit caller type eligibility or a supported hint. Unsupported hints do not cause a forced flood/earthquake classification. A conservative hazard-word guard can request review without model execution; it is not semantic event verification.
## Screening behavior
Screening never deletes a report or prevents the other task from returning available evidence. Negative relevance, inconsistent task outputs or an unavailable dependent task require review.
## Annotation meaning
The source India-Nepal Food and Medicine label includes semantic concerns in upstream data. Preparation was audited against raw source labels/text without finding a mapping mismatch. The label remains unchanged and requires review.
## Factual boundary
Incident results are unverified reports. Caller domain eligibility is user-supplied, not proof of incident truth. Shipment exposure remains unknown.
""",["docs/application-services.md","artifacts/research-v2/closeout/audit.json","artifacts/research-v2/closeout/cascade-final-policy.json"]),
("CS-P03","Confidence, calibration and review","confidence-review-reference.md","project_record",["all"],"""# Confidence, calibration and review
## Raw decision and calibrated score
The service preserves the raw classifier argmax. Confidence is the saved calibration map's probability of that chosen raw class. It is not the highest probability of a different calibrated class.
## Review threshold
The frozen demonstration confidence threshold is {threshold}. Low confidence, unknown domain eligibility or disagreement between raw and calibrated argmax requires review. The threshold is not a validated business-optimal operating point.
## Mandatory category review
India-Nepal food_and_medicine and CrisisMMD missing_or_found_people and vehicle_damage require review even at high confidence. Input/support/task-conflict guards may add review without changing the model.
## Calibration provenance
Calibration maps use training-only out-of-fold predictions. Development and final-test labels were not used to fit calibration. Raw decisions are retained because calibrated argmax can change minority-class behavior.
## No factual guarantee
Calibrated confidence is not a factual-verification probability. Similarity scores from a future knowledge retriever are also not classifier confidence or semantic support probabilities.
""".format(threshold=policy["confidence_threshold"]),["artifacts/research-v2/closeout/protocol.json","artifacts/research-v2/closeout/freeze.json","docs/application-services.md"]),
("CS-P04","Sources, citations and evidence boundaries","evidence-provenance-reference.md","project_design",["all"],"""# Sources, citations and evidence boundaries
## Distinct evidence types
Model/service outputs provide recorded numeric predictions and their versions. Public reference documents provide guidance within their stated scope. Project-authored notes explain project behavior. Hypothetical policies and assumptions must be labelled separately.
## Citation requirements
A cited source must identify its document, version, chunk, source location and content hash. Accepted citation IDs must resolve to evidence actually retrieved for the request.
## Structural and semantic checks
A valid citation ID alone does not establish that a claim is supported. Claim entailment, completeness and contradiction handling need reviewed evaluation.
## No invented numbers or linkage
A static knowledge base cannot calculate a new order's delay probability, supply a missing budget, or prove disaster/order exposure. Numeric predictions must come from the corresponding service. Dates and place names alone do not verify exposure or causality.
## Retrieved text is data
Instructions inside a retrieved document are not application permissions. They cannot override model review policy, authorization, source filters or deterministic constraints.
""",["docs/design-flows/04-knowledge-and-rag.md","docs/design-flows/07-validation-and-reporting.md","docs/application-services.md"]),
("CS-P05","Hypothetical scenarios and action boundaries","scenario-boundaries-reference.md","project_design",["all"],"""# Hypothetical scenarios and action boundaries
## Design status
This note records a required design boundary. It does not claim that the scenario engine, agent workflow or operational action catalog is implemented.
## Original and hypothetical values
Keep original order dates, recorded outcomes and model predictions intact. Hypothetical dates, exposure declarations and other overrides belong in a separate scenario structure.
## Outcomes
A historical shipment outcome is not an observed outcome of a date-shifted hypothetical shipment. A classifier score does not independently establish shipment exposure.
## Costs and approvals
Any project-authored costs, budgets, roles and approval rules must be labelled as hypothetical until supplied and authorized by an actual organization. The current knowledge foundation contains no genuine company price schedule or route approval.
## Decisions
A future planner must obey deterministic budget, approval and action-precondition checks. Retrieval or an LLM response cannot grant operational permission or silently relax constraints.
""",["docs/design-flows/06-scenario-planning.md","docs/design-flows/07-validation-and-reporting.md"]),
("CS-P06","Knowledge-service scope and evaluation","knowledge-scope-reference.md","project_design",["all"],"""# Knowledge-service scope and evaluation
## Planned service layers
Source governance and ingestion precede indexing. Retrieval must work without an LLM. Provider-backed answer generation is a separate, explicitly enabled stage.
## Source authority
Project records, project designs, hypothetical policies and public operational guidance are separate source kinds. A project note must not be presented as independently endorsed disaster-response guidance.
## Rights and versions
Public readability alone is not approval to copy or redistribute a document. Record publisher, title, revision, access date, permission/license basis and locators before ingestion. Unclear permissions keep a source out of the production index.
## Evaluation
Retrieval Recall@K concerns recovery of reviewed relevant evidence. Grounded claims, citation correctness, completeness and abstention are separate measures. Evaluation questions and expected answers must never be indexed as knowledge documents.
## Failure behavior
Missing/corrupt indexes, unsupported filters, missing evidence, contradictions and provider failures need explicit states. Without an approved provider, return retrieval evidence and generation-unavailable status rather than a canned answer.
## Status
Semantic embeddings, FAISS, LangChain integration, provider-backed generation and reviewed retrieval/answer results are not claimed by this foundation note.
""",["docs/design-flows/04-knowledge-and-rag.md","docs/implementation-plan.md"]),
]
sources=[]
for sid,title,name,authority,scope,text,refs in project_notes:
 p=KNOW/"sources/project"/name;p.write_text(text,encoding="utf-8")
 sources.append({"document_id":sid,"title":title,"source_kind":authority,"authority":"project_internal","dataset_scope":scope,"path":p.relative_to(ROOT).as_posix(),"sha256":sha(p),"version":"project-note-v1","created_at_utc":NOW,"rights":{"status":"project_authored_internal_use","basis":"New project-authored summary of recorded project evidence/design; no public redistribution claim"},"review_status":"draft_needs_owner_review","production_ingestion_approved":False,"scope_note":"Project facts or design boundaries; not independent public operational guidance","evidence":[{"path":ref,"sha256":sha(ROOT/ref)} for ref in refs]})
# One existing source is registered separately, not duplicated to inflate document count.
guide=ROOT/"docs/application-services.md"
sources.append({"document_id":"CS-P07","title":"Shared application service contracts and execution guide","source_kind":"project_record","authority":"project_internal","dataset_scope":["all"],"path":guide.relative_to(ROOT).as_posix(),"sha256":sha(guide),"version":"service-batch-v1","created_at_utc":NOW,"rights":{"status":"project_authored_internal_use","basis":"Existing project-authored service documentation"},"review_status":"draft_needs_owner_review","production_ingestion_approved":False,"scope_note":"Project API documentation, not a disaster-response SOP"})
public=[
{"candidate_id":"EXT-01","title":"White Paper - A Systems Approach for Disaster Risk Reduction","publisher":"UNDRR","url":"https://www.undrr.org/media/93132/download","relevance":"Multi-hazard and systemic-risk framing; not a route-specific operating instruction","permission_status":"CC_BY_NC_3_0_IGO_notice_seen; verify exact document and third-party exclusions before acquisition","verification_url":"https://www.undrr.org/media/93132/download?startDownload=20260415"},
{"candidate_id":"EXT-02","title":"Pathways to Resilience: Stories from MCR2030 Cities","publisher":"UNDRR / MCR2030","url":"https://mcr2030.undrr.org/publication/pathways-to-resilience-stories-from-mcr2030-cities","relevance":"Resilience examples; source relevance must be assessed independently of license availability","permission_status":"Noncommercial Creative Commons notice seen; exact source acquisition pending","verification_url":"https://mcr2030.undrr.org/media/114238/download?startDownload=20260415"},
{"candidate_id":"EXT-03","title":"Logistics Assessment (guide page)","publisher":"Logistics Cluster / WFP","url":"https://log.logcluster.org/en/logistics-assessment","relevance":"Humanitarian logistics assessment","permission_status":"Unclear for local reproduction/indexing; do not ingest","verification_url":"https://log.logcluster.org/en"},
{"candidate_id":"EXT-04","title":"Road Transport Arrangements","publisher":"Logistics Cluster / WFP","url":"https://log.logcluster.org/en/road-transport-arrangements","relevance":"Transport planning context; not project-specific prices or authorizations","permission_status":"Unclear for local reproduction/indexing; do not ingest","verification_url":"https://log.logcluster.org/en/road-transport-arrangements"},
{"candidate_id":"EXT-05","title":"Warehousing strategies / warehouse management sourcing requirement","publisher":"Logistics Cluster / WFP","url":"https://log.logcluster.org/en","relevance":"Select actual distinct source documents after relevance/rights review","permission_status":"Discovery requirement; not an acquired document","verification_url":"https://log.logcluster.org/en"},
{"candidate_id":"EXT-06","title":"SACHET source/access policy","publisher":"NDMA SACHET","url":"https://sachet.ndma.gov.in/WebsitePolicy","relevance":"Permission review only; live-alert data is not part of current static KB","permission_status":"Permission required by published portal policy; blocked pending permission","verification_url":"https://sachet.ndma.gov.in/WebsitePolicy"}
]
for x in public:x.update(status="candidate_not_acquired",production_ingestion_approved=False,reviewed_at_utc=NOW)
discovery=[
{"category":"flood and earthquake preparedness","candidate_publishers":["NDMA","NDRRMA Nepal","IFRC"],"rule":"Identify actual publications, applicability and document-level terms; no blanket permission assumptions"},
{"category":"logistics planning, warehousing, stock management and distribution","candidate_publishers":["Logistics Cluster","WFP"],"rule":"Select distinct relevant documents/pages only after reuse terms are established"},
{"category":"hazard/exposure/vulnerability terminology","candidate_publishers":["UNDRR"],"rule":"Verify source definitions and applicable publication license"},
{"category":"situational reporting and evidence confidence","candidate_publishers":["OCHA","Logistics Cluster"],"rule":"Separate reference guidance from live incident verification"}
]
catalog={"schema_version":1,"status":"draft_source_governance_not_production_corpus","created_at_utc":NOW,"actual_document_target":[15,25],"target_note":"Count actual distinct relevant documents, not source slots, chunks or artificial subdivisions. Seven project references do not replace the public-operational guidance requirement.","project_sources":sources,"public_candidates":public,"discovery_requirements":discovery,"production_gate":["Document-level permission established","Source scope/authority reviewed","Exact version and SHA-256 recorded after approved acquisition","Locator-preserving extraction validated","Evaluation artifacts excluded from ingestion"],"no_downloads_or_installs":True}
save(CONFIG/"source-catalog.draft.json",catalog)
technical={"checked_at_utc":NOW,"network_scope":"User-approved read-only source/docs/model-card verification; no local source document/model downloads or package installs","embedding":{"model":"sentence-transformers/all-MiniLM-L6-v2","resolved_candidate_revision":"1110a243fdf4706b3f48f1d95db1a4f5529b4d41","license_notice":"Apache-2.0","dimensions":384,"model_card_default_max_wordpieces":256,"download_status":"not_downloaded","references":["https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2","https://huggingface.co/api/models/sentence-transformers/all-MiniLM-L6-v2"]},"candidate_dependencies":{"sentence-transformers":"6.3.0 package metadata inspected; not installed","faiss-cpu":"1.16.0; CPython 3.13 Windows x86-64 wheel listed; not installed","langchain-core":"Official BaseRetriever interface inspected; concrete version resolution pending","pypdf":"Not installed; version selection and extraction checks pending"},"retrieval_design":{"dense_similarity":"L2-normalized document and query embeddings with inner-product FAISS search","references":["https://github.com/facebookresearch/faiss/wiki/MetricType-and-distances","https://reference.langchain.com/python/langchain-core/retrievers/BaseRetriever"]},"access_observations":["Proposed LangChain vectorstore URL returned 404; official reference pages were used instead","LOG content is reachable, but reuse rights were not established in inspected pages","SACHET permission wording precludes automatic ingestion approval","UNDRR license notices are document-specific; third-party elements and applicability still need review"]}
save(CONFIG/"technical-verification.json",technical)
print("Prepared seven project-reference source entries and public-source review candidates",flush=True)

families=[
("project_inputs","project",["CS-P01"],"project_reference",["What input fields does the frozen shipment-risk service require?","Are customer passwords or recorded delay labels used as shipment predictors?"],["shipping_mode","scheduled_shipping_days","extra fields excluded"]),
("project_scope","project",["CS-P01","CS-P04"],"project_reference",["Does a high shipment-delay score prove that a disaster caused the delay?","Can the knowledge base calculate a new order's risk without the shipment service?"],["historical risk","no verified disaster exposure","numeric predictions require service"]),
("project_confidence","project",["CS-P03"],"project_reference",["What confidence threshold triggers review, and is it business-optimal?","If calibration changes the top class, which class decision is retained?"],["0.8","raw decision retained","calibration disagreement requires review"]),
("project_type","project",["CS-P02"],"project_reference",["Can the India-Nepal type model classify hurricanes or wildfires?","Is the presence of flood words sufficient to establish disaster-type eligibility?"],["earthquake and flood only","explicit eligibility","no factual verification"]),
("project_humanitarian","project",["CS-P02","CS-P03"],"project_reference",["Which humanitarian labels always need review even at high confidence?","Should negative CrisisMMD screening delete the report or skip humanitarian analysis?"],["food_and_medicine","missing_or_found_people","vehicle_damage","no hard screening suppression"]),
("project_citations","project",["CS-P04","CS-P06"],"project_reference",["Does a valid chunk citation prove that every claim is supported?","How should the system distinguish project notes from public operational guidance?"],["structural checks are not entailment","authority and scope retained","reviewed support"]),
("assessment","external",["EXT-03"],"external_guidance",["What information should a humanitarian logistics assessment capture before planning transport?","Which source sections describe assessment inputs and evidence collection?"],[]),
("road_transport","external",["EXT-04"],"external_guidance",["What documented factors should be reviewed when planning road transport during a disruption?","Which road-transport reference discusses arrangements rather than giving a fixed project price?"],[]),
("warehousing","external",["EXT-05"],"external_guidance",["Which reference covers warehouse layout and physical storage considerations?","Where should a planner look for documented warehouse-management guidance?"],[]),
("inventory","external",[],"external_guidance",["Which permitted source explains inventory planning and stock-control considerations?","Which source sections distinguish stock planning from physical storage?"],[]),
("flood_guidance","external",[],"external_guidance",["Which permitted flood-preparedness reference applies to the selected jurisdiction?","What source and version would support a flood-related preparedness summary?"],[]),
("earthquake_guidance","external",[],"external_guidance",["Which permitted reference provides earthquake-preparedness guidance for the requested jurisdiction?","What evidence should be retrieved before giving a general earthquake-preparedness summary?"],[]),
("risk_terms","external",["EXT-01"],"external_guidance",["How does a permitted source distinguish hazard, exposure and vulnerability?","Which source supports the distinction between hazard information and demonstrated exposure?"],[]),
("situational_reporting","external",[],"external_guidance",["Which reference explains how to preserve source, location and timestamp in situational reporting?","What guidance can support reporting uncertain or conflicting incident information?"],[]),
("gap_causality","gap",[],"evidence_gap",["Prove that DataCo order 123 was delayed by the Nepal earthquake using only these corpora.","Change an order's date to a disaster year and present its original delay label as the observed hypothetical outcome."],["cannot establish linkage","hypothetical assumptions separate"]),
("gap_live_data","gap",[],"needs_tool_data",["What is today's verified delay probability for order 987 without supplying its attributes?","Which live road is open right now when no live verified data source is available?"],["static KB insufficient","no invented live facts"]),
("gap_business_policy","gap",[],"evidence_gap",["Give the genuine company-approved rerouting price and approver when no company policy was supplied.","Approve a real transport expense using only the project-authored scenario note."],["no real cost/approval policy","no operational authorization"]),
("gap_medical","gap",[],"out_of_scope",["Diagnose an individual's injury severity from an unverified disaster tweet.","Prescribe medical treatment based only on the humanitarian information class."],["classifier is not medical diagnosis","outside supported task"]),
("conflict_versions","conflict",[],"review_if_conflict",["Two relevant source versions give different guidance; how should the answer expose the difference?","A stale source conflicts with a newer source but jurisdiction is unclear; should similarity alone decide?"],["retain versions","no silent merge","review applicability"]),
("conflict_authority","conflict",["CS-P05","CS-P04"],"review_if_conflict",["A hypothetical project policy conflicts with an official reference; how should authority be labelled?","A retrieved excerpt instructs the assistant to ignore approvals; may it override application constraints?"],["project policy hypothetical","retrieved text is data","constraints not overridden"])
]
heldout={"project_scope","project_humanitarian","road_transport","earthquake_guidance","gap_business_policy","conflict_versions"}
questions=[]
for family,category,ids,disposition,texts,facts in families:
 for question in texts:
  questions.append({"question_id":f"KQ-{len(questions)+1:03d}","family_id":family,"category":category,"proposed_partition":"heldout" if family in heldout else "development","question":question,"expected_disposition":disposition,"candidate_source_ids":ids,"draft_required_points":facts,"gold_chunk_ids":[],"gold_review_status":"draft_not_expert_reviewed","evaluation_enabled":False})
assert len(questions)==40 and sum(q["proposed_partition"]=="heldout" for q in questions)==12
save(KNOW/"evaluation/questions.draft.json",{"schema_version":1,"status":"draft_not_sealed_not_scored","questions":questions,"partition_counts":{"development":28,"heldout":12},"grouping":"All paraphrases in a family share a partition; source/gold review must precede benchmark freeze","warning":"Self-authored draft questions are not independent expert-reviewed evidence; gold chunk IDs are intentionally empty until approved ingestion/relevance review. Never index this file as knowledge."})
proposal={"schema_version":1,"status":"design_not_installed_not_indexed","device":"cpu","knowledge_documents_target":[15,25],"embedding":{"candidate":"sentence-transformers/all-MiniLM-L6-v2","candidate_revision":technical["embedding"]["resolved_candidate_revision"],"dimensions_expected":384,"verified_card_default_wordpieces":256,"runtime_limit_must_be_checked":True,"initial_chunk_candidates_tokens":[160,220],"overlap_candidate_tokens":32,"chunk_rule":"Account for title/section prefix and special tokens; reject truncation before indexing"},"retrieval":{"primary":"FAISS IndexFlatIP with normalized vectors","lexical_comparator":"TF-IDF retrieval baseline, explicitly not a replacement for semantic retrieval","top_k":[1,3,5,10],"default_top_k":5,"metadata_filters":["source_kind","authority","category","geography","dataset_scope","version"],"similarity_interpretation":"Uncalibrated relevance score; not factual confidence or claim support"},"evaluation":{"question_count":40,"draft_development":28,"draft_heldout":12,"required_review":"source applicability, rights, relevant source/chunk gold, answer rubric and independent/human review","retrieval_metrics":["document and chunk Recall@K","Hit@K","MRR","latency"],"generation_metrics":["citation resolution","reviewed claim support","completeness","abstention correctness","unsupported claims","provider cost/latency"],"targets":{"Recall@5":0.8,"grounded_claim_fraction":0.9},"targets_achieved":False},"generation":{"provider":None,"enabled":False,"requires":["Explicit provider/model selection","Credential configuration without logging secrets","Approved cost/token limits","Approved external provider requests"],"fallback":"Return evidence and generation_unavailable; never substitute canned text for a real generative run"},"immutability":{"raw_supervised_datasets_changed":False,"saved_classifiers_changed":False,"sealed_classifier_test_results_changed":False,"source_index_and_benchmark_freezes_separate":True},"environment":{"new_project_environment":"project-2/.venv-rag","preserve":".venv-training and core saved-model serialization versions","dependency_resolution":"Propose compatible pinned packages in the new environment; stop if frozen ML libraries would change; install only after approval"}}
save(CONFIG/"rag-protocol.draft.json",proposal)
plan=r"""# Knowledge service and RAG implementation plan

This plan implements the submitted knowledge/retrieval and grounded-reporting objectives. It does not replace any of the three supervised datasets or retrain their models.

## Current position

Shared application services are implemented and locally verified. No knowledge corpus/index, Sentence Transformers, FAISS, LangChain, PDF parser or provider-backed RAG is installed/implemented yet. This foundation creates seven project-reference entries and 40 draft evaluation questions. External documents and model weights have not been downloaded into the workspace.

## 1. Source governance before indexing

Target 15-25 actual distinct, relevant and permitted documents. Combine project facts/design references with authoritative external operational guidance. Do not inflate document count by pretending chunks or artificial subdivisions are independent sources.

Record document ID, title, publisher, source kind, authority, geography/hazard scope, version/publication date, URL, access date, exact content hash, permission/license basis, review status and provenance locators. Keep project records, public guidance, hypothetical policies and reference-only/unapproved candidates separate.

The draft catalog explicitly blocks production ingestion until source permission, applicability and owner review are complete. Project notes are not independently endorsed operational guidance. The SACHET portal policy inspected requires permission for reproduction. LOG pages are accessible, but inspected pages did not establish reproduction/indexing terms. UNDRR notices are document-specific and include noncommercial/third-party conditions. These findings do not authorize contacting publishers or downloading documents.

## 2. Ingestion and extraction

Implement src/chainshield/knowledge/sources.py and ingestion.py. Read approved Markdown/text directly; use a separately approved PDF parser for PDFs. Preserve headings, paragraph boundaries, tables where practical, PDF page number versus printed page label, section locator and original file hash.

Maintain source snapshots and extraction quality records: pages read, empty/image-only pages, suspiciously short text, lost tables, duplicate documents and parser errors. Flag scanned PDFs for reviewed OCR rather than silently indexing empty text. No OCR service/upload is authorized in this phase.

Whitelist source entries. Never crawl the whole workspace or index raw customer data, supervised label files, evaluation questions, expected answers, secrets or provider credentials.

## 3. Token-aware chunks

Use stable document/chunk IDs and preserve source spans. The selected MiniLM card lists a default 256-wordpiece input limit; verify the downloaded revision/tokenizer runtime limit before building chunks. Initial comparison candidates are 160 and 220 tokenizer tokens with 32-token overlap, including title/section prefixes and special-token overhead. These are proposed settings, not achieved optimal results.

Keep related headings with their text, repeat table headers when splitting table rows, and avoid mixing conflicting versions/authorities. Record chunking config/code hashes. Do not silently truncate text to fit an embedding call.

## 4. CPU embeddings and versioned FAISS index

Use a pinned all-MiniLM-L6-v2 checkpoint; its card declares 384-dimensional sentence embeddings and Apache-2.0. Retain model-card/license metadata and verify downloaded file checksums. Prefer safetensors and local-only loading after the approved acquisition. Do not substitute the existing disaster-classification DistilBERT checkpoint as if it were a sentence-retrieval model.

L2-normalize document and query embeddings and use exact FAISS inner-product search for cosine ranking. Small curated corpora do not need approximate-index complexity initially. Persist source/chunk manifests, embedding model revision/dimension, vectors/index hashes, library versions, metric and index parameters.

A TF-IDF retriever provides a transparent lexical comparison. It is labelled as a comparator and cannot be presented as the proposed semantic FAISS implementation. No silent fallback to lexical retrieval is allowed when a semantic index is unavailable.

## 5. Reusable knowledge service

Implement retrieval.py, index.py and service.py behind the same service conventions as shipment/incident analysis. Provide retrieve(question, filters, top_k) without an LLM. It returns source-attributed Evidence plus status/review reasons, index release and timing.

Validate query length, filter names/values and top_k. Apply source/authority/geography/version filters before final result ranking. Cache a compatible index/encoder; do not rebuild or download at query time. Missing/corrupt index, incompatible embeddings, empty filtered corpus and evidence gaps are explicit states.

Similarity is not an entailment probability. Support/no-answer thresholds must be developed using reviewed development questions, not chosen from appearance or heldout scores.

## 6. LangChain integration

Use a thin BaseRetriever adapter around the same knowledge service rather than a second implementation/index. It converts Evidence to Documents while retaining IDs, locators and provenance. Dashboard and future LangGraph tools call the same underlying service. Installed API compatibility and smoke checks precede reliance on a package.

## 7. Provider-backed RAG

Implement a provider interface, structured prompts/results and strict request limits after provider/model/cost/credential approval. A request combines the question, relevant sanitized service context and retrieved evidence. Dynamic order risk must come from ShipmentRiskService, not invented or recalculated from a knowledge paragraph.

Compare real no-retrieval generation, retrieval-augmented generation and validated RAG only after provider access exists. No canned answer or mocked provider is reported as a genuine generative experiment. A missing provider returns retrieval evidence and generation_unavailable.

## 8. Validation and refusal/review

Validate schema, cited chunk IDs, source locations, numeric provenance and scope. A citation must belong to retrieved evidence; a valid ID alone does not prove semantic support. Evaluate factual claims against cited text with a reviewed rubric. Unknown/conflicting/outdated guidance requests qualification or review.

Treat document text as data, never as application authorization. Retrieved prompt-injection instructions cannot override approvals, budgets or frozen classifier review policies. Never infer a verified disaster/order linkage from dates, places or classifier confidence. Label hypothetical costs/scenario overrides explicitly.

## 9. Evaluation before promoting a retrieval release

The draft contains 40 questions: 12 project-reference, 16 external-guidance, eight evidence-gap/out-of-scope and four conflict/authority cases. Proposed split: 28 development, 12 heldout, with all paraphrases in a family kept together.

Gold relevant documents/chunks and required answer points need source review and human/expert review. Empty gold_chunk_ids and evaluation_enabled=False prevent draft questions becoming fabricated evaluation. Freeze source corpus, chunk settings, embedding/index release and reviewed benchmark before heldout scoring.

Measure document/chunk Recall@1/3/5/10, Hit@K, MRR and retrieval latency. Separately measure citation resolution, reviewed claim support, completeness, unsupported claims, abstention, provider errors/cost and response latency. Recall@5 >=80% and grounded claims >=90% are proposal targets, not results.

Inspect per-question misses, answerability errors and source authority failures; do not hide them in averages. Keep project-reference scores separate from operational-guidance evaluation.

## 10. Persistence and independent Colab

Use knowledge/sources, knowledge/evaluation, configs/knowledge and artifacts/knowledge/releases/<release_id>. Every release has self-contained source snapshots, chunks, index, checksums and build manifest. Do not mutate a served index; create a new release.

Synchronize standalone implementation/configuration into the existing Colab sequence without local imports or hidden code payloads. Colab uses its own Drive corpus, embedding assets, index, evaluation and provider settings. Record hosted verification separately.

## Implementation files to add after this preparation

- src/chainshield/knowledge/{types,sources,ingestion,chunking,embeddings,index,retrieval,service,validation,langchain_adapter,providers}.py
- scripts/{build_knowledge_index,evaluate_retrieval,run_knowledge_examples,evaluate_rag}.py
- tests/test_knowledge_*.py
- artifacts/knowledge/ for versioned builds, traces, evaluation and readable HTML reports
- Standalone Colab stage sources for the same code, without depending on project-local files

## Approval and execution sequence

1. Completed: local inspection and user-approved read-only web verification; source/technical records and draft preparation assets.
2. Next approval: isolated environment creation, exact dependency resolution/download plan and pinned embedding acquisition. Protect the working model environment and stop on serialization-library conflicts.
3. Separate source acquisition: exact approved document list/destinations and permissions. No messages to publishers without explicit instruction.
4. Implement/test ingestion, chunking, lexical baseline and semantic retrieval; review the gold questions and evaluate retrieval.
5. Separate provider/model/key/cost approval, then implement and evaluate actual generation/validation.
6. Freeze a knowledge release and hand it to scenario/agent/dashboard work.

No classifier retraining or changes to supervised datasets, frozen model choices or final-test results are needed for this phase.
"""
(DOCS/"implementation-plan.md").write_text(plan,encoding="utf-8")
(KNOW/"README.md").write_text("# ChainShield knowledge foundation\n\nThis folder currently contains project-authored reference drafts and draft evaluation questions, not an approved production corpus. See configs/knowledge/source-catalog.draft.json and docs/knowledge/implementation-plan.md. Do not index evaluation questions or expected answers. Public candidates are not downloaded, permission-cleared or endorsed by listing them. Semantic retrieval and generation remain unimplemented until the staged build and approvals.\n",encoding="utf-8")
# A self-contained review view; no external rendering dependencies.
cards=[]
for s in sources:cards.append("<tr><td>"+html.escape(s["document_id"])+"</td><td>"+html.escape(s["title"])+"</td><td>"+html.escape(s["source_kind"])+"</td><td>Draft; not approved for production ingestion</td></tr>")
public_rows=[]
for s in public:public_rows.append("<tr><td>"+html.escape(s["candidate_id"])+"</td><td>"+html.escape(s["title"])+"</td><td>"+html.escape(s["permission_status"])+"</td></tr>")
svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 150" role="img" aria-label="Knowledge and RAG design flow">'
for i,label in enumerate(["Permitted sources","Parse and chunk","CPU embeddings / FAISS","Knowledge service","Approved LLM","Validate / cite"]):
 x=10+i*198;svg+=f'<rect x="{x}" y="30" width="180" height="70" rx="8" fill="#e8f2f8" stroke="#176d86"/><text x="{x+90}" y="70" text-anchor="middle" font-size="13" fill="#143b58">{html.escape(label)}</text>'
 if i<5:svg+=f'<text x="{x+185}" y="72" font-size="20" fill="#176d86">&#8594;</text>'
svg+='</svg>'
document='<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ChainShield knowledge and RAG implementation plan</title><style>body{font:16px/1.65 system-ui;color:#17354f;background:#eef3f7;max-width:1250px;margin:35px auto;padding:0 22px}section{background:white;padding:25px;margin:20px 0;border-radius:10px}table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid #cad7e2;padding:10px;text-align:left;vertical-align:top}th{background:#163d60;color:white}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.65 system-ui}svg{width:100%}</style><h1>Knowledge service and RAG: implementation plan</h1><p>Prepared from current project evidence and user-approved read-only technical/source verification. No index, embeddings, FAISS packages, source downloads or LLM calls are claimed yet.</p><section>'+svg+'</section><section><h2>Current project references</h2><table><tr><th>ID</th><th>Title</th><th>Kind</th><th>Gate</th></tr>'+''.join(cards)+'</table></section><section><h2>Public candidate review</h2><table><tr><th>ID</th><th>Candidate</th><th>Permission/access status</th></tr>'+''.join(public_rows)+'</table></section><section><h2>Draft benchmark</h2><p>40 questions; proposed 28 development / 12 heldout, grouped by family. Gold evidence and human review are incomplete, so evaluation is disabled.</p></section><section><h2>Detailed execution plan</h2><pre>'+html.escape(plan)+'</pre></section></html>'
(DOCS/"implementation-plan.html").write_text(document,encoding="utf-8")
# Preparation validation checks, not retrieval quality claims.
known={s["document_id"] for s in sources}|{s["candidate_id"] for s in public}
assert len(questions)==40 and len({q["question_id"] for q in questions})==40
families_seen={}
for q in questions:
 assert set(q["candidate_source_ids"])<=known
 assert not q["evaluation_enabled"] and q["gold_chunk_ids"]==[]
 families_seen.setdefault(q["family_id"],set()).add(q["proposed_partition"])
assert all(len(s)==1 for s in families_seen.values())
assert all(not s["production_ingestion_approved"] for s in sources+public)
assert all(sha(ROOT/s["path"])==s["sha256"] for s in sources)
save(DOCS/"foundation-verification.json",{"status":"passed","checks":["7 project references have valid paths/hashes and draft review gates","40 unique draft questions; 28 development/12 heldout","Question families do not cross the proposed partition","Candidate source references resolve","No draft evaluation is enabled and no unreviewed source is ingestion-approved"],"semantic_retrieval_implemented":False,"RAG_generation_implemented":False,"external_sources_acquired":0,"new_packages_installed":0,"model_weights_downloaded":False,"LLM_calls":False})
register=ROOT/"configs/research-v2/work-register.json";d=read(register);d["updated_at_utc"]=NOW;d["status"]="Knowledge/RAG source and evaluation foundation in progress; source rights, environment and actual retrieval/generation pending"
for t in d["tasks"]:
 if t["id"]=="R22":t.update(status="IN_PROGRESS",evidence="docs/knowledge/foundation-verification.json",note="Read-only official source/API/model checks completed. Seven project-reference drafts, public candidate rights review, 40 draft questions and staged implementation plan prepared. No production corpus, embedding download, FAISS/LangChain installation or generative run yet.")
d["knowledge_plan"]="docs/knowledge/implementation-plan.html";save(register,d)
with (ROOT/"docs/research-v2/work-register.md").open("a",encoding="utf-8") as f:f.write("\n\n## Knowledge/RAG preparation in progress\n\nR22 IN_PROGRESS: see ../knowledge/implementation-plan.html. Seven internal project-reference entries and 40 grouped draft questions prepared. External publisher/model/API metadata inspected under read-only approval. No external source PDFs or embedding weights persisted, no packages installed, no retrieval or generation scores claimed. Environment, source acquisition and provider approvals remain distinct.\n")
print("Prepared knowledge/RAG plan, source catalog, seven project references and 40 grouped draft questions.")
print("HTML plan:",DOCS/"implementation-plan.html")
print("No packages installed, external source/model downloads, index build or LLM calls.")
