# RansomShield Review-04 Viva Preparation Guide (Frontend, Backend & ML Pipeline)

> Generated from actual source code in this repository. No application code, security settings, tests, model files, or datasets were modified.  
> Project root: `behavioural-ransomware-detection-dashboard/`  
> Date generated: 2026-10-27

---

## 1) Project Architecture and Data Flow (Frontend → Backend → Dashboard Update)

### High-level architecture (verified)
```mermaid
graph TD
  A[React/Vite Frontend - src/main.jsx] -->|HTTP GET/POST to /api/*| B[FastAPI Backend - backend/main.py]
  B --> C[LabSession - backend/main.py]
  C --> D[Sensor - backend/monitor.py]
  C --> E[ML Model - backend/ml_model.py]
  C --> F[Simulator - backend/simulator.py]
  C --> G[Response/Evidence/Audit - backend/response.py, evidence.py, audit.py]
  D --> H[(backend/test_environment/)]
  F --> H
  B --> I[(backend/model/ransomware_rf.joblib)]
  B --> J[(backend/data/synthetic_behavioral_dataset.csv)]
  B --> K[(backend/logs/*)]
  B -->|WebSocket /ws| A
  A -->|Polls every 1000ms via api.state()| B
```

**Data flow (step by step, verified):**
1. **Frontend boot**: `src/main.jsx:createRoot(document.getElementById("root")).render(<App />)`. App sets up polling (`POLL_MS=1000`, `useEffect` at ~line 692-728), calls `api.state()` repeatedly.
2. **API request**: `src/api.js:request()` builds URL via `BASE = (import.meta.env.VITE_API_BASE_URL||"").replace(/\/$/,"")` + path, uses `fetch` with timeout `TIMEOUT_MS=8000`. For POST sets `Content-Type: application/json` (no body sent by current calls). Returns parsed JSON or throws with `error.status`.
3. **Backend routing**: `backend/main.py:app = FastAPI(...)` with CORS from `config.CORS_ORIGINS`, lifespan starts sensor + ensures model + starts broadcaster task.
4. **State assembly**: `GET /api/state` → `build_state()` (line ~603-608) calls `session.evaluate()` then returns `session.state_locked()` under lock. `POST` endpoints go through session methods.
5. **Evaluation**: `LabSession.evaluate()` (line ~309-376) calls `sensor.features()`, `predict(features)`, applies activity gate + threshold, manages latch/incident lifecycle, updates `live_window`, may call `session._open_case()` which calls `response.contain()`.
6. **Sensor telemetry**: `Sensor` polls `TEST_DIR` every 0.15s (`monitor.py:_poll`), tracks creates/writes/renames/deletes, computes entropy deltas on writes, stores events in deque, computes features via `features()` over last `WINDOW_SECONDS`.
7. **ML prediction**: `ml_model.predict(features)` loads validated bundle via `ensure_model()` (cached), builds DataFrame in `FEATURES` order, returns `predict_proba` for class 1, importance sorted.
8. **Response**: If threat/latch conditions met, `session._open_case()` creates incident, calls `response.contain()` which calls `evidence.build_manifest()`, `audit.record()`, writes to `logs/incidents.log` via `log_action()`, returns simulated response.
9. **Dashboard update**: Frontend receives state, updates React state (`state`, `history`), computes derived values (`detectionPresentation`, `buildResponseSteps`), renders charts/tables/panels. WebSocket `/ws` also broadcasts state (line ~786-798, broadcaster at ~610-634).

**Source files:** `src/main.jsx`, `src/api.js`, `backend/main.py`, `backend/monitor.py`, `backend/ml_model.py`, `backend/simulator.py`, `backend/response.py`, `backend/evidence.py`, `backend/audit.py`, `backend/config.py`

---

## 2) Frontend Structure

### Entry point
- **File:** `src/main.jsx:1-3, 2389`  
  - Imports React, createRoot, icons, recharts, api, styles.  
  - `createRoot(document.getElementById("root")).render(<App />)` at end.
- **HTML:** `index.html` (exists in repo root).

### Routing (if present)
- **Verified:** No external router (React Router) imported/used. Routing is **state-based** via `const [page, setPage] = useState("Overview")` in `App` (line ~598), `navigate(label)` sets page and closes mobile menu (line ~827-830), `renderPage()` switches on `page` (line ~838-854). Pages are component functions defined in same file (e.g., `Overview`, `Monitoring`, `BehaviouralEvents`, `Endpoints`, `DetectionEngine`, `Alerts`, `Incidents`, `Evidence`, `Response`, `Analytics`, `Sandbox`, `Architecture`, `Settings`).

### Important components (verified)
- **Shell/layout:** `App` (line ~598+) - sidebar nav, topbar, content area, footer (line ~1033-1036 now includes `CopyrightNotice`), modals.
- **UI primitives:** `Badge`, `StatusBadge`, `Card`, `MetricCard`, `PageHeader`, `Empty`, `GateNotice`, `ReadOnlyNotice`, `ConnectionPill` (line ~138-279).
- **Domain components:** `Pipeline`, `ProcessTree`, `EventRow`, `Workflow`, `ChartTooltip`, `ChartState`, `ReliabilityBanner` (line ~304-596).
- **Pages:** `Overview`, `Monitoring`, `BehaviouralEvents`, `Endpoints`, `DetectionEngine`, `Alerts`, `Incidents`, `Evidence`, `Response`, `Analytics`, `Sandbox`, `Architecture`, `Settings` (defined throughout `main.jsx`).
- **New components:** `src/components/common/CopyrightNotice.tsx` reads `src/config/copyright.config.json` and renders attribution/copyright.

