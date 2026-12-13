"""Incident release must be driven by genuine inactivity, not elapsed time."""
import main

from conftest import FakeClock, make_features


def go_threat(lab):
    lab.state["probability"] = 0.9
    lab.state["features"] = make_features(burst=20.0, events=30)


def go_quiet(lab):
    lab.state["probability"] = 0.05
    lab.state["features"] = make_features(burst=0.0, events=0)


def consistent(state):
    detection = state["detection"]
    endpoint = state["endpoints"][0]
    return (
        endpoint["score"] == detection["score"]
        and endpoint["label"] == detection["label"]
        and endpoint["risk_level"] == detection["risk_level"]
        and (endpoint["status"] == "ISOLATED") == (detection["label"] == "RANSOMWARE_LIKE")
        and (state["response"] is not None) == (detection["label"] == "RANSOMWARE_LIKE")
    )


def test_incident_stays_open_during_sustained_activity(controlled_detector, monkeypatch):
    lab = controlled_detector
    session = lab.session
    monkeypatch.setattr(main, "INCIDENT_HOLD_SECONDS", 10.0)
    clock = FakeClock()
    monkeypatch.setattr(main.time, "time", clock)

    go_threat(lab)
    session.evaluate()
    assert session._open_incident() is not None
    first_id = session.incidents[0]["id"]

    # Keep the attack "live" for far longer than the hold. It must not release.
    for _ in range(6):
        clock.advance(4.0)
        go_threat(lab)
        session.evaluate()
        assert session.incidents[0]["status"] == "OPEN"
        assert session.endpoints()[0]["status"] == "ISOLATED"

    assert clock.t - session.incidents[0]["opened_epoch"] > 10.0
    assert len(session.incidents) == 1
    assert session.incidents[0]["id"] == first_id


def test_brief_lull_does_not_release_incident(controlled_detector, monkeypatch):
    lab = controlled_detector
    session = lab.session
    monkeypatch.setattr(main, "INCIDENT_HOLD_SECONDS", 10.0)
    clock = FakeClock()
    monkeypatch.setattr(main.time, "time", clock)

    go_threat(lab)
    session.evaluate()
    clock.advance(9.0)  # less than the hold
    go_quiet(lab)
    session.evaluate()
    assert session.incidents[0]["status"] == "OPEN"
    assert session.endpoints()[0]["status"] == "ISOLATED"


def test_incident_releases_after_genuine_inactivity(controlled_detector, monkeypatch):
    lab = controlled_detector
    session = lab.session
    monkeypatch.setattr(main, "INCIDENT_HOLD_SECONDS", 10.0)
    clock = FakeClock()
    monkeypatch.setattr(main.time, "time", clock)

    go_threat(lab)
    session.evaluate()
    assert session._open_incident() is not None

    clock.advance(11.0)  # past the hold with no qualifying activity
    go_quiet(lab)
    session.evaluate()

    assert session._open_incident() is None
    assert session.incidents[0]["status"] == "CLOSED"
    assert session.incidents[0]["closed_reason"]
    assert session.endpoints()[0]["status"] == "MONITORING"
    assert session.active_response() is None
    assert session.detection["incident_id"] is None
    assert session.detection["label"] == "BENIGN"
    state = session.state_locked()
    assert consistent(state)


def test_renewed_episode_opens_a_new_incident_after_release(controlled_detector, monkeypatch):
    lab = controlled_detector
    session = lab.session
    monkeypatch.setattr(main, "INCIDENT_HOLD_SECONDS", 10.0)
    clock = FakeClock()
    monkeypatch.setattr(main.time, "time", clock)

    go_threat(lab)
    session.evaluate()
    first_id = session.incidents[0]["id"]
    clock.advance(11.0)
    go_quiet(lab)
    session.evaluate()
    assert session.incidents[0]["status"] == "CLOSED"

    clock.advance(1.0)
    go_threat(lab)
    session.evaluate()

    assert len(session.incidents) == 2
    assert session.incidents[0]["status"] == "OPEN"
    assert session.incidents[0]["id"] != first_id
    assert session.endpoints()[0]["status"] == "ISOLATED"
    assert consistent(session.state_locked())


def test_reset_clears_state_and_stays_consistent(controlled_detector, monkeypatch):
    lab = controlled_detector
    session = lab.session
    monkeypatch.setattr(main, "INCIDENT_HOLD_SECONDS", 10.0)

    go_threat(lab)
    session.evaluate()
    assert session.incidents

    session.reset(clear_log=False)

    assert session.incidents == []
    assert session._open_incident() is None
    assert session.detection["evaluated"] is False
    assert session.last_suspicious_epoch is None
    state = session.state_locked()
    assert state["response"] is None
    assert state["endpoints"][0]["status"] == "MONITORING"
    assert consistent(session.state_locked())

    # A fresh quiet evaluation after reset must be a clean benign verdict.
    go_quiet(lab)
    session.evaluate()
    assert session.detection["label"] == "BENIGN"
    assert consistent(session.state_locked())
