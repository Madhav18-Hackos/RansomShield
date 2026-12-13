"""Shared pytest fixtures for the RansomShield backend regression suite.

Every fixture redirects the sensor, simulator and logs at a temporary directory
so the tests never read or modify the real laboratory corpus, and monkeypatches
the detector so incident lifecycle tests are deterministic and fast.
"""
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import main  # noqa: E402
import monitor  # noqa: E402
import response  # noqa: E402
import audit  # noqa: E402
import evidence  # noqa: E402


class FakeClock:
    """Deterministic replacement for time.time() inside main."""

    def __init__(self, start=1000.0):
        self.t = float(start)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += float(seconds)
        return self.t


def make_features(burst=0.0, events=0):
    """A feature dict in exactly the shape monitor.Sensor.features() returns."""
    return {
        "writes_per_sec": round(float(burst), 2),
        "renames_per_sec": 0.0,
        "deletes_per_sec": 0.0,
        "creates_per_sec": 0.0,
        "extension_changes_per_sec": 0.0,
        "entropy_delta": 0.0,
        "unique_files_per_sec": 0.0,
        "window_seconds": 3.0,
        "event_count": int(events),
        "event_mix": {
            "FILE_WRITE": int(events),
            "FILE_RENAME": 0,
            "FILE_DELETE": 0,
            "FILE_CREATE": 0,
        },
    }


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """An isolated lab directory, log directory and fresh LabSession."""
    lab_dir = tmp_path / "lab"
    log_dir = tmp_path / "logs"
    lab_dir.mkdir()
    log_dir.mkdir()

    # Child processes (the simulator) read these at import time.
    monkeypatch.setenv("RANSOMSHIELD_LAB_DIR", str(lab_dir))
    monkeypatch.setenv("RANSOMSHIELD_LOG_DIR", str(log_dir))

    # Parent-process paths used by response.log_action and _refresh_simulator.
    monkeypatch.setattr(response, "LOG_PATH", log_dir / "incidents.log")
    monkeypatch.setattr(main, "SIMULATOR_PHASE_PATH", log_dir / "simulator_phase.json")
    monkeypatch.setattr(main, "TEST_DIR", lab_dir)

    # Isolate the append-only audit trail and the evidence lab root.
    monkeypatch.setattr(audit, "AUDIT_PATH", log_dir / "audit.jsonl")
    monkeypatch.setattr(evidence, "LAB_ROOT", lab_dir.resolve())

    sensor = monitor.Sensor(root=lab_dir)
    monkeypatch.setattr(main, "sensor", sensor)

    session = main.LabSession()
    return SimpleNamespace(
        dir=lab_dir,
        lab_dir=lab_dir,
        log_dir=log_dir,
        sensor=sensor,
        session=session,
    )


@pytest.fixture
def controlled_detector(lab, monkeypatch):
    """Make detection deterministic: a scripted probability and feature window."""
    state = {"probability": 0.9, "features": make_features(burst=0.0, events=0)}
    monkeypatch.setattr(
        main,
        "predict",
        lambda features: {
            "label": "RANSOMWARE_LIKE" if state["probability"] >= 0.5 else "BENIGN",
            "probability": state["probability"],
            "score": round(state["probability"] * 100, 1),
            "feature_importance": [],
            "metrics": {},
        },
    )
    monkeypatch.setattr(
        main, "ensure_model", lambda: {"metrics": {"sklearn_version": "test", "dataset_type": "test"}}
    )
    monkeypatch.setattr(lab.sensor, "features", lambda seconds=3: dict(state["features"]))
    lab.state = state
    return lab
