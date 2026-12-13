"""Reset must stop a running simulator through its own lifecycle and reap it."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time

import pytest
from fastapi import HTTPException

import main
import simulator
from simulator import SCENARIOS

BACKEND = Path(__file__).resolve().parents[1]


def snapshot(root):
    return {
        str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in root.rglob("*")
        if p.is_file()
    }


def read_phase(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def wait_for_first_phase(proc, phase_path, scenario, timeout=15.0):
    """Block until this child has entered the scenario's first phase.

    ``simulator.run()`` installs its cooperative SIGTERM/SIGINT handler before it
    writes any phase, so observing the first phase marker proves the handler is
    registered. A fixed startup sleep is not reliable on a cold or loaded machine,
    where SIGTERM can arrive first and be actioned by the default handler (the
    child then dies with -15/143 instead of stopping cooperatively).
    """
    expected = SCENARIOS[scenario][0]
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(
                f"simulator exited (returncode={proc.returncode}) before entering phase {expected!r}"
            )
        data = read_phase(phase_path)
        if data:
            last = data
            if (
                data.get("pid") == proc.pid
                and data.get("scenario") == scenario
                and data.get("phase") == expected
            ):
                return data
        time.sleep(0.05)
    raise AssertionError(
        f"simulator (pid={proc.pid}) did not enter phase {expected!r} within {timeout}s; "
        f"last phase file={last!r}"
    )


def test_reset_stops_running_simulator_and_prevents_further_writes(lab):
    session = lab.session
    session.start_simulator("entropy_spike")
    proc = session.simulator["process"]
    assert proc is not None and proc.poll() is None

    # Give it time to move past the baseline settle and start writing lab files.
    time.sleep(3.6)
    assert proc.poll() is None, "simulator should still be running before reset"

    session.reset(clear_log=False)

    assert proc.poll() is not None, "reset must terminate the child process"
    assert session.simulator["process"] is None
    assert session.simulator["running"] is False

    before = snapshot(lab.lab_dir)
    time.sleep(1.5)
    after = snapshot(lab.lab_dir)
    assert before == after, "lab files changed after reset; the simulator was not stopped"


def test_simulator_handles_sigterm_cooperatively(lab):
    env = dict(os.environ)
    env["RANSOMSHIELD_LAB_DIR"] = str(lab.lab_dir)
    env["RANSOMSHIELD_LOG_DIR"] = str(lab.log_dir)
    phase_path = lab.log_dir / "simulator_phase.json"
    proc = subprocess.Popen(
        [sys.executable, str(BACKEND / "simulator.py"), "full_workflow"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # Only signal once the child has demonstrably registered its cooperative
        # stop handler (proved by the first phase marker, written after signal.signal).
        ready = wait_for_first_phase(proc, phase_path, "full_workflow")
        assert ready["pid"] == proc.pid
        assert proc.poll() is None, "simulator should still be running once ready"

        proc.terminate()
        proc.wait(timeout=5)
        assert proc.returncode == 0, (
            f"a ready simulator must handle SIGTERM cooperatively; got returncode={proc.returncode}"
        )

        phase = None
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            phase = read_phase(phase_path)
            if phase and phase.get("phase") == "stopped":
                break
            time.sleep(0.02)
        assert phase is not None and phase.get("phase") == "stopped", f"final phase={phase!r}"
        assert phase.get("stopped") is True
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_start_simulator_rejects_unknown_scenario(lab):
    with pytest.raises(HTTPException) as excinfo:
        lab.session.start_simulator("not_a_scenario")
    assert excinfo.value.status_code == 400


def test_simulator_launch_failure_rolls_back_state(lab, monkeypatch):
    session = lab.session

    original_popen = main.subprocess.Popen

    def boom(*args, **kwargs):
        raise OSError("simulated launch failure")

    monkeypatch.setattr(main.subprocess, "Popen", boom)

    with pytest.raises(HTTPException) as excinfo:
        session.start_simulator("entropy_spike")

    assert excinfo.value.status_code == 503
    # No phantom "running" session is left behind to block later requests.
    assert session.simulator["running"] is False
    assert session.simulator["process"] is None
    assert session.simulator["phase"] == "failed"

    # The next launch attempt is not refused with 409 (state was rolled back).
    monkeypatch.setattr(main.subprocess, "Popen", original_popen)
    info = session.start_simulator("entropy_spike")
    try:
        assert info["running"] is True
    finally:
        session.stop_simulator(reason="test")


def test_trim_artifacts_caps_disposable_lab_files(lab, monkeypatch):
    monkeypatch.setattr(simulator, "TEST_DIR", lab.lab_dir)
    monkeypatch.setattr(simulator, "pause", lambda seconds: None)

    extra = 12
    for index in range(simulator.ARTIFACT_LIMIT + extra):
        (lab.lab_dir / f"leftover_{index:03d}{simulator.LOCKED_SUFFIX}").write_text("x")

    removed = simulator.trim_artifacts()

    assert removed == extra
    remaining = list(lab.lab_dir.glob(f"*{simulator.LOCKED_SUFFIX}"))
    assert len(remaining) == simulator.ARTIFACT_LIMIT
