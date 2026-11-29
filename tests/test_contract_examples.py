import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from backend.evaluation import accept_result, summarize
from contracts.validate import check_request

REPO = Path(__file__).resolve().parents[1]


def test_shipped_examples_with_validator():
    subprocess.run([sys.executable, "-m", "contracts.validate", "--examples"], cwd=REPO, check=True)


@pytest.mark.parametrize("module", ["static", "dynamic"])
def test_relabelled_shipped_example_cannot_be_real(module):
    root = REPO / "contracts/examples" / module
    req, res = [json.loads((root / name).read_bytes()) for name in ["request.json", "result.json"]]
    req["mode"] = res["mode"] = "real"
    raw = json.dumps(req).encode()
    res["request_sha256"] = hashlib.sha256(raw).hexdigest()
    assert accept_result(raw, json.dumps(res).encode(), root)["status"] == "rejected"
    res["provenance"] = "observed"
    assert accept_result(raw, json.dumps(res).encode(), root)["status"] == "rejected"


@pytest.mark.parametrize(("scenario", "acceptance", "verdict", "count"), [
    ("match", "accepted", "consistent_on_tested_inputs", 2),
    ("mismatch", "accepted", "mismatch", 2),
    ("mixed", "partial", "mismatch", 1),
    ("incomplete", "partial", "inconclusive", 1),
    ("invalid", "rejected", "inconclusive", 0),
    ("unsupported", "partial", "inconclusive", 0),
    ("analyzer_error", "partial", "inconclusive", 0),
    ("truncated", "partial", "inconclusive", 0),
])
def test_fixture_cli_outputs(tmp_path, scenario, acceptance, verdict, count):
    shutil.copytree(REPO / "contracts/examples/dynamic", tmp_path, dirs_exist_ok=True)
    request_path = tmp_path / "request.json"
    request = json.loads(request_path.read_bytes())
    request["settings"]["scenario"] = scenario
    request["cases"].append({"id": "second", "input": request["cases"][0]["input"]})
    raw = json.dumps(request).encode()
    request_path.write_bytes(raw)
    check_request(raw, tmp_path)
    completed = subprocess.run([sys.executable, str(REPO / "modules/fixture.py"),
                                "--request", "request.json", "--output", "fresh.json"],
                               cwd=tmp_path, capture_output=True, check=True)
    assert completed.stdout.startswith(b"fixture dynamic")
    result = accept_result(raw, (tmp_path / "fresh.json").read_bytes(), tmp_path)
    assert result["status"] == acceptance
    report = summarize(["dynamic"], "fixture", ["echo", "second"], [result])
    assert report["fixture_verdict"] == verdict
    assert report["fixture_coverage"]["compared"] == count
    assert report["real_coverage"]["compared"] == 0
    for ref in result["evidence"]:
        assert hashlib.sha256((tmp_path / ref["path"]).read_bytes()).hexdigest() == ref["sha256"]
