## Current documentation - Final v7

Chat-scoped contribution additions are included for Muthu and Gokul. The architect/lead and other descriptions remain unchanged. [Report and presentation](docs/submission/final-v7/README.md). V6 files are preserved.

## Admin chat and runtime policy update - 2 December 2026

Admin-only **Ask ChainShield** opens from a floating bottom-right chat bubble across existing workspaces, with isolated synthetic-demo selections/history and separate model/key controls. There is no chat sidebar item. Existing investigations retain their context. Application request-count and USD testing caps have been removed for authorized AI users. Provider limits, consent, role controls and bounded tool execution remain.

See [admin setup, usage and isolation checks](docs/deployment/admin-chat-v1/README.md). Submitted Final v6 report files are preserved; this note supersedes their previous runtime testing-cap descriptions.

---

# Final publication and reviewer access

Repository: https://github.com/shivanshcognitive/cs-final-public-release

Application: https://chainshield.streamlit.app/

Login: **operations_supervisor_01**. Password: **owner sets and shares privately**.

- [Publication, private accounts and deployment](docs/submission/final-v7/README_DEPLOYMENT.md)
- [CASE-02 live journey and local tests](docs/submission/final-v7/README_TESTING.md)
- [Report PDF](docs/submission/final-v7/ChainShield_Project_Report_Final_v7.pdf) | [Word](docs/submission/final-v7/ChainShield_Project_Report_Final_v7.docx) | [HTML](docs/submission/final-v7/ChainShield_Project_Report_Final_v7.html)
- [Presentation](docs/submission/final-v7/ChainShield_Presentation_Final_v7.pptx)

These are owner-supplied destinations. No push or remote endpoint verification was performed by document generation.

---

# ChainShield AI - public runtime and academic handover

Deploy **launch_cloud.py**, branch **main**, Python **3.13**. This is a reduced distribution of the tested value-release application: full historical catalog, selected trained services, local retrieval, bounded agent investigations, scenarios, roles, reports and continuation remain available.

## Start here

- [Local package verification](docs/verification/final-public-v1/packaging.json)
- [Dataset sources and terms](docs/DATASETS.md)
- [Submission document status](docs/submission/STATUS.md)
- [Final report and presentation](docs/submission/final-v7/README.md)
- [Package contents and limits](docs/RELEASE_CONTENTS.md)
- Four self-contained research HTML dossiers remain under `docs/research-v2/illustrated-research-reports/` and in the application's research library.

Final v6 DOCX/PDF/HTML, PPTX and guides are under docs/submission/final-v6/. Team review and Institute acceptance of appendices remain owner checks. Independent Colab execution and broad hosted acceptance remain open. There is no default password. Configure private account hashes through Streamlit Secrets; enter OpenRouter keys only in the session UI.

The source tree includes research/training code, but runtime startup uses saved assets. A full research rerun requires acquiring the source datasets and a suitable training environment; it is not performed by deployment. Legacy research/packaging scripts may reference omitted historical documents or notebooks. Use the supported runtime verification commands below, not an assumption that every historical script can run from this reduced distribution.

## Current execution guide

# ChainShield AI - Code flow and execution guide

Current standalone handover guide for the authenticated value release. This guide supplements earlier README snapshots without changing them. It describes execution of saved models and indexes, not a fresh research training run.

## 1. Choose the correct project root

- **Published runtime:** its root contains `launch_cloud.py`, `requirements.txt`, `runtime-manifest.json`, `src/`, `scripts/`, `data/`, `knowledge/` and selected `artifacts/`.
- **Existing developer workspace:** `project-2` contains `app_value_release.py` and the established Windows `.venv-rag` environment; the independent runtime is `deployment/final-public-release/`.
- Use the authenticated value release for review. Earlier `app.py`, `app_v2.py`, `app_v3.py` and `app_v4.py` are preserved historical interfaces.

## 2. Prerequisites and dependencies

