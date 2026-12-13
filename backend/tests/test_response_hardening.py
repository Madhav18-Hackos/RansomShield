"""Phase 2: simulation-only response, append-only audit and truthful evidence.

Every test runs against the isolated lab/log directories from the shared ``lab``
fixture (and its ``controlled_detector`` variant), so nothing here reads or writes
the real laboratory corpus, the real log directory or a real audit file.
"""
from pathlib import Path
import hashlib
import json

import pytest

import audit
import config
import evidence
import main
import response
from conftest import make_features


def go_threat(lab):
    lab.state["probability"] = 0.9
    lab.state["features"] = make_features(burst=20.0, events=30)


# --------------------------------------------------------------------------
# 1. Default configuration remains simulation-only
# --------------------------------------------------------------------------

def test_default_response_mode_is_simulation_only():
    assert config.SIMULATION_ONLY is True
    assert config.RESPONSE_MODE in ("SIMULATE", "DRY_RUN")
    assert response.RESPONSE_MODE in response.SAFE_RESPONSE_MODES
    assert response._assert_simulation_only() is None


def test_response_mode_resolver_defaults_safe_and_rejects_others():
    assert config.resolve_response_mode(None) == "SIMULATE"
    assert config.resolve_response_mode("") == "SIMULATE"
    assert config.resolve_response_mode("simulate") == "SIMULATE"
    assert config.resolve_response_mode("dry_run") == "DRY_RUN"
    for bad in ("REAL", "isolate", "SIMULATE_AND_KILL", "yes", "1"):
        with pytest.raises(config.ResponseModeError):
            config.resolve_response_mode(bad)


def test_contain_refuses_when_simulation_invariant_is_broken(monkeypatch):
    monkeypatch.setattr(response, "SIMULATION_ONLY", False)
    with pytest.raises(response.UnsafeResponseModeError):
        response.contain(incident_id="LAB-999", detection={"score": 99, "label": "RANSOMWARE_LIKE"})
    monkeypatch.setattr(response, "SIMULATION_ONLY", True)
    monkeypatch.setattr(response, "RESPONSE_MODE", "REAL")
    with pytest.raises(response.UnsafeResponseModeError):
        response.contain(incident_id="LAB-999", detection={"score": 99, "label": "RANSOMWARE_LIKE"})


def test_contain_never_claims_host_changes(lab):
    result = response.contain(
        incident_id="LAB-1",
        detection={"score": 90, "label": "RANSOMWARE_LIKE", "risk_level": "CRITICAL"},
    )
    assert result["mode"] == "SAFE_LAB_SIMULATION"
    assert result["response_mode"] in response.SAFE_RESPONSE_MODES
    assert result["host_changes"] == "NONE"
    assert result["network_isolation"] == "SIMULATED_ISOLATION"
    assert result["process_termination"] == "SIMULATED_SAFE_MODE"


def test_response_layer_contains_no_process_termination_primitives():
    source = Path(response.__file__).read_text(encoding="utf-8")
    for forbidden in ("os.kill", "subprocess", "Popen", "os.system", "shutil.rmtree"):
        assert forbidden not in source, f"response layer must not reference {forbidden!r}"


# --------------------------------------------------------------------------
# 2. Append-only audit records
# --------------------------------------------------------------------------

def test_containment_produces_a_truthful_audit_record(controlled_detector):
    lab = controlled_detector
    go_threat(lab)
    session = lab.session
    session.evaluate()
    incident = session.incidents[0]

    result = audit.read_all()
    assert result["malformed"] == []
    containments = [r for r in result["records"] if r["action"] == "RESPONSE_CONTAINMENT"]
    assert len(containments) == 1
    record = containments[0]
    assert record["incident_id"] == incident["id"]
    assert record["actor"] == "backend"
    assert record["scope"] == f"endpoint:{main.ENDPOINT_ID}"
    assert record["result"] == "SIMULATED_CONTAINMENT"
    assert record["response_mode"] in ("SIMULATE", "DRY_RUN")
    assert record["timestamp"]
    # The persisted record and the incident's response agree on the audit outcome.
    assert incident["response"]["audit"]["recorded"] is True
    assert incident["response"]["audit"]["action"] == "RESPONSE_CONTAINMENT"


