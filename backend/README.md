# RansomShield backend — Review-03 prototype

This backend turns the dashboard from a browser-only simulation into a working safe laboratory prototype.

## Pipeline

`filesystem activity → feature extraction → Random Forest inference → risk gate → FastAPI → React dashboard`

## Run

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

The backend loads the tracked model `model/ransomware_rf.joblib` and dataset
`data/synthetic_behavioral_dataset.csv` **read-only**. Startup never trains or overwrites
them: if either artifact is missing, corrupt or built for a different scikit-learn
version, startup logs a clear error and the API reports `degraded` (model requests return
HTTP 503) rather than silently regenerating the reviewed artifacts.

Model artifact checks and explicit rebuild:

```bash
cd backend
.venv/bin/python -m ml_model --check      # validate the tracked artifacts (read-only)
.venv/bin/python -m ml_model --retrain    # explicitly regenerate dataset + model
```

Environment variables (override defaults):
- `RANSOMSHIELD_LAB_DIR`, `RANSOMSHIELD_DATA_DIR`, `RANSOMSHIELD_MODEL_DIR`, `RANSOMSHIELD_LOG_DIR`
- `DETECTION_WINDOW_SECONDS`, `RISK_THRESHOLD`, `ACTIVITY_GATE_MIN_RATE`, `INCIDENT_HOLD_SECONDS`
- `LAB_ENDPOINT_ID`, `CORS_ORIGINS`, `RANSOMSHIELD_RESPONSE_MODE` (SIMULATE/DRY_RUN)
- `SIMULATOR_STOP_GRACE_SECONDS`, `SENSOR_STALE_SECONDS`

## Safe demo

The dashboard's **Run safe detection demo** starts `simulator.py`. It only creates/modifies/renames/deletes
files inside `backend/test_environment/`. It does not encrypt user files, terminate arbitrary processes,
or modify network interfaces.

## Security posture (local lab only)

- Run the backend bound to `127.0.0.1` (the documented command uses `--host 127.0.0.1`). This is a
  single-operator academic lab, so no authentication or rate limiting is added deliberately; exposing
  it on a shared network would be out of scope for the prototype.
- State-changing routes (`/api/reset`, `/api/response`, `/api/simulate/full-workflow`) are validated and
  recorded in the append-only audit trail. Unknown scenarios are rejected with HTTP 400 and a
  conflicting simulator request with HTTP 409.
- The simulator only ever touches `backend/test_environment/`; every path is resolved and asserted inside
  that directory before use (`simulator.safe_path`).
- The response layer is simulation-only and refuses to act if the simulation invariant is not intact.
