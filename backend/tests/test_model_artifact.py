"""Phase 4: loading a saved model must never retrain, overwrite or silently repair.

Every test isolates the artifact paths to ``tmp_path`` so the real tracked model
and dataset are never touched, except for one test that deliberately fingerprints
the real artifacts to prove that loading them is read-only.
"""
from pathlib import Path
from types import SimpleNamespace
import asyncio
import hashlib
import json

import joblib
import numpy as np
import pytest
import sklearn
from sklearn.ensemble import RandomForestClassifier

import main
import ml_model
from config import DATASET_PATH, MODEL_PATH


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fingerprints(*paths):
    return tuple(sha(p) for p in paths)


def write_valid_dataset(path):
    """A minimal dataset with the exact required columns (structure only)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    header = ",".join(ml_model.FEATURES + ["label"])
    row = ",".join(["0.1"] * len(ml_model.FEATURES) + ["0"])
    path.write_text(header + "\n" + row + "\n", encoding="utf-8")


def compatible_bundle():
    """A real, version-matched bundle that satisfies the feature contract."""
    X = np.array(
        [[float(i), 0, 0, 0, 0, 0, 0] for i in range(4)]
        + [[float(i), 1, 1, 1, 1, 1, 1] for i in range(4)]
    )
    y = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    model = RandomForestClassifier(n_estimators=3, max_depth=2, random_state=0).fit(X, y)
    return {
        "model": model,
        "metrics": {
            "features": list(ml_model.FEATURES),
            "sklearn_version": sklearn.__version__,
        },
    }


@pytest.fixture
def artifacts(tmp_path, monkeypatch):
    """Point ml_model at disposable, empty artifact paths."""
    model_path = tmp_path / "model" / "ransomware_rf.joblib"
    data_path = tmp_path / "data" / "synthetic_behavioral_dataset.csv"
    model_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(ml_model, "MODEL_PATH", model_path)
    monkeypatch.setattr(ml_model, "DATASET_PATH", data_path)
    ml_model.ensure_model.cache_clear()
    yield model_path, data_path
    ml_model.ensure_model.cache_clear()


def test_compatible_model_loads_read_only(artifacts):
    model_path, data_path = artifacts
    joblib.dump(compatible_bundle(), model_path)
    write_valid_dataset(data_path)
    before = fingerprints(model_path, data_path)

    bundle = ml_model.ensure_model()

    assert bundle["metrics"]["features"] == list(ml_model.FEATURES)
    assert bundle["metrics"]["sklearn_version"] == sklearn.__version__
    assert fingerprints(model_path, data_path) == before, "loading rewrote an artifact"


def test_version_mismatch_fails_clearly_without_overwriting(artifacts):
    model_path, data_path = artifacts
    bundle = compatible_bundle()
    bundle["metrics"]["sklearn_version"] = "0.0.0"
    joblib.dump(bundle, model_path)
    write_valid_dataset(data_path)
    before = fingerprints(model_path, data_path)

    with pytest.raises(ml_model.ModelArtifactError) as excinfo:
        ml_model.ensure_model()

    message = str(excinfo.value)
    assert "version mismatch" in message
    assert "retrain" in message.lower()  # actionable recovery is present
    assert fingerprints(model_path, data_path) == before, "mismatch must not trigger a retrain"


def test_corrupt_model_artifact_fails_without_overwriting(artifacts):
    model_path, data_path = artifacts
    model_path.write_bytes(b"this is not a joblib bundle")
    write_valid_dataset(data_path)
    before = fingerprints(model_path, data_path)

    with pytest.raises(ml_model.ModelArtifactError) as excinfo:
        ml_model.ensure_model()

    assert "corrupt or unreadable" in str(excinfo.value)
    assert fingerprints(model_path, data_path) == before


def test_missing_model_and_dataset_fail_clearly(artifacts):
    model_path, data_path = artifacts

    with pytest.raises(ml_model.ModelArtifactError) as excinfo:
        ml_model.ensure_model()
    message = str(excinfo.value)
    assert "model artifact is missing" in message
    assert "dataset artifact is missing" in message
    assert not model_path.exists() and not data_path.exists(), "nothing should be created"

    # Now supply only the model: the missing dataset alone must still fail closed.
    joblib.dump(compatible_bundle(), model_path)
    ml_model.ensure_model.cache_clear()
    with pytest.raises(ml_model.ModelArtifactError) as excinfo:
        ml_model.ensure_model()
    assert "dataset artifact is missing" in str(excinfo.value)
    assert not data_path.exists(), "a missing dataset must not be regenerated"


def test_unexpected_feature_schema_fails(artifacts):
    model_path, data_path = artifacts
    bundle = compatible_bundle()
    renamed = list(ml_model.FEATURES)
    renamed[0] = "files_per_sec"
    bundle["metrics"]["features"] = renamed
    joblib.dump(bundle, model_path)
    write_valid_dataset(data_path)

    with pytest.raises(ml_model.ModelArtifactError) as excinfo:
        ml_model.ensure_model()
    assert "feature schema mismatch" in str(excinfo.value)


def test_model_with_wrong_feature_count_fails(artifacts):
    model_path, data_path = artifacts
    X = np.array([[0.0, 0.0], [1.0, 1.0]])
    y = np.array([0, 1])
    model = RandomForestClassifier(n_estimators=2, random_state=0).fit(X, y)
    joblib.dump(
        {"model": model, "metrics": {"features": list(ml_model.FEATURES), "sklearn_version": sklearn.__version__}},
        model_path,
    )
    write_valid_dataset(data_path)

    with pytest.raises(ml_model.ModelArtifactError) as excinfo:
        ml_model.ensure_model()
    assert "expects 2 features" in str(excinfo.value)


def test_a_corrupt_dataset_fails_without_overwriting(artifacts):
    model_path, data_path = artifacts
    joblib.dump(compatible_bundle(), model_path)
    data_path.write_text(f"{'x' * 5}\nnot,the,right,columns\n", encoding="utf-8")
    before = fingerprints(model_path, data_path)

    with pytest.raises(ml_model.ModelArtifactError) as excinfo:
        ml_model.ensure_model()
    assert "missing required columns" in str(excinfo.value)
    assert fingerprints(model_path, data_path) == before


def test_loading_the_real_tracked_artifacts_is_read_only():
    """The production model/dataset are never rewritten by a normal load."""
    before = fingerprints(MODEL_PATH, DATASET_PATH)
    ml_model.ensure_model.cache_clear()
    try:
        ml_model.ensure_model()
    except ml_model.ModelArtifactError:
        # An incompatible environment is allowed to fail -- but never to write.
        pass
    assert fingerprints(MODEL_PATH, DATASET_PATH) == before


def test_model_artifact_error_handler_returns_useful_503():
    exc = ml_model.ModelArtifactError(["simulated missing artifact"])
    request = SimpleNamespace(url=SimpleNamespace(path="/api/state"))

    response = asyncio.run(main.model_artifact_error_handler(request, exc))

    assert response.status_code == 503
    payload = json.loads(response.body.decode())
    assert payload["error"] == "MODEL_ARTIFACT_UNAVAILABLE"
    assert "simulated missing artifact" in payload["detail"]
    assert "retrain" in payload["detail"].lower()


def test_retrain_is_the_only_explicit_writer(artifacts, monkeypatch):
    """``retrain()`` is an explicit, opt-in operation and is not reached by load."""
    model_path, data_path = artifacts
    calls = {"n": 0}

    def fake_train():
        calls["n"] += 1
        bundle = compatible_bundle()
        joblib.dump(bundle, model_path)
        write_valid_dataset(data_path)
        return bundle

    monkeypatch.setattr(ml_model, "train_model", fake_train)

    # Loading an absent artifact must fail, not train.
    with pytest.raises(ml_model.ModelArtifactError):
        ml_model.ensure_model()
    assert calls["n"] == 0

    # Only the explicit call writes.
    ml_model.retrain()
    assert calls["n"] == 1
