"""Bind observations to their request and derive verdicts from verified raw evidence."""
import hashlib
import json
from pathlib import Path

from contracts.validate import decode, read_request, safe_path, schema, validate, verified_file

SIDES = ("original", "reconstruction")
STREAMS = ("stdout", "stderr")


def _local_refs(result):
    """Only these fields may lose a reference without changing the request binding."""
    if not isinstance(result, dict):
        return
    structure = result.get("static")
    if isinstance(structure, dict):
        yield None, "static.evidence", structure, "evidence"
    rows = result.get("observations")
    if not isinstance(rows, list):
        return
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue  # Strict result-schema validation rejects malformed rows.
        for side in SIDES:
            observation = row.get(side)
            if isinstance(observation, dict):
                for key in ("exit", *STREAMS):
                    if key in observation:
                        yield row["id"], f"{side}.{key}", observation, key


def _validate_result(result, root):
    """Quarantine malformed evidence fields on the decoded copy; retain raw result.json."""
    errors = {}
    validator = schema("result")
    ref_schema = validator.evolve(schema=validator.schema["$defs"]["ref"])
    for case_id, label, parent, key in _local_refs(result):
        ref = parent.get(key)
        if ref is None and key in parent:
            continue
        path = ref.get("path") if isinstance(ref, dict) else None
        if isinstance(path, str) and path:
            # Even an invalid digest or missing size cannot mask a forbidden path.
            safe_path(root, path, evidence=True)
        error = next(ref_schema.iter_errors(ref), None)
        if error is not None:
            errors.setdefault(case_id, []).append(
                f"{label}: evidence ref schema {error.json_path}: {error.message[:240]}"
            )
            parent[key] = None
    validate("result", result)
    return errors


def _read_observation(root, observation, side, reasons, evidence):
    side_data = {"exit": None, "termination": None, "stdout": None, "stderr": None}
    for key in ("exit", *STREAMS):
        ref = (observation or {}).get(key)
        if ref is None:
            reasons.append(f"{side}.{key}: missing")
            continue
        try:
            path = verified_file(root, ref, evidence=True)
            if key == "exit":
                if ref["size"] > 16384:
                    raise ValueError("termination JSON exceeds 16 KiB")
                meta = decode(path.read_bytes())
                validate("termination", meta)
                side_data["termination"] = meta
        except (OSError, ValueError, RecursionError) as exc:
            reasons.append(f"{side}.{key}: {exc}")
            continue
        side_data[key] = ref
        evidence[(ref["path"], ref["sha256"])] = ref
    return side_data


def _compare_case(root, case, observation, stderr, evidence, input_error):
    reasons = []
    if input_error:
        reasons.append(input_error)
    if not observation:
        reasons.append("case not observed")
    elif observation.get("reason"):
        reasons.append(observation["reason"])
    sides = {side: _read_observation(root, (observation or {}).get(side), side, reasons, evidence)
             for side in SIDES}
    a, b = (sides[side]["termination"] for side in SIDES)
    for side, termination in zip(SIDES, (a, b)):
        if termination and termination["kind"] != "exit":
            reasons.append(f"{side}: {termination['kind']}")
    normal = bool(not input_error and a and b and a["kind"] == b["kind"] == "exit")
    items = {"exit_code": "incomparable"}
    if normal:
        items["exit_code"] = "match" if a["code"] == b["code"] else "mismatch"
    for stream in STREAMS if stderr else ("stdout",):
        items[stream] = "incomparable"
        if not normal:
            continue
        if a[f"{stream}_truncated"] or b[f"{stream}_truncated"]:
            reasons.append(f"{stream}: truncated")
            continue
        left, right = (sides[side][stream] for side in SIDES)
        if left and right:
            # Digests were calculated over the original file bytes immediately above.
            items[stream] = "match" if left["sha256"] == right["sha256"] else "mismatch"
    complete = "incomparable" not in items.values()
    verdict = "inconclusive"
    if "mismatch" in items.values():
        verdict = "mismatch"
    elif complete:
        verdict = "match"
    executed = not input_error and all(t and t["kind"] in ("exit", "timeout", "signal") for t in (a, b))
    return {**case, **sides, "executed": executed, "complete": complete, "verdict": verdict,
            "items": items, "reasons": reasons}