1. Clean installation: **CPython 3.13 with venv/pip, Linux x86_64** (also the Community Cloud/GitHub verification target).
2. CPU execution: no NVIDIA GPU or CUDA setup is required for the selected runtime.
3. Install the pinned `requirements.txt` for the published runtime. It includes a Linux CPU PyTorch wheel and is **not a native Windows installation file**.
4. Main libraries: Streamlit/Plotly, pandas/NumPy, scikit-learn/joblib, XGBoost, PyTorch/Transformers, FAISS, LangChain core/LangGraph, httpx, python-docx and ReportLab. Exact pins are in the release requirements.
5. Keep the distributed catalog, models, feature/preprocessing objects, calibration maps, MiniLM assets and FAISS/index files in their packaged paths. Runtime startup does not require retraining or fetching replacement assets.
6. The runtime root must be writable for verified catalog expansion and local verification outputs. Investigations remain in session memory until downloaded.
7. Configure at least one enabled business account with a valid password hash in private Streamlit Secrets. There are no default passwords.
8. Internet is needed to install dependencies and for optional OpenRouter requests. Packaged prediction and retrieval can run locally without an OpenRouter key; synthesis cannot.
9. Optional live generation requires a compatible model and OpenRouter key with provider credit; no application-imposed USD or request-count cap. The tested model ID is `openai/gpt-6-luna`; compatibility/availability is provider-dependent.

## 3. Code flow

1. `launch_cloud.py` verifies the manifest binding and packaged file hashes before importing the authenticated application.
2. Login validates a configured account and role. Resource loading/catalog creation occurs through the application after authentication.
3. The dashboard stores selected orders, incident messages, explicit association hypotheses and declared scenario constraints.
4. Direct buttons call shared services: shipment, incident classification, knowledge retrieval and scenario evaluation.
5. Optional LangGraph investigation sends the objective and bounded summaries to the session provider; the provider returns one named tool decision.
6. The application checks schema/permissions, runs the actual service and returns evidence to the graph; the next step may be another tool, clarification or finish.
7. Citations, numeric surfaces and limited protected-claim checks validate the draft. Tool findings survive a rejected/unfinished narrative.
8. Operator review, HTML/PDF/Word reports and a separate archive preserve the investigation. Uploaded history is revalidated and continued as a fresh revision, not restored as current authorization.

## 4. Important modules and files

| Path | Purpose |
|---|---|
| `launch_cloud.py` | Integrity-bound entry point for the independent runtime and Community Cloud. |
| `app_value_release.py` | Authenticated entry point in the full development workspace. |
| `src/chainshield/dashboard/value_release/app.py` | Business workspaces, guided cases, selections, session controls and investigation display. |
| `src/chainshield/dashboard/value_release/catalog.py` | Verified historical catalog loading and order/message browsing. |
| `src/chainshield/dashboard/value_release/workspace.py` | Investigation state, manual inputs, archives and fresh continuation. |
| `src/chainshield/dashboard/value_release/reports.py` | Readable investigation export content and HTML/PDF/Word generation. |
| `src/chainshield/services/value_release/runtime.py` | Source-bound full-feature shipment estimation and explicit incomplete-input fallback. |
| `src/chainshield/services/models.py`, `incidents.py`, `scenarios.py` | Frozen model access, task routing and deterministic hypothetical constraints. |
| `src/chainshield/agents/reviewer/engine.py` | Conditional LangGraph workflow, actual tool execution, evidence reuse and finding validation. |
| `src/chainshield/agents/reviewer/provider.py` | Session OpenRouter adapter, native-function schema, budget/attempt limits and safe diagnostics. |
| `src/chainshield/knowledge/reviewer/research.py`, `knowledge/embeddings.py` | Scoped hybrid retrieval and pinned local sentence embeddings. |
| `src/chainshield/dashboard/release/auth.py`, `session.py` | Account hashes, roles, protected actions, expiry and logout. |
| `scripts/create_account_hash.py` | Hidden-password helper that prints a TOML account block; it does not save credentials. |
| `scripts/value_release/build_release.py` | Package verification, offline service probe, regression tests and authenticated entry checks. |
| `runtime-manifest.json`, `requirements.txt`, `.github/workflows/verify-release.yml` | Asset inventory, pinned Linux dependencies and repeatable verification workflow. |

## 5. Fresh Linux installation - published runtime

Open a terminal at the published repository root. These commands create an isolated environment and install its dependencies; they do not train models.

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B scripts/value_release/build_release.py --verify --root .
.venv/bin/python -B scripts/create_account_hash.py
```

The account helper asks for a fixed business ID, role, password and confirmation. For a full review flow use `operations_supervisor_01` with role `operations_supervisor`. `academic_reviewer_01` is read/retrieval-only and cannot run the full investigation.

Privately create `.streamlit/secrets.toml` in this runtime root and paste the helper's output. The structure below is illustrative; its placeholder is intentionally invalid:

```toml
[accounts.operations_supervisor_01]
password_hash = "PASTE_HASH_FROM_THE_HELPER"
role = "operations_supervisor"
enabled = true
```

Never commit this file or share passwords/API keys in chat. Do not reuse test credentials.

Start the application:

```bash
.venv/bin/python -m streamlit run launch_cloud.py --server.address 127.0.0.1 --server.port 8501
```

Open `http://127.0.0.1:8501`. Keep the terminal running; press **Ctrl+C** there to stop. Restart after account configuration changes.