### State management
- **Verified:** Local React state via `useState`/`useEffect`/`useRef`/`useMemo`/`useCallback`. No Redux/Zustand. Key state in `App`: `page`, `mobileOpen`, `collapsed` (persisted to `localStorage` key `ransomshield.sidebarCollapsed`), `state`, `status` ("connecting"|"online"|"offline"), `history` (array of last 60 samples), `startingDemo`, `selectedEvent`, `notice`, `operatorBlocked`, `tick`. Derived: `online`, `demoRunning`, `canOperate` (based on `OPERATOR_CONTROLS_ALLOWED` and `operatorBlocked`).

### API service/helper
- **File:** `src/api.js`  
  - `BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "")` (line 9)  
  - `url(path)` returns `${BASE}${path}` (line 11)  
  - `TIMEOUT_MS = 8000` (line 13)  
  - `request(path, {method="GET", timeout=TIMEOUT_MS}={})` (line 15-42): AbortController timeout, sets `Content-Type: application/json` only for POST, parses JSON/text, throws Error with `error.status` if not ok  
  - Export `api = { base, health, state, model, runWorkflow, contain, reset }` (line 44-57)

### Polling mechanism
- **File:** `src/main.jsx:692-728`  
  - `useEffect` polls every `POLL_MS=1000` (line 18). Uses `inFlight.current` ref to prevent overlapping requests. On success: sets `state`, `status="online"`, pushes to `history` if `live_window.sampled_at` exists (keeps last `HISTORY_MAX=60`), updates `history` with `{t, live, entropy, burst}`. On error: sets `status="offline"`, `state=null`, clears `history`. Also has `refresh()` that resets state/status and increments `tick`.

### CSS/design system
- **File:** `src/styles.css` (large file)  
  - CSS variables in `:root` (line ~6-88): colors (`--bg-0/1/2`, `--surface-*`, `--text/*`, `--blue/cyan/green/amber/red/purple`), layout (`--sidebar-width`, `--topbar-height`, `--content-max`), spacing/radii/shadows, Inter font.  
  - Dark navy SOC theme, gradients, glassmorphism effects. Responsive breakpoints handled via media queries (e.g., `.mobile-only` shown at max-width ~980px). Footer styles added for copyright notice.

### Build command
- **File:** `package.json:1-24`  
  - `"dev": "vite"`  
  - `"build": "vite build"`  
  - `"preview": "vite preview"`  
  - Dependencies: `vite ^6.1.0`, `@vitejs/plugin-react ^4.4.1`, `react ^19.0.0`, `react-dom ^19.0.0`, `lucide-react ^0.468.0`, `recharts ^2.15.1`

---

## 3) Backend Structure

### FastAPI application entry point
- **File:** `backend/main.py:666-798`  
  - `app = FastAPI(title="RansomShield Backend", version="1.1.0", lifespan=lifespan)` (line 666)  
  - CORS middleware (line 667-673): allows methods GET,POST, all headers, credentials False, origins from `config.CORS_ORIGINS`  
  - Lifespan (line 638-663): starts `sensor.start()`, calls `ensure_model()` (logs error if fails), starts `broadcaster()` task, cancels on shutdown, calls `session.stop_simulator(reason="shutdown")`, `sensor.stop()`

### Configuration
- **File:** `backend/config.py`  
  - Paths resolved relative to `BASE_DIR` with env overrides (`_env_path`). Creates dirs.  
  - Constants: `MODE="SAFE_LAB"`, `WINDOW_SECONDS` (default 3), `RISK_THRESHOLD` (default 0.65), `BURST_GATE_MIN` (default 8), `INCIDENT_HOLD_SECONDS` (180), `MAX_INCIDENTS=20`, `EVENT_LIMIT=120`  
  - Response: `RESPONSE_MODE` via `resolve_response_mode()` allows only `SIMULATE`/`DRY_RUN`, sets `SIMULATION_ONLY=True` (line ~175-220)  
  - Public demo: `PUBLIC_DEMO_MODE` defaults True if env not set/falsey; `_resolve_public_demo_mode` returns False only for `"false","0","off","no"` (line ~223-240)  
  - CORS origins default includes localhost:5173/4173  
  - `PYTHON_EXECUTABLE = sys.executable`

### API endpoints (verified)
- **File:** `backend/main.py`  
  - `GET /api/health` (line ~686-714): returns sensor health, model/sklearn version or error, config values  
  - `GET /api/state` (line ~717-719): `return build_state()`  
  - `GET /api/model` (line ~722-724): `return model_report()`  
  - `POST /api/response` (line ~727-749): checks `PUBLIC_DEMO_MODE` → 403 if true; ensures evaluated; if incident open returns it; else requires `detection.label == "RANSOMWARE_LIKE"` else 409; calls `session._open_case()`  
  - `POST /api/reset` (line ~752-760): checks `PUBLIC_DEMO_MODE` → 403 if true; returns `session.reset(clear_log=True)`  
  - `POST /api/simulate/full-workflow?scenario=...` (line ~763-783): checks `PUBLIC_DEMO_MODE` → 403 if true; validates scenario in `SCENARIOS`; calls `session.start_simulator(scenario)`  
  - `WebSocket /ws` (line ~786-798): accepts, adds to clients, sends initial state, echoes/keeps alive

