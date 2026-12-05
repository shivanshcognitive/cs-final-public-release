> Runtime update: admin chat and application testing caps changed on 2 December 2026. See ../../deployment/admin-chat-v1/README.md. The submitted report/slides are preserved.

# ChainShield AI - publication and deployment

Repository: https://github.com/shivanshcognitive/cs-final-public-release
Application: https://chainshield.streamlit.app/
These are owner-supplied destinations; this documentation build does not perform publication or verify remote endpoints.

## 1. Verify, stage and inspect
Open PowerShell:

```powershell
Set-Location -LiteralPath 'C:\DevTools\Codex\workspace\project-2\deployment\final-public-release'
& '..\..\.venv-rag\Scripts\python.exe' -B scripts/value_release/build_release.py --verify --root .
git init -b main
git add --all
git status --short
git diff --cached --stat
```

Set-Location changes the working folder; & runs the quoted existing Windows Python; -B avoids bytecode. git init creates local repository metadata; git add stages locally, without uploading. Inspect the list: real .env, .streamlit/secrets.toml, downloaded histories, environments and expanded SQLite must not be included. Preserve .gitattributes and packaged paths.

## 2. Commit and push
After reviewing the staged files:

```powershell
git -c user.name="shivanshcognitive" -c user.email="shivanshcognitive@users.noreply.github.com" commit -m "Publish ChainShield final academic release"
git remote add origin https://github.com/shivanshcognitive/cs-final-public-release.git
git push -u origin main
```

Identity options apply to this commit; the remote applies to this repository. If origin already exists, inspect git remote -v instead of adding it twice. If remote commits exist, inspect first; do not force-push. Enter authentication in Git's credential prompt. The included workflow may require workflow permission for the chosen credential. MiniLM is about 86.66 MiB and may cause a size warning; do not replace it with an unresolved LFS pointer.

## 3. Linux verification and hosting
In GitHub Actions manually run ChainShield value release Linux verification and wait for green. It checks integrity, services, regression tests and authenticated entry using offline provider mocks.
In Community Cloud select repository shivanshcognitive/cs-final-public-release, branch main, launch_cloud.py and Python 3.13. Use https://chainshield.streamlit.app/ as the intended address subject to availability. If an existing app points to another repository, configure the correct source in owner settings or create the appropriate app; pushing this repo does not repoint an unrelated app.

## 4. Configure the supervisor account privately
User: operations_supervisor_01 (underscores). Role: operations_supervisor.
Password: [OWNER TO SET AND SHARE PRIVATELY - NO PUBLIC PASSWORD].

```powershell
& '..\..\.venv-rag\Scripts\python.exe' -B scripts/create_account_hash.py
```

Enter operations_supervisor_01, operations_supervisor, a private 12-256-character password, then the same password again. The helper prints a salted-hash TOML block; it saves no password. Paste the output only into Cloud Settings > Secrets, or the release's ignored .streamlit/secrets.toml for local use. Never commit real account Secrets/API keys. Share the password privately with reviewers.

```toml
[accounts.operations_supervisor_01]
password_hash = "PASTE_GENERATED_HASH_PRIVATELY"
role = "operations_supervisor"
enabled = true
```

This placeholder is not a functioning account. Publishing does not create passwords.

## 5. Local execution
Existing Windows environment, same release folder:

```powershell
& '..\..\.venv-rag\Scripts\python.exe' -m streamlit run launch_cloud.py --server.address 127.0.0.1 --server.port 8501
```

Open http://127.0.0.1:8501. Ctrl+C in the server terminal stops it.
Fresh Linux clone at the repository root:

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B scripts/value_release/build_release.py --verify --root .
.venv/bin/python -B scripts/create_account_hash.py
.venv/bin/python -m streamlit run launch_cloud.py --server.address 127.0.0.1 --server.port 8501
```

Configure private Secrets before login. requirements.txt includes a Linux x86_64/Python 3.13 CPU PyTorch wheel, not a native Windows installer. No runtime training or GPU is required.

## 6. Code and Streamlit flow
GitHub main -> Cloud checkout -> pinned dependency installation -> launch_cloud.py verifies manifest/assets -> private account login -> cached saved models/indexes and catalog -> selected records -> direct services or bounded OpenRouter/LangGraph tools -> reviewed draft -> reports/archive downloads.

Cloud expands the catalog locally; no separate mutable remote database is required. Optional OpenRouter keys are held in server session memory, not repository files. Configuring a key does not call inference. Per-interaction tool steps remain bounded; no session request-count or USD cap. No automatic retries. Download work before restart/logout. Uploaded history is validated and continued as a fresh revision, not restored as current approval.

Later commits to the connected branch trigger Cloud rebuild/restart; inspect logs and retest. Preserve the submitted version as a dated release/commit. Packaged file changes require a refreshed manifest/launcher binding. See README_TESTING.md.