## 6. Existing Windows developer environment

These commands reuse the established `.venv-rag`; they do not install the Linux dependency file on Windows. Configure private account hashes in the release folder's `.streamlit/secrets.toml` before login.

```powershell
Set-Location "C:\DevTools\Codex\workspace\project-2\deployment\final-public-release"
& "..\..\.venv-rag\Scripts\python.exe" -B scripts/create_account_hash.py
& "..\..\.venv-rag\Scripts\python.exe" -B scripts/value_release/build_release.py --verify --root .
& "..\..\.venv-rag\Scripts\python.exe" -m streamlit run launch_cloud.py --server.address 127.0.0.1 --server.port 8501
```

`Set-Location` changes the working folder; `&` runs the quoted Python executable; `-B` avoids Python bytecode files. Open the local URL and use Ctrl+C to stop.

Alternatively, from the full `project-2` root with its private account setup:

```powershell
.\.venv-rag\Scripts\python.exe -m streamlit run app_value_release.py --server.address 127.0.0.1 --server.port 8501
```

A fresh Windows clone without the established environment should use the documented Linux target, for example within an existing suitable WSL environment, rather than installing the Linux wheel list natively.

## 7. Community Cloud execution

Publish the verified runtime as repository root, preserving `.gitattributes`. Run its Linux verification workflow. In Streamlit Community Cloud select branch `main`, entry `launch_cloud.py` and Python 3.13. Configure the private `[accounts]` blocks in the application's Secrets settings, not GitHub files. Community Cloud manages its own server address/port. No separate mutable remote database is required by this session/download design.

For live synthesis, enter the OpenRouter model ID and private key in **Investigation room > Investigation model and private session key**. Click **Use this model and key in my session**, approve the bounded public/synthetic investigation, then click **Start agent investigation** once. Merely configuring a key makes no inference request.

## 8. Review workflow

1. Sign in with a role that permits the requested actions.
2. Open **Value evidence & guided cases > Guided investigations**, choose a case and start it.
3. Confirm order/message selections and keep the prefilled objective for the standard flow.
4. Run direct assessments without generation, or configure the session model/key and start the agent once.
5. Inspect the latest numbered run, actual tools, citations, uncertainties and scenario alternatives.
6. Record operator review; prepare and download HTML/PDF/Word reports and the archive before leaving.
7. Test upload/continuation only with public or synthetic records. Prior findings and approvals do not become current evidence.

Each investigation has bounded tool decisions, but there is no application session request-count or USD cap. Usage is tracked and provider limits still apply; no automatic retries.

## 9. Offline verification - published runtime root

```bash
.venv/bin/python -B scripts/value_release/build_release.py --verify --root .
.venv/bin/python -B scripts/value_release/build_release.py --probe --root .
.venv/bin/python -B scripts/value_release/build_release.py --tests --root .
.venv/bin/python -B scripts/value_release/build_release.py --entry-checks --root .
```

`--verify` checks the release; the other checks may write local `.release-checks/` evidence and expand the catalog. Service/provider tests use offline mocks rather than paid inference. Use the Windows Python path above for the existing Windows environment. Documentation preparation did not execute installation, account setup or live requests.

## 10. Interpreting results and troubleshooting

- **RELEASE_INTEGRITY:** check the exact published files and manifest/launcher binding; do not replace missing assets ad hoc.
- **Account configuration unavailable:** generate a real hash with the helper, check role/enabled fields and restart; there is no default password.
- **Linux wheel error on Windows:** the published dependency list targets Linux x86_64; use the correct platform/environment.
- **Port 8501 in use:** stop your previous Streamlit terminal with Ctrl+C, or choose another local port.
- **Provider limit/credit/rate error:** inspect the explicit state and retained tool evidence; do not assume another request is free.
- **Draft/review required:** a valid review outcome can retain uncertain model results. It is not incident verification or action authorization.
- Download work before sign-out/restart. The runtime expands local catalog files; session investigations are not a durable order-management database.

The document and guide distinguish original frozen final-test scores from the later shipment temporal backtest. RAG citations and numeric checks are not semantic verification. Final publication and broader acceptance should retain the recorded limitations.
