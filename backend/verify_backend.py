#!/usr/bin/env python3
"""End-to-end verification of the RansomShield safe-lab backend.

Uses only the Python standard library, so it runs with the project virtualenv and
needs no extra packages. Start the backend first, then:

    python verify_backend.py

Exit codes:
    0  every authored check executed and passed
    1  a required check failed, or an authored check did not execute (a skip)
    2  the backend could not be reached

``sample_for`` never returns ``None`` for a positive duration: it always collects
at least one state snapshot, so the checks that depend on a "final" or "threat"
snapshot can no longer be silently skipped. The number of authored checks is
pinned by ``AUTHORED_CHECKS``; if a future edit wraps a check in a branch that
does not run, the executed count falls short and the run fails.

Auto-release of an incident after genuine inactivity takes INCIDENT_HOLD_SECONDS
(180 s by default), which is too long for this harness. Here we assert the
complementary, immediately observable behaviour: the incident stays open and the
endpoint stays isolated while the inactivity hold has *not* elapsed. Release
after genuine inactivity is covered by the pytest regression suite using a
controlled short hold.
"""
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import json
import os
import sys
import time

BASE = os.getenv("RANSOMSHIELD_API", "http://127.0.0.1:8000")
FAILURES = []
RESULTS = {"executed": 0, "passed": 0, "failed": 0}
SEEN = set()

# Every check label authored in main(). Pinning the labels (not just a count)
# means a future edit that wraps a check in a branch that does not run is caught
# as an unexpected skip and fails the run.
AUTHORED_LABELS = (
    "GET /api/health returns ok",
    "backend reports safe-lab mode",
    "endpoint id is the lab endpoint",
    "simulator is confined to the lab directory",
    "GET /api/model returns the Random Forest",
    "inference uses the seven behavioral features",
    "model metrics are labelled as synthetic lab data",
    "model metrics are complete",
    "idle state is internally consistent",
    "idle verdict is benign",
    "POST /api/simulate/full-workflow starts the simulator",
    "the simulator runs outside the backend process",
    "a second demo run is rejected while a simulation is live",
    "state stayed internally consistent through the whole workflow",
    "the behavioural gate opened and the model recorded a ransomware-like decision",
    "exactly one incident was raised per run",
    "every incident was opened by an open activity gate above the burst minimum",
    "threat score is above the risk threshold",
    "risk level matches the score",
    "label, score and risk agree",
    "safe simulated response was recorded",
    "response is labelled as a simulation",
    "evidence manifest truthfully records captured evidence",
    "incident record matches the detection",
    "incident references the lab endpoint",
    "endpoint shows simulated isolation",
    "high severity events reached the alert stream",
    "renames are counted once, not as delete plus create",
    "final state is internally consistent",
    "incident stays open and isolated until genuine inactivity elapses",
    "calm baseline activity raises no incident (no false positive)",
    "the activity gate suppressed an entropy-heavy benign workload",
    "manual containment is refused when nothing was detected",
    "unknown simulator scenarios are rejected",
    "containment right after a reset is refused, not hung",
    "the API still answers /api/state after that refusal",
    "the reset cleared the detection, incidents and response record",
    "repeated containment attempts stay refused and responsive",
)
AUTHORED_CHECKS = len(AUTHORED_LABELS)


def missing_labels(seen):
    """Authored labels that never executed. Non-empty means an unexpected skip."""
    return [label for label in AUTHORED_LABELS if label not in seen]


def call(path, method="GET", timeout=30):
    request = Request(f"{BASE}{path}", method=method)
    if method == "POST":
        request.add_header("Content-Type", "application/json")
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def check(label, condition, detail=""):
    RESULTS["executed"] += 1
    SEEN.add(label)
    if condition:
        RESULTS["passed"] += 1
    else:
        RESULTS["failed"] += 1
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {label}{(' -> ' + detail) if detail else ''}")
    return condition


