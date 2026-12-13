"""Safe behavioural simulator for the isolated laboratory directory.

This module is a teaching aid, not malware. It never encrypts anything: it
overwrites disposable text files in backend/test_environment/ with high-entropy
bytes, renames them to a .locked-demo suffix and removes some of them, purely so
the filesystem sensor has realistic *behavioural* telemetry to observe. Every
path it touches is asserted to live inside TEST_DIR before it is used.

The simulator owns its own stop lifecycle: SIGTERM/SIGINT set a cooperative stop
flag which the running stage checks between file operations, so the backend can
always ask it to stop cleanly rather than killing it mid-write.
"""
from datetime import datetime
from pathlib import Path
from threading import Event
import json
import os
import signal
import sys

from config import TEST_DIR, SIMULATOR_PHASE_PATH

LOCKED_SUFFIX = ".locked-demo"
PAYLOAD = os.urandom(4096)

STOP = Event()


class StopRequested(Exception):
    """Raised internally when a cooperative stop has been requested."""


def _handle_stop(signum, frame):
    STOP.set()


def pause(seconds):
    """Sleep, but return early (raising StopRequested) if a stop is requested."""
    if STOP.wait(seconds):
        raise StopRequested()


SCENARIOS = {
    "full_workflow": ["baseline", "high_entropy_writes", "mass_rename", "partial_delete", "artifact_trim"],
    "mass_rename": ["baseline", "mass_rename", "artifact_trim"],
    "entropy_spike": ["baseline", "high_entropy_writes", "artifact_trim"],
    "benign_baseline": ["baseline", "calm_high_entropy", "artifact_trim"],
}

PHASE_LABELS = {
    "baseline": "Calm baseline activity (the activity gate should stay closed)",
    "calm_high_entropy": "A few slow high-entropy writes (benign, but entropy-heavy)",
    "high_entropy_writes": "Rapid high-entropy rewrites of lab files",
    "mass_rename": "Mass rename to .locked-demo",
    "partial_delete": "Removal of renamed lab files",
    "artifact_trim": "Slow post-scenario trim of leftover lab artifacts",
    "done": "Scenario complete",
}

ARTIFACT_LIMIT = 150
ARTIFACT_TRIM_RATE = 0.25
BASELINE_SETTLE_SECONDS = 3.0


class UnsafePathError(RuntimeError):
    pass


def safe_path(path) -> Path:
    """Resolve a path and refuse anything outside the laboratory directory."""
    root = TEST_DIR.resolve()
    resolved = Path(path).resolve()
    if root != resolved and root not in resolved.parents:
        raise UnsafePathError(f"refusing to touch {resolved} outside {root}")
    return resolved


def write_phase(phase, scenario, index=0, total=1, extra=None):
    payload = {
        "phase": phase,
        "label": PHASE_LABELS.get(phase, phase),
        "scenario": scenario,
        "index": index,
        "total": total,
        "pid": os.getpid(),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    if extra:
        payload.update(extra)
    try:
        SIMULATOR_PHASE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError:
        pass
    return payload


def ensure_corpus(target=60):
    """Make sure the lab directory holds a disposable corpus of plain text files."""
    TEST_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in TEST_DIR.glob("*.txt") if p.is_file())
    index = len(files)
    while len(files) < target:
        candidate = safe_path(TEST_DIR / f"document_{index:03d}.txt")
        candidate.write_text("SAFE LAB DISPOSABLE DATA " * 24, encoding="utf-8")
        files.append(candidate)
        index += 1
    return files[:target]


def trim_artifacts():
    """Remove leftover .locked-demo files slowly, and only above the artifact limit.

    The trim rate is deliberately below the activity gate so housekeeping can
    never be mistaken for ransomware-like behaviour.
    """
    leftovers = sorted(TEST_DIR.glob(f"*{LOCKED_SUFFIX}"))
    excess = len(leftovers) - ARTIFACT_LIMIT
    if excess <= 0:
        return 0
    for path in leftovers[:excess]:
        safe_path(path).unlink(missing_ok=True)
        pause(ARTIFACT_TRIM_RATE)
    return excess


def stage_baseline(files):
    pause(BASELINE_SETTLE_SECONDS)
    for path in files[:8]:
        if not path.exists():
            continue
        safe_path(path).write_text("SAFE LAB DISPOSABLE DATA " * 24, encoding="utf-8")
        pause(0.35)
    pause(1.2)


def stage_high_entropy_writes(files):
    for path in files:
        if not path.exists():
            continue
        safe_path(path).write_bytes(PAYLOAD)
        pause(0.03)


def stage_calm_high_entropy(files, count=6, interval=1.4):
    """Entropy-heavy but slow writes, like a large archive or a media file.

    This pushes the Random Forest score up while the activity rate stays low, so
    it demonstrates that stage 1 (the behavioural gate) is what prevents a false
    positive on benign entropy-heavy work.
    """
    for path in files[:count]:
        if not path.exists():
            continue
        safe_path(path).write_bytes(PAYLOAD)
        pause(interval)


def stage_mass_rename(files):
    for path in files:
        if not path.exists():
            continue
        safe_path(path).rename(safe_path(path.with_suffix(LOCKED_SUFFIX)))
        pause(0.03)


def stage_partial_delete(limit=8):
    for path in sorted(TEST_DIR.glob(f"*{LOCKED_SUFFIX}"))[:limit]:
        safe_path(path).unlink(missing_ok=True)
        pause(0.05)


def run(scenario="full_workflow"):
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario '{scenario}'; expected one of {sorted(SCENARIOS)}")
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)
    stages = SCENARIOS[scenario]
    files = ensure_corpus()
    try:
        for index, stage in enumerate(stages, start=1):
            if STOP.is_set():
                raise StopRequested()
            write_phase(stage, scenario, index, len(stages))
            if stage == "baseline":
                stage_baseline(files)
            elif stage == "calm_high_entropy":
                stage_calm_high_entropy(files)
            elif stage == "high_entropy_writes":
                stage_high_entropy_writes(files)
            elif stage == "mass_rename":
                stage_mass_rename(files)
            elif stage == "partial_delete":
                stage_partial_delete()
            elif stage == "artifact_trim":
                trim_artifacts()
    except StopRequested:
        write_phase("stopped", scenario, extra={"stopped": True})
        return scenario
    write_phase("done", scenario, len(stages), len(stages))
    return scenario


if __name__ == "__main__":
    requested = sys.argv[1] if len(sys.argv) > 1 else "full_workflow"
    run(requested)
