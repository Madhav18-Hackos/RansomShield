"""FastAPI service connecting the safe laboratory sensor to the React dashboard.

State contract
--------------
`/api/state` is the single source of truth for the dashboard. It is assembled by
`build_state()` from exactly one detector evaluation per request, so a single
response can never report two different scores, labels or risk levels.

The detector keeps a *latched* decision (`state.detection`). The latch is
refreshed on the first evaluation and whenever no containment incident is
holding it; while an incident is open the latch is held, so the label, the
score, the endpoint status and the incident record can never contradict each
other. An open incident is released only after genuine inactivity: the
two-stage detector must not classify any window as ransomware-like for
`INCIDENT_HOLD_SECONDS`, and qualifying activity keeps refreshing that clock.
Live per-tick telemetry is published separately under `state.live_window`, so
the monitoring views can show current rates without rewriting the recorded
decision.
"""
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from threading import RLock
import asyncio
import copy
import json
import logging
import subprocess
import time

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import (
    BURST_GATE_MIN,
    CORS_ORIGINS,
    DEPLOYMENT_BOUNDARY,
    ENDPOINT_ADDRESS,
    ENDPOINT_ID,
    ENDPOINT_OS,
    EVENT_LIMIT,
    INCIDENT_HOLD_SECONDS,
    MAX_INCIDENTS,
    MODE,
    PUBLIC_DEMO_MODE,
    PYTHON_EXECUTABLE,
    RISK_THRESHOLD,
    SIMULATOR_PHASE_PATH,
    SIMULATOR_STOP_GRACE_SECONDS,
    TEST_DIR,
    WINDOW_SECONDS,
)
import audit
from ml_model import ModelArtifactError, ensure_model, model_report, predict
from monitor import Sensor
from response import contain, log_action, mark_session_boundary
from simulator import SCENARIOS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ransomshield")

sensor = Sensor()
clients = set()


def _clock():
    return time.strftime("%H:%M:%S")


def _iso():
    return datetime.now().isoformat(timespec="seconds")


def risk_level(score):
    if score >= 85:
        return "CRITICAL"
    if score >= 65:
        return "HIGH"
    if score >= 40:
        return "MEDIUM"
    return "LOW"


