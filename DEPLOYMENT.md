# RansomShield — Public Deployment Readiness and Security

This document covers portability, setup, hosting considerations, security boundaries, and safe public demo recommendations (Phase 5).

## 1. Architecture (current)

- Frontend (React + Vite): `src/`, built to `dist/`. API base via `VITE_API_BASE_URL` (defaults same-origin proxied by Vite in dev). See `vite.config.js` for proxy of `/api` and `/ws` to backend.
- Backend (FastAPI): Python in `backend/`. Reads/writes only to project-relative directories configured via env (defaults under `backend/`). 
- Filesystem sensor: polls `RANSOMSHIELD_LAB_DIR` (default `backend/test_environment/`). Simulator only touches that lab directory (enforced by `simulator.safe_path`).
- Inference: loads model from `RANSOMSHIELD_MODEL_DIR` (default `backend/model/`) and dataset from `RANSOMSHIELD_DATA_DIR` (default `backend/data/`) — **read-only**. Retraining is explicit only (`python -m ml_model --retrain`).
- Storage: in-memory `LabSession` state; logs under `RANSOMSHIELD_LOG_DIR` (default `backend/logs/`, append-only `audit.jsonl` and `incidents.log`); simulator phase under logs. Background tasks: `broadcaster()` async task, sensor thread, simulator subprocess (Popen).

Single source of truth: `GET /api/state`. State-changing endpoints: `POST /api/simulate/full-workflow?scenario=...`, `POST /api/response`, `POST /api/reset`.

## 2. API routes (frontend-used)

- GET `/api/health` — liveness, sensor/model status, `model_error` if degraded (ModelArtifactError).
- GET `/api/state` — full dashboard state.
- GET `/api/model` — algorithm, synthetic metrics, feature importance.
- WS `/ws` — state broadcasts on change.
- POST `/api/simulate/full-workflow?scenario=...` — start scenario (400 invalid, 409 running).
- POST `/api/response` — record safe simulated containment (409 if nothing to contain, 503 if model unusable).
- POST `/api/reset` — clear telemetry/score/incidents/response (preserves append-only audit trail).

## 3. Installation

Backend:
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Frontend:
```bash
npm install
```

Dependencies (Python): fastapi, uvicorn, numpy, pandas, scikit-learn, joblib, pytest (test).

## 4. Startup, shutdown, model/artifact checks, testing

Model/artifact checks (read-only):
```bash
cd backend
.venv/bin/python -m ml_model --check
```

Explicit retrain (only if needed):
```bash
cd backend
.venv/bin/python -m ml_model --retrain
```

Local backend:
```bash
cd backend && .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Local frontend (dev):
```bash
npm run dev
```

Frontend build (production/static):
```bash
npm run build
```

Backend tests:
```bash
cd backend && .venv/bin/python -m pytest -v
```

End-to-end harness:
```bash
cd backend && RANSOMSHIELD_API=http://127.0.0.1:8000 .venv/bin/python verify_backend.py
```

Shutdown: stop uvicorn (Ctrl+C). Backend stops sensor, broadcaster task, and simulator subprocess gracefully.

## 5. Portability and environment variables

All filesystem paths are configurable; non-absolute paths are resolved relative to `backend/`.

| Variable | Default | Notes |
|---|---|---|
| `RANSOMSHIELD_LAB_DIR` | `backend/test_environment` | Only location touched by simulator. Created if missing. |
| `RANSOMSHIELD_DATA_DIR` | `backend/data` | Read-only dataset. |
| `RANSOMSHIELD_MODEL_DIR` | `backend/model` | Read-only model bundle. |
| `RANSOMSHIELD_LOG_DIR` | `backend/logs` | Append-only audit/incidents/simulator phase. Created if missing. |
| `DETECTION_WINDOW_SECONDS` | `3` | Feature window length. |
| `RISK_THRESHOLD` | `0.65` | Two-stage decision threshold. |
| `ACTIVITY_GATE_MIN_RATE` | `8` | Burst gate (writes+renames+deletes/sec). |
| `INCIDENT_HOLD_SECONDS` | `180` | Genuine inactivity hold before release. |
| `LAB_ENDPOINT_ID` | `LAB-LOCAL-001` | Endpoint identity. |
| `CORS_ORIGINS` | `http://localhost:5173,...,http://127.0.0.1:4173` | Comma-separated; allow_credentials=false. |
| `RANSOMSHIELD_RESPONSE_MODE` | `SIMULATE` | `SIMULATE` or `DRY_RUN`; other values rejected at import (safety). |
| `SIMULATOR_STOP_GRACE_SECONDS` | `5` | Cooperative stop grace before kill. |
| `SENSOR_STALE_SECONDS` | `5` | Sensor staleness threshold. |
| `VITE_API_BASE_URL` | empty | If set, frontend uses that base for API; else same-origin (dev proxy). |
| `VITE_HOST`, `VITE_PORT`, `VITE_PREVIEW_PORT` | `127.0.0.1`, `5173`, `4173` | Vite dev/preview binding (localhost-only recommended). |