def test_reset_audits_without_erasing_previous_history(controlled_detector):
    lab = controlled_detector
    go_threat(lab)
    session = lab.session
    session.evaluate()
    assert any(r["action"] == "RESPONSE_CONTAINMENT" for r in audit.read_all()["records"])
    before = audit.read_all()["records"]
    lines_before = len(response.LOG_PATH.read_text(encoding="utf-8").splitlines())

    session.reset(clear_log=True)

    after = audit.read_all()["records"]
    assert len(after) == len(before) + 1
    # Every earlier record survives, byte-for-byte, in its original position.
    assert after[: len(before)] == before
    assert after[-1]["action"] == "SESSION_RESET"
    assert after[-1]["result"] == "OK"
    assert after[-1]["actor"] == "operator"
    assert after[-1]["audit_history_preserved"] is True

    # The human-readable action log is append-only too: the previous line and a
    # new session boundary are both present; nothing was truncated.
    log_lines = response.LOG_PATH.read_text(encoding="utf-8").splitlines()
    assert len(log_lines) > lines_before
    assert any("CONTAINMENT" in line for line in log_lines)
    assert any("SESSION_BOUNDARY" in line for line in log_lines)


def test_malformed_audit_lines_are_reported_not_fatal(lab):
    audit.AUDIT_PATH.write_text(
        '{"action": "OLD", "result": "OK"}\nnot json\n\n42\n',
        encoding="utf-8",
    )
    result = audit.read_all()
    assert len(result["records"]) == 1
    assert result["records"][0]["action"] == "OLD"
    assert len(result["malformed"]) == 2
    assert [m["line"] for m in result["malformed"]] == [2, 4]

    record = audit.record("TEST_ACTION", actor="tester", scope="lab", result="OK")
    assert record["recorded"] is True
    fresh = audit.read_all()
    assert fresh["records"][-1]["action"] == "TEST_ACTION"
    # Appending did not repair or rewrite the malformed lines.
    assert len(fresh["malformed"]) == 2


def test_audit_write_failure_is_handled_and_surfaced(lab, monkeypatch):
    blocked = lab.log_dir / "audit_as_directory"
    blocked.mkdir()
    monkeypatch.setattr(audit, "AUDIT_PATH", blocked)

    record = audit.record("TEST_ACTION", actor="tester", result="OK")
    assert record["recorded"] is False
    assert record["error"]

    # Containment must still return, but must not claim the audit succeeded.
    result = response.contain(incident_id="LAB-1", detection={"score": 10, "label": "BENIGN"})
    assert result["audit"]["recorded"] is False
    assert result["audit"]["error"]


def test_audit_read_error_is_explicit(lab):
    unreadable = lab.log_dir / "audit_read_as_directory"
    unreadable.mkdir()
    with pytest.raises(audit.AuditReadError):
        audit.read_all(unreadable)


# --------------------------------------------------------------------------
# 3. Evidence manifest
# --------------------------------------------------------------------------

def test_event_snapshot_hash_matches_canonical_payload(lab):
    payload = {"b": 2, "a": 1}
    entry = evidence.event_snapshot("snap-1", payload)
    expected = hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert entry["kind"] == "event_snapshot"
    assert entry["outcome"] == "captured"
    assert entry["sha256"] == expected
    assert entry["size_bytes"] > 0


def test_lab_artifact_hash_matches_exact_authorized_bytes(lab):
    target = lab.lab_dir / "artifact.bin"
    target.write_bytes(b"safe lab evidence bytes")
    entry = evidence.capture_artifact(target)
    assert entry["kind"] == "lab_artifact"
    assert entry["outcome"] == "hashed"
    assert entry["sha256"] == hashlib.sha256(b"safe lab evidence bytes").hexdigest()
    assert entry["size_bytes"] == len(b"safe lab evidence bytes")
    assert entry["artifact_id"] == "artifact.bin"