class LabSession:
    """Owns the latched detection decision, the incident ledger and the simulator."""

    def __init__(self):
        self.lock = RLock()
        self.incidents = []
        self.incident_seq = 0
        self.evaluations = 0
        self.runs = 0
        self.simulator = {}
        # Epoch of the most recent qualifying (two-stage) ransomware-like
        # evaluation. An open incident is only released after this timestamp has
        # been quiet for INCIDENT_HOLD_SECONDS; sustained activity refreshes it.
        self.last_suspicious_epoch = None
        self._clear_detection()
        self._clear_simulator()
        self.live = self._empty_live()

    def _empty_live(self):
        return {
            "window_active": False,
            "event_count": 0,
            "burst_rate": 0.0,
            "gate_open": False,
            "threat": False,
            "probability": 0.0,
            "live_score": 0.0,
            "sampled_at": None,
            "features": sensor.features(),
        }

    def _clear_detection(self):
        self.detection = {
            "evaluated": False,
            "label": "AWAITING_TELEMETRY",
            "score": 0.0,
            "probability": 0.0,
            "confidence": 0.0,
            "risk_level": "LOW",
            "decided_at": None,
            "decided_at_iso": None,
            "window_seconds": WINDOW_SECONDS,
            "window_active": False,
            "gate_open": False,
            "burst_rate": 0.0,
            "threshold": RISK_THRESHOLD,
            "burst_min": BURST_GATE_MIN,
            "features": {},
            "feature_importance": [],
            "metrics": {},
            "model": "Random Forest (prototype)",
            "dataset_type": "synthetic laboratory behavioral traces",
            "model_risk_level": "LOW",
            "gate_suppressed": False,
            "incident_id": None,
            "reason": "No evaluation has run yet. Run the safe lab detection demo to produce telemetry.",
        }

    def _clear_simulator(self):
        self.simulator = {
            "running": False,
            "pid": None,
            "scenario": None,
            "started_at": None,
            "finished_at": None,
            "phase": None,
            "phase_label": None,
            "phase_index": 0,
            "phase_total": 0,
            "stopping": False,
            "process": None,
        }

    def stop_simulator(self, reason="reset", grace=None):
        """Stop a running safe-lab simulator through its own controlled lifecycle.

        The child is asked to stop cooperatively (SIGTERM, handled by simulator.py,
        which writes a final phase and exits). Only if it does not exit within the
        grace period is it force-killed, and only ever the child this backend
        started. The process is always waited on and reaped before returning so a
        reset can never leave a simulator still touching the lab directory.
        """
        grace = SIMULATOR_STOP_GRACE_SECONDS if grace is None else grace
        with self.lock:
            process = self.simulator.get("process")
            if process is None:
                return {"stopped": False, "reason": "no simulator process"}
            if process.poll() is not None:
                self.simulator["process"] = None
                self.simulator["running"] = False
                return {"stopped": True, "reason": "already exited", "pid": process.pid}
            pid = process.pid
            scenario = self.simulator.get("scenario")
            self.simulator["stopping"] = True

        log_action("SIMULATION_STOP_REQUEST", f"scenario={scenario} pid={pid} reason={reason}")
        log.info("requesting cooperative stop of safe-lab simulator pid=%s (%s)", pid, reason)

        signaled = True
        try:
            process.terminate()  # cooperative stop; simulator.py handles SIGTERM
        except OSError as exc:
            signaled = False
            log.warning("could not signal simulator pid=%s: %s", pid, exc)

        timed_out = False
        try:
            process.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            timed_out = True
            log.warning(
                "simulator pid=%s ignored the %.1fs cooperative stop window; escalating",
                pid,
                grace,
            )
            try:
                process.kill()
                process.wait(timeout=grace)
            except (OSError, subprocess.TimeoutExpired) as exc:
                log.error("simulator pid=%s could not be reaped: %s", pid, exc)
        except OSError as exc:
            log.error("error waiting for simulator pid=%s: %s", pid, exc)

        return_code = process.poll()
        with self.lock:
            if self.simulator.get("process") is process:
                self.simulator["process"] = None
                self.simulator["running"] = False
            self.simulator["stopping"] = False
        log_action(
            "SIMULATION_STOPPED",
            f"pid={pid} return_code={return_code} forced={timed_out} reason={reason}",
        )
        audit.record(
            "SIMULATION_STOP",
            actor="backend",
            scope=f"lab:{TEST_DIR}",
            result="STOPPED" if not timed_out else "FORCED",
            reason=reason,
            pid=pid,
            return_code=return_code,
            forced=timed_out,
        )
        return {
            "stopped": True,
            "pid": pid,
            "return_code": return_code,
            "timed_out": timed_out,
            "signaled": signaled,
        }

    def reset(self, clear_log=True):
        # Stop any running simulator through its own lifecycle *before* clearing
        # state, so a reset can never orphan a child that keeps modifying lab files.
        self.stop_simulator(reason="reset")
        with self.lock:
            cleared_incidents = len(self.incidents)
            self._clear_detection()
            self._clear_simulator()
            self.incidents = []
            self.incident_seq = 0
            self.last_suspicious_epoch = None
            self.live = self._empty_live()
        sensor.clear_history()
        if clear_log:
            # Append a boundary marker; the action log is never truncated, and the
            # durable audit trail below is append-only, so a reset cannot silently
            # erase the operational history.
            mark_session_boundary("reset")
        audit_record = audit.record(
            "SESSION_RESET",
            actor="operator",
            scope=f"endpoint:{ENDPOINT_ID}",
            result="OK",
            reason="session reset",
            cleared_incidents=cleared_incidents,
            audit_history_preserved=True,
        )
        return {
            "reset": True,
            "mode": MODE,
            "endpoint": ENDPOINT_ID,
            "audit": {
                "action": audit_record["action"],
                "recorded": audit_record["recorded"],
                "error": audit_record["error"],
            },
        }

    def _open_incident(self):
        if self.incidents and self.incidents[0]["status"] == "OPEN":
            return self.incidents[0]
        return None

    def _latch(self, label, probability, features, burst, gate_open, reason, importance):
        score = round(probability * 100, 1)
        threat = label == "RANSOMWARE_LIKE"
        incident = self._open_incident()
        self.detection = {
            "evaluated": True,
            "label": label,
            "score": score,
            "probability": round(probability, 4),
            "confidence": score if threat else round((1 - probability) * 100, 1),
            "risk_level": risk_level(score) if threat else "LOW",
            "model_risk_level": risk_level(score),
            "gate_suppressed": not threat and gate_open,
            "decided_at": _clock(),
            "decided_at_iso": _iso(),
            "window_seconds": WINDOW_SECONDS,
            "window_active": features.get("event_count", 0) > 0,
            "gate_open": gate_open,
            "burst_rate": round(burst, 2),
            "threshold": RISK_THRESHOLD,
            "burst_min": BURST_GATE_MIN,
            "features": features,
            "feature_importance": importance,
            "metrics": ensure_model()["metrics"],
            "model": "Random Forest (prototype)",
            "dataset_type": "synthetic laboratory behavioral traces",
            "incident_id": incident["id"] if incident else None,
            "reason": reason,
        }

    def evaluate(self):
        """Run one detection pass.

        The latched decision is refreshed while no containment incident holds it,
        and released only after genuine inactivity, so every view stays consistent.
        """
        features = sensor.features()
        result = predict(features)
        probability = result["probability"]
        burst = features["writes_per_sec"] + features["renames_per_sec"] + features["deletes_per_sec"]
        window_active = features.get("event_count", 0) > 0
        gate_open = burst >= BURST_GATE_MIN
        threat = gate_open and probability >= RISK_THRESHOLD
        label = "RANSOMWARE_LIKE" if threat else "BENIGN"

        with self.lock:
            self.evaluations += 1
            now = time.time()
            if threat:
                # Qualifying suspicious activity (gate open AND probability at or
                # above the risk threshold) refreshes the inactivity clock so an
                # open incident is not released while the attack is still live.
                self.last_suspicious_epoch = now
                active = self._open_incident()
                if active:
                    active["last_suspicious_epoch"] = now
                    active["last_suspicious_at"] = _clock()
            self.live = {
                "window_active": window_active,
                "event_count": features.get("event_count", 0),
                "burst_rate": round(burst, 2),
                "gate_open": gate_open,
                "threat": threat,
                "label": label,
                "probability": round(probability, 4),
                "live_score": round(probability * 100, 1),
                "sampled_at": _clock(),
                "features": features,
            }

            self._release_idle_incident(now)
            first_evaluation = not self.detection["evaluated"]
            # The latch is refreshed whenever no incident is holding it: on the
            # first evaluation, and after a genuine release. While an incident is
            # open the recorded decision is held so every view stays consistent.
            incident = self._open_incident()
            if first_evaluation or incident is None:
                if threat:
                    reason = (
                        "Activity gate opened and the Random Forest crossed the risk threshold."
                    )
                elif gate_open and not window_active:
                    reason = "No filesystem activity in the window. Verdict is benign."
                else:
                    reason = (
                        "Random Forest ransomware probability stayed below the risk threshold."
                    )
                self._latch(label, probability, features, burst, gate_open, reason, result["feature_importance"])
                if threat:
                    self._open_case()
            else:
                self.detection["window_active"] = window_active
                self.detection["reason"] = (
                    "Containment incident open. The recorded decision is held until the incident is "
                    "released, so the label, score and endpoint status stay consistent."
                )
            return copy.deepcopy(self.detection)

    def _open_case(self):
        self.incident_seq += 1
        incident_id = f"LAB-{self.incident_seq:03d}"
        self.detection["incident_id"] = incident_id
        detection = copy.deepcopy(self.detection)
        record = {
            "id": incident_id,
            "status": "OPEN",
            "trigger": "AUTOMATIC_GATE",
            "opened_at": _clock(),
            "opened_at_iso": _iso(),
            "opened_epoch": time.time(),
            "last_suspicious_at": _clock(),
            "last_suspicious_epoch": self.last_suspicious_epoch,
            "closed_at": None,
            "closed_at_iso": None,
            "closed_reason": None,
            "endpoint": ENDPOINT_ID,
            "detection": detection,
            "response": contain(
                host=ENDPOINT_ID,
                incident_id=incident_id,
                detection=detection,
                snapshot={
                    "incident_id": incident_id,
                    "endpoint": ENDPOINT_ID,
                    "opened_at_iso": _iso(),
                    "detection": detection,
                },
            ),
        }
        self.incidents.insert(0, record)
        del self.incidents[MAX_INCIDENTS:]
        return record

    def _release_idle_incident(self, now=None):
        """Release an open incident only after genuine inactivity.

        Release requires INCIDENT_HOLD_SECONDS to have elapsed with *no*
        qualifying ransomware-like activity (activity gate open AND Random Forest
        probability at or above the risk threshold). The reference time is the
        latest suspicious evaluation, not the moment the incident opened, so
        sustained activity keeps the incident open.
        """
        incident = self._open_incident()
        if not incident:
            return
        now = time.time() if now is None else now
        reference = max(incident.get("opened_epoch", now), self.last_suspicious_epoch or 0.0)
        if now - reference < INCIDENT_HOLD_SECONDS:
            return
        incident["status"] = "CLOSED"
        incident["closed_at"] = _clock()
        incident["closed_at_iso"] = _iso()
        incident["idle_seconds"] = round(now - reference, 1)
        incident["closed_reason"] = (
            f"No qualifying ransomware-like activity for {int(INCIDENT_HOLD_SECONDS)}s "
            "(activity gate open and Random Forest probability at or above the risk threshold). "
            "The safe lab endpoint was released back to monitoring."
        )
        log_action("RELEASE", f"{incident['id']} | {incident['closed_reason']}")
        audit.record(
            "INCIDENT_RELEASED",
            incident_id=incident["id"],
            actor="backend",
            scope=f"endpoint:{incident.get('endpoint', ENDPOINT_ID)}",
            result="CLOSED",
            reason=incident["closed_reason"],
            idle_seconds=incident.get("idle_seconds"),
        )

    def endpoints(self):
        incident = self._open_incident()
        return [
            {
                "id": ENDPOINT_ID,
                "ip": ENDPOINT_ADDRESS,
                "os": ENDPOINT_OS,
                "status": "ISOLATED" if incident else "MONITORING",
                "network": "SIMULATED_ISOLATION" if incident else "LOCAL_LAB",
                "score": self.detection["score"],
                "label": self.detection["label"],
                "risk_level": self.detection["risk_level"],
                "confidence": self.detection["confidence"],
                "sensor": sensor.health()["status"],
                "isolation_mode": "SAFE_LAB_SIMULATION",
                "incident_id": incident["id"] if incident else None,
                "last": "just now",
            }
        ]

    def active_response(self):
        incident = self._open_incident()
        return copy.deepcopy(incident["response"]) if incident else None

    def _read_phase(self):
        try:
            return json.loads(SIMULATOR_PHASE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _refresh_simulator(self):
        process = self.simulator.get("process")
        running = process is not None and process.poll() is None
        if running:
            phase = self._read_phase()
            if phase:
                self.simulator["phase"] = phase.get("phase")
                self.simulator["phase_label"] = phase.get("label")
                self.simulator["phase_index"] = phase.get("index", 0)
                self.simulator["phase_total"] = phase.get("total", 0)
        elif self.simulator["running"]:
            self.simulator["running"] = False
            self.simulator["finished_at"] = _clock()
            self.simulator["phase"] = "done"
            self.simulator["phase_label"] = "Scenario complete"
        info = {k: v for k, v in self.simulator.items() if k != "process"}
        info["boundary"] = "backend/test_environment only"
        info["scenarios"] = sorted(SCENARIOS)
        info["detail"] = (
            "Safe laboratory simulator running against backend/test_environment only."
            if self.simulator["running"]
            else "No safe lab simulation is running."
        )
        return info

    def start_simulator(self, scenario):
        # Validate here as well as at the route so a direct caller (or a future
        # route) cannot launch a scenario that does not exist and crash on
        # SCENARIOS[scenario].
        if scenario not in SCENARIOS:
            raise HTTPException(
                status_code=400, detail=f"Unknown scenario '{scenario}'. Available: {sorted(SCENARIOS)}"
            )
        with self.lock:
            process = self.simulator.get("process")
            if process is not None and process.poll() is None:
                raise HTTPException(status_code=409, detail="A safe lab simulation is already running.")
            sensor.clear_history()
            self._clear_detection()
            self.incidents = []
            self.incident_seq = 0
            self.last_suspicious_epoch = None
            self.live = self._empty_live()
            self.runs += 1
            self.simulator = {
                "running": True,
                "pid": None,
                "scenario": scenario,
                "started_at": _clock(),
                "finished_at": None,
                "phase": "starting",
                "phase_label": "Safe lab simulator starting",
                "phase_index": 0,
                "phase_total": len(SCENARIOS[scenario]),
                "stopping": False,
                "process": None,
            }
            log_action("SIMULATION_START", f"run={self.runs} | scenario={scenario} | endpoint={ENDPOINT_ID}")
            audit.record(
                "SIMULATION_START",
                actor="operator",
                scope=f"lab:{TEST_DIR}",
                result="STARTED",
                reason=f"scenario={scenario}",
                run=self.runs,
            )
            try:
                child = subprocess.Popen(
                    [PYTHON_EXECUTABLE, str(Path(__file__).parent / "simulator.py"), scenario],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as exc:
                # Roll the session back so a failed launch can never leave a
                # phantom "running" simulation that blocks every later request.
                self._clear_simulator()
                self.simulator["scenario"] = scenario
                self.simulator["phase"] = "failed"
                self.simulator["phase_label"] = f"Simulator failed to start: {exc}"
                log.error("could not start safe-lab simulator scenario=%s: %s", scenario, exc)
                audit.record(
                    "SIMULATION_START",
                    actor="operator",
                    scope=f"lab:{TEST_DIR}",
                    result="FAILED",
                    reason=f"{type(exc).__name__}: {exc}",
                    scenario=scenario,
                )
                raise HTTPException(
                    status_code=503, detail=f"Could not start the safe-lab simulator: {exc}"
                ) from exc
            self.simulator["process"] = child
            self.simulator["pid"] = child.pid
            return self._refresh_simulator()

    def state_locked(self):
        return {
            "mode": MODE,
            "generated_at": _clock(),
            "generated_at_iso": _iso(),
            "endpoint_id": ENDPOINT_ID,
            "window_seconds": WINDOW_SECONDS,
            "risk_threshold": RISK_THRESHOLD,
            "burst_gate_min": BURST_GATE_MIN,
            "incident_hold_seconds": INCIDENT_HOLD_SECONDS,
            "test_directory": str(TEST_DIR),
            "deployment_boundary": DEPLOYMENT_BOUNDARY,
            "evaluations": self.evaluations,
            "runs": self.runs,
            "detection": copy.deepcopy(self.detection),
            "live_window": copy.deepcopy(self.live),
            "features": copy.deepcopy(self.live["features"]),
            "response": self.active_response(),
            "incidents": copy.deepcopy(self.incidents),
            "endpoints": self.endpoints(),
            "simulator": self._refresh_simulator(),
            "sensor": sensor.health(),
            "model": model_report(),
            "events": [e.dict() for e in sensor.latest_events(EVENT_LIMIT)],
        }


session = LabSession()


def build_state():
    """Evaluate once, then serialise every view of that same evaluation."""
    session.evaluate()
    with session.lock:
        return session.state_locked()


async def broadcaster():
    previous = None
    while True:
        try:
            state = build_state()
            fingerprint = json.dumps(
                {k: state[k] for k in ("detection", "live_window", "response")}, default=str
            )
            if fingerprint != previous and clients:
                payload = json.dumps({"type": "state", "data": state}, default=str)
                dead = []
                for ws in clients:
                    try:
                        await ws.send_text(payload)
                    except Exception:
                        dead.append(ws)
                for ws in dead:
                    clients.discard(ws)
            previous = fingerprint
        except asyncio.CancelledError:
            raise
        except Exception:
            # A single failed iteration must not silently kill state streaming.
            log.exception("state broadcaster iteration failed")
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app):
    sensor.start()
    try:
        ensure_model()
    except ModelArtifactError as exc:
        # Fail visibly instead of crashing the process: the API stays reachable,
        # /api/health reports degraded with the recovery procedure, and any
        # detection request returns a clear 503 rather than a wrong verdict.
        log.error(
            "detector model could not be loaded; the API will report degraded until it is "
            "repaired: %s",
            exc,
        )
    task = asyncio.create_task(broadcaster())
    log.info("RansomShield backend ready (mode=%s, endpoint=%s)", MODE, ENDPOINT_ID)
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        session.stop_simulator(reason="shutdown")
        sensor.stop()
        log.info("RansomShield backend shutdown complete")


app = FastAPI(title="RansomShield Backend", version="1.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.exception_handler(ModelArtifactError)
async def model_artifact_error_handler(request, exc):
    """Return a useful 503 (not a generic 500) when the detector is unusable."""
    log.error("model artifact error serving %s: %s", request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": str(exc), "error": "MODEL_ARTIFACT_UNAVAILABLE"},
    )


@app.get("/api/health")
def health():
    sensor_health = sensor.health()
    model_error = None
    try:
        sklearn_version = ensure_model()["metrics"]["sklearn_version"]
    except ModelArtifactError as exc:
        sklearn_version = None
        model_error = str(exc)
    return {
        "status": "ok" if sensor_health["healthy"] and model_error is None else "degraded",
        "mode": MODE,
        "sensor": sensor_health["status"],
        "sensor_detail": {
            "thread_alive": sensor_health["thread_alive"],
            "last_scan_age_seconds": sensor_health["last_scan_age_seconds"],
            "scan_count": sensor_health["scan_count"],
            "error_count": sensor_health["error_count"],
        },
        "model": "Random Forest (prototype)",
        "sklearn_version": sklearn_version,
        "model_error": model_error,
        "test_directory": str(TEST_DIR),
        "endpoint_id": ENDPOINT_ID,
        "window_seconds": WINDOW_SECONDS,
        "risk_threshold": RISK_THRESHOLD,
        "burst_gate_min": BURST_GATE_MIN,
        "deployment_boundary": DEPLOYMENT_BOUNDARY,
    }


@app.get("/api/state")
def state():
    return build_state()


@app.get("/api/model")
def model_info():
    return model_report()


@app.post("/api/response")
def trigger_response():
    """Operator-requested safe simulated containment for the lab endpoint."""
    if PUBLIC_DEMO_MODE:
        raise HTTPException(
            status_code=403,
            detail="State-changing operations are disabled in public-demo mode. Set RANSOMSHIELD_PUBLIC_DEMO_MODE=false for local/authorized use.",
        )
    if not session.detection["evaluated"]:
        session.evaluate()
    with session.lock:
        if session._open_incident() is not None:
            return session.active_response()
        if session.detection["label"] != "RANSOMWARE_LIKE":
            raise HTTPException(
                status_code=409,
                detail=(
                    "No qualifying detection to contain. Run the safe detection demo first so the "
                    "behavioural gate opens and the Random Forest records a ransomware-like decision."
                ),
            )
        session._open_case()
        return session.active_response()


@app.post("/api/reset")
def reset():
    """Clear the incident ledger and the latched decision for a fresh demonstration."""
    if PUBLIC_DEMO_MODE:
        raise HTTPException(
            status_code=403,
            detail="State-changing operations are disabled in public-demo mode. Set RANSOMSHIELD_PUBLIC_DEMO_MODE=false for local/authorized use.",
        )
    return session.reset(clear_log=True)


@app.post("/api/simulate/full-workflow")
def simulate_full_workflow(scenario: str = "full_workflow"):
    if PUBLIC_DEMO_MODE:
        raise HTTPException(
            status_code=403,
            detail="State-changing operations are disabled in public-demo mode. Set RANSOMSHIELD_PUBLIC_DEMO_MODE=false for local/authorized use.",
        )
    if scenario not in SCENARIOS:
        raise HTTPException(
            status_code=400, detail=f"Unknown scenario '{scenario}'. Available: {sorted(SCENARIOS)}"
        )
    info = session.start_simulator(scenario)
    return {
        "started": True,
        "scenario": scenario,
        "stages": SCENARIOS[scenario],
        "endpoint": ENDPOINT_ID,
        "mode": MODE,
        "message": "Safe lab behavior simulator started against backend/test_environment only.",
        "simulator": info,
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    clients.add(websocket)
    try:
        await websocket.send_text(json.dumps({"type": "state", "data": build_state()}, default=str))
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        clients.discard(websocket)
    except Exception:
        clients.discard(websocket)
        log.exception("websocket /ws connection failed")