Hardcoded absolute paths in source: none. Evaluations use repo-relative paths where applicable. `dist/index.html` uses root-relative `/assets/...` (correct for hosting at site root).

## 6. Deployment requirements

### React/Vite
- Build: `npm run build` produces static `dist/`. Serve with any static file server (nginx, Caddy, Apache). If hosting under a subpath, set `base` in `vite.config.js`.
- API connectivity: frontend talks to backend via `VITE_API_BASE_URL` (e.g., `https://backend.example.com`) or same-origin. CORS must allow the frontend origin.
- HTTPS recommended for public; cookies not used.

### FastAPI
- Run behind a reverse proxy (nginx, Caddy) for TLS, timeouts, connection limits, and path-based access control.
- Bind to localhost in single-operator case (`127.0.0.1`). Do not bind to `0.0.0.0` without defense-in-depth.
- Persistent writable storage for `RANSOMSHIELD_LAB_DIR`, `RANSOMSHIELD_LOG_DIR`. Ephemeral filesystem (serverless/CF Workers style, read-only root) will not work (sensor polls, simulator writes, logs append, phase file). 
- In-memory state: `LabSession` is per-process; multiple replicas lose coherence; sticky sessions needed if scaling horizontally. No cross-process replication implemented.
- Long-lived background work: async broadcaster (1s tick), daemon sensor thread, subprocess (Popen). Not suitable for typical short-lived serverless invocations without persistent process model.

## 7. API base URL and CORS
- Frontend: `VITE_API_BASE_URL` set to backend origin (or omit if same-origin). API client in `src/api.js` prepends BASE.
- Backend CORS: configured via `CORS_ORIGINS` (comma-separated). `allow_credentials` is `False`. No wildcard origins in default; restrict to exact frontend origin(s).

## 8. Background tasks, filesystem assumptions, simulator lifecycle
- Broadcaster task runs continuously while app alive (publishes state deltas to `/ws`).
- Sensor thread polls filesystem on `poll_interval=0.15s`; health computed from last scan age/errors.
- Simulator is launched as subprocess: `[PYTHON_EXECUTABLE, "simulator.py", scenario]`, `stdout/stderr=DEVNULL`. Tracks `process`, supports cooperative stop (SIGTERM) with grace (`SIMULATOR_STOP_GRACE_SECONDS`), then kill if timeout; reaps before clearing. Phase written to `SIMULATOR_PHASE_PATH`.
- Simulator paths enforced inside `TEST_DIR` via `safe_path` (rejects anything outside). Writes/renames/deletes only lab files. `ARTIFACT_LIMIT`, slow trim keep housekeeping below gate.
- Logs: `audit.jsonl` append-only (no truncate); `incidents.log` append-only, boundary markers on reset; failures degrade safely.
- Model loading: cached in `ensure_model` (lru_cache maxsize=1); failure raises `ModelArtifactError`, mapped to HTTP 503, health reports `degraded` + `model_error`.

## 9. Unsafe public exposure — identify and block

State-changing endpoints must NOT be exposed to unauthenticated public internet:
- `POST /api/simulate/full-workflow` (can start subprocess, create/modify files in lab dir)
- `POST /api/response` (records simulated containment, may open incident; operator action)
- `POST /api/reset` (clears in-memory state; preserves append-only audit trail but resets demo)

Read-only endpoints can be exposed carefully but still reveal system state: `/api/state`, `/api/model`, `/api/health`, `/ws`.

### Block recommended
1. **Do not expose the existing localhost-only backend directly to the public internet.** Bind backend to `127.0.0.1` only; put behind a reverse proxy on a private network/operator-only endpoint.
2. **Path-based blocking at reverse proxy** (example nginx):
   - Allow `/api/health`, `/api/state`, `/api/model`, `/ws` for the demo.
   - Deny or require auth for `/api/simulate/*`, `/api/response`, `/api/reset`.
   - Return 403 for state-changing routes if accessed publicly.
3. **Operator-only access**: use SSH tunnel (`-L`), VPN, or IP allowlist. Never serve backend on `0.0.0.0` without auth+rate limits.
4. **CORS restrictiveness**: set `CORS_ORIGINS` to the exact public frontend origin(s). Do not use `*`.
5. **Defense-in-depth** (optional, not implemented): consider a `PUBLIC_DEMO_MODE` flag that disables state-changing endpoints (return 403) or a read-only facade. If adding such flag later, default must be `false`; do not add credentials/secrets in source.

