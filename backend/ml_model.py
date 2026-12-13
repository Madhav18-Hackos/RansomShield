"""Train/load the prototype Random Forest behavioral detector.

The included dataset is synthetic laboratory data. It is intentionally labeled as
such so prototype metrics are not presented as real-world ransomware benchmarks.

Loading is strictly read-only
-----------------------------
``ensure_model()`` never trains and never writes. If the tracked model or dataset
artifact is missing, corrupt, was produced by a different scikit-learn version,
or carries an unexpected feature schema, it raises :class:`ModelArtifactError`
with an actionable recovery procedure instead of silently retraining and
overwriting the tracked artifacts. That failure mode used to be an implicit side
effect of normal application startup and could destroy the reviewed model/dataset.

Retraining the bundled artifacts is an *explicit* operation, reached only through
``retrain()`` or ``python -m ml_model --retrain`` (see ``RETRAIN_COMMAND``). It is
never invoked from startup, request handling or error recovery.

The model is loaded once per backend process. This avoids repeatedly unpickling the
model on every telemetry tick.
"""
from functools import lru_cache
import argparse
import logging
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score
from sklearn.model_selection import train_test_split

from config import DATASET_PATH, MODEL_PATH

log = logging.getLogger("ransomshield.model")

FEATURES = [
    "writes_per_sec",
    "renames_per_sec",
    "deletes_per_sec",
    "creates_per_sec",
    "extension_changes_per_sec",
    "entropy_delta",
    "unique_files_per_sec",
]

# The single, documented recovery path. It is intentionally verbose so the error
# message below is copy-pasteable.
RETRAIN_COMMAND = "cd backend && .venv/bin/python -m ml_model --retrain"


class ModelArtifactError(RuntimeError):
    """The tracked model/dataset artifacts are missing, corrupt or incompatible.

    Carries the individual ``problems`` (so callers/tests can inspect them) and a
    message that names the problem *and* the supported recovery procedure.
    """

    def __init__(self, problems, *, model_path=None, dataset_path=None):
        self.problems = [str(p) for p in problems]
        self.model_path = model_path if model_path is not None else MODEL_PATH
        self.dataset_path = dataset_path if dataset_path is not None else DATASET_PATH
        detail = "; ".join(self.problems)
        message = (
            f"RansomShield detector artifacts are not usable: {detail}. "
            f"Loading is read-only and will not retrain or overwrite "
            f"{self.model_path} or {self.dataset_path}. "
            f"Recovery: restore the tracked artifacts from version control, or run the explicit "
            f"retraining command `{RETRAIN_COMMAND}` to regenerate the synthetic dataset and model "
            f"for scikit-learn {sklearn.__version__}."
        )
        super().__init__(message)


def _generate_dataset(n=1600, seed=42):
    rng = np.random.default_rng(seed)
    half = n // 2
    benign = np.column_stack([
        rng.gamma(2.0, 1.5, half),
        rng.gamma(1.5, 0.7, half),
        rng.gamma(1.2, 0.5, half),
        rng.gamma(1.5, 1.0, half),
        rng.gamma(1.0, 0.25, half),
        np.clip(rng.normal(0.35, 0.25, half), 0, 1.5),
        rng.gamma(2.0, 1.2, half),
    ])
    ransomware = np.column_stack([
        rng.gamma(6.0, 3.0, half),
        rng.gamma(5.0, 2.0, half),
        rng.gamma(3.0, 1.5, half),
        rng.gamma(4.0, 2.0, half),
        rng.gamma(5.0, 1.5, half),
        np.clip(rng.normal(5.0, 1.0, half), 2.0, 8.0),
        rng.gamma(5.0, 3.0, half),
    ])
    flip = max(1, int(0.10 * half))
    benign[:flip] = ransomware[:flip] * rng.uniform(0.35, 0.65, size=(flip, 1))
    ransomware[:flip] = benign[flip:2 * flip] * rng.uniform(1.2, 2.0, size=(flip, 1))
    X = np.vstack([benign, ransomware])
    y = np.array([0] * half + [1] * half)
    idx = rng.permutation(len(y))
    return pd.DataFrame(X[idx], columns=FEATURES).assign(label=y[idx])


