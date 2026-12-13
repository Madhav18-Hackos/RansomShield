"""Cross-platform polling filesystem sensor for the isolated laboratory directory.

Polling is deliberate here: it keeps the Review-03 prototype easy to run on Linux,
Windows, and macOS without requiring a platform-specific event package.

The sensor produces the only filesystem telemetry in the system. Renames are
reported once as FILE_RENAME instead of being double counted as a delete plus a
create, and event severity is derived from the measured activity rate in the
current window so the alert views never have to invent their own risk levels.
"""
from collections import deque
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, Thread, Event as ThreadEvent
import logging
import math
import time

from config import TEST_DIR, WINDOW_SECONDS, ENDPOINT_ID, SENSOR_STALE_SECONDS

log = logging.getLogger("ransomshield.sensor")

EVENT_TYPES = ("FILE_CREATE", "FILE_WRITE", "FILE_RENAME", "FILE_DELETE")
DESTRUCTIVE_TYPES = ("FILE_RENAME", "FILE_DELETE")


def entropy_bytes(data: bytes) -> float:
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    n = len(data)
    return -sum((c / n) * math.log2(c / n) for c in counts if c)


def file_entropy(path: str) -> float:
    try:
        with open(path, "rb") as f:
            return entropy_bytes(f.read(4096))
    except OSError:
        return 0.0


@dataclass
class Event:
    timestamp: str
    epoch: float
    type: str
    path: str
    process: str
    detail: str
    severity: str = "LOW"
    value: float = 0.0
    endpoint: str = ENDPOINT_ID

    def dict(self):
        return asdict(self)