### Monitoring sensor
- **File:** `backend/monitor.py`  
  - Polls every 0.15s (`poll_interval`), scans `root.rglob("*")` tracking inode/size/mtime. Detects creates/writes/renames/deletes. Renames detected by inode reuse (removed+added same inode). Computes entropy on writes via `file_entropy()` reading first 4096 bytes. Events stored in `deque(maxlen=2000)`, severity classified by window rate. `features(seconds=WINDOW_SECONDS)` computes rates and entropy delta/unique files. Health reports ONLINE/STARTING/DEGRADED/STOPPED based on thread alive, scan age, errors.

### Feature extraction
- **File:** `backend/monitor.py:258-320` - `features()` returns dict with `writes_per_sec`, `renames_per_sec`, `deletes_per_sec`, `creates_per_sec`, `extension_changes_per_sec` (computed as `renames*0.7 + deletes*0.15`), `entropy_delta` (mean of write deltas), `unique_files_per_sec`, `window_seconds`, `event_count`, `event_mix`.  
- **File:** `backend/ml_model.py:28-41` - `FEATURES` list in exact order: `["writes_per_sec","renames_per_sec","deletes_per_sec","creates_per_sec","extension_changes_per_sec","entropy_delta","unique_files_per_sec"]`

### ML model loading/prediction
- **File:** `backend/ml_model.py`  
  - Loads via `ensure_model()` (cached with `@lru_cache(maxsize=1)`, read-only, never trains) - validates paths exist, dataset schema, bundle structure, feature schema matches, sklearn version matches, model has `predict_proba`/`feature_importances_`, feature count matches. Raises `ModelArtifactError` on any issue with recovery message.  
  - `predict(features)` builds DataFrame in FEATURES order with `float(features.get(k,0.0))`, calls `model.predict_proba(row)[0][1]`, returns probability/score/importance/metrics. Label set as `RANSOMWARE_LIKE` if probability >= 0.5 in predict() (note: main.py applies gate+threshold separately).  
  - Artifacts: `MODEL_PATH = MODEL_DIR / "ransomware_rf.joblib"`, `DATASET_PATH = DATA_DIR / "synthetic_behavioral_dataset.csv"` (from config). `train_model()` creates RF with `n_estimators=180, max_depth=9, class_weight="balanced", n_jobs=-1`, saves bundle `{"model": model, "metrics": {...}}`.

### Simulator
- **File:** `backend/simulator.py`  
  - Scenarios in `SCENARIOS`: `full_workflow`, `mass_rename`, `entropy_spike`, `benign_baseline` with stage lists. Writes phases to `SIMULATOR_PHASE_PATH`. Touches only files under `TEST_DIR` (validated by `safe_path()`). Never encrypts - overwrites with `os.urandom(4096)`, renames to `.locked-demo`, deletes some. Handles SIGTERM/SIGINT cooperatively via `STOP` event. Started by `LabSession.start_simulator()` via subprocess calling `simulator.py <scenario>`.

### Response logic
- **File:** `backend/response.py`  
  - `contain()` asserts simulation-only (`_assert_simulation_only()` checks `SIMULATION_ONLY` and `RESPONSE_MODE` in `("SIMULATE","DRY_RUN")`), builds evidence manifest via `evidence.build_manifest()`, records audit via `audit.record()`, appends to `logs/incidents.log` via `log_action()`, returns simulated response dict with `process_termination="SIMULATED_SAFE_MODE"`, `network_isolation="SIMULATED_ISOLATION"`, `host_changes="NONE"`.  
  - `main.py:LabSession._open_case()` creates incident record, calls `contain()` with snapshot, inserts into incidents list (max `MAX_INCIDENTS`).

### Health checks
- **File:** `backend/main.py:686-714` (`/api/health`), `backend/monitor.py:144-172` (`Sensor.health()`).

---

## 4) Exact Communication Method Between Frontend and Backend

### API base URL
- **File:** `src/api.js:9` - `const BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");`  
- **Default behavior:** If empty string, `url()` produces paths like `/api/state` (same-origin). Vite dev server proxies to backend per comment in api.js:1-8 and `vite.config.js` (exists). Production can set `VITE_API_BASE_URL` for different origin.

### Representative actual API paths, methods, response formats

