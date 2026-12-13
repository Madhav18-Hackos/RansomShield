"""Evidence manifest for the safe laboratory prototype.

Two kinds of evidence are described, and they are deliberately distinguished:

* ``event_snapshot`` - a SHA-256 hash of in-memory state (the detection, the
  incident identity) serialised canonically. Nothing is copied to disk.
* ``lab_artifact``   - a SHA-256 hash of a file that is already inside the
  authorized laboratory root (``config.TEST_DIR``). The original file is read in
  place; it is never copied, moved or modified.

Every capture reports an outcome (``captured``/``hashed`` on success; ``missing``,
``out_of_scope``, ``unsupported``, ``read_error`` or ``serialization_error`` on
failure) so a manifest can never claim evidence that was not actually captured.
Paths are validated against the lab root *before* any file is opened, so a path
outside the authorized scope is rejected without being read.

This prototype provides no chain-of-custody guarantee: the hashes show that a
particular byte sequence existed at capture time, nothing more.
"""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import logging

from config import TEST_DIR

log = logging.getLogger("ransomshield.evidence")

MANIFEST_VERSION = 1
LAB_ROOT = Path(TEST_DIR).resolve()

# Seam so tests can force an I/O error without touching the real filesystem.
_open = open


class OutOfScopePathError(ValueError):
    """Raised when a path resolves outside the authorized laboratory root."""


def _now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def resolve_lab_path(path):
    """Resolve ``path`` and refuse anything outside the authorized lab root."""
    candidate = Path(path)
    resolved = (candidate if candidate.is_absolute() else LAB_ROOT / candidate).resolve()
    if resolved != LAB_ROOT and LAB_ROOT not in resolved.parents:
        raise OutOfScopePathError(f"refusing to read {resolved}; it is outside the lab root {LAB_ROOT}")
    return resolved


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def capture_artifact(path, artifact_id=None):
    """Hash a single authorized lab artifact, reporting the true outcome."""
    captured_at = _now_iso()
    entry = {
        "kind": "lab_artifact",
        "artifact_id": artifact_id,
        "captured_at": captured_at,
        "outcome": None,
        "sha256": None,
        "size_bytes": None,
        "reason": None,
    }
    try:
        resolved = resolve_lab_path(path)
    except OutOfScopePathError as exc:
        entry["outcome"] = "out_of_scope"
        entry["reason"] = str(exc)
        entry["artifact_id"] = artifact_id or str(path)
        return entry

    entry["artifact_id"] = artifact_id or str(resolved.relative_to(LAB_ROOT))
    if not resolved.exists():
        entry["outcome"] = "missing"
        entry["reason"] = "artifact not found"
        return entry
    if not resolved.is_file():
        entry["outcome"] = "unsupported"
        entry["reason"] = "artifact is not a regular file"
        return entry

    try:
        digest = hashlib.sha256()
        size = 0
        with _open(resolved, "rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
                size += len(chunk)
    except OSError as exc:
        entry["outcome"] = "read_error"
        entry["reason"] = f"{type(exc).__name__}: {exc}"
        return entry

    entry["outcome"] = "hashed"
    entry["sha256"] = digest.hexdigest()
    entry["size_bytes"] = size
    return entry


def event_snapshot(snapshot_id, payload, captured_at=None):
    """Hash an in-memory event snapshot; nothing is written to disk."""
    captured_at = captured_at or _now_iso()
    entry = {
        "kind": "event_snapshot",
        "artifact_id": snapshot_id,
        "captured_at": captured_at,
        "outcome": None,
        "sha256": None,
        "size_bytes": None,
        "reason": None,
    }
    try:
        raw = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        entry["outcome"] = "serialization_error"
        entry["reason"] = f"{type(exc).__name__}: {exc}"
        return entry
    entry["outcome"] = "captured"
    entry["sha256"] = _sha256_bytes(raw)
    entry["size_bytes"] = len(raw)
    return entry


def build_manifest(incident_id=None, snapshot=None, artifacts=None):
    """Assemble a truthful manifest from an event snapshot and/or lab artifacts.

    ``evidence_preserved`` is True only when at least one entry was captured and
    no entry failed, so the dashboard cannot claim success on a failed capture.
    """
    captured_at = _now_iso()
    entries = []
    if snapshot is not None:
        entries.append(event_snapshot(f"incident:{incident_id}:event_snapshot", snapshot, captured_at))
    for artifact in artifacts or []:
        if isinstance(artifact, (str, Path)):
            entries.append(capture_artifact(artifact))
        else:
            entries.append(capture_artifact(artifact.get("path"), artifact_id=artifact.get("id")))

    succeeded = [e for e in entries if e["outcome"] in ("captured", "hashed")]
    failed = [e for e in entries if e["outcome"] not in ("captured", "hashed")]
    return {
        "manifest_version": MANIFEST_VERSION,
        "generated_at": captured_at,
        "lab_root": str(LAB_ROOT),
        "entries": entries,
        "captured_count": len(succeeded),
        "failed_count": len(failed),
        "evidence_preserved": bool(succeeded) and not failed,
        "note": (
            "Event snapshots are hashes of in-memory state; lab artifacts are hashes of files under "
            "the authorized lab root, hashed in place and not copied. No chain-of-custody guarantee "
            "is provided by this prototype."
        ),
    }
