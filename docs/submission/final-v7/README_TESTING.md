> Runtime update: admin chat and application testing caps changed on 2 December 2026. See ../../deployment/admin-chat-v1/README.md. The submitted report/slides are preserved.

# ChainShield AI - CASE-02 live journey and local testing

Application: https://chainshield.streamlit.app/
Login: operations_supervisor_01. Password: [OWNER TO SET AND SHARE PRIVATELY].
Provider output can vary; the checks below are expectations, not a guarantee of future live inference success.

## CASE-02 guided journey
1. Sign in; download existing work first. Use a fresh signed-in session for a full agent run; do not refresh mid-investigation.
2. Value evidence & guided cases > Guided investigations > CASE-02 (Standard Class / earthquake investigation). Confirm the replacement checkbox; click Start this guided investigation once.
3. Keep the default objective. Confirm order 43813, India-Nepal ID starting IN-00367d85 and CrisisMMD CM-905734518438539264. Associations are hypothetical. Original order: Angola / Standard Class / 2016-10-01; dates are not altered to infer exposure.
4. Shipment portfolio > Assess selected shipments once. Expect risk about 0.34700936 (34.70%), suggested class 0, accepted class empty and LOW_CONFIDENCE review. Confidence about 65.30% is below the demonstration threshold. Inspect explanation/provenance; this is not live carrier status or verified incident impact.
5. Incident desk > Classify selected messages once. India-Nepal predicts disaster and earthquake; food_and_medicine humanitarian suggestion requires review (about 0.29755 confidence and calibration disagreement). CrisisMMD predicts informative and other_relevant_information. These are model classes, not verified event facts.
6. Response planning: keep INR 750, carrier contact, hypothetical operations approval and carrier-confirmation plus expedited-review request. Expected total INR 750 (250+500); eligible only under declared hypothetical rules. Inspect individual alternatives and no-action availability. Permitted is not real authorization or execution.
7. Knowledge library: ask 'What should a humanitarian logistics assessment investigate before a response is planned?' > Find guidance. Inspect sources, locators, citations and applicability caveats; retrieval does not establish shipment exposure.
8. Investigation room > Investigation model and private session key: enter openai/gpt-6-luna and your dedicated OpenRouter key once; click Use this model and key in my session. No application key spending cap or minimum-dollar threshold is imposed; provider credit and rate limits apply. Configuration alone makes no inference call.
9. Confirm bounded public/synthetic consent, keep the objective, click Start agent investigation once and wait. Tool steps are bounded per interaction; no session request-count/USD cap. Provider credit and rate limits apply, with no automatic retry.
10. Inspect the automatically selected newest numbered run. Tool order varies; check shipment, both incident assessments, guidance and scenario evidence. A successful narrative is draft_requires_review. Unknown carrier/route/exposure and hypothetical constraints remain explicit. A rejected/failed run must retain findings and reasons without invented conclusions.
11. Reports & research: record operator review, Prepare readable HTML, PDF and Word reports, download all formats and the archive. Compare order/messages/risk/scenario/evidence/review state with the UI. No carrier action executes.
12. Optional continuation: upload exported archive > Validate and inspect history > preserve current work > confirm a fresh revision > Continue as fresh investigation. Old approvals must not silently become current authorization.

## Local page checks without paid generation
| Page | Test and expected behavior |
|---|---|
| Login / overview | Private supervisor login; correct role/catalog counts; no displayed credentials. |
| Guided cases | CASE-02 activates order, messages and constraints together. Temporal comparison clearly labelled. |
| Shipment portfolio | Search 43813, assess once, inspect about 34.70% risk and explanation. Portfolio charts describe filters, not automatically one order. |
| Incident desk | Switch datasets; correct selectors and five task outputs across both messages; no unsupported CrisisMMD type routing. |
| Response planning | Original 750 bundle eligible hypothetically. Optional budget 500 rejects requested 750 bundle; individual alternatives depend on prerequisites. Reactivate CASE-02 to reset. |
| Knowledge library | Find guidance without generation; inspect sources and caveats. |
| Investigation room | No call simply by opening/configuring; consent/start required for live test. |
| Reports & research | Export values match case; frozen final scores distinguished from temporal backtest. |
| Earlier preview | Replay/sandbox/continuity render without silently replacing guided-case state. |
| Logout | Download work first; authentication and provider state cleared. |

## Owner verification commands
From the release root; verify is read-only. Other checks can write .release-checks and expand the catalog. Offline provider mocks do not incur paid inference.

```powershell
& '..\..\.venv-rag\Scripts\python.exe' -B scripts/value_release/build_release.py --verify --root .
& '..\..\.venv-rag\Scripts\python.exe' -B scripts/value_release/build_release.py --probe --root .
& '..\..\.venv-rag\Scripts\python.exe' -B scripts/value_release/build_release.py --tests --root .
& '..\..\.venv-rag\Scripts\python.exe' -B scripts/value_release/build_release.py --entry-checks --root .
```

Record pass/fail, screenshot, case/run ID, model and provider diagnostics. Local tests do not certify hosted behavior or semantic support. No exhaustive bug-free claim is made.
