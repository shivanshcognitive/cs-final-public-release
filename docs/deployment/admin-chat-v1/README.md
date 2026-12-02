# Ask ChainShield - admin chat addition (2 December 2026)

## Scope and isolation
A floating bottom-right chat bubble **Ask ChainShield** appears only for account `app_admin_01` configured with role `app_admin`. Both account ID and role are checked before chat processing. Other users retain their existing workspaces and permissions. There is no chat sidebar item. If only the supervisor account is configured, add the admin account privately before expecting this bubble.

The page uses the older **24 synthetic demo orders** and synthetic demo messages, not the full historical catalog or CASE-02/31/40. Their order IDs are CS-DEMO-1001 through CS-DEMO-1024, displayed using short IDs where appropriate. These are demonstration records, not additional observed DataCo shipments or evidence of shipment-disaster exposure.

Chat selections, conversation history, follow-up memory, model/key and usage counters use separate `_admin_chat_*` session keys. Switching pages retains both contexts. Clearing chat does not reset the main investigation. The chat calls the key-free frozen service layer; synthetic orders use the two-feature shipping-profile model. Historical source-bound XGBoost remains unchanged in the main application. Scenario planning and main reports remain separate from chat.

The contributor files in reference-files/contributor were reviewed and left unchanged. brain.py, agent.py and llm.py were adapted; the old Version 3 entry was replaced by a guarded native floating popover. Adaptations add account/role enforcement, isolated lifecycle, current limits policy and integration tests. No extra dependency or model training was required.

## Provider and runtime policy update
The application no longer imposes a per-session request-count limit, maximum key spending cap, minimum remaining-dollar threshold, per-request cost ceiling or provider max_price ceiling. This applies to authorized existing investigation/guidance users as well as admin chat. Usage remains visible. Provider account credit/rate limits, request timeouts, payload sizes, per-interaction tool-step limits, role permissions, consent and validation still apply. There are no automatic retries.

Chat has its own editable OpenRouter model ID and private key controls. It never reads or replaces the investigation key, environment variables or shared Secrets for model access. Any explicit model ID can be entered, but the model/provider must support the requested tools and routing parameters. Compatibility is not guaranteed. A failed or incomplete response is explicit; it does not manufacture an accepted result. AI text is a draft for human review; numeric checks do not prove semantic support.

This README supersedes the **testing cap descriptions** in the previously submitted Final v6 report/slides and older evidence files. Those submitted artifacts are preserved; historical evaluation protocols are not rewritten as if these settings existed in past experiments.

## Private admin account setup
From the release folder, run:

```powershell
& '..\..\.venv-rag\Scripts\python.exe' -B scripts/create_account_hash.py
```

Enter account `app_admin_01`, role `app_admin`, a private password and its confirmation. Add the printed salted-hash account block to Streamlit Secrets alongside the existing supervisor block. For local execution use the ignored .streamlit/secrets.toml. No password or actual key is included in code or documents. This helper prints configuration; it does not write Secrets automatically.

## Review steps
1. Sign in as operations_supervisor_01: Ask ChainShield must not appear; existing CASE-02 flow remains available.
2. Sign out and sign in as app_admin_01. Click the bottom-right chat bubble to open Ask ChainShield. Confirm the synthetic-demo warning and independent selections.
3. Without AI enabled, send `Analyze all orders`, then `Why is order 1006 risky?`. Inspect real saved-model results and explanation.
4. Send `Add order 1006 and SIG-01 to my case`, then `Investigate my case`. Inspect chat case, model findings, guidance and tool/workflow trace.
5. Switch to Investigation room: its selected historical orders/messages must remain unchanged. Switch back: chat selections/history must remain.
6. In Chat model and private key enter a compatible explicit OpenRouter model ID and key; click Use this model and key for chat only. Configuration makes no inference request.
7. Check Use the separate chat model for submitted messages and public/synthetic consent. Submit a request once. Inspect AI draft/tool trace and usage; provider failures are explicit. This step can incur provider charges.
8. Disconnect chat provider: the investigation provider must remain configured if it had one. Clear chat history and selections: the main case must remain unchanged.
9. Download chat transcript if needed; it is a readable chat log, not an importable main-investigation archive. Sign out: both provider credentials and contexts are cleared.

The page retains the latest forty display entries and a bounded model context, rather than unlimited memory growth. This is not a usage allowance; further requests remain possible. Manual live chat-provider and hosted-browser acceptance must be performed by the owner; offline tests do not establish live model compatibility.