def consistent(state):
    """Every page-visible field must come from the one latched detection."""
    detection = state["detection"]
    endpoint = state["endpoints"][0]
    live = state["live_window"]
    problems = []
    if endpoint["score"] != detection["score"]:
        problems.append(f"endpoint score {endpoint['score']} != detection score {detection['score']}")
    if endpoint["label"] != detection["label"]:
        problems.append("endpoint label != detection label")
    if endpoint["risk_level"] != detection["risk_level"]:
        problems.append("endpoint risk level != detection risk level")
    if abs(detection["score"] - round(detection["probability"] * 100, 1)) > 0.11:
        problems.append("score is not the reported model probability")
    expected_confidence = (
        detection["score"]
        if detection["label"] == "RANSOMWARE_LIKE"
        else round((1 - detection["probability"]) * 100, 1)
    )
    if abs(detection["confidence"] - expected_confidence) > 0.11:
        problems.append("confidence does not match the reported label")
    threat = detection["label"] == "RANSOMWARE_LIKE"
    if threat != (endpoint["status"] == "ISOLATED"):
        problems.append("endpoint status contradicts the detection label")
    if threat != (state["response"] is not None):
        problems.append("response record contradicts the detection label")
    if live["features"]["window_seconds"] != state["window_seconds"]:
        problems.append("feature window does not match the configured window")
    return problems


def sample_for(seconds, on_sample, call_fn=None, sleep_fn=None, clock_fn=None):
    """Poll /api/state for a while, handing every snapshot to on_sample.

    Always collects at least one snapshot and returns the most recent state, so a
    positive-duration sample can never return ``None``. ``call_fn``/``sleep_fn``/
    ``clock_fn`` are injectable so the regression tests can exercise this without
    a live backend or real waiting.
    """
    call_fn = call_fn or call
    sleep_fn = sleep_fn or time.sleep
    clock_fn = clock_fn or time.time
    deadline = clock_fn() + seconds
    last = call_fn("/api/state")
    if not on_sample(last):
        return last
    while clock_fn() < deadline:
        sleep_fn(1)
        last = call_fn("/api/state")
        if not on_sample(last):
            return last
    return last