| Endpoint | Method | Request | Response (verified structure) | Notes |
|----------|--------|---------|-------------------------------|-------|
| `/api/health` | GET | None | `{status, mode, sensor, sensor_detail:{thread_alive,last_scan_age_seconds,scan_count,error_count}, model, sklearn_version, model_error, test_directory, endpoint_id, window_seconds, risk_threshold, burst_gate_min, deployment_boundary}` | See main.py:686-714 |
| `/api/state` | GET | None | Full state object from `build_state()` including `detection`, `live_window`, `features`, `response`, `incidents`, `endpoints`, `simulator`, `sensor`, `model`, `events` (see main.py:573-598) | Polled every 1000ms by frontend |
| `/api/model` | GET | None | `model_report()` output: `{algorithm, status, metrics, features, n_estimators, max_depth, sklearn_version, feature_importance:[{feature,importance}]}` | main.py:722-724, ml_model.py:246-265 |
| `/api/response` | POST | None (no body) | On success: active response object from `contain()` (see response.py:107-165). Errors: 403 if PUBLIC_DEMO_MODE, 409 if no qualifying detection, 503 if model artifact error | main.py:727-749 |
| `/api/reset` | POST | None | Result from `session.reset()`: `{reset:true, mode, endpoint, audit:{action,recorded,error}}` | main.py:752-760 |
| `/api/simulate/full-workflow` | POST | Query param `scenario` (default "full_workflow") | `{started:true, scenario, stages, endpoint, mode, message, simulator:{...}}` | main.py:763-783 |
| `/ws` | WebSocket | Text messages (ping/pong style) | Server sends `{"type":"state","data":{...}}` on connect and when state changes (broadcaster) | main.py:786-798, 610-634 |

**Response formats:** JSON for HTTP, JSON over WebSocket. Errors return JSON with `detail` (and sometimes extra fields). Frontend parses response text as JSON with fallback to `{detail:text}`.

---

## 5) Actual ML Algorithm, Features, Artifacts, Prediction, Gate, Threshold, Window

### Algorithm
- **Verified:** Random Forest Classifier (`sklearn.ensemble.RandomForestClassifier`) - `ml_model.py:129-144` in `train_model()`. Algorithm name reported as "Random Forest" in `model_report()` and `predict()`.

### Exact seven feature names (confirmed)
From `backend/ml_model.py:28-41`:
```python
FEATURES = [
    "writes_per_sec",
    "renames_per_sec", 
    "deletes_per_sec",
    "creates_per_sec",
    "extension_changes_per_sec",
    "entropy_delta",
    "unique_files_per_sec",
]
```
Order is fixed and used in `predict()` to build DataFrame.

### Model artifact location
- **Config:** `backend/config.py:60-70` - `MODEL_DIR = _env_path("RANSOMSHIELD_MODEL_DIR", BASE_DIR / "model")`, `MODEL_PATH = MODEL_DIR / "ransomware_rf.joblib"`, `DATASET_PATH = DATA_DIR / "synthetic_behavioral_dataset.csv"`.  
- **Actual files:** `backend/model/ransomware_rf.joblib`, `backend/data/synthetic_behavioral_dataset.csv` exist.

### Prediction process
1. `predict(features: dict)` in `ml_model.py:267-285` calls `ensure_model()` (loads/caches validated bundle).  
2. Builds `row = pd.DataFrame([[float(features.get(k,0.0)) for k in FEATURES]], columns=FEATURES)`.  
3. `probability = float(model.predict_proba(row)[0][1])` (class 1 probability).  
4. Computes feature importance from `model.feature_importances_` sorted desc.  
5. Returns `{label: "RANSOMWARE_LIKE" if probability>=0.5 else "BENIGN", probability, score: round(probability*100,1), feature_importance, metrics}`.  
6. In `main.py:LabSession.evaluate()` (line ~316-376), `result = predict(features)`, gets `probability = result["probability"]`, computes `burst = writes_per_sec + renames_per_sec + deletes_per_sec`, applies gate/threshold (see below), may call `session._latch()` and possibly `session._open_case()`.

### Activity gate
- **Config:** `BURST_GATE_MIN = float(os.getenv("ACTIVITY_GATE_MIN_RATE", "8"))` (`backend/config.py:83`)  
- **Usage:** `main.py:318-321` computes `burst = features["writes_per_sec"] + features["renames_per_sec"] + features["deletes_per_sec"]`, `gate_open = burst >= BURST_GATE_MIN`, `threat = gate_open and probability >= RISK_THRESHOLD`.  
- **Frontend display:** Pipeline shows gate status based on `live.gate_open` and burst rate vs `state.burst_gate_min`.

### Threshold
- **Config:** `RISK_THRESHOLD = float(os.getenv("RISK_THRESHOLD", "0.65"))` (`backend/config.py:82`)  
- **Usage:** Threat requires both gate open AND `probability >= RISK_THRESHOLD` (main.py:321). `ml_model.predict()` itself uses 0.5 for its own label but main.py does not rely solely on that - it applies the two-stage logic.

### Observation window
- **Config:** `WINDOW_SECONDS = float(os.getenv("DETECTION_WINDOW_SECONDS", "3"))` (`backend/config.py:81`)  
- **Usage:** Sensor accumulates events over window; `features(seconds=WINDOW_SECONDS)` filters events where `e.epoch >= time.time() - seconds`. Backend passes through to state as `window_seconds`.

---

## 6) Complete Detection Workflow Step by Step (with Mermaid Diagram)

