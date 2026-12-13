# Phase 5: Finalization and Public Deployment Readiness — Final Report

Date: Wed Oct 14 2026  
Decision: PASS

## Changes made and files changed

Task 1 (documentation audit/correction): 
- `backend/evaluate.py`: added `_repo_root()` and `_relative_to_repo()` helpers, use repo-relative paths in output; improved held-out heading and note to distinguish RF-only (0.5) from two-stage (configured production 0.65); clarified note text.
- `backend/evaluation/EVALUATION_REPORT.md`: path to repo-relative, held-out heading updated, note updated (string edits preserving metrics).
- `backend/evaluation/evaluation_results.json`: dataset/model paths repo-relative, final_test.note updated (JSON string edit preserving metrics/sha256s/timestamps).
- `backend/model/MODEL_CARD.md`: held-out heading updated to explicitly distinguish both thresholds.
- `backend/data/README.md`: clarified dataset is tracked and read-only; explicit retrain instructions.
- `REVIEW_03_RUNBOOK.md`: corrected stale description (dataset not auto-generated at startup).
- `REPORT_REVIEW03_DRAFT.md`: minor clarification referencing evaluation outputs.

Task 3 (portability/setup):
- `backend/README.md`: added environment variables table, artifact checks/retrain commands already present; clarified env vars.
- `README.md`: expanded env overrides (DATA_DIR/MODEL_DIR) and portability notes.

Task 4 (public hosting): 
- `DEPLOYMENT.md` (new): architecture, API routes, install/start/checks/testing, env vars, portability, deployment requirements (React/Vite, FastAPI behind proxy, TLS, writable storage, in-memory state, background tasks/serverless caveats), CORS/API base, filesystem assumptions/simulator lifecycle, unsafe exposure identification + blocking (proxy rules, operator-only access, CORS, defense-in-depth), safe public demo recommendation (abuse protection/request limits), evaluation/model-card consistency, release archive guidance.

## Commands executed and exit codes

1. `cd backend && .venv/bin/python -m pytest -v` → exit 0 (66 passed).  
2. `cd backend && .venv/bin/python -m ml_model --check` → exit 0 (model artifacts OK, sklearn 1.9.1, 7 features).  
3. `cd backend && RANSOMSHIELD_API=http://127.0.0.1:8000 .venv/bin/python verify_backend.py` → exit 0 (authored=38 executed=38 passed=38 failed=0 skipped=0; completed in background, results received).  
4. `cd /home/maddy/Downloads/RansomShield_Review03_50percent_UPDATED/behavioural-ransomware-detection-dashboard && npm run build` → exit 0 (built in ~9.97s; dist created).  
5. Model/dataset sha256 comparison → exit 0 (unchanged).  
6. Release archive creation → exit 0.

## Test counts and results
- Backend pytest: 66 passed, 0 failed. Tests cover detection consistency, evaluation, incident lifecycle, model artifact safety/503, monitor health, response hardening, simulator lifecycle, verify harness.
- Backend verification harness: 38/38 checks passed (no skips, no failures). Ran against real backend at :8000 (user server untouched).
- Frontend build: succeeded; no build errors (chunk size warning noted, non-blocking).

## Model and dataset hash comparison
- `backend/model/ransomware_rf.joblib`: 7f0fa2d8e6388bbe0df3dec74c50588d7a35f566932774322607f7155ae3fe9e (unchanged)
- `backend/data/synthetic_behavioral_dataset.csv`: b846ffc54cb3bc57bbf410c514e9371c18cbe1fd85b2bd3a8860f329cbf2207d (unchanged)

## Release ZIP inventory and size

Archive: `/tmp/RansomShield_Phase5_Release.zip`
- Compressed: 534395 bytes (~522 KB)
- Uncompressed: 2050361 bytes (~2.00 MB)
- Files (excluding excluded): 51 files total in archive
- Key inclusions: backend source (config/main/ml_model/monitor/simulator/response/audit/evidence/run_backend/requirements/pytest.ini/verify_backend/README/tests), model/ (MODEL_CARD.md + ransomware_rf.joblib), data/ (synthetic_behavioral_dataset.csv + README), evaluation/ (EVALUATION_REPORT.md + evaluation_results.json), frontend src/, package.json/package-lock.json, vite.config.js, index.html, root README/REPORT/REVIEW/RUNBOOK/SLIDE_CONTENT, DEPLOYMENT.md
- Excluded categories: `.venv`, `node_modules`, `dist` (build output; document build), `backend/__pycache__`, `backend/tests/__pycache__`, `.pytest_cache`, `backend/logs/*.log/*.json/*.jsonl`, `backend/test_environment/*`, `.git` (as configured)

## Remaining deployment blockers and risks
- No authentication/rate-limiting (by design, localhost-only single-operator lab). Must add auth + rate limits + abuse protection before public exposure.
- In-memory state (`LabSession`) — not replicated; horizontal scaling requires sticky sessions and shared state (not implemented). 
- Background model (async broadcaster, daemon sensor thread, subprocess) — not suitable for typical short-lived serverless (e.g., AWS Lambda) without persistent process model; needs persistent VM/container with writable filesystem.
- WebSocket `/ws` requires persistent connection; proxy must support WS upgrade.
- Writable persistent storage required for `RANSOMSHIELD_LAB_DIR` and `RANSOMSHIELD_LOG_DIR` (simulator writes, logs append). Ephemeral read-only storage breaks functionality.
- Simulator lifecycle bounds exist (grace+kill, path enforcement) but lab dir isolation must be maintained operationally in multi-tenant contexts.
- Evaluation outputs contain repo-relative paths; if project moved, regenerate or adjust as needed.

## Conclusion
All Phase 5 tasks completed: docs fixed/verified for consistency, portability documented, hosting/deployment/security guidance provided (including explicit blocking of unsafe unauthenticated state-changing endpoints), regression verification passed (pytest 66/66, harness 38/38, npm build OK, artifacts unchanged), release archive prepared with clean exclusions and inventory. No destructive actions, no tests weakened, no silent retraining/overwrites.

Decision: **PASS — Phase 5 complete; do not deploy publicly without review approval.**