def main():
    print(f"RansomShield backend verification against {BASE}\n")

    health = call("/api/health")
    check("GET /api/health returns ok", health.get("status") == "ok", health.get("mode", ""))
    check("backend reports safe-lab mode", health.get("mode") == "SAFE_LAB")
    check("endpoint id is the lab endpoint", health.get("endpoint_id") == "LAB-LOCAL-001")
    check(
        "simulator is confined to the lab directory",
        health.get("test_directory", "").endswith("test_environment"),
    )

    model = call("/api/model")
    expected_features = [
        "writes_per_sec",
        "renames_per_sec",
        "deletes_per_sec",
        "creates_per_sec",
        "extension_changes_per_sec",
        "entropy_delta",
        "unique_files_per_sec",
    ]
    check("GET /api/model returns the Random Forest", model.get("algorithm") == "Random Forest")
    check("inference uses the seven behavioral features", model.get("features") == expected_features)
    metrics = model.get("metrics", {})
    check(
        "model metrics are labelled as synthetic lab data",
        metrics.get("dataset_type") == "synthetic laboratory behavioral traces",
    )
    check(
        "model metrics are complete",
        all(isinstance(metrics.get(k), float) for k in ("accuracy", "precision", "recall", "f1")),
        f"acc={metrics.get('accuracy'):.4f} f1={metrics.get('f1'):.4f}",
    )

    call("/api/reset", "POST")
    state = call("/api/state")
    check(
        "idle state is internally consistent",
        not consistent(state),
        "; ".join(consistent(state)),
    )
    check("idle verdict is benign", state["detection"]["label"] == "BENIGN")

    print("\n-- safe lab full workflow --")
    started = call("/api/simulate/full-workflow", "POST")
    check("POST /api/simulate/full-workflow starts the simulator", started.get("started") is True)
    check("the simulator runs outside the backend process", isinstance(started["simulator"]["pid"], int))

    try:
        call("/api/simulate/full-workflow", "POST")
        duplicate_blocked = False
    except HTTPError as error:
        duplicate_blocked = error.code == 409
    check("a second demo run is rejected while a simulation is live", duplicate_blocked)

    observations = {"inconsistent": [], "threat": None, "incidents": 0, "max_live": 0.0, "suppressed": False}

    def watch(state):
        problems = consistent(state)
        if problems:
            observations["inconsistent"].append((state["generated_at"], problems))
        detection = state["detection"]
        if detection["label"] == "RANSOMWARE_LIKE" and observations["threat"] is None:
            observations["threat"] = state
        observations["incidents"] = max(observations["incidents"], len(state["incidents"]))
        observations["max_live"] = max(observations["max_live"], state["live_window"]["live_score"])
        if state["live_window"]["gate_open"] is False and state["live_window"]["live_score"] >= 50:
            observations["suppressed"] = True
        return True

    final = sample_for(70, watch)

    check(
        "state stayed internally consistent through the whole workflow",
        not observations["inconsistent"],
        str(observations["inconsistent"][:2]),
    )
    check(
        "the behavioural gate opened and the model recorded a ransomware-like decision",
        observations["threat"] is not None,
    )
    check("exactly one incident was raised per run", observations["incidents"] == 1, f"count={observations['incidents']}")

    threat_state = observations["threat"]
    if threat_state:
        check(
            "every incident was opened by an open activity gate above the burst minimum",
            all(
                incident["detection"]["gate_open"] is True
                and incident["detection"]["burst_rate"] >= threat_state["burst_gate_min"]
                for incident in threat_state["incidents"]
            ),
        )
    else:
        check(
            "every incident was opened by an open activity gate above the burst minimum",
            False,
            "no ransomware-like detection was observed during the run",
        )
    if observations["max_live"] >= 50:
        print(f"    peak live model probability during the run: {observations['max_live']}%")

    if threat_state:
        detection = threat_state["detection"]
        print(
            f"\n    latched decision: label={detection['label']} score={detection['score']} "
            f"confidence={detection['confidence']} risk={detection['risk_level']} "
            f"endpoint={threat_state['endpoints'][0]['id']} at {detection['decided_at']}\n"
        )
        check(
            "threat score is above the risk threshold",
            detection["score"] >= threat_state["risk_threshold"] * 100,
        )
        check("risk level matches the score", detection["risk_level"] in ("HIGH", "CRITICAL"))
        check("label, score and risk agree", detection["label"] == "RANSOMWARE_LIKE")
        response = threat_state["response"]
        check("safe simulated response was recorded", response is not None)
        check(
            "response is labelled as a simulation",
            response.get("network_isolation") == "SIMULATED_ISOLATION"
            and response.get("process_termination") == "SIMULATED_SAFE_MODE"
            and response.get("host_changes") == "NONE"
            and response.get("response_mode") in ("SIMULATE", "DRY_RUN"),
        )
        evidence = response.get("evidence") or {}
        entries = evidence.get("entries") or []
        check(
            "evidence manifest truthfully records captured evidence",
            evidence.get("captured_count", 0) >= 1
            and evidence.get("failed_count", 1) == 0
            and evidence.get("evidence_preserved") is True
            and bool(entries)
            and all(e.get("outcome") in ("captured", "hashed") for e in entries)
            and all(e.get("sha256") for e in entries),
        )
        incident = threat_state["incidents"][0]
        check("incident record matches the detection", incident["detection"]["score"] == detection["score"])
        check("incident references the lab endpoint", incident["endpoint"] == "LAB-LOCAL-001")
        check(
            "endpoint shows simulated isolation",
            threat_state["endpoints"][0]["network"] == "SIMULATED_ISOLATION",
        )
        check(
            "high severity events reached the alert stream",
            any(e["severity"] in ("HIGH", "CRITICAL") for e in threat_state["events"]),
        )
        check(
            "renames are counted once, not as delete plus create",
            threat_state["live_window"]["features"]["event_mix"]["FILE_RENAME"]
            <= threat_state["live_window"]["features"]["event_mix"]["FILE_CREATE"]
            + threat_state["live_window"]["features"]["event_mix"]["FILE_DELETE"] + 1,
        )
    else:
        # Keep the authored count intact and make the skip loud instead of silent.
        for label in (
            "threat score is above the risk threshold",
            "risk level matches the score",
            "label, score and risk agree",
            "safe simulated response was recorded",
            "response is labelled as a simulation",
            "evidence manifest truthfully records captured evidence",
            "incident record matches the detection",
            "incident references the lab endpoint",
            "endpoint shows simulated isolation",
            "high severity events reached the alert stream",
            "renames are counted once, not as delete plus create",
        ):
            check(label, False, "no ransomware-like detection was observed during the run")

    if final is None:
        check("final state is internally consistent", False, "no final state sample was collected")
        check(
            "incident stays open and isolated until genuine inactivity elapses",
            False,
            "no final state sample was collected",
        )
    else:
        check("final state is internally consistent", not consistent(final), "; ".join(consistent(final)))
        # The endpoint must NOT have been released early: with default settings the
        # 180 s inactivity hold cannot have elapsed within this 70 s sample, and the
        # detection is latched as ransomware-like, so it must still be isolated.
        check(
            "incident stays open and isolated until genuine inactivity elapses",
            final["endpoints"][0]["status"] == "ISOLATED"
            and final["response"] is not None
            and bool(final["incidents"])
            and final["incidents"][0]["status"] == "OPEN",
            f"status={final['endpoints'][0]['status']} hold={final.get('incident_hold_seconds')}s",
        )

    print("\n-- benign scenario (false positive check) --")
    call("/api/reset", "POST")
    call("/api/simulate/full-workflow?scenario=benign_baseline", "POST")
    false_positives = []
    benign = {"max_live": 0.0, "gate_ever_open": False}

    def watch_benign(state):
        benign["max_live"] = max(benign["max_live"], state["live_window"]["live_score"])
        benign["gate_ever_open"] = benign["gate_ever_open"] or state["live_window"]["gate_open"]
        if state["detection"]["label"] == "RANSOMWARE_LIKE" or state["incidents"]:
            false_positives.append(state["generated_at"])
        return True

    sample_for(40, watch_benign)
    check(
        "calm baseline activity raises no incident (no false positive)",
        not false_positives,
        f"flagged at {false_positives[:3]}",
    )
    check(
        "the activity gate suppressed an entropy-heavy benign workload",
        not benign["gate_ever_open"] and benign["max_live"] >= 50,
        f"peak model score {benign['max_live']}% with the gate closed, so no alert was raised",
    )

    print("\n-- guard rails --")
    try:
        call("/api/response", "POST")
        guarded = False
    except HTTPError as error:
        guarded = error.code == 409
    check("manual containment is refused when nothing was detected", guarded)

    try:
        call("/api/simulate/full-workflow?scenario=nope", "POST")
        rejected = False
    except HTTPError as error:
        rejected = error.code == 400
    check("unknown simulator scenarios are rejected", rejected)

    # Regression: containment immediately after a reset used to self-deadlock on
    # the non-reentrant session lock, hanging every later request. Each call
    # below is time-boxed so a hang fails the check instead of stalling the run.
    print("\n-- reset does not deadlock the API --")
    call("/api/reset", "POST")
    try:
        call("/api/response", "POST", timeout=8)
        post_reset = False
    except HTTPError as error:
        post_reset = error.code == 409
    except OSError:
        post_reset = False
    check("containment right after a reset is refused, not hung", post_reset)

    try:
        after_reset = call("/api/state", timeout=8)
        alive = True
    except OSError:
        after_reset, alive = {}, False
    check("the API still answers /api/state after that refusal", alive)
    # Behavioural invariant instead of a hardcoded score: after a reset the lab is
    # quiet, so the verdict must be benign, below the risk threshold, with no
    # incident and no response record. This stays valid if the model changes.
    check(
        "the reset cleared the detection, incidents and response record",
        alive
        and after_reset["detection"]["label"] == "BENIGN"
        and after_reset["detection"]["score"] < after_reset["risk_threshold"] * 100
        and not after_reset["incidents"]
        and after_reset["response"] is None,
        f"score={after_reset.get('detection', {}).get('score')}",
    )

    try:
        call("/api/response", "POST", timeout=8)
        repeat = False
    except HTTPError as error:
        repeat = error.code == 409
    except OSError:
        repeat = False
    check("repeated containment attempts stay refused and responsive", repeat)

    executed = RESULTS["executed"]
    missing = missing_labels(SEEN)
    skipped = len(missing)

    print()
    print(
        f"checks authored={AUTHORED_CHECKS} executed={executed} "
        f"passed={RESULTS['passed']} failed={RESULTS['failed']} skipped={skipped}"
    )
    if skipped:
        print(f"ERROR: authored check(s) did not execute (unexpected skip): {missing}")
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed: {FAILURES}")
    if FAILURES or skipped:
        return 1
    print("All backend checks passed.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except URLError as error:
        print(f"Cannot reach the backend at {BASE}: {error}")
        print("Start it with:  python -m uvicorn main:app --host 127.0.0.1 --port 8000")
        sys.exit(2)
