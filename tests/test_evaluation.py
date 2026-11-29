"""Independent expected values applied to stored observations, without an ELF runner."""
import copy
import hashlib
import json

import pytest

from backend.evaluation import accept_result, summarize


@pytest.fixture
def documents(tmp_path):
    """Manufacture a test-analyzer response to unit-test the observed wire format."""
    def blob(path, raw):
        destination = tmp_path / path
        destination.parent.mkdir(exist_ok=True, parents=True)
        destination.write_bytes(raw)
        return {"path": path, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}

    req = dict(schema_version="0.1.0", run_id="unit-run", attempt_id="unit-attempt",
               module="dynamic", mode="real", policy={"compare_stderr": False, "version": "0.1.0"},
               targets={side: blob(f"inputs/{side}", side.encode()) for side in ["original", "reconstruction"]},
               cases=[{"id": "echo", "input": blob("inputs/stdin", b"hello\n")}], settings={})
    termination = json.dumps(dict(kind="exit", code=0, stdout_truncated=False, stderr_truncated=False)).encode()
    row = {"id": "echo"}
    for side in req["targets"]:
        row[side] = {key: blob(f"evidence/{side}-{key}", raw) for key, raw in
                     {"stdout": b"hello\n", "stderr": b"", "exit": termination}.items()}
    res = {**copy.deepcopy(req), "provenance": "observed", "tool": {"name": "test-analyzer", "version": "0-unit",
           "subtools": {}}, "environment": {"runner": "test-only-contract-stub"}, "observations": [row],
           "status": "completed", "reason": None, "static": None}
    return tmp_path, req, res


def evaluate(docs, update=None):
    root, req, res = docs
    raw = json.dumps(req, indent=2).encode()
    res["request_sha256"] = hashlib.sha256(raw).hexdigest()
    if update:
        update(res)
    return accept_result(raw, json.dumps(res).encode(), root)


def rewrite(root, ref, content):
    (root / ref["path"]).write_bytes(content)
    ref.update(size=len(content), sha256=hashlib.sha256(content).hexdigest())


def summary(*evals, ids=("echo",), modules=("dynamic",), mode="real"):
    return summarize(list(modules), mode, list(ids), list(evals))


def test_match_and_static_failure(documents):
    accepted = evaluate(documents)
    summary_report = summary(accepted, modules=("static", "dynamic"))
    assert summary_report["verdict"] == "consistent_on_tested_inputs"
    assert summary_report["coverage"] == {"planned": 1, "executed": 1, "compared": 1, "incomplete": 0}
    assert summary_report["completeness"] == "partial"
    assert len(accepted["evidence"]) == 6
    assert summary(accepted)["completeness"] == "complete"


def test_case_missing_and_zero_and_unrequested(documents):
    root, req, res = documents
    assert summary(ids=[], modules=["static"])["verdict"] == "not_evaluated"
    res["observations"] = []
    assert summary(evaluate(documents))["verdict"] == "inconclusive"
    req["cases"] = res["cases"] = []
    assert summary(evaluate(documents), ids=[])["verdict"] == "inconclusive"


def test_mismatch_preserved_despite_missing_case_and_retry(documents):
    root, req, res = documents
    row = res["observations"][0]
    req["cases"].append({"id": "miss", "input": req["cases"][0]["input"]})
    res["cases"] = req["cases"]
    ref = row["reconstruction"]["stdout"]
    rewrite(root, ref, b"different\n")
    observation = copy.deepcopy(row)
    observation["id"] = "miss"
    observation["original"]["stdout"]["path"] = "evidence/missing.txt"
    res["observations"].append(observation)
    first = evaluate(documents)
    assert first["status"] == "partial"
    report = summary(first, ids=["echo", "miss"])
    assert report["verdict"] == "mismatch"
    assert report["coverage"]["incomplete"] == 1
    assert first["cases"][1]["items"]["exit_code"] == "match"
    rewrite(root, ref, b"hello\n")
    req["attempt_id"] = res["attempt_id"] = "retry"
    res["observations"][1] = copy.deepcopy(row) | {"id": "miss"}
    retry = evaluate(documents)
    assert summary(first, retry, ids=["echo", "miss"])["verdict"] == "mismatch"


@pytest.mark.parametrize("kind,code", [("timeout", None), ("signal", 11), ("analyzer_error", None), ("unsupported", None)])
def test_non_normal_termination(documents, kind, code):
    root, req, res = documents
    for side in ["original", "reconstruction"]:
        ref = res["observations"][0][side]["exit"]
        rewrite(root, ref, json.dumps(dict(kind=kind, code=code, stdout_truncated=False, stderr_truncated=False)).encode())
    assert summary(evaluate(documents))["verdict"] == "inconclusive"


def test_truncation_per_item(documents):
    root, req, res = documents
    ref = res["observations"][0]["original"]["exit"]
    meta = json.loads((root / ref["path"]).read_bytes()) | {"stdout_truncated": True}
    rewrite(root, ref, json.dumps(meta).encode())
    assert summary(evaluate(documents))["verdict"] == "inconclusive"
    rewrite(root, ref, json.dumps(meta | {"code": 7}).encode())
    answer = summary(evaluate(documents))
    assert answer["verdict"] == "mismatch"
    assert answer["coverage"]["incomplete"] == 1


@pytest.mark.parametrize("enabled,expected", [(False, "consistent_on_tested_inputs"), (True, "mismatch")])
def test_stderr_policy(documents, enabled, expected):
    root, req, res = documents
    req["policy"]["compare_stderr"] = res["policy"]["compare_stderr"] = enabled
    rewrite(root, res["observations"][0]["original"]["stderr"], b"warning")
    assert summary(evaluate(documents))["verdict"] == expected