### Step by step (verified)
1. **Sensor initialization** (backend startup): `lifespan` calls `sensor.start()` → `Sensor.start()` clears stop event, does initial scan, sets up last_entropy baseline, starts daemon thread running `_poll()` (monitor.py:229-239).
2. **Continuous polling**: `_poll()` loops every 0.15s calling `_poll_once()`, updates `last_scan_epoch`, increments counters, handles errors (monitor.py:127-142, 174-223).
3. **Event detection**: `_poll_once()` scans filesystem, compares with previous snapshot (inode/size/mtime), detects renames by inode reuse, creates/writes/deletes by diff, records entropy delta on writes (monitor.py:174-223).
4. **Event storage/classification**: `_add()` creates `Event`, appends to left of deque (max 2000). `_assign_severities()` classifies by window rate every few polls (monitor.py:94-110, 215-222).
5. **Feature extraction on demand**: When state/evaluation needed, `sensor.features(WINDOW_SECONDS)` counts events in window by type, computes rates, entropy delta mean, unique files/sec (monitor.py:258-320).
6. **State request**: Frontend polls `GET /api/state` every 1000ms; backend `build_state()` calls `session.evaluate()` then `session.state_locked()` (main.py:603-608).
7. **Evaluation**: `LabSession.evaluate()` gets features, calls `predict(features)` (ml_model.py:267-285), computes burst/gate/threat, updates live window, manages latch/incident release, may latch and/or open case (main.py:309-376).
8. **Latching logic**: If no incident open or first evaluation, latches decision via `_latch()` (sets detection dict with score/probability/confidence/risk/thresholds/features/importance). If incident open, holds previous decision but updates window_active/reason.
9. **Incident management**: If threat and no open incident, calls `_open_case()` (main.py:377-410) which creates incident record, calls `response.contain()` (response.py:107-165) which builds evidence manifest, records audit, logs action, returns simulated response. Incidents released after `INCIDENT_HOLD_SECONDS` of inactivity with no qualifying threat (main.py:412-446).
10. **State serialization**: `state_locked()` assembles full state dict with copies under lock (main.py:573-598). `/api/state` returns it.
11. **Frontend update**: Frontend receives state, updates React state, recomputes derived views (charts from history, pipeline, detection presentation, workflow steps), re-renders.

### Mermaid architecture diagram
```mermaid
graph TD
  subgraph Frontend["Frontend (React/Vite) - src/"]
    UI[App & Pages - main.jsx]
    API[src/api.js]
    CSS[styles.css]
  end
  
  subgraph Backend["Backend (FastAPI) - backend/"]
    FAST[main.py - FastAPI app, routes, LabSession]
    MON[monitor.py - Sensor]
    ML[ml_model.py - RF model]
    SIM[simulator.py - Safe simulator]
    RESP[response.py - Containment]
    EV[evidence.py]
    AUD[audit.py]
    CFG[config.py]
  end
  
  subgraph Storage["Storage/Artifacts"]
    LAB[(test_environment/)]
    MOD[(model/ransomware_rf.joblib)]
    DAT[(data/synthetic_behavioral_dataset.csv)]
    LOG[(logs/)]
  end
  
  UI -->|poll /api/state every 1s| FAST
  UI <-->|WebSocket /ws| FAST
  API --> FAST
  FAST --> MON
  FAST --> ML
  FAST --> RESP
  MON --> LAB
  SIM --> LAB
  ML --> MOD
  ML --> DAT
  RESP --> EV
  RESP --> AUD
  EV --> LOG
  AUD --> LOG
  SIM --> LOG
```

---

## 7) Public-Demo Mode Protection

### How it works
- **Config:** `backend/config.py:223-240` - `PUBLIC_DEMO_MODE = _resolve_public_demo_mode(os.getenv("RANSOMSHIELD_PUBLIC_DEMO_MODE"))`. Defaults to `True` if env var missing. Returns `False` only for values `"false","0","off","no"` (case-insensitive, stripped). Otherwise `True`.
- **Enforcement:** Routes check `if PUBLIC_DEMO_MODE: raise HTTPException(status_code=403, detail="...")` before performing state-changing operations.

### Affected routes (verified)
From `backend/main.py`:
- `POST /api/response` (line ~727-735) - 403 if PUBLIC_DEMO_MODE
- `POST /api/reset` (line ~752-760) - 403 if PUBLIC_DEMO_MODE  
- `POST /api/simulate/full-workflow` (line ~763-770) - 403 if PUBLIC_DEMO_MODE

**Read-only routes (not affected):** `GET /api/health`, `GET /api/state`, `GET /api/model`, `WebSocket /ws` - remain accessible.

### Distinguish safe public-demo vs trusted local testing
- **Public-demo (safe default):** `RANSOMSHIELD_PUBLIC_DEMO_MODE` not set or set to truthy values like `true/1/on/yes` → `PUBLIC_DEMO_MODE=True` → POST to response/reset/simulate return 403. Frontend also shows read-only notices (`ReadOnlyNotice`, `canOperate` logic in main.jsx considers `OPERATOR_CONTROLS_ALLOWED` and `operatorBlocked`).
- **Trusted local testing:** Set `RANSOMSHIELD_PUBLIC_DEMO_MODE=false` (or `0/off/no`) in environment where backend runs → `PUBLIC_DEMO_MODE=False` → state-changing endpoints allowed (subject to other logic like detection requirements). Also note frontend has `OPERATOR_ENV` from `VITE_OPERATOR_CONTROLS` and allows operator controls on localhost by default (`main.jsx:94-98`).

**Test coverage:** `backend/tests/test_public_demo_mode.py` exists.

