"""Administrator-owned analyzer registration. Clients cannot supply a command."""

import json
import hashlib
import os
import platform
import sys
from pathlib import Path


FIXTURE = Path(__file__).resolve().parents[1] / "modules" / "fixture.py"
ISOLATION = {
    "network_disabled", "resource_limits", "time_limit", "output_limit",
    "read_only_inputs", "bounded_workspace",
}
SCENARIOS = {
    "match", "mismatch", "mixed", "incomplete", "unsupported", "invalid",
    "static_failure", "timeout", "signal", "analyzer_error", "truncated", "stderr",
}


def registration(module: str, data_root: Path) -> dict:
    location = os.getenv("AIP_MODULE_CONFIG")
    if not location:
        raise ValueError(f"real {module}: AIP_MODULE_CONFIG에 검증된 모듈을 등록하세요.")
    if sys.platform != "linux" or platform.machine().lower() not in {"x86_64", "amd64"}:
        raise ValueError("real 실행에는 Linux x86_64 환경이 필요합니다.")
    try:
        path = Path(location).resolve(strict=True)
        if path.is_relative_to(data_root):
            raise ValueError("모듈 설정은 업로드 저장소 외부에 두세요.")
        entry = json.loads(path.read_text(encoding="utf-8"))[module]
        args = entry["argv"]
        if not isinstance(args, list) or not args or not all(isinstance(arg, str) and arg for arg in args):
            raise ValueError("argv 배열에 실행 파일이 필요합니다.")
        exe = Path(args[0])
        if not exe.is_absolute() or exe.resolve().is_relative_to(data_root) or not exe.is_file() or not os.access(exe, os.X_OK):
            raise ValueError("argv[0]에는 데이터 폴더 외부의 실행 가능한 절대 경로가 필요합니다.")
        if not isinstance(entry["version"], str) or not entry["version"].strip():
            raise ValueError("version이 필요합니다.")
        if "settings" in entry and not isinstance(entry["settings"], dict):
            raise ValueError("settings는 JSON 객체여야 합니다.")
        if module == "dynamic":
            if not isinstance(entry.get("verified_by"), str) or not entry["verified_by"].strip():
                raise ValueError("격리 runner 검증 기록(verified_by)이 필요합니다.")
            if any(entry.get("isolation", {}).get(key) is not True for key in ISOLATION):
                raise ValueError("격리 runner의 여섯 가지 보호 조건을 확인하세요.")
        return entry
    except (OSError, TypeError, KeyError, ValueError, AttributeError) as exc:
        raise ValueError(f"real {module} 차단: {exc}") from exc


def command_for(module: str, mode: str, data_root: Path) -> list[str]:
    if mode == "fixture":
        return [sys.executable, str(FIXTURE)]
    return list(registration(module, data_root)["argv"])


def describe(entry):
    canonical = json.dumps(entry, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    result = {"version": entry["version"], "config_sha256": hashlib.sha256(canonical).hexdigest()}
    for key in ("isolation", "verified_by", "settings"):
        if key in entry:
            result[key] = entry[key]
    return result