def test_artifact_hash_tracks_content_change(lab):
    target = lab.lab_dir / "authorized.txt"
    target.write_bytes(b"authorized lab artifact")
    first = evidence.capture_artifact(target)
    target.write_bytes(b"authorized lab artifact CHANGED")
    second = evidence.capture_artifact(target)
    assert first["sha256"] != second["sha256"]
    assert second["sha256"] == hashlib.sha256(b"authorized lab artifact CHANGED").hexdigest()


def test_manifest_distinguishes_event_snapshot_from_lab_artifact(lab):
    target = lab.lab_dir / "artifact.txt"
    target.write_bytes(b"abc")
    manifest = evidence.build_manifest(
        incident_id="LAB-7",
        snapshot={"incident_id": "LAB-7", "detection": {"score": 90}},
        artifacts=[target],
    )
    kinds = {entry["kind"] for entry in manifest["entries"]}
    assert kinds == {"event_snapshot", "lab_artifact"}
    assert manifest["captured_count"] == 2
    assert manifest["failed_count"] == 0
    assert manifest["evidence_preserved"] is True
    assert manifest["lab_root"] == str(lab.lab_dir.resolve())
    assert "chain-of-custody" in manifest["note"]


def test_contain_response_evidence_is_grounded_in_the_manifest(lab):
    target = lab.lab_dir / "artifact.txt"
    target.write_bytes(b"xyz")
    result = response.contain(
        incident_id="LAB-3",
        detection={"score": 88, "label": "RANSOMWARE_LIKE", "risk_level": "CRITICAL"},
        snapshot={"incident_id": "LAB-3"},
        artifacts=[target],
    )
    assert result["evidence"]["failed_count"] == 0
    assert result["evidence"]["evidence_preserved"] is True
    assert result["evidence_preserved"] is True
    artifact_entry = [e for e in result["evidence"]["entries"] if e["kind"] == "lab_artifact"][0]
    assert artifact_entry["sha256"] == hashlib.sha256(b"xyz").hexdigest()


def test_out_of_scope_paths_are_rejected_without_reading(lab, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"SECRET USER DATA")

    entry = evidence.capture_artifact(outside)
    assert entry["outcome"] == "out_of_scope"
    assert entry["sha256"] is None
    with pytest.raises(evidence.OutOfScopePathError):
        evidence.resolve_lab_path(outside)

    # Traversal out of the lab root is refused as well.
    traversal = lab.lab_dir / ".." / "outside.txt"
    assert evidence.capture_artifact(traversal)["outcome"] == "out_of_scope"
    assert evidence.capture_artifact("../../etc/passwd")["outcome"] == "out_of_scope"


def test_missing_artifact_does_not_report_false_success(lab):
    entry = evidence.capture_artifact(lab.lab_dir / "does_not_exist.txt")
    assert entry["outcome"] == "missing"
    assert entry["sha256"] is None

    manifest = evidence.build_manifest(
        incident_id="LAB-8", snapshot=None, artifacts=[lab.lab_dir / "does_not_exist.txt"]
    )
    assert manifest["captured_count"] == 0
    assert manifest["failed_count"] == 1
    assert manifest["evidence_preserved"] is False


def test_unreadable_artifact_reports_read_error(lab, monkeypatch):
    target = lab.lab_dir / "unreadable.txt"
    target.write_bytes(b"data")

    def boom(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(evidence, "_open", boom)
    entry = evidence.capture_artifact(target)
    assert entry["outcome"] == "read_error"
    assert entry["sha256"] is None
    assert "PermissionError" in entry["reason"]

    manifest = evidence.build_manifest(incident_id="LAB-9", snapshot=None, artifacts=[target])
    assert manifest["evidence_preserved"] is False
    assert manifest["failed_count"] == 1


# --------------------------------------------------------------------------
# 4. Integration through the session state
# --------------------------------------------------------------------------

def test_state_response_exposes_audit_and_evidence(controlled_detector):
    lab = controlled_detector
    go_threat(lab)
    session = lab.session
    session.evaluate()
    state = session.state_locked()
    response_obj = state["response"]
    assert response_obj["response_mode"] == config.RESPONSE_MODE
    assert response_obj["host_changes"] == "NONE"
    assert response_obj["audit"]["recorded"] is True
    assert response_obj["evidence"]["captured_count"] >= 1
    assert response_obj["evidence_preserved"] is True