---

## 8) How to Run Frontend and Backend Locally (Actual Commands)

### Frontend
From `package.json` and repo:
```bash
# Install dependencies (if needed)
npm install

# Development server
npm run dev

# Production build
npm run build

# Preview production build
npm run preview
```
Frontend runs on Vite dev server (default port 5173). API calls go to same-origin `/api/*` by default; Vite proxies to backend per `vite.config.js` (exists in repo). To point to different backend: set `VITE_API_BASE_URL=http://127.0.0.1:8000`.

### Backend
From `backend/README.md`, `backend/run_backend.sh`, `backend/requirements.txt`:
```bash
# Setup virtual environment (example)
cd backend
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# or .venv\Scripts\activate on Windows

# Install dependencies
pip install -r requirements.txt

# Run backend (from backend directory)
# Option 1: using run_backend.sh
./run_backend.sh

# Option 2: directly with uvicorn
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```
Backend listens on port 8000 by default. API docs at `/docs`. Health at `/api/health`.

**Environment variables (backend):** `RANSOMSHIELD_PUBLIC_DEMO_MODE`, `RISK_THRESHOLD`, `ACTIVITY_GATE_MIN_RATE`, `DETECTION_WINDOW_SECONDS`, `INCIDENT_HOLD_SECONDS`, `LAB_ENDPOINT_ID`, `CORS_ORIGINS`, etc. (see config.py).

---

## 9) 20+ Likely Viva Questions with Short Technical Answers

### General Architecture & Design
1. **Q:** What is the overall architecture of RansomShield?  
   **A:** Three-tier: React/Vite frontend (state-based SPA), FastAPI backend (LabSession orchestrating sensor/model/simulator/response), with local filesystem artifacts (test_environment, model, dataset, logs). Communication via REST + WebSocket. *(Files: src/main.jsx, backend/main.py)*

2. **Q:** How does data flow from file changes to dashboard update?  
   **A:** Sensor polls TEST_DIR every 0.15s detecting creates/writes/renames/deletes (by inode/size/mtime), stores events, computes features over 3s window; on /api/state request LabSession evaluates via RF model with gate+threshold, updates state; frontend polls every 1s and renders. *(monitor.py, ml_model.py, main.py, main.jsx)*

3. **Q:** Why React + Vite for frontend?  
   **A:** React for component-based UI/state management; Vite for fast dev server/HMR and fast builds. Project uses functional components with hooks, no heavy router needed (state-based navigation). *(package.json, src/main.jsx)*

4. **Q:** Why FastAPI for backend?  
   **A:** Async support, automatic OpenAPI docs, easy JSON serialization, WebSocket support, good for REST APIs. Used with lifespan for startup/shutdown, Pydantic not heavily used but FastAPI handles requests. *(backend/main.py, requirements.txt)*

5. **Q:** Why Python for backend/ML?  
   **A:** Rich ML ecosystem (scikit-learn, pandas, numpy, joblib), easy filesystem monitoring, FastAPI integration. ML pipeline uses scikit-learn RandomForest. *(backend/ml_model.py, requirements.txt)*

6. **Q:** Why Random Forest?  
   **A:** Ensemble of decision trees good for tabular features, provides feature importance, handles non-linear patterns, relatively robust. Configured as 180 trees, max_depth 9, balanced class weights. *(ml_model.py:129-144, train_model)*

### ML & Detection
7. **Q:** What are the 7 features?  
   **A:** `writes_per_sec`, `renames_per_sec`, `deletes_per_sec`, `creates_per_sec`, `extension_changes_per_sec` (computed as renames*0.7+deletes*0.15), `entropy_delta` (mean write entropy delta), `unique_files_per_sec`. *(ml_model.py:28-41, monitor.py:258-320)*

8. **Q:** How is prediction done?  
   **A:** Features built over 3s window by sensor, passed to `predict()` which loads validated RF bundle, creates DataFrame in feature order, calls `predict_proba()[0][1]` for ransomware probability. *(ml_model.py:267-285)*

9. **Q:** What is the activity gate?  
   **A:** Two-stage detection - first requires burst rate (writes+renames+deletes/sec) >= 8/s (`BURST_GATE_MIN`). Only then threat is considered if probability >= 0.65 (`RISK_THRESHOLD`). Prevents false positives on low-activity benign cases. *(main.py:318-321, config.py:82-83)*

10. **Q:** What is the observation window?  
   **A:** 3 seconds (`WINDOW_SECONDS=3`). Sensor aggregates events in last 3s for feature computation. *(config.py:81, monitor.py:258-320)*

### Backend Details
11. **Q:** How does the sensor detect renames?  
   **A:** Compares filesystem snapshots by inode - if inode removed from old set and added to new set, it's a rename (reported once as FILE_RENAME, not delete+create). *(monitor.py:174-213)*

12. **Q:** How does the backend ensure consistent state?  
   **A:** `build_state()` calls `session.evaluate()` once then serializes via `state_locked()` under lock. Latching holds detection decision while incident is open so all views stay consistent. *(main.py:603-608, 309-376)*

13. **Q:** What are the API endpoints?  
   **A:** GET /api/health, GET /api/state, GET /api/model, POST /api/response, POST /api/reset, POST /api/simulate/full-workflow, WebSocket /ws. *(main.py:686-798)*

