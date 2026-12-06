# ChainShield AI - Project Submission Help File

A guide for : application access, code structure, execution, dataset sources and a guided demonstration.

This file is self-contained. Internal development notes and earlier document versions are not required to follow this guide.

## 1. Submission and access details

Project: ChainShield AI
Purpose: Supply-chain risk and disaster-information investigation support.

Hosted Streamlit application:
https://chainshield.streamlit.app/

Public source-code repository:
https://github.com/shivanshcognitive/cs-final-public-release

Recommended login for the business review flow:
    User ID: operations_supervisor_01
    Password: Supplied privately to the Institute by the project owner.

Administrator login, including the separate AskChainShield chat demonstration:
    User ID: app_admin_01
    Password: Supplied privately to the Institute by the project owner.


## 2. Final project report and presentation

Final project report (PDF):
    ChainShield_Project_Report_Institute_v10.docx.pdf

Final presentation (PowerPoint):
    ChainShield_AI_Premium_Repository_Enhanced_v7.pptx


Repository document folder:
https://github.com/shivanshcognitive/cs-final-public-release/tree/main/docs/submission-final/final


## 3. What the application demonstrates

- Predictive value: historical shipment late-delivery estimates, model comparisons, class confidence, review reasons and feature explanations.
- Investigation value: dataset-specific message classification, retrieval of logistics guidance and an agent that selects and calls actual tools.
- Operational usability: connected shipment/message selections, explicit association hypotheses, hypothetical response constraints, operator review,
  readable reports and portable investigation history.

The main workspaces are Operations overview, Value evidence & guided cases, Shipment portfolio, Incident desk, Investigation room, Response planning,
Knowledge library, and Reports & research. Earlier preview capabilities are retained separately.

AskChainShield is a separate administrator-only chat demonstration. It maintains its own conversation, selections and model/key settings. Its 24 synthetic demo orders must not be confused with the main application's historical catalog.

## 4. Code flow - from startup to a reviewed result

1. launch_cloud.py checks the release manifest and packaged file hashes. If an asset is missing or has changed unexpectedly, startup stops with an integrity
   error rather than downloading a replacement model or silently changing data.
2. The login layer validates the configured account and assigns its permissions.
3. The application loads the verified historical catalog and saved model/index assets. The user selects shipments and messages, or supplies supported inputs.
4. Direct assessment buttons invoke shipment and incident services. The knowledge service retrieves source passages; the scenario service checks declared
   hypothetical costs, prerequisites and budget constraints.
5. Optionally, the Investigation room uses a session OpenRouter key and compatible model. A LangGraph workflow obtains one structured decision at a time, validates it, executes the selected permitted tool and returns the actual tool findings for the next decision. The agent can finish or ask for missing information.
6. Draft validation checks structure, references, numeric surfaces and limited claim patterns. These checks do not prove complete semantic support. Completed
   tool findings remain available if a final narrative is rejected or incomplete.
7. An operator reviews findings and unresolved questions. The application exports HTML, PDF and Word reports, plus a separate JSON investigation archive.
8. An uploaded archive is validated and inspected as historical information. Continuing creates a fresh revision that requires new assessments and review;
   imported predictions and approvals do not become current authorization.

## 5. Repository structure and important files

Repository root:
- README.md: repository overview and additional internal execution guidance.
- launch_cloud.py: supported integrity-checked deployment entry point.
- runtime-manifest.json: packaged asset inventory, sizes and hashes.
- requirements.txt: pinned CPU runtime dependencies for Python 3.13 / Linux x86_64.
- pyproject.toml: source-package metadata and research/development configuration.
- THIRD_PARTY_NOTICES.md and LICENSES/: third-party attribution and licence records.

Application source under src/chainshield/:
- dashboard/value_release/app.py: the integrated Streamlit workspaces and controls.
- dashboard/value_release/catalog.py: historical catalog access.
- dashboard/value_release/workspace.py: case state, inputs, archive validation and fresh investigation continuation.
- dashboard/value_release/reports.py: readable HTML, PDF and Word exports.
- dashboard/release/auth.py and session.py: account verification, role permissions and session controls shared by the integrated application.
- services/value_release/runtime.py: source-bound, full-feature shipment estimator and the separate fallback for incomplete operator-supplied shipment inputs.
- services/models.py and incidents.py: saved model access and incident task routing.
- services/scenarios.py: deterministic hypothetical response-constraint checks.
- agents/reviewer/engine.py: investigation workflow, tool execution and validation.
- agents/reviewer/provider.py: session provider adapter and structured decisions.
- knowledge/: ingestion, embeddings, dense/lexical retrieval and evidence handling.
- chat/: the separate administrator chat interface and adapters to existing services.
- data/, ml/, nlp/ and research/: dataset preparation, modelling and evaluation code.