def accept_result(request_bytes: bytes, result_bytes: bytes, root: Path) -> dict:
    """Root is the trusted attempt directory. Return only usable evidence references."""
    out = dict(status="rejected", reasons=[], evidence=[], cases=[], static=None,
               module_status=None, tool=None, environment={}, provenance=None, mode=None, module=None,
               run_id=None, attempt_id=None)
    try:
        request = read_request(request_bytes)
        for key in ("mode", "module", "run_id", "attempt_id"):
            out[key] = request[key]
        for ref in request["targets"].values():
            verified_file(root, ref)
        for case in request["cases"]:
            safe_path(root, case["input"]["path"])
        result = decode(result_bytes)
        ref_errors = _validate_result(result, root)
        if request["mode"] == "real":
            tool_name = result["tool"]["name"].strip().casefold()
            runner = result["environment"].get("runner", "").strip().casefold()
            if tool_name in {"contract-fixture", "contract-example"} or runner in {"synthetic", "fixture"}:
                raise ValueError("Synthetic analyzer or runner in real result")
        if result["request_sha256"] != hashlib.sha256(request_bytes).hexdigest():
            raise ValueError("request_sha256 mismatch")
        for key, value in request.items():
            # JSON booleans and numbers are distinct even though True == 1 in Python.
            if json.dumps(result[key], sort_keys=True) != json.dumps(value, sort_keys=True):
                raise ValueError(f"Request binding mismatch: {key}")
        planned = {case["id"] for case in request["cases"]}
        rows = {row["id"]: row for row in result["observations"]}
        if len(rows) != len(result["observations"]) or not rows.keys() <= planned:
            raise ValueError("Unexpected or repeated observation ID")
    except (OSError, ValueError, RecursionError) as exc:
        out["reasons"].append(str(exc))
        return out

    out.update(module_status=result["status"], tool=result["tool"], environment=result["environment"],
               provenance=result["provenance"])
    if result["reason"]:
        out["reasons"].append(result["reason"])
    evidence = {}
    if result["module"] == "dynamic":
        for case in request["cases"]:
            input_error = None
            try:
                verified_file(root, case["input"])
            except (OSError, ValueError) as exc:
                input_error = f"input: {exc}"
            item = _compare_case(root, case, rows.get(case["id"]), request["policy"]["compare_stderr"],
                                 evidence, input_error)
            item["reasons"].extend(ref_errors.get(case["id"], []))
            out["cases"].append(item)
            out["reasons"].extend(f"{case['id']}: {reason}" for reason in item["reasons"])
    else:
        structure = result["static"]
        out["reasons"].extend(ref_errors.get(None, []))
        try:
            if not structure or not structure["evidence"]:
                raise ValueError("Missing static evidence")
            ref = structure["evidence"]
            verified_file(root, ref, evidence=True)
            evidence[(ref["path"], ref["sha256"])] = ref
            out["static"] = structure
        except (OSError, ValueError) as exc:
            out["reasons"].append(str(exc))
    out["evidence"] = list(evidence.values())
    out["status"] = "partial" if out["reasons"] or result["status"] == "partial" else "accepted"
    return out


def summarize(modules: list[str], mode: str, case_ids: list[str], evaluations: list[dict]) -> dict:
    """Reduce attempts in creation order. Positive coverage uses the latest attempt."""
    requested = "dynamic" in modules
    relevant = [e for e in evaluations if e.get("mode") == mode and e.get("module") in modules]
    latest = {e["module"]: e for e in relevant}
    dynamic = latest.get("dynamic", {})
    rows = dynamic.get("cases", []) if dynamic.get("status") != "rejected" else []
    planned = len(case_ids) if requested else 0
    ids = set(case_ids)
    compared = sum(row["complete"] for row in rows if row["id"] in ids)
    executed = sum(row["executed"] for row in rows if row["id"] in ids)
    coverage = dict(planned=planned, executed=executed, compared=compared, incomplete=planned-compared)
    mismatches = [
        {"attempt_id": e.get("attempt_id"), "case_id": row["id"]}
        for e in relevant if e["module"] == "dynamic" and e.get("status") in ("partial", "accepted")
        for row in e.get("cases", []) if row["id"] in ids and row["verdict"] == "mismatch"
    ]
    if not requested:
        simulated, rule = "not_evaluated", "dynamic_not_requested"
    elif mismatches:
        simulated, rule = "mismatch", "verified_item_mismatch"
    elif planned and compared == planned and dynamic.get("module_status") in ("completed", "partial"):
        simulated, rule = "consistent_on_tested_inputs", "all_required_items_match"
    elif dynamic.get("module_status") in ("failed", "unsupported"):
        simulated, rule = "inconclusive", "module_failed_or_unsupported"
    else:
        simulated, rule = "inconclusive", "missing_comparable_evidence"
    complete = all(latest.get(name, {}).get("status") == "accepted" for name in modules)
    if requested:
        complete = complete and planned > 0 and compared == planned
    fixture = mode == "fixture"
    zero = dict.fromkeys(coverage, 0)
    return {"verdict": "inconclusive" if fixture and requested else simulated,
            "fixture_verdict": simulated if fixture else None,
            "rule": "fixture_only" if fixture and requested else rule,
            "fixture_rule": rule if fixture else None,
            "coverage": coverage, "mismatches": mismatches,
            "real_coverage": zero if fixture else coverage,
            "fixture_coverage": coverage if fixture else zero,
            "completeness": "complete" if complete else "partial"}