### Frontend Details
14. **Q:** How does frontend get updates?  
   **A:** Polls `/api/state` every 1000ms via `api.state()`, also supports WebSocket `/ws`. History of last 60 samples kept for charts. *(main.jsx:692-728, api.js)*

15. **Q:** How is routing handled?  
   **A:** State-based - `page` state in App, `navigate()` updates it, `renderPage()` switches components. No React Router. *(main.jsx:598, 827-854)*

### Security/Simulation
16. **Q:** How does public-demo mode protect the system?  
   **A:** When `RANSOMSHIELD_PUBLIC_DEMO_MODE` is true (default), POST to /api/response, /api/reset, /api/simulate/full-workflow return 403. Read-only GET endpoints remain accessible. *(config.py:223-240, main.py:727-783)*

17. **Q:** Is this doing real containment?  
   **A:** No - simulation only. Response sets `network_isolation: "SIMULATED_ISOLATION"`, `process_termination: "SIMULATED_SAFE_MODE"`, `host_changes: "NONE"`. Response mode must be SIMULATE/DRY_RUN (enforced). Simulator only touches test_environment. *(response.py:20-165, config.py:175-220)*

18. **Q:** How is the model loaded safely?  
   **A:** `ensure_model()` is read-only, cached, validates paths/schema/version/structure; raises `ModelArtifactError` if issues found with recovery instructions, never retrains on startup. Retraining only via explicit `--retrain`. *(ml_model.py:198-244)*

### Follow-up Questions
19. **Q:** Why use polling instead of pure WebSocket?  
   **A:** Polling every 1s is simple and reliable; WebSocket also exists for real-time updates. Both get same state from `build_state()`. Polling ensures consistent updates even if WS drops. *(main.jsx:692-728, main.py:610-634, 786-798)*

20. **Q:** Why latching of detection decision?  
   **A:** To keep all dashboard views consistent while incident is open - score/label/endpoint status/incident record won't contradict each other. Released only after inactivity period. *(main.py:9-16, 309-376, 412-446)*

---

## 10) Common Troubleshooting Questions

### API connection failures
- **Symptoms:** Frontend shows "Backend offline", GateNotice appears, ConnectionPill shows bad/offline.
- **Causes:** Backend not running, wrong port/CORS, firewall, wrong VITE_API_BASE_URL.
- **Debug:** Check `/api/health` directly (curl), verify backend logs, check vite.config proxy, confirm CORS origins in backend/config.py include frontend origin.
- **Files:** `src/api.js`, `src/main.jsx:692-728`, `backend/main.py:666-673`, `vite.config.js`

### Backend health degradation
- **Symptoms:** `/api/health` returns status "degraded", sensor shows DEGRADED/STOPPED, model_error present.
- **Causes:** Sensor thread dead/errors, model artifact missing/corrupt/wrong sklearn version/schema.
- **Debug:** Check sensor.health() output, logs, run `python -m ml_model --check` in backend, restore artifacts or retrain explicitly.
- **Files:** `backend/main.py:686-714`, `backend/monitor.py:144-172`, `backend/ml_model.py:198-300`

### Frontend build errors
- **Symptoms:** `npm run build` fails.
- **Causes:** Syntax errors, missing imports, dependency issues.
- **Debug:** Check error messages, verify imports exist, run `npm install`, check Node version. Current build passed with Vite 6.4.3.
- **Files:** `package.json`, `src/main.jsx`, `vite.config.js`

### Model loading errors
- **Symptoms:** Backend logs show ModelArtifactError, /api/health has model_error, requests may return 503.
- **Causes:** Missing `model/ransomware_rf.joblib` or `data/synthetic_behavioral_dataset.csv`, corruption, sklearn version mismatch, feature schema mismatch.
- **Debug:** Run `cd backend && .venv/bin/python -m ml_model --check` (read-only). If needs rebuild, use explicit `--retrain`. Never relies on auto-retrain.
- **Files:** `backend/ml_model.py:198-300`, `backend/config.py:60-70`, `backend/main.py:640-652, 676-684`

### Why live simulation may be disabled
- **Causes:** 
  1. `PUBLIC_DEMO_MODE` is true (default) → POST /api/simulate/full-workflow returns 403 (main.py:763-770)
  2. Frontend `canOperate` is false (not localhost/operator or operatorBlocked) → UI disables simulation buttons (main.jsx:94-98, 621, 1108, 2135)
  3. Simulator already running → 409 conflict (main.py:513-515, 772-775)
  4. Backend can't start subprocess (OSError) → 503 (main.py:544-568)
- **Debug:** Check env vars, browser location, backend logs, /api/state simulator status.

---

## 11) Project Status: What It Does, Tested Locally, Not Deployed, Limitations

### What the project currently does (verified)
- **Detection:** Behavioral monitoring of filesystem in isolated lab dir, feature extraction over 3s window, two-stage detection (burst gate + Random Forest), incident latching.
- **Visualization:** SOC-style dashboard with live monitoring, events, detection engine view, incidents, response workflow, ML analytics, sandbox controls.
- **Simulation:** Safe lab simulator that creates benign/ransomware-like behavior patterns without encryption.
- **Response:** Simulated containment (no real host changes), evidence capture, audit logging.
- **Safety:** Public demo mode by default, simulation-only response, read-only model loading.

