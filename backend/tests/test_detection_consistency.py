"""Phase 4: training/evaluation and live inference must agree on feature semantics.

The detector has one seven-feature contract. These tests pin the ordering that
``predict`` uses (independent of caller dict order), confirm the live sensor
produces that schema, and confirm the live two-stage decision uses the same gate
and threshold defined in ``config``.
"""
import numpy as np

import main
import ml_model
import monitor
from conftest import make_features


def test_live_sensor_features_cover_the_training_schema(tmp_path):
    sensor = monitor.Sensor(root=tmp_path)
    features = sensor.features()
    for name in ml_model.FEATURES:
        assert name in features, f"sensor is missing training feature {name!r}"
    assert features["event_count"] == 0


def test_inference_builds_features_in_training_order(monkeypatch):
    captured = {}

    class FakeModel:
        feature_importances_ = [0.0] * len(ml_model.FEATURES)

        def predict_proba(self, row):
            captured["columns"] = list(row.columns)
            captured["values"] = [float(v) for v in row.iloc[0]]
            return np.array([[0.2, 0.8]])

    monkeypatch.setattr(ml_model, "ensure_model", lambda: {"model": FakeModel(), "metrics": {}})

    # Supply the features in reverse order; predict() must align them to FEATURES.
    supplied = {name: float(i) for i, name in enumerate(reversed(ml_model.FEATURES))}
    result = ml_model.predict(supplied)

    assert captured["columns"] == ml_model.FEATURES
    assert captured["values"] == [6.0, 5.0, 4.0, 3.0, 2.0, 1.0, 0.0]
    assert result["probability"] == 0.8


def test_live_two_stage_decision_uses_config_gate_and_threshold(controlled_detector):
    lab = controlled_detector
    session = lab.session
    threshold = main.RISK_THRESHOLD

    # Gate closed but probability very high: the burst gate must suppress it.
    lab.state["features"] = make_features(burst=main.BURST_GATE_MIN - 0.1, events=3)
    lab.state["probability"] = 0.99
    session.evaluate()
    assert session._open_incident() is None

    # Gate open but probability just below the configured threshold: benign.
    lab.state["features"] = make_features(burst=main.BURST_GATE_MIN + 0.1, events=3)
    lab.state["probability"] = threshold - 0.001
    session.evaluate()
    assert session._open_incident() is None

    # Gate open and probability at the threshold: ransomware-like.
    lab.state["probability"] = threshold
    session.evaluate()
    assert session._open_incident() is not None