def train_model():
    """Generate the synthetic lab dataset, train RF, and persist a version-matched bundle.

    This is the only function that writes the tracked model and dataset. It is
    reached deliberately through :func:`retrain` (never from startup or
    :func:`ensure_model`).
    """
    df = _generate_dataset()
    DATASET_PATH.parent.mkdir(parents=True, exist_ok=True)
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(DATASET_PATH, index=False)

    X_train, X_test, y_train, y_test = train_test_split(
        df[FEATURES], df["label"], test_size=0.25, random_state=42, stratify=df["label"]
    )
    model = RandomForestClassifier(
        n_estimators=180,
        max_depth=9,
        random_state=42,
        class_weight="balanced",
        n_jobs=-1,
    )
    model.fit(X_train, y_train)
    pred = model.predict(X_test)
    metrics = {
        "accuracy": float(accuracy_score(y_test, pred)),
        "precision": float(precision_score(y_test, pred, zero_division=0)),
        "recall": float(recall_score(y_test, pred, zero_division=0)),
        "f1": float(f1_score(y_test, pred, zero_division=0)),
        "dataset_type": "synthetic laboratory behavioral traces",
        "samples": int(len(df)),
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "features": list(FEATURES),
        "n_estimators": int(model.n_estimators),
        "max_depth": int(model.max_depth),
        "sklearn_version": sklearn.__version__,
    }
    joblib.dump({"model": model, "metrics": metrics}, MODEL_PATH)
    return {"model": model, "metrics": metrics}


def _dataset_problems():
    """Validate the tracked dataset artifact without ever rewriting it."""
    if not DATASET_PATH.exists():
        return [f"dataset artifact is missing ({DATASET_PATH})"]
    try:
        header = pd.read_csv(DATASET_PATH, nrows=5)
    except Exception as exc:  # noqa: BLE001 - any read failure is a corrupt artifact
        return [f"dataset artifact is corrupt or unreadable ({type(exc).__name__}: {exc})"]
    required = set(FEATURES) | {"label"}
    missing = sorted(required - set(header.columns))
    if missing:
        return [f"dataset artifact is missing required columns {missing}"]
    return []


def _bundle_problems(bundle):
    """Validate a loaded bundle against the running environment and feature contract."""
    problems = []
    if not isinstance(bundle, dict):
        return [f"model bundle is not a mapping (found {type(bundle).__name__})"]

    model = bundle.get("model")
    metrics = bundle.get("metrics")
    if model is None:
        problems.append("model bundle has no 'model' entry")
    if not isinstance(metrics, dict):
        problems.append("model bundle has no 'metrics' mapping")
    else:
        saved_features = metrics.get("features")
        if saved_features != FEATURES:
            problems.append(f"feature schema mismatch (bundle features={saved_features!r})")
        saved_version = metrics.get("sklearn_version")
        if saved_version != sklearn.__version__:
            problems.append(
                f"scikit-learn version mismatch (bundle={saved_version!r}, running={sklearn.__version__})"
            )

    if model is not None:
        if not hasattr(model, "predict_proba"):
            problems.append("model does not support predict_proba")
        if not hasattr(model, "feature_importances_"):
            problems.append("model has no feature_importances_ (unexpected estimator type)")
        n_features = getattr(model, "n_features_in_", None)
        if n_features is not None and int(n_features) != len(FEATURES):
            problems.append(
                f"model expects {n_features} features but {len(FEATURES)} are configured"
            )
    return problems