### What has only been tested locally
- **Verified:** Tests exist in `backend/tests/` (pytest.ini present). Frontend built successfully locally. No deployment configs show production deployment - just dev/build scripts and deployment docs exist (`DEPLOYMENT.md`, `DEPLOYMENT_HOSTING_FREE_TIER.md`).
- **Evidence:** Backend has `.venv/`, test files cover detection consistency, incidents, model artifacts, public demo mode, simulator lifecycle, etc. Frontend runs via `npm run dev`.

### What has not been deployed
- **Verified:** No CI/CD files obvious, no cloud deployment configs in root except docs. Project appears as local/lab prototype. `dist/` exists (built artifacts) but deployment not confirmed.
- **Source:** README, deployment docs describe options but don't show deployed instance.

### Main limitations (verified from code/docs)
- **Prototype only:** Uses synthetic dataset, simulated responses only, no real host isolation/process termination (config.py:35-50, response.py, main.py comments).
- **Single endpoint:** Monitors one lab endpoint (ENDPOINT_ID).
- **Polling-based:** 150ms sensor poll, 1s frontend poll (not event-driven at OS level).
- **Platform-agnostic polling:** Deliberate choice but less efficient than native event APIs.
- **Model:** Trained on synthetic data labeled as such; metrics not real-world benchmarks (ml_model.py:1-15).
- **Client-side protection limits:** Frontend restrictions can be bypassed by direct API calls; real security requires server-side auth (documented in COPYRIGHT.md).
- **No real auth:** No authentication/authorization system in backend (no auth routes found).
- **Lab-only:** Simulator asserts paths under TEST_DIR, won't touch outside.

---

## 12) Simple Explanations to Practise Aloud

### 60-second explanation
"RansomShield is a behavioral ransomware detection prototype. The FastAPI backend monitors a safe lab directory every 150ms, tracking file creates, writes, renames, and deletes. It extracts 7 features over a 3-second window and feeds them to a scikit-learn Random Forest trained on synthetic data. A two-stage detector first checks if activity burst exceeds 8 operations per second, then classifies with a 65% threshold. When ransomware-like behavior is detected, it opens an incident, records simulated containment (no real system changes), and logs evidence. The React dashboard polls the backend every second to show live telemetry, events, and response status. It's designed for safe lab demonstration with public-demo mode enabled by default."

### 3-minute explanation
"RansomShield demonstrates behavioral ransomware detection in a controlled lab environment. 

**Frontend (React/Vite):** A SOC-style dashboard with state-based navigation shows overview, monitoring, events, detection engine, incidents, response workflow, and sandbox. It polls `/api/state` every second and also uses WebSocket for updates. The UI is read-only in public demo mode.

**Backend (FastAPI):** The LabSession orchestrates everything. A polling filesystem sensor watches `backend/test_environment/` every 150ms, detecting changes by comparing inode/size/mtime - renames are tracked specially. It computes rates for writes, renames, deletes, creates, extension changes, entropy deltas on writes, and unique files over a 3-second window.

**ML Pipeline:** A Random Forest (180 trees, max depth 9) trained on synthetic behavioral traces predicts ransomware probability. But it's two-stage: first the activity gate requires burst rate ≥8/s, then if probability ≥0.65 it's classified as ransomware-like. This reduces false positives.

**Response & Safety:** On detection, an incident opens, `response.contain()` simulates containment (records actions, captures evidence hashes, writes audit logs) but makes no real host changes. The simulator safely generates test patterns without encryption. Public demo mode blocks state-changing operations by default. Model loading is read-only with validation. Everything runs locally as a prototype - synthetic data only, no deployment claimed."

---

## Appendices

### Files Inspected (key)
**Frontend:** `package.json`, `src/main.jsx`, `src/api.js`, `src/styles.css`, `index.html`, `vite.config.js`, `src/config/copyright.config.json`, `src/components/common/CopyrightNotice.tsx`  
**Backend:** `backend/main.py`, `backend/config.py`, `backend/ml_model.py`, `backend/monitor.py`, `backend/simulator.py`, `backend/response.py`, `backend/evidence.py`, `backend/audit.py`, `backend/requirements.txt`, `backend/run_backend.sh`, `backend/README.md`  
**Artifacts/Docs:** `backend/model/ransomware_rf.joblib`, `backend/data/synthetic_behavioral_dataset.csv`, `backend/logs/*`, `README.md`, `COPYRIGHT.md`, `DEPLOYMENT*.md`

### Verified Facts vs Items Needing Confirmation
**Verified:** All feature names, algorithm (RandomForestClassifier), gate/threshold/window values, API paths/methods, public demo mode logic, simulation-only response, read-only model loading, polling intervals, state-based routing.  
**Needs confirmation:** Exact production deployment status (docs suggest options but no live instance confirmed), whether WebSocket is heavily used vs polling in practice, full test results not re-run in this session.

### Gaps Discovered
- No authentication/authorization system exists in backend (confirmed by grep - no auth routes)
- Frontend has operator controls logic but no actual auth UI
- No CI/CD configuration files found
- Tests exist but not executed as part of this inspection
- Some files in node_modules/.venv not inspected (intentionally skipped as third-party)
