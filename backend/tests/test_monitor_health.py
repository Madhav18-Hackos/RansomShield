"""Sensor health must be honest and must surface background failures."""
import time

import main


def wait_for(sensor, status, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if sensor.health()["status"] == status:
            return True
        time.sleep(0.05)
    return False


def test_sensor_health_is_stopped_before_start(lab):
    health = lab.sensor.health()
    assert health["status"] == "STOPPED"
    assert health["thread_alive"] is False
    assert health["healthy"] is False


def test_sensor_reports_online_and_tracks_last_scan(lab):
    lab.sensor.start()
    try:
        assert wait_for(lab.sensor, "ONLINE"), "sensor never reported ONLINE"
        health = lab.sensor.health()
        assert health["healthy"] is True
        assert health["scan_count"] > 0
        assert health["last_scan_age_seconds"] is not None
        assert health["last_scan_age_seconds"] < 5
    finally:
        lab.sensor.stop()
    assert lab.sensor.health()["status"] == "STOPPED"


def test_sensor_reports_degraded_on_scan_failure(lab):
    lab.sensor.start()
    try:
        assert wait_for(lab.sensor, "ONLINE")

        def boom():
            raise RuntimeError("simulated scan failure")

        lab.sensor._scan = boom
        assert wait_for(lab.sensor, "DEGRADED"), "scan failure was not surfaced"
        health = lab.sensor.health()
        assert health["healthy"] is False
        assert health["thread_alive"] is True
        assert health["error_count"] > 0
        # The raw exception text must not be exposed through health().
        assert "boom" not in repr(health)
    finally:
        lab.sensor.stop()


def test_sensor_recovers_to_online_after_scan_failure(lab):
    lab.sensor.start()
    try:
        assert wait_for(lab.sensor, "ONLINE")
        original_scan = lab.sensor._scan

        def boom():
            raise RuntimeError("transient scan failure")

        lab.sensor._scan = boom
        assert wait_for(lab.sensor, "DEGRADED"), "a scan failure must surface as DEGRADED"

        lab.sensor._scan = original_scan
        assert wait_for(lab.sensor, "ONLINE"), "the sensor did not recover after the failure cleared"
        health = lab.sensor.health()
        assert health["healthy"] is True
        # The failure remains visible in the cumulative error count after recovery.
        assert health["error_count"] > 0
    finally:
        lab.sensor.stop()


def test_endpoint_reports_sensor_status(lab):
    assert lab.session.endpoints()[0]["sensor"] == lab.sensor.health()["status"]


def test_api_health_surfaces_model_artifact_error(lab, monkeypatch):
    import ml_model

    def boom():
        raise ml_model.ModelArtifactError(["model artifact is missing (simulated)"])

    monkeypatch.setattr(main, "ensure_model", boom)
    lab.sensor.start()
    try:
        assert wait_for(lab.sensor, "ONLINE")
        health = main.health()
    finally:
        lab.sensor.stop()
    assert health["status"] == "degraded"
    assert health["model_error"]
    assert health["sklearn_version"] is None


def test_api_health_reports_degraded_when_sensor_stopped(lab, monkeypatch):
    monkeypatch.setattr(main, "ensure_model", lambda: {"metrics": {"sklearn_version": "test"}})
    health = main.health()
    assert health["status"] == "degraded"
    assert health["sensor"] == "STOPPED"
    assert health["sensor_detail"]["thread_alive"] is False


def test_api_health_is_ok_when_sensor_online(lab, monkeypatch):
    monkeypatch.setattr(main, "ensure_model", lambda: {"metrics": {"sklearn_version": "test"}})
    lab.sensor.start()
    try:
        assert wait_for(lab.sensor, "ONLINE")
        health = main.health()
        assert health["status"] == "ok"
        assert health["sensor"] == "ONLINE"
    finally:
        lab.sensor.stop()
