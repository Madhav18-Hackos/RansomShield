"""Central configuration for the RansomShield safe laboratory prototype.

Every value that the dashboard displays (endpoint identity, detection window,
activity gate, thresholds) is defined here so the backend is the single source
of truth. Nothing in this module performs destructive actions; the only writable
location used by the simulator is TEST_DIR.
"""
from pathlib import Path
import os
import platform
import sys

BASE_DIR = Path(__file__).resolve().parent


def _env_path(name: str, default: Path) -> Path:
    """Resolve a directory/file override relative to BASE_DIR when not absolute.

    Overrides exist so tests can point the sensor, simulator and logs at an
    isolated temporary directory without touching the real laboratory corpus.
    """
    value = os.getenv(name)
    if not value:
        return default
    candidate = Path(value).expanduser()
    return candidate if candidate.is_absolute() else BASE_DIR / candidate


TEST_DIR = _env_path("RANSOMSHIELD_LAB_DIR", BASE_DIR / "test_environment")
DATA_DIR = _env_path("RANSOMSHIELD_DATA_DIR", BASE_DIR / "data")
MODEL_DIR = _env_path("RANSOMSHIELD_MODEL_DIR", BASE_DIR / "model")
LOG_DIR = _env_path("RANSOMSHIELD_LOG_DIR", BASE_DIR / "logs")
MODEL_PATH = MODEL_DIR / "ransomware_rf.joblib"
DATASET_PATH = DATA_DIR / "synthetic_behavioral_dataset.csv"
SIMULATOR_PHASE_PATH = LOG_DIR / "simulator_phase.json"

for _directory in (TEST_DIR, DATA_DIR, MODEL_DIR, LOG_DIR):
    _directory.mkdir(parents=True, exist_ok=True)

MODE = "SAFE_LAB"
DEPLOYMENT_BOUNDARY = (
    "Safe laboratory prototype. The simulator only touches backend/test_environment/ and "
    "the response orchestrator never changes host networking or terminates arbitrary processes."
)

WINDOW_SECONDS = float(os.getenv("DETECTION_WINDOW_SECONDS", "3"))
RISK_THRESHOLD = float(os.getenv("RISK_THRESHOLD", "0.65"))
BURST_GATE_MIN = float(os.getenv("ACTIVITY_GATE_MIN_RATE", "8"))

ENDPOINT_ID = os.getenv("LAB_ENDPOINT_ID", "LAB-LOCAL-001")
ENDPOINT_ADDRESS = os.getenv("LAB_ENDPOINT_ADDRESS", "127.0.0.1")
ENDPOINT_OS = f"{platform.system()} {platform.release()} safe lab host".strip()

INCIDENT_HOLD_SECONDS = float(os.getenv("INCIDENT_HOLD_SECONDS", "180"))
MAX_INCIDENTS = 20
EVENT_LIMIT = 120

# A running safe-lab simulator is always asked to stop cooperatively first; it is
# only force-killed after this grace period, and only ever the child this backend
# started. The sensor is reported DEGRADED when no successful scan has happened
# within this window (poll interval is ~0.15 s).
SIMULATOR_STOP_GRACE_SECONDS = float(os.getenv("SIMULATOR_STOP_GRACE_SECONDS", "5"))
SENSOR_STALE_SECONDS = float(os.getenv("SENSOR_STALE_SECONDS", "5"))

# --- Response layer ---------------------------------------------------------
# The prototype is simulation-only. RESPONSE_MODE may be "SIMULATE" (default) or
# "DRY_RUN"; both are non-destructive. Any other value is rejected here, at import
# time, so an ambiguous or unsafe configuration can never silently enable a real
# response action. ``SIMULATION_ONLY`` is a hard invariant this build never flips.
ALLOWED_RESPONSE_MODES = ("SIMULATE", "DRY_RUN")


class ResponseModeError(ValueError):
    """Raised when the configured response mode is not a safe simulation mode."""


def resolve_response_mode(value):
    """Coerce a raw RESPONSE_MODE value to a safe mode, or fail safely."""
    mode = (value or "SIMULATE").strip().upper()
    if mode not in ALLOWED_RESPONSE_MODES:
        raise ResponseModeError(
            f"unsupported response mode {value!r}; allowed values are {ALLOWED_RESPONSE_MODES}. "
            "Real host network isolation and process termination are not implemented in this prototype."
        )
    return mode


RESPONSE_MODE = resolve_response_mode(os.getenv("RANSOMSHIELD_RESPONSE_MODE"))
SIMULATION_ONLY = True

# --- Public demo safety ------------------------------------------------------
# When PUBLIC_DEMO_MODE is true, state-changing endpoints are disabled and return 403.
# Default is true for safety; set to "false" (or "0") for local/authorized operator use.
def _resolve_public_demo_mode(value) -> bool:
    if value is None:
        return True  # safe default
    v = str(value).strip().lower()
    return v not in ("false", "0", "off", "no")


PUBLIC_DEMO_MODE = _resolve_public_demo_mode(os.getenv("RANSOMSHIELD_PUBLIC_DEMO_MODE"))

CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173",
    ).split(",")
    if origin.strip()
]

PYTHON_EXECUTABLE = sys.executable
