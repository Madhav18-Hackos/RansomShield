"""Append-only JSON Lines audit trail for the safe laboratory prototype.

Every operational action (a simulated containment, a session reset, a simulator
start/stop) appends one self-contained JSON object to ``audit.jsonl`` inside the
authorized log directory. Records are never rewritten or truncated: the file is
opened in append mode and one line is written per action, so a later session
reset cannot silently erase earlier history.

This is an *append-only* trail, not a tamper-proof one. Nothing here protects
against an operator editing or deleting the file, and no cryptographic
immutability or chain-of-custody guarantee is claimed. The module deliberately
degrades safely: a write failure is logged, reported on the returned record and
never crashes the caller, so a failed audit cannot be mistaken for a successful
action.
"""
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
import json
import logging
import os

from config import LOG_DIR

log = logging.getLogger("ransomshield.audit")

AUDIT_PATH = Path(LOG_DIR) / "audit.jsonl"
SCHEMA_VERSION = 1
_write_lock = Lock()


class AuditReadError(RuntimeError):
    """Raised when the audit file exists but cannot be read."""


def _now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def record(action, *, incident_id=None, actor="backend", scope=None, result="OK", reason=None, **extra):
    """Append one audit record and return it.

    ``action`` is the event type (for example ``RESPONSE_CONTAINMENT`` or
    ``SESSION_RESET``). ``incident_id`` is included when the action belongs to an
    incident, ``actor``/``scope`` say who did what to which resource, ``result``
    is the outcome and ``reason`` explains a failure when one occurred.

    The returned dict carries two extra, non-persisted keys: ``recorded`` (bool)
    and ``error`` (str or None). Callers surface those so an audit-write failure
    is visible rather than silent.
    """
    entry = {
        "schema_version": SCHEMA_VERSION,
        "timestamp": _now_iso(),
        "action": str(action),
        "incident_id": incident_id,
        "actor": actor,
        "scope": scope,
        "result": result,
        "reason": reason,
        "pid": os.getpid(),
    }
    entry.update(extra)
    line = json.dumps(entry, sort_keys=True, default=str)

    recorded = True
    error = None
    try:
        with _write_lock:
            with open(AUDIT_PATH, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
                handle.flush()
    except OSError as exc:
        recorded = False
        error = f"{type(exc).__name__}: {exc}"
        log.error("audit write failed for action=%s path=%s: %s", action, AUDIT_PATH, error)

    entry["recorded"] = recorded
    entry["error"] = error
    return entry


def read_all(path=None):
    """Read every audit record, tolerating and reporting malformed lines.

    Returns ``{"records": [...], "malformed": [{"line": n, "error": str}, ...],
    "path": str, "exists": bool}``. A missing file is not an error; an unreadable
    file raises :class:`AuditReadError` explicitly.
    """
    target = Path(path) if path is not None else AUDIT_PATH
    if not target.exists():
        return {"records": [], "malformed": [], "path": str(target), "exists": False}
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise AuditReadError(f"could not read audit file {target}: {exc}") from exc

    records = []
    malformed = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except ValueError as exc:
            malformed.append({"line": number, "error": str(exc)})
            continue
        if not isinstance(parsed, dict):
            malformed.append({"line": number, "error": "record is not a JSON object"})
            continue
        records.append(parsed)
    return {"records": records, "malformed": malformed, "path": str(target), "exists": True}


def count(path=None):
    """Number of well-formed audit records currently on disk."""
    return len(read_all(path)["records"])
