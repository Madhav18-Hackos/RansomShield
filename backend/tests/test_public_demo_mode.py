from fastapi.testclient import TestClient
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def test_public_demo_blocks_state_changing_endpoints(tmp_path, monkeypatch):
    lab = tmp_path / "lab"
    logs = tmp_path / "logs"
    lab.mkdir()
    logs.mkdir()
    monkeypatch.setenv("RANSOMSHIELD_LAB_DIR", str(lab))
    monkeypatch.setenv("RANSOMSHIELD_LOG_DIR", str(logs))
    monkeypatch.setenv("RANSOMSHIELD_PUBLIC_DEMO_MODE", "true")
    # reload config/main to pick up env
    import importlib
    import config as cfg
    import main as main_mod
    importlib.reload(cfg)
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/state").status_code == 200
    assert client.get("/api/model").status_code == 200
    r = client.post("/api/simulate/full-workflow")
    assert r.status_code == 403
    r = client.post("/api/response")
    assert r.status_code == 403
    r = client.post("/api/reset")
    assert r.status_code == 403
    client.close()


def test_public_demo_disabled_allows_normal_ops(tmp_path, monkeypatch):
    lab = tmp_path / "lab"
    logs = tmp_path / "logs"
    lab.mkdir()
    logs.mkdir()
    monkeypatch.setenv("RANSOMSHIELD_LAB_DIR", str(lab))
    monkeypatch.setenv("RANSOMSHIELD_LOG_DIR", str(logs))
    monkeypatch.setenv("RANSOMSHIELD_PUBLIC_DEMO_MODE", "false")
    import importlib
    import config as cfg
    import main as main_mod
    importlib.reload(cfg)
    importlib.reload(main_mod)
    client = TestClient(main_mod.app)
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/state").status_code == 200
    assert client.get("/api/model").status_code == 200
    client.close()