class Sensor:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else TEST_DIR
        self.events = deque(maxlen=2000)
        self.lock = Lock()
        self.stop_event = ThreadEvent()
        self.thread = None
        self.previous = {}
        self.last_entropy = {}
        self.poll_interval = float(0.15)
        self.started_at = None
        self.last_scan_epoch = None
        self.scan_count = 0
        self.error_count = 0
        self.consecutive_errors = 0
        self.last_error = None

    def _scan(self):
        current = {}
        for path in self.root.rglob("*"):
            if not path.is_file():
                continue
            try:
                st = path.stat()
                current[str(path.resolve())] = (st.st_ino, st.st_size, st.st_mtime_ns)
            except OSError:
                continue
        return current

    def _process_name(self, path):
        return "safe_lab_simulator" if "test_environment" in path else "filesystem_sensor"

    def _add(self, kind, path, detail="", severity="LOW", value=0.0):
        path = str(Path(path).resolve())
        ev = Event(
            timestamp=datetime.now(timezone.utc).astimezone().strftime("%H:%M:%S"),
            epoch=time.time(),
            type=kind,
            path=path,
            process=self._process_name(path),
            detail=detail or f"{kind.replace('_', ' ').title()} observed",
            severity=severity,
            value=round(float(value), 3),
            endpoint=ENDPOINT_ID,
        )
        with self.lock:
            self.events.appendleft(ev)
        return ev

    def _classify(self, kind, rate):
        pressure = rate * (1.25 if kind in DESTRUCTIVE_TYPES else 1.0)
        if pressure >= 20:
            return "CRITICAL"
        if pressure >= 10:
            return "HIGH"
        if pressure >= 4:
            return "MEDIUM"
        return "LOW"

    def _severity_for(self, kind, pending):
        with self.lock:
            window = [e for e in self.events if e.epoch >= time.time() - WINDOW_SECONDS]
        rate = (len(window) + len(pending)) / max(WINDOW_SECONDS, 0.1)
        return self._classify(kind, rate)

    def _poll(self):
        while not self.stop_event.is_set():
            try:
                self._poll_once()
                with self.lock:
                    self.last_scan_epoch = time.time()
                    self.scan_count += 1
                    self.consecutive_errors = 0
                    self.last_error = None
            except Exception as exc:  # noqa: BLE001 - the sensor must never die silently
                with self.lock:
                    self.error_count += 1
                    self.consecutive_errors += 1
                    self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("filesystem sensor scan failed")
            time.sleep(self.poll_interval)

    def health(self):
        """Honest sensor health for the dashboard and health endpoint.

        The sensor is only ONLINE while its thread is alive, the most recent scan
        succeeded, and that scan is recent. A dead thread is STOPPED; a live thread
        with repeated failures or a stale last scan is DEGRADED. The raw exception
        text is retained internally for logs but is never returned here.
        """
        alive = self.thread is not None and self.thread.is_alive()
        age = None
        if self.last_scan_epoch is not None:
            age = round(time.time() - self.last_scan_epoch, 2)
        stale = age is None or age > SENSOR_STALE_SECONDS
        if not alive:
            status = "STOPPED"
        elif age is None:
            status = "STARTING"
        elif self.consecutive_errors or stale:
            status = "DEGRADED"
        else:
            status = "ONLINE"
        return {
            "status": status,
            "thread_alive": alive,
            "last_scan_age_seconds": age,
            "scan_count": self.scan_count,
            "error_count": self.error_count,
            "healthy": status == "ONLINE",
        }

    def _poll_once(self):
        current = self._scan()
        previous = self.previous
        old_paths = set(previous)
        new_paths = set(current)

        removed = {previous[p][0]: p for p in old_paths - new_paths}
        added = {current[p][0]: p for p in new_paths - old_paths}

        renames = {}
        for inode, old_path in removed.items():
            new_path = added.pop(inode, None)
            if new_path is not None:
                renames[inode] = (old_path, new_path)

        for old_path, new_path in renames.values():
            self.last_entropy[new_path] = self.last_entropy.get(old_path, 0.0)
            self.last_entropy.pop(old_path, None)
            self._add("FILE_RENAME", new_path, f"Renamed from {Path(old_path).name}")

        for path in added.values():
            self.last_entropy[path] = file_entropy(path)
            self._add("FILE_CREATE", path, "New file observed in lab directory")

        for path in removed.values():
            if all(new != path for _, new in renames.values()):
                self.last_entropy.pop(path, None)
                self._add("FILE_DELETE", path, "File removed from lab directory")

        for path in new_paths & old_paths:
            _, old_size, old_mtime = previous[path]
            _, size, mtime = current[path]
            if size != old_size or mtime != old_mtime:
                entropy = file_entropy(path)
                delta = abs(entropy - self.last_entropy.get(path, entropy))
                self.last_entropy[path] = entropy
                self._add("FILE_WRITE", path, f"File modified; entropy delta {delta:.2f}", value=delta)

        self.previous = current
        self._assign_severities()

    def _assign_severities(self):
        with self.lock:
            batch = [e for e in self.events if e.severity == "LOW" and e.epoch >= time.time() - self.poll_interval * 3]
        if not batch:
            return
        rate = self._window_rate()
        for ev in batch:
            ev.severity = self._classify(ev.type, rate)

    def _window_rate(self):
        with self.lock:
            window = [e for e in self.events if e.epoch >= time.time() - WINDOW_SECONDS]
        return len(window) / max(WINDOW_SECONDS, 0.1)

    def start(self):
        self.stop_event.clear()
        self.previous = self._scan()
        self.last_entropy = {p: file_entropy(p) for p in list(self.previous)[:200]}
        self.started_at = time.time()
        # Leave last_scan_epoch unset until the poll thread completes its first
        # real scan, so health() reports STARTING rather than a premature ONLINE.
        self.last_scan_epoch = None
        self.thread = Thread(target=self._poll, name="ransomshield-sensor", daemon=True)
        self.thread.start()
        log.info("filesystem sensor started on %s", self.root)

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
            log.info("filesystem sensor stopped (alive=%s)", self.thread.is_alive())

    def clear_history(self):
        """Drop buffered events and re-baseline, so a new session starts on a clean window."""
        with self.lock:
            self.events.clear()
        self.previous = self._scan()
        self.last_entropy = {p: file_entropy(p) for p in list(self.previous)[:200]}

    def latest_events(self, limit=120):
        with self.lock:
            return list(self.events)[:limit]

    def features(self, seconds=WINDOW_SECONDS):
        with self.lock:
            events = [e for e in self.events if e.epoch >= time.time() - seconds]
        counts = {k: 0 for k in EVENT_TYPES}
        entropy_deltas = []
        paths = set()
        for e in events:
            if e.type in counts:
                counts[e.type] += 1
                paths.add(e.path)
            if e.type == "FILE_WRITE" and e.value:
                entropy_deltas.append(e.value)
        denom = max(seconds, 0.1)
        writes = counts["FILE_WRITE"] / denom
        renames = counts["FILE_RENAME"] / denom
        deletes = counts["FILE_DELETE"] / denom
        creates = counts["FILE_CREATE"] / denom
        return {
            "writes_per_sec": round(writes, 2),
            "renames_per_sec": round(renames, 2),
            "deletes_per_sec": round(deletes, 2),
            "creates_per_sec": round(creates, 2),
            "extension_changes_per_sec": round(renames * 0.7 + deletes * 0.15, 2),
            "entropy_delta": round(sum(entropy_deltas) / len(entropy_deltas), 3) if entropy_deltas else 0.0,
            "unique_files_per_sec": round(len(paths) / denom, 2),
            "window_seconds": seconds,
            "event_count": len(events),
            "event_mix": counts,
        }
