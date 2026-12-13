# Review-03 Runbook — RansomShield

## What is now implemented

This repository contains a safe, local end-to-end prototype:

`Lab filesystem activity → Python sensor → 3-second behavioral features → Random Forest → risk gate → FastAPI → React dashboard → safe containment log`

### Implemented modules

- Cross-platform polling filesystem sensor for `backend/test_environment/`
- Behavioral feature extraction: writes, renames, deletes, creates, extension-change proxy, entropy delta, unique files
- Two-stage detection concept: behavioral activity gate + Random Forest probability
- Actual scikit-learn Random Forest inference
- Synthetic laboratory training/validation dataset (tracked; loaded read-only on startup)
- FastAPI REST API and WebSocket telemetry endpoint
- Safe response orchestrator that records containment; it does not change host networking or terminate arbitrary processes
- Benign ransomware-behavior simulator restricted to `backend/test_environment/`
- React dashboard connected to backend state when FastAPI is available
- No offline data fallback: if the backend is unavailable the dashboard shows an explicit **BACKEND OFFLINE** notice and renders no security telemetry (it never invents data)
- Honest sensor health (`ONLINE` / `DEGRADED` / `STARTING` / `STOPPED`) surfaced in `/api/health` and the endpoint view
- Focused pytest regression suite alongside the end-to-end `verify_backend.py` harness

## Honest wording for the review

Say: **"This is a Review-03 prototype using a synthetic laboratory behavioral dataset and a controlled, non-destructive ransomware-behavior simulator. The core detection pipeline is implemented; real-world endpoint deployment and larger benchmark validation are future work."**

Do not claim the synthetic dataset is a real ransomware benchmark. Do not claim the demo isolates a real network adapter.

## Demo sequence

### Terminal 1 — backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000
```

### Terminal 2 — frontend

```bash
npm install
npm run dev
```

Open the Vite URL. The Overview page should show **BACKEND CONNECTED**.

### Live demo

1. Open **Overview**.
2. Confirm **BACKEND CONNECTED**.
3. Open **Testing / Sandbox** if desired.
4. Click **Run safe detection demo**.
5. The backend creates only disposable files under `backend/test_environment/`.
6. The sensor observes rapid file activity.
7. The feature window updates.
8. Random Forest inference produces a risk score.
9. When the risk/activity gate is crossed, the backend records a safe containment action.
10. Return to **Overview** or **Live Monitoring** and show the real telemetry.
11. Show `backend/logs/incidents.log` (append-only action log) and
    `backend/logs/audit.jsonl` (structured audit records for containment, reset and
    simulator lifecycle) as evidence of the response action. A reset appends a
    session boundary and a `SESSION_RESET` record; it never truncates either file.

## If the evaluator asks what is still pending

- Real Windows endpoint sensor integration (Sysmon/ETW/Windows-specific process telemetry)
- Larger real-world labeled ransomware/benign dataset
- External validation and benchmark comparison
- Production-grade response/isolation orchestration
- Real network isolation only inside an explicitly authorized lab
- More extensive false-positive and latency evaluation

These are Review-04/future-extension items, not hidden functionality.