### Abuse protection / request limits
- Rate-limit `/api/simulate/*`, `/api/response`, `/api/reset` at proxy (e.g., `limit_req` in nginx, per IP). 
- Limit `/ws` connections and message rates. 
- Timeouts: use reasonable timeouts (backend client uses 8000ms/15000ms; proxy should also enforce).
- Resource bounds: simulator respects `ARTIFACT_LIMIT`; subprocess lifecycle bounded by grace; sensor bounded by deque sizes.

## 10. Safe public demo recommendation

Proportionate approach for a safe public demo:
- Keep backend **localhost-only** or on an operator-controlled network; do not open unauthenticated state-changing routes to the public.
- Prefer a **read-only demo**: either (a) proxy-block state-changing routes and allow only read endpoints, or (b) run the backend in a controlled environment and expose only the frontend (with frontend configured to hit a read-only API). 
- If state-changing actions must be available in a public demo, require strong authentication (e.g., OAuth/proxy auth) and per-session isolation (ephemeral lab dirs, per-session in-memory state). The current prototype has no auth; do **not** rely on obscurity.
- Isolate lab: `RANSOMSHIELD_LAB_DIR` must be a bounded, disposable temp dir per session; ensure subprocesses cannot escape it. The code enforces containment to that dir but lifecycle isolation must be maintained operationally.
- Audit visibility: preserve append-only logs (do not expose raw logs to public; surface sanitized incident summaries).
- Do not claim production readiness or real-world performance. Display the synthetic-lab disclaimers present in `README.md`, `MODEL_CARD.md`, and `evaluation/EVALUATION_REPORT.md`.

## 11. Evaluation outputs and model/card consistency (Task 1 verification)

Evaluation outputs (MD/JSON) and MODEL_CARD agree after edits: 
- Held-out section distinguishes RF-only at 0.5 vs two-stage at configured production threshold 0.65. 
- Dataset/model paths are repo-relative in evaluation outputs.
- Model/dataset hashes match tracked artifacts. Model card references evaluation outputs.

## 12. Release archive (Task 2)

Create clean source release (exclude caches, .venv, node_modules, dist, runtime artifacts). Include source, tests, model/dataset, evaluation outputs, docs.

To build archive (example):
```bash
cd /home/maddy/Downloads/RansomShield_Review03_50percent_UPDATED
rm -f RansomShield_Phase5_Release.zip
zip -r RansomShield_Phase5_Release.zip \
  behavioural-ransomware-detection-dashboard \
  -x "behavioural-ransomware-detection-dashboard/backend/.venv/*" \
  -x "behavioural-ransomware-detection-dashboard/node_modules/*" \
  -x "behavioural-ransomware-detection-dashboard/dist/*" \
  -x "behavioural-ransomware-detection-dashboard/backend/__pycache__/*" \
  -x "behavioural-ransomware-detection-dashboard/backend/**/__pycache__/*" \
  -x "behavioural-ransomware-detection-dashboard/backend/.pytest_cache/*" \
  -x "behavioural-ransomware-detection-dashboard/backend/logs/*.log" \
  -x "behavioural-ransomware-detection-dashboard/backend/logs/*.json" \
  -x "behavioural-ransomware-detection-dashboard/backend/logs/*.jsonl" \
  -x "behavioural-ransomware-detection-dashboard/backend/test_environment/*" \
  -x "behavioural-ransomware-detection-dashboard/backend/test_environment/**/*" \
  -x "behavioural-ransomware-detection-dashboard/.git/*" \
  -x "behavioural-ransomware-detection-dashboard/**/*.pyc"
```

Inventory (current working tree, excluded as above):
- Backend source: config.py, main.py, ml_model.py, monitor.py, simulator.py, response.py, audit.py, evidence.py, run_backend.sh, requirements.txt, pytest.ini, verify_backend.py, README.md, tests/, model/ (includes MODEL_CARD.md, model artifact), data/ (includes dataset, README), evaluation/ (includes MD+JSON).
- Frontend: src/, index.html, package.json, vite.config.js, README.md, dist/ (excluded from source-archive; build required).
- Docs: README.md (root), REPORT_REVIEW03_DRAFT.md, REVIEW_03_RUNBOOK.md, REVIEW_03_SLIDE_CONTENT.md, DEPLOYMENT.md (this file).

## 13. Verification status
- pytest: 66 passed.
- verify_backend.py: 38/38 passed (authored/executed/passed/failed/skipped = 38/38/38/0/0), isolated against real backend at :8000 (user’s server untouched).
- npm build: succeeded (dist generated; gzip sizes reported).
- Model/dataset hashes: unchanged (7f0fa2d8…, b846ffc5…).
- Evaluation consistency: MD/JSON/MODEL_CARD agree after edits.

## Notes on limitations
- No authentication or rate-limiting implemented (by design, localhost-only single-operator lab). This must be addressed before any public exposure.
- In-memory state; non-replicable. Subprocess/threaded model — not serverless-friendly.
- Response is simulation-only by design; safety enforced via config/guards.
- Synthetic dataset; metrics are lab-only, not real-world benchmarks.
