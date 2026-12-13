"""Safe response orchestrator for the isolated laboratory endpoint.

The prototype never changes host networking and never terminates arbitrary
processes. It records a simulated containment action for the laboratory endpoint
and writes both a human-readable line and a structured audit record. Stopping the
safe-lab simulator happens only through the simulator's own controlled lifecycle
(see ``main.LabSession.stop_simulator``), never here.

The response mode comes from configuration and is simulation-only: ``SIMULATE``
or ``DRY_RUN``. Any other value is rejected at import time by ``config``, and
``contain`` additionally re-checks the invariant before acting, so this module
cannot perform an unintended host change even if it is called directly. The
evidence manifest is grounded in an actual capture (an in-memory event snapshot
and, optionally, hashes of authorized lab artifacts), never a hardcoded claim.
"""
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

import audit
import evidence
from config import (
    DEPLOYMENT_BOUNDARY,
    ENDPOINT_ID,
    LOG_DIR,
    RESPONSE_MODE,
    SIMULATION_ONLY,
)

LOG_PATH = Path(LOG_DIR) / "incidents.log"
_log_lock = Lock()

SAFE_RESPONSE_MODES = ("SIMULATE", "DRY_RUN")

SIMULATION_NOTE = (
    "Simulated safe-lab containment. No host firewall, network interface or operating "
    "system isolation was modified, and no third-party process was terminated."
)


class UnsafeResponseModeError(RuntimeError):
    """Raised if containment is attempted while real response is somehow enabled."""


def _assert_simulation_only():
    if not SIMULATION_ONLY or RESPONSE_MODE not in SAFE_RESPONSE_MODES:
        raise UnsafeResponseModeError(
            f"refusing to act: response_mode={RESPONSE_MODE!r} simulation_only={SIMULATION_ONLY!r}. "
            "This prototype only performs simulated containment."
        )


def log_action(action: str, detail: str):
    line = f"{datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')} | {action} | {detail}\n"
    with _log_lock:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(line)
    return line


def mark_session_boundary(reason="reset"):
    """Append a session boundary marker instead of truncating the action log.

    The action log is a demonstration aid; it is never rewritten, so a reset can
    never silently erase the operational history an operator may be reviewing.
    """
    return log_action("SESSION_BOUNDARY", f"reason={reason}")


def contain(host=ENDPOINT_ID, incident_id=None, detection=None, snapshot=None, artifacts=None):
    """Record a safe, simulated containment action for the lab endpoint."""
    _assert_simulation_only()

    manifest = evidence.build_manifest(
        incident_id=incident_id,
        snapshot=snapshot if snapshot is not None else {"incident_id": incident_id, "detection": detection},
        artifacts=artifacts or [],
    )

    audit_record = audit.record(
        "RESPONSE_CONTAINMENT",
        incident_id=incident_id,
        actor="backend",
        scope=f"endpoint:{host}",
        result="SIMULATED_CONTAINMENT",
        reason=None,
        mode="SAFE_LAB_SIMULATION",
        response_mode=RESPONSE_MODE,
        detection_score=(detection or {}).get("score"),
        detection_label=(detection or {}).get("label"),
        evidence_captured=manifest["captured_count"],
        evidence_failed=manifest["failed_count"],
    )

    result = {
        "host": host,
        "incident_id": incident_id,
        "mode": "SAFE_LAB_SIMULATION",
        "response_mode": RESPONSE_MODE,
        "process_termination": "SIMULATED_SAFE_MODE",
        "network_isolation": "SIMULATED_ISOLATION",
        "host_changes": "NONE",
        "evidence_preserved": manifest["evidence_preserved"],
        "evidence": manifest,
        "audit": {
            "action": audit_record["action"],
            "recorded": audit_record["recorded"],
            "error": audit_record["error"],
            "timestamp": audit_record["timestamp"],
        },
        "detection_score": (detection or {}).get("score"),
        "detection_label": (detection or {}).get("label"),
        "risk_level": (detection or {}).get("risk_level"),
        "note": SIMULATION_NOTE,
        "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    }
    log_action("CONTAINMENT", repr(result))
    return result


def deployment_boundary():
    return DEPLOYMENT_BOUNDARY
