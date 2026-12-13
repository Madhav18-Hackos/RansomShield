"""Tests for the reproducible detector evaluation module.

Covers: metric correctness and undefined cases, confusion matrix counts,
threshold sweeps and config immutability, leakage grouping, leakage-free
StratifiedGroupKFold behaviour, determinism, synthetic-labelling of outputs,
and latency harness with fakes.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import evaluate
import ml_model
from config import BURST_GATE_MIN, RISK_THRESHOLD

FEATURES = ml_model.FEATURES


def test_classification_metrics_correct_counts():
    y_true = [1, 1, 0, 0]
    y_pred = [1, 0, 1, 0]
    y_score = [0.9, 0.1, 0.8, 0.2]
    m = evaluate.classification_metrics(y_true, y_pred, y_score)
    assert m["true_positives"] == 1
    assert m["true_negatives"] == 1
    assert m["false_positives"] == 1
    assert m["false_negatives"] == 1
    assert m["accuracy"] == 0.5
    assert abs(m["precision"] - 0.5) < 1e-9
    assert abs(m["recall"] - 0.5) < 1e-9
    assert abs(m["f1"] - 0.5) < 1e-9


def test_classification_metrics_perfect_and_undefined():
    m = evaluate.classification_metrics([1, 0, 1, 0], [1, 0, 1, 0], [0.8, 0.1, 0.9, 0.2])
    assert m["accuracy"] == 1.0
    assert m["precision"] == 1.0
    assert m["recall"] == 1.0
    assert m["f1"] == 1.0

    # precision undefined if no positive predictions
    m = evaluate.classification_metrics([1, 1, 0, 0], [0, 0, 0, 0], [0.1, 0.2, 0.3, 0.4])
    assert m["precision"] is None
    assert "precision" in m["undefined"]

    # recall undefined if no positive ground truth
    m = evaluate.classification_metrics([0, 0], [1, 0], [0.8, 0.2])
    assert m["recall"] is None
    assert "recall" in m["undefined"]

    # roc_auc undefined when a single class present
    m = evaluate.classification_metrics([1, 1], [1, 0], [0.9, 0.1])
    assert m["roc_auc"] is None
    assert "roc_auc" in m["undefined"]

    # no scores supplied
    m = evaluate.classification_metrics([1, 0], [1, 0], y_score=None)
    assert m["roc_auc"] is None
    assert m["average_precision"] is None
    assert "roc_auc" in m["undefined"]


def test_confusion_matrix_counts():
    m = evaluate.classification_metrics([1, 0, 1, 0], [1, 1, 0, 0])
    assert m["confusion_matrix"] == {"tp": 1, "tn": 1, "fp": 1, "fn": 1}


def test_load_dataset_validation(tmp_path):
    csv = tmp_path / "bad.csv"
    pd.DataFrame([{"a": 1, "label": 0}]).to_csv(csv, index=False)
    with pytest.raises(ValueError):
        evaluate.load_dataset(csv)

    # NaN
    df = pd.DataFrame([dict(zip(FEATURES, [0.1]*7)) | {"label": 0}])
    df.loc[0, "entropy_delta"] = np.nan
    csv = tmp_path / "nan.csv"
    df.to_csv(csv, index=False)
    with pytest.raises(ValueError):
        evaluate.load_dataset(csv)

    # bad labels
    csv = tmp_path / "lab.csv"
    pd.DataFrame([dict(zip(FEATURES, [0.1]*7)) | {"label": 2}]).to_csv(csv, index=False)
    with pytest.raises(ValueError):
        evaluate.load_dataset(csv)


def test_threshold_sweep_does_not_change_config():
    before = BURST_GATE_MIN, RISK_THRESHOLD
    evaluate.threshold_sweep(
        np.array([0, 1, 1, 0]),
        np.array([0.1, 0.8, 0.7, 0.2]),
        np.array([5.0, 12.0, 9.0, 4.0]),
        thresholds=(0.5, 0.65, 0.8),
        gate_min=8.0,
    )
    after = BURST_GATE_MIN, RISK_THRESHOLD
    assert before == after


def test_leakage_groups_detects_proportional_pairs():
    # perfect scaled pair
    X = np.array(
        [
            [6.0, 5.0, 3.0, 4.0, 5.0, 5.0, 5.0],
            [2.0, 5.0 / 3, 1.0, 4.0 / 3, 5.0 / 3, 5.0 / 3, 5.0 / 3],  # scaled
        ]
    )
    g = evaluate.leakage_groups(X, direction_decimals=6)
    assert g[0] == g[1]

    # distinct
    X2 = np.array([[1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0], [1.1, 2.1, 3.1, 4.1, 5.1, 6.1, 7.1]])
    g2 = evaluate.leakage_groups(X2, direction_decimals=6)
    assert g2[0] != g2[1]


def test_group_folds_are_disjoint_with_groups(tmp_path):
    # create small synthetic with groups
    rng = np.random.default_rng(0)
    n = 120
    X = rng.normal(size=(n, len(FEATURES)))
    y = np.array([i % 2 for i in range(n)])
    groups = np.array([(i // 2) for i in range(n)])  # pair rows in same group
    folds = evaluate.group_folds(y, groups, n_splits=4, seed=123)
    for tr, va in folds:
        assert evaluate.assert_groups_disjoint(groups, tr, va)
        assert len(set(tr) & set(va)) == 0


def test_cross_validate_folds_internal_fit(monkeypatch):
    X = pd.DataFrame(np.random.default_rng(1).normal(size=(60, len(FEATURES))), columns=FEATURES)
    y = pd.Series([i % 2 for i in range(60)])
    groups = np.array([i // 3 for i in range(60)])
    oof, per_fold = evaluate.cross_validate(
        X.values, y.values, groups,
        folds=3, seed=7, gate_min=BURST_GATE_MIN, production_threshold=RISK_THRESHOLD
    )
    assert oof.shape == (60,)
    assert sum(1 for v in oof if not np.isnan(v)) == 60
    assert len(per_fold) == 3
    for fold in per_fold:
        assert fold["n_train"] + fold["n_val"] == 60


def test_latency_run_trial_with_fakes():
    # alert fires
    steps = [
        {"phase_seen": True, "event_seen": False},
        {"phase_seen": True, "event_seen": True},
        {"phase_seen": True, "event_seen": True, "alert": True},
    ]
    class C:
        def __init__(self, v): self.t = 0; self.v = iter(v)
        def __call__(self): return self.t
        def advance(self, s): self.t += s; return self.t
        def sleep(self, s): self.advance(s)

    c = C(steps)
    step_iter = iter(steps)
    def step():
        try: return next(step_iter)
        except StopIteration: return {"finished": True}
    # fake clock+sleep
    t = 0.0
    def clock(): return t
    def sleep(s): nonlocal t; t += s
    r = evaluate.run_trial(step, clock=clock, sleep=sleep, timeout=10.0, poll=0.1)
    assert r["outcome"] == "alert"
    assert r["total_alert_seconds"] == 0.2

    # timeout
    def step2(): return {"phase_seen": False}
    t = 0.0
    r2 = evaluate.run_trial(step2, clock=clock, sleep=sleep, timeout=0.15, poll=0.05)
    assert r2["outcome"] == "timeout"

    # no alert expected case
    def step3(): return {"finished": True}
    t = 0.0
    r3 = evaluate.run_trial(step3, clock=clock, sleep=sleep, timeout=10.0, poll=0.05)
    assert r3["outcome"] == "no_alert"


def test_latency_percentile_and_summary():
    trials = [
        {"outcome": "alert", "total_alert_seconds": 1.0, "sensor_observation_seconds": 0.2, "detector_decision_seconds": 0.8},
        {"outcome": "alert", "total_alert_seconds": 2.0, "sensor_observation_seconds": 0.3, "detector_decision_seconds": 1.7},
        {"outcome": "timeout", "total_alert_seconds": None, "sensor_observation_seconds": 0.1, "detector_decision_seconds": None},
    ]
    s = evaluate.summarize_latency(trials, expect_alert=True)
    assert s["trials"] == 3
    assert s["alerted"] == 2
    assert s["timeouts"] == 1
    assert s["missed_detections"] == 1  # suspicious case that timed out
    assert s["median_total_alert_seconds"] == 1.5
    assert abs(s["p90_total_alert_seconds"] - 1.9) < 1e-9

    s2 = evaluate.summarize_latency([{"outcome": "no_alert"}], expect_alert=False)
    assert s2["missed_detections"] == 0
    assert s2["no_alert"] == 1


def test_evaluate_dataset_writes_outputs_to_tempdir(tmp_path, monkeypatch):
    out = tmp_path / "evalout"
    res = evaluate.evaluate_dataset()
    jsonp, mdp = evaluate.write_outputs(res, latency=None, out_dir=out)
    assert jsonp.exists()
    assert mdp.exists()
    content = jsonp.read_text()
    assert "synthetic_warning" in content
    assert "dataset_type" in content
    assert res["leakage_control"]["multi_row_groups"] >= 0


def test_evaluation_reproducible_across_runs():
    r1 = evaluate.evaluate_dataset(seed=42)
    r2 = evaluate.evaluate_dataset(seed=42)
    assert r1["seed"] == r2["seed"]
    # exclude timestamp
    r1c = dict(r1); r1c.pop("generated_at")
    r2c = dict(r2); r2c.pop("generated_at")
    assert r1c["dataset"] == r2c["dataset"]
    assert r1c["final_test"]["two_stage"]["true_positives"] == r2c["final_test"]["two_stage"]["true_positives"]
    assert r1c["final_test"]["two_stage"]["false_positives"] == r2c["final_test"]["two_stage"]["false_positives"]