Supporting folders:
- configs/: dataset, model, knowledge, scenario and runtime configuration.
- data/reviewer/: compressed historical catalog and its manifest.
- data/value-release/: guided investigation cases.
- data/manifests/: original dataset acquisition and provenance records.
- artifacts/: selected model files, calibrations, retrieval indexes and evaluation evidence. Some files with historical-looking paths are active runtime dependencies.
- knowledge/models/: pinned local MiniLM embedding assets.
- scripts/: acquisition, preparation, training, reporting and verification utilities.
- tests/: automated checks for services, interfaces, agents, reports and continuity.
- docs/: dataset notes, research evidence, final documents and verification records.
- .streamlit/config.toml: interface settings; private secrets are configured separately.
- .github/workflows/verify-release.yml: the Linux release-verification workflow.

Important executable helpers:
- scripts/create_account_hash.py: prompts for a password privately and prints an
  account configuration block. It does not save the password or account file.
- scripts/value_release/build_release.py: verifies packaged assets and provides
  offline service probes, regression checks and entry-point checks.

Keep the distributed structure intact. Do not remove model/index files or rename
manifest-bound files just because their folder names refer to earlier experiments.

## 6. Prerequisites and dependencies

Hosted use:
- A modern web browser and an enabled application account.
- A personal OpenRouter key with sufficient provider credit only for optional live agent generation. Direct saved-model assessments, guidance retrieval, scenario checks and report/continuation flows do not require that key.

Clean local installation:
- CPython 3.13, pip and venv on Linux x86_64; Git to obtain the source repository.
- CPU execution is supported; a GPU is not required for the selected runtime.
- Internet access for installation and optional OpenRouter calls.
- Write access to the project folder for catalog expansion and verification outputs.
- The distributed catalog, models, calibrations, features and retrieval assets.

The pinned requirements include Streamlit, Plotly, pandas, NumPy, scikit-learn, XGBoost, PyTorch, Transformers, sentence-transformers, FAISS, LangChain core,
LangGraph, httpx, python-docx and ReportLab. requirements.txt supplies the exact versions, including a Linux CPU PyTorch wheel. It is not a native Windows
installation file. Installing only pyproject.toml does not install the runtime.

Startup uses saved models and indexes; it does not retrain them. Research reruns need the original datasets and an appropriate training environment. Some historical research utilities reference development inputs outside this reduced runtime; they are not prerequisites for the supported application startup below.

## 7. Run the published code locally - clean Linux setup

Run the following commands in a terminal:

    git clone https://github.com/shivanshcognitive/cs-final-public-release.git
    cd cs-final-public-release
    python3.13 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python -B scripts/value_release/build_release.py --verify --root .
    .venv/bin/python -B scripts/create_account_hash.py

For a full business review account, enter operations_supervisor_01 as the account
ID and operations_supervisor as the role. Choose your own password. The helper
prints a TOML block containing its password hash.

Create .streamlit/secrets.toml privately and paste that generated block into it.
For an administrator account, run the helper again using app_admin_01 and app_admin.
Do not commit secrets.toml or replace the generated hash with a plain password.

Then start the application:

    .venv/bin/python -B -m streamlit run launch_cloud.py

Open http://localhost:8501 and log in using the local account you configured.
Leave the terminal running. Press Ctrl+C in that terminal to stop the application.

For an existing Windows development environment only, the established project-2
virtual environment can be reused from deployment/final-public-release/:

    ..\..\.venv-rag\Scripts\python.exe -B -m streamlit run launch_cloud.py

This Windows command assumes that .venv-rag already exists and is configured;
it is not a clean Windows installation procedure. A new Windows reviewer should
use the hosted application or the documented Linux setup in a suitable environment.

## 8. Streamlit Community Cloud deployment

1. Use the repository root as the deployment root.
2. Select branch main, entry point launch_cloud.py and Python 3.13.
3. Configure generated account blocks in the application's private Secrets settings.
4. Keep runtime-manifest.json, its bound files and launch_cloud.py consistent.
5. After deployment, open the application URL and test with an enabled account.

No separate external relational database is required for this packaged runtime.
Investigation state is session-based; download work before signing out or restarting.

## 9. Guided demonstration - CASE-02

1. Log in to the hosted application as app_admin_01.
2. Open Value evidence & guided cases, choose CASE-02 in the guided investigation controls and load/start that case. Confirm its selected shipment and messages.
3. Open Investigation room. Click Assess investigation shipments now and then Classify investigation messages now. Wait for each assessment to complete.
4. Inspect the shipment risk estimate, review state, feature explanations and message classifications. Low confidence can correctly require review.
5. Open Knowledge library, enter a logistics question and click Find guidance. Inspect the retrieved source passages and their applicability limitations.
6. Open Response planning. Inspect the hypothetical budget, action selections, contacts and approval assumptions. Click Check response feasibility.
7. For an optional live agent demonstration, return to Investigation room, expand Investigation model and private session key, enter a compatible model ID and your private key, activate that session configuration, confirm the displayed consent and click Start agent investigation once. Keep the default case objective.
8. Inspect the newest investigation run: actual tools called, evidence, draft or clarification state and unresolved questions. A review-required outcome is not automatically an application error. No external carrier action is executed.
9. Open Reports & research and complete the reporting flow in the next section.

