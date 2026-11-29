"""Synthetic module for exercising the integration contract. Never starts targets."""
import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path


def as_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def evidence(root, name, content):
    path = root / "evidence" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return {"path": path.relative_to(root).as_posix(), "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest()}


def observation(root, index, case, scenario):
    row = {"id": case["id"]}
    for role in ("original", "reconstruction"):
        stdout = (root / case["input"]["path"]).read_bytes()
        stderr = b""
        kind, code = "exit", 0
        if scenario in ("timeout", "unsupported", "analyzer_error"):
            kind, code = scenario, None
        elif scenario == "signal":
            kind, code = "signal", 11
        if role == "reconstruction":
            if scenario in ("mismatch", "mixed") and index == 0:
                stdout += b"[fixture difference]\n"
            if scenario == "stderr":
                stderr = b"[fixture diagnostic]\n"
        truncated = scenario == "truncated" and role == "reconstruction"
        meta = dict(kind=kind, code=code, stdout_truncated=truncated, stderr_truncated=False)
        # Use the case index in filenames to keep paths portable for arbitrary case IDs.
        prefix = f"case-{index+1:03d}/{role}"
        row[role] = {"exit": evidence(root, f"{prefix}.exit.json", as_bytes(meta)),
                     "stdout": evidence(root, f"{prefix}.stdout.bytes", stdout),
                     "stderr": evidence(root, f"{prefix}.stderr.bytes", stderr)}
    return row


def generate(request_path, output):
    raw = request_path.read_bytes()
    request = json.loads(raw.decode("utf-8"))
    if request["mode"] != "fixture":
        raise ValueError("Fixture module accepts fixture requests only")
    root = request_path.parent
    scenario = request["settings"].get("scenario", "match")
    print(f"fixture {request['module']} {scenario}", flush=True)
    result = {**request, "request_sha256": hashlib.sha256(raw).hexdigest(), "provenance": "synthetic",
              "tool": {"name": "contract-fixture", "version": "0.1.0",
                       "subtools": {"python": platform.python_version()}},
              "environment": {"runner": "synthetic", "platform": sys.platform},
              "status": "completed", "reason": None, "observations": [], "static": None}
    if scenario == "unsupported":
        result.update(status="unsupported", reason="fixture: unsupported target")
    elif request["module"] == "static":
        if scenario == "static_failure":
            result.update(status="failed", reason="fixture: static analyzer error")
        else:
            structure = {"fixture": True, "functions": [{"original": "main", "reconstruction": "main"}]}
            ref = evidence(root, "structure.json", as_bytes(structure))
            result["static"] = {"summary": "모의 함수 대응 1건 (main ↔ main)", "evidence": ref}
    else:
        for index, case in enumerate(request["cases"]):
            if (scenario == "incomplete" and index == len(request["cases"])-1
                    or scenario == "mixed" and index > 0):
                result.update(status="partial", reason="fixture: planned observation missing")
                continue
            result["observations"].append(observation(root, index, case, scenario))
    if scenario == "invalid":
        result["request_sha256"] = "0" * 64
    output.write_bytes(as_bytes(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    generate(args.request, args.output)