@pytest.mark.parametrize("change", [
    lambda res: res.update(run_id="other"), lambda res: res.update(attempt_id="other"),
    lambda res: res.update(request_sha256="0"*64),
    lambda res: res["targets"]["original"].update(sha256="0"*64),
    lambda res: res.update(cases=[]), lambda res: res["policy"].update(compare_stderr=True),
    lambda res: res["observations"][0]["original"]["stdout"].update(path="../outside"),
    lambda res: res["observations"][0]["original"]["stdout"].update(path="C:/outside"),
    lambda res: res["observations"].append(res["observations"][0]),
])
def test_invalid_binding_rejects_whole_attempt(documents, change):
    evaluated = evaluate(documents, change)
    assert evaluated["status"] == "rejected"
    assert evaluated["evidence"] == []
    assert summary(evaluated)["verdict"] == "inconclusive"


def test_corrupt_input_and_noncanonical_request_bytes(documents):
    root, req, res = documents
    original = json.dumps(req).encode()
    res["request_sha256"] = hashlib.sha256(original).hexdigest()
    assert accept_result(original+b"\n", json.dumps(res).encode(), root)["status"] == "rejected"
    (root / req["cases"][0]["input"]["path"]).write_bytes(b"wrong")
    damaged = evaluate(documents)
    assert damaged["status"] == "partial" and damaged["cases"][0]["verdict"] == "inconclusive"
    (root / req["targets"]["original"]["path"]).write_bytes(b"damaged")
    assert evaluate(documents)["status"] == "rejected"


def test_fixture_never_counts_as_real(documents):
    root, req, res = documents
    req["mode"] = res["mode"] = "fixture"
    res["provenance"] = "synthetic"
    record = evaluate(documents)
    report = summary(record, mode="fixture")
    assert report["fixture_verdict"] == "consistent_on_tested_inputs"
    assert report["verdict"] == "inconclusive"
    assert report["rule"] == "fixture_only" and report["fixture_rule"] == "all_required_items_match"
    assert report["real_coverage"]["compared"] == 0 and report["fixture_coverage"]["compared"] == 1
    assert summary(record)["verdict"] == "inconclusive"


@pytest.mark.parametrize("change", [
    lambda res: res.update(provenance="synthetic"),
    lambda res: res.pop("provenance"),
    lambda res: res["tool"].update(name="contract-fixture"),
    lambda res: res["tool"].update(name="contract-example"),
    lambda res: res["environment"].update(runner="synthetic"),
])
def test_real_rejects_fixture_provenance(documents, change):
    record = evaluate(documents, change)
    assert record["status"] == "rejected" and not record["evidence"]
    assert summary(record)["real_coverage"]["compared"] == 0


def test_module_failed_after_valid_observations(documents):
    root, req, res = documents
    res.update(status="failed", reason="module failed during finalization")
    assert summary(evaluate(documents))["verdict"] == "inconclusive"
    rewrite(root, res["observations"][0]["original"]["stdout"], b"observed difference")
    assert summary(evaluate(documents))["verdict"] == "mismatch"


def test_damaged_case_snapshot_preserves_independent_mismatch(documents):
    root, req, res = documents
    req["cases"].append({"id": "broken", "input": {**req["cases"][0]["input"], "path": "inputs/absent"}})
    res["cases"] = req["cases"]
    res["observations"].append(dict(res["observations"][0], id="broken"))
    rewrite(root, res["observations"][0]["original"]["stdout"], b"different")
    record = evaluate(documents)
    assert record["cases"][0]["verdict"] == "mismatch" and record["cases"][1]["verdict"] == "inconclusive"
    assert summary(record, ids=["echo","broken"])["verdict"] == "mismatch"


def test_hardlinked_evidence_is_rejected(documents):
    root, req, res = documents
    ref = res["observations"][0]["original"]["stdout"]
    target = root / ref["path"]
    target.unlink()
    target.hardlink_to(root / res["cases"][0]["input"]["path"])
    assert evaluate(documents)["status"] == "rejected"


@pytest.mark.parametrize("break_ref", [
    lambda ref: ref.pop("size"),
    lambda ref: ref.update(sha256="f"),
    lambda ref: ref.pop("path"),
    lambda ref: ref.update(path=42),
])
def test_local_ref_schema_error_preserves_other_case_mismatch(documents, break_ref):
    root, req, res = documents
    req["cases"].append({"id": "other", "input": req["cases"][0]["input"]})
    res["cases"] = req["cases"]
    rewrite(root, res["observations"][0]["original"]["stdout"], b"mismatch")
    damaged = copy.deepcopy(res["observations"][0]) | {"id": "other"}
    res["observations"].append(damaged)
    break_ref(damaged["original"]["stdout"])
    record = evaluate(documents)
    assert record["status"] == "partial"
    assert record["cases"][0]["verdict"] == "mismatch"
    assert record["cases"][1]["original"]["stdout"] is None
    assert any("schema" in s for s in record["cases"][1]["reasons"])
    assert summary(record, ids=["echo", "other"])["verdict"] == "mismatch"


def test_bad_metadata_cannot_hide_escape(documents):
    *_, res = documents
    res["observations"][0]["original"]["stdout"] = {"path": "../outside", "sha256": "f"}
    record = evaluate(documents)
    assert record["status"] == "rejected"
    assert "Unsafe path" in record["reasons"][0]
