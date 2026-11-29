"""Exercise the public API and a running worker against fixed fixture expectations."""
import argparse
import json
import time
from pathlib import Path
from urllib.request import Request, urlopen


MATCH = "consistent_on_tested_inputs"
HOLD = "inconclusive"
# label, fixture scenario, modules, case count, compare stderr, verdict, compared
MATRIX = (
    ("all-match", "match", ["dynamic"], 2, False, MATCH, 2),
    ("mismatch-and-missing", "mixed", ["static", "dynamic"], 2, False, "mismatch", 1),
    ("static-only", "match", ["static"], 1, False, "not_evaluated", 0),
    ("empty-plan", "match", ["dynamic"], 0, False, HOLD, 0),
    ("missing-case", "incomplete", ["dynamic"], 2, False, HOLD, 1),
    ("static-failure", "static_failure", ["static", "dynamic"], 2, False, MATCH, 2),
    ("timeout", "timeout", ["dynamic"], 2, False, HOLD, 0),
    ("signal", "signal", ["dynamic"], 2, False, HOLD, 0),
    ("analyzer-error", "analyzer_error", ["dynamic"], 2, False, HOLD, 0),
    ("output-truncated", "truncated", ["dynamic"], 2, False, HOLD, 0),
    ("stderr-off", "stderr", ["dynamic"], 2, False, MATCH, 2),
    ("stderr-on", "stderr", ["dynamic"], 2, True, "mismatch", 2),
    ("bad-binding", "invalid", ["dynamic"], 2, False, HOLD, 0),
    ("unsupported", "unsupported", ["dynamic"], 2, False, HOLD, 0),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--output", type=Path, required=True, help="new directory for receipt and sample archive")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    url = args.base_url.rstrip("/") + "/api/runs"
    template = json.loads(Path(__file__).with_name("mixed-run.json").read_text("utf-8"))
    receipts = []
    for label, scenario, modules, count, stderr, expected, compared in MATRIX:
        payload = dict(template, scenario=scenario, modules=modules, cases=template["cases"][:count],
                       compare_stderr=stderr)
        request = Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
        with urlopen(request, timeout=10) as response:
            rid = json.load(response)["run_id"]
        detail = url + "/" + rid
        deadline = time.monotonic() + 45
        while True:
            with urlopen(detail, timeout=10) as response:
                report = json.load(response)
            if report["status"] not in ("queued", "running", "cancelling"):
                break
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{rid} has not finished. Check the worker.")
            time.sleep(0.2)
        actual = (report["fixture_verdict"], report["fixture_coverage"]["compared"],
                  report["real_coverage"]["compared"], report["verdict"])
        wanted = (expected, compared, 0, HOLD if "dynamic" in modules else "not_evaluated")
        if actual != wanted:
            raise ValueError(f"{label} {rid}: expected {wanted}, got {actual}")
        if label == "static-failure" and report["completeness"] != "partial":
            raise ValueError(f"{rid}: missing static result must reduce completeness")
        if label == "mismatch-and-missing":
            with urlopen(detail + "/export/zip", timeout=10) as response:
                (args.output / "mixed-evidence.zip").write_bytes(response.read())
        receipts.append({
            "scenario": label, "run_id": rid, "attempt_ids": [a["attempt_id"] for a in report["attempts"]],
            "fixture_verdict": expected, "fixture_coverage": report["fixture_coverage"],
            "completeness": report["completeness"], "real_compared": actual[2],
        })
        print(f"PASS {label}: {expected} ({compared} compared)")
    (args.output / "receipt.json").write_text(json.dumps(receipts, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