@lru_cache(maxsize=1)
def ensure_model():
    """Load and validate the tracked model bundle, read-only.

    Never trains and never writes. Any problem (missing/corrupt model or dataset,
    scikit-learn version mismatch, unexpected feature schema) raises
    :class:`ModelArtifactError` rather than silently retraining and overwriting
    the tracked artifacts.
    """
    problems = []
    if not MODEL_PATH.exists():
        problems.append(f"model artifact is missing ({MODEL_PATH})")
    if not DATASET_PATH.exists():
        problems.append(f"dataset artifact is missing ({DATASET_PATH})")
    if problems:
        raise ModelArtifactError(problems)

    problems.extend(_dataset_problems())

    try:
        bundle = joblib.load(MODEL_PATH)
    except Exception as exc:  # noqa: BLE001 - a bad bundle must fail closed, not retrain
        problems.append(f"model artifact is corrupt or unreadable ({type(exc).__name__}: {exc})")
        raise ModelArtifactError(problems, model_path=MODEL_PATH, dataset_path=DATASET_PATH) from exc

    problems.extend(_bundle_problems(bundle))
    if problems:
        raise ModelArtifactError(problems, model_path=MODEL_PATH, dataset_path=DATASET_PATH)
    return bundle


def retrain():
    """Explicitly regenerate the synthetic dataset and the model bundle.

    This is the documented recovery/rebuild operation. It is *not* called by
    startup, request handling or :func:`ensure_model`.
    """
    ensure_model.cache_clear()
    bundle = train_model()
    log.info("explicit retrain complete: wrote %s and %s", MODEL_PATH, DATASET_PATH)
    return bundle


def reload_model():
    """Clear the process-local cache and load the validated model again (read-only)."""
    ensure_model.cache_clear()
    return ensure_model()


def model_report():
    """Return the JSON-safe model description used by /api/model and /api/state."""
    bundle = ensure_model()
    model = bundle["model"]
    return {
        "algorithm": "Random Forest",
        "status": "prototype",
        "metrics": bundle["metrics"],
        "features": list(FEATURES),
        "n_estimators": int(getattr(model, "n_estimators", 0)),
        "max_depth": model.max_depth,
        "sklearn_version": sklearn.__version__,
        "feature_importance": [
            {"feature": name, "importance": round(float(value), 6)}
            for name, value in sorted(
                zip(FEATURES, model.feature_importances_), key=lambda pair: pair[1], reverse=True
            )
        ],
    }


def predict(features: dict):
    """Run one inference over the seven behavioral features, in the training order."""
    bundle = ensure_model()
    model = bundle["model"]
    row = pd.DataFrame([[float(features.get(k, 0.0)) for k in FEATURES]], columns=FEATURES)
    probability = float(model.predict_proba(row)[0][1])
    importance = sorted(
        ((name, float(value)) for name, value in zip(FEATURES, model.feature_importances_)),
        key=lambda x: x[1],
        reverse=True,
    )
    return {
        "label": "RANSOMWARE_LIKE" if probability >= 0.5 else "BENIGN",
        "probability": probability,
        "score": round(probability * 100, 1),
        "feature_importance": importance,
        "metrics": bundle["metrics"],
    }


def main(argv=None):
    """Explicit artifact CLI: ``--check`` (read-only) or ``--retrain`` (writes)."""
    parser = argparse.ArgumentParser(description="RansomShield model artifact utility")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--check",
        action="store_true",
        help="load and validate the tracked model/dataset artifacts (read-only)",
    )
    group.add_argument(
        "--retrain",
        action="store_true",
        help="explicitly regenerate the synthetic dataset and the model artifact",
    )
    args = parser.parse_args(argv)

    if args.check:
        try:
            bundle = ensure_model()
        except ModelArtifactError as exc:
            print(f"MODEL ARTIFACTS INVALID:\n{exc}")
            return 1
        print(
            f"model artifacts OK: {MODEL_PATH} "
            f"(sklearn {bundle['metrics']['sklearn_version']}, {len(FEATURES)} features)"
        )
        return 0

    bundle = retrain()
    print(f"retrained: {MODEL_PATH} (sklearn {bundle['metrics']['sklearn_version']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
