import hashlib
import io
import json
import zipfile
from pathlib import Path, PureWindowsPath

import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.store import Store
from backend.worker import Worker


@pytest.fixture
def system(tmp_path):
    store = Store(tmp_path)
    with TestClient(create_app(store)) as client:
        yield store, client


def sample():
    return json.loads(Path("examples/mixed-run.json").read_text(encoding="utf-8"))


def test_report_to_raw_and_portable_export(system):
    store, client = system
    created = client.post("/api/runs", json=sample())
    assert created.status_code == 201, created.text
    rid = created.json()["run_id"]
    with Worker(store) as worker:
        while worker.step():
            pass
    url = f"/api/runs/{rid}"
    report = client.get(url).json()
    assert report["fixture_verdict"] == "mismatch"
    assert report["verdict"] == "inconclusive"
    assert report["coverage"]["incomplete"] == 1
    assert client.get("/api/runs").json()[0]["verdict"] == report["verdict"]
    dynamic = next(a for a in report["attempts"] if a["module"] == "dynamic")
    case = next(c for c in dynamic["evaluation"]["cases"] if c["verdict"] == "mismatch")
    ref = case["original"]["stdout"]
    artifact = next(f for f in dynamic["files"] if f["path"] == ref["path"])
    raw = client.get(artifact["url"])
    assert hashlib.sha256(raw.content).hexdigest() == ref["sha256"]
    preview = client.get(artifact["url"], params={"preview": True}).json()
    assert preview["sha256"] == ref["sha256"] and preview["text"]
    assert client.get(report["cases"][0]["input_url"]).content == b"42\n"
    assert client.get(f"{url}/export/json").json() == report
    html = client.get(f"{url}/export/html")
    assert rid in html.text and "mismatch" in html.text
    assert "http://testserver" + artifact["url"] in html.text
    with zipfile.ZipFile(io.BytesIO(client.get(f"{url}/export/zip").content)) as bundle:
        assert json.loads(bundle.read("report.json")) == report
        assert bundle.read(artifact["archive_path"]) == raw.content
        assert bundle.read(report["cases"][0]["archive_path"]) == b"42\n"
        assert artifact["archive_path"] in bundle.read("report.html").decode()
        assert "report.html" in bundle.namelist()
        assert not any("targets/" in p for p in bundle.namelist())
    (store.attempt_dir(rid, dynamic["attempt_id"]) / ref["path"]).write_bytes(b"changed")
    assert client.get(artifact["url"]).status_code == 409
    assert client.get(f"{url}/export/zip").status_code == 409


def test_archive_keeps_distinct_inputs_on_windows(system):
    _, client = system
    payload = sample() | {"cases": [{"id": cid, "data_base64": ""} for cid in ("a", "A", "CON")]}
    rid = client.post("/api/runs", json=payload).json()["run_id"]
    view = client.get(f"/api/runs/{rid}").json()
    members = [PureWindowsPath(c["archive_path"]) for c in view["cases"]]
    assert len(set(members)) == 3
    assert all(p.name != "CON.bin" for p in members)


def test_invalid_requests_and_real_block(system, monkeypatch):
    _, client = system
    monkeypatch.delenv("AIP_MODULE_CONFIG", raising=False)
    for changes in [
        {"mode": "real"},
        {"modules": []},
        {"cases": [{"id": "dup", "data_base64": ""}] * 2},
        {"cases": [{"id": "x", "data_base64": "%"}]},
    ]:
        assert client.post("/api/runs", json=sample() | changes).status_code == 422
    assert client.get("/api/runs").json() == []


def test_retry_and_cancel_from_api(system):
    _, client = system
    rid = client.post("/api/runs", json=sample()).json()["run_id"]
    url = f"/api/runs/{rid}"
    assert client.post(url + "/cancel").status_code == 200
    assert client.post(url + "/retry", json={"module": "dynamic"}).status_code == 200
    report = client.get(url).json()
    assert len(report["attempts"]) == 3
    assert client.get(f"{url}/attempts/unowned/files/missing").status_code == 404