Live model availability depends on the provider and the structured tool-decision contract. There are no application-wide USD or request-count testing caps; provider limits, consent, role permissions and bounded tool execution still apply.

## 10. Report download, upload and continuation demonstration

This flow can be tested without an OpenRouter key.

1. In Reports & research, open Operator review. Enter a note explaining what is confirmed and what remains unknown, select an outcome and Record operator review.
2. Open Download reports. Download complete investigation archive, then click Prepare readable HTML, PDF and Word reports and download the desired formats.
3. Open a readable report. Confirm the selected order, shipment estimate, message assessments, scenario results where present, review note and limitations match the investigation. Agent findings appear only when a run has produced them.
4. Open Continue from history and upload the saved .reviewer.json archive. PDF, Word and HTML reports are for reading, not for investigation import.
5. Click Validate and inspect history. Check the historical objective, revision and payload. The warning about user-supplied history is expected.
6. Confirm that current work has been downloaded, then click Continue as fresh investigation. Confirm the fresh-revision message.
7. Return to Investigation room and rerun shipment/message assessments. Prior findings and approvals must not silently become active current decisions.
8. Download and inspect the new archive. Its revision should increase by one.

The archive may be uploaded in the same session or after signing out and back in. Keys, login credentials and authenticated authorization are not restored from it. this is a focused acceptance check, not proof of every application flow or a guarantee of defect-free operation.

## 11. Optional local verification commands

From the Linux repository root, after installing the runtime dependencies:

    .venv/bin/python -B scripts/value_release/build_release.py --verify --root .
    .venv/bin/python -B scripts/value_release/build_release.py --probe --root .
    .venv/bin/python -B scripts/value_release/build_release.py --tests --root .
    .venv/bin/python -B scripts/value_release/build_release.py --entry-checks --root .

The first command verifies packaged hashes. The remaining commands exercise saved
services, the selected regression suite and authenticated entry points. They may
expand the local catalog and write local verification outputs. Offline provider
fixtures do not establish live compatibility with every OpenRouter model.

## 12. Dataset sources and access

DataCo Smart Supply Chain dataset - recorded acquisition version 5:
https://data.mendeley.com/datasets/8gx2fvg2k6/5
Recorded licence: Creative Commons Attribution 4.0 (CC BY 4.0).
Use in this project: historical shipment features and late-delivery modelling.

India-Nepal disaster-message dataset - recorded acquisition version 1:
https://data.mendeley.com/datasets/psv6b4zy9f/1
Recorded licence: Creative Commons Attribution 4.0 (CC BY 4.0).
Use in this project: disaster relevance, flood/earthquake type and humanitarian
information classification using the dataset's supported task scope.

CrisisMMD - QCRI public dataset repository:
https://huggingface.co/datasets/QCRI/CrisisMMD
Recorded revision: 10a5626ba112ab9c50369c473a2062bcf205d708.
Recorded licence: Creative Commons Attribution-NonCommercial-ShareAlike 4.0
(CC BY-NC-SA 4.0).
Use in this project: text-only informative and humanitarian classification.
Images and multimodal inference are outside this implementation's runtime scope.

These are the public source links recorded in the project's acquisition manifests.
They were not rechecked over the network during this documentation update.
No project-owner private dataset access invitation is required for the packaged
runtime. Source hosts' download requirements and applicable licences still apply.

The repository distributes a derived historical catalog and selected prepared
features, not the complete raw tables/images. See data/manifests/ for acquisition
provenance and docs/DATASETS.md plus THIRD_PARTY_NOTICES.md for source/rights notes.
Do not treat guided shipment-message associations as verified real-world linkage.

## 13. Boundaries and troubleshooting

- Shipment scores are historical model estimates, not a live carrier feed.
- Message classifications do not verify event truth, route exposure or disaster causality. Some results appropriately remain low-confidence/review-required.
- Scenario costs and permissions are hypothetical demonstration assumptions; feasibility does not prove authorization, action execution or delay reduction.
- Retrieval ranking, citations and numeric checks do not prove semantic support.
- Guidance applicability and agent-generated drafts require operator review.
- The separate administrator chat uses synthetic demonstration records; the main workspaces expose the prepared historical catalog.
- RELEASE_INTEGRITY means a packaged asset or manifest binding is inconsistent. Restore the matched release; do not download or substitute arbitrary assets.
- Login errors require an enabled private account with a generated valid hash. The project has no public default password.
- If a local port is occupied, stop the earlier Streamlit process with Ctrl+C or start on another port using --server.port 8502.
- Provider errors can retain tool findings without an accepted final narrative. Inspect the displayed trace before making another paid request.
- Save reports and the archive before logout, browser-session loss or app restart.

The complete executable application source, selected runtime assets and supporting verification code are provided in the public release. Additional research runs require separately acquired source inputs, as described above.
