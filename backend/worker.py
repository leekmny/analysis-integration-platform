"""Separate single-worker process for trusted module CLIs."""

import argparse
import hashlib
import json
import math
import os
import sys
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from .adapters import command_for, describe, registration
from .store import Store
from .supervisor import take_lock


SYSTEM_FILES = ("request.json", "result.json", "analyzer.stdout.log", "analyzer.stderr.log")
RESULT_LIMIT = 8 * 1024 * 1024


def regular_file(path):
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def bounded_read(path, limit):
    if not regular_file(path) or path.stat().st_size > limit:
        raise ValueError(f"{path.name}: 허용 크기를 넘었거나 일반 파일이 아닙니다.")
    with path.open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"{path.name}: 파일 크기 초과")
    return raw


def artifacts(directory):
    result = []
    for name in SYSTEM_FILES:
        try:
            data = bounded_read(directory / name, RESULT_LIMIT)
        except (OSError, ValueError):
            continue
        result.append({"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    return result


def prepare_request(store, run, attempt, directory):
    directory.mkdir(parents=True)
    (directory / "inputs").mkdir()

    def copy(snapshot, name):
        relative = f"inputs/{name}"
        raw = store.blob_path(snapshot["sha256"]).read_bytes()
        if len(raw) != snapshot["size"] or hashlib.sha256(raw).hexdigest() != snapshot["sha256"]:
            raise ValueError(f"{relative}: 원본 스냅샷의 해시 또는 크기가 변경되었습니다.")
        # Separate copies protect input snapshots and other attempts even if a module misbehaves.
        path = directory / relative
        path.write_bytes(raw)
        path.chmod(0o444)
        return {"path": relative, "size": len(raw), "sha256": snapshot["sha256"]}

    targets = {"original": copy(run["original"], "original.elf"),
               "reconstruction": copy(run["reconstructed"], "reconstruction.elf")}
    cases = [{"id": c["id"], "input": copy(c, f"case-{i}.stdin")} for i, c in enumerate(run["cases"])]
    module = attempt["module"]
    if run["mode"] == "fixture":
        settings = {"scenario": run["scenario"]}
    else:
        metadata = dict(run["registrations"][module])
        settings = {"registration": metadata}
        if "settings" in metadata:
            settings["options"] = metadata.pop("settings")
    request = dict(schema_version="0.1.0", run_id=run["run_id"], attempt_id=attempt["attempt_id"],
                   module=module, mode=run["mode"], targets=targets, cases=cases, policy=run["policy"], settings=settings)
    raw = (json.dumps(request, ensure_ascii=False, indent=2) + "\n").encode()
    (directory / "request.json").write_bytes(raw)
    return raw


def check_request_file(directory, original):
    path = directory / "request.json"
    try:
        if bounded_read(path, RESULT_LIMIT) == original:
            return
    except (OSError, ValueError):
        pass
    # Restore the request without writing through a link left by the module.
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
        temp.write(original)
    try:
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    raise ValueError("모듈이 원본 request.json을 변경했습니다.")


def invoke(command, directory, timeout, cancelled):
    env_keys = {"PATH", "SystemRoot", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR",
                "HOME", "LANG", "LC_ALL", "USERPROFILE", "COMSPEC", "PATHEXT"}
    environment = {k: v for k, v in os.environ.items() if k in env_keys}
    environment["PYTHONUTF8"] = "1"
    environment["PYTHONIOENCODING"] = "utf-8"
    helper = Path(__file__).with_name("supervisor.py")
    # The helper uses only the standard library. The module command keeps its own interpreter.
    process = subprocess.Popen([sys._base_executable, str(helper), *command, "--request", "request.json",
                                "--output", "result.json"], cwd=directory, shell=False,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               env=environment, start_new_session=(os.name == "posix"))
    try:
        if process.stdout.read(1) != b"R":
            return "failed", "분석기 supervisor를 시작할 수 없습니다."
        process.stdin.write(b"G")
        process.stdin.flush()
        deadline = time.monotonic() + timeout
        while process.poll() is None:
            if cancelled():
                return "cancelled", "사용자가 실행을 취소했습니다."
            if time.monotonic() >= deadline:
                return "timed_out", f"모듈 CLI의 제한 시간 {timeout:g}초를 초과했습니다."
            time.sleep(0.05)
        if process.returncode:
            return "failed", f"모듈 CLI 종료 코드 {process.returncode}"
        return "completed", None
    finally:
        # Closing the unique writer is also what the OS does on abrupt worker death.
        process.stdin.close()
        process.stdout.close()
        process.wait()


class Worker:
    def __init__(self, store: Store, timeout=120.0):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("worker timeout must be positive and finite")
        self.store = store
        self.timeout = timeout
        self.lock = None

    def __enter__(self):
        self.lock = take_lock(self.store.root / "worker.lock")
        try:
            self.recover()
        except BaseException:
            self.lock.close()
            self.lock = None
            raise
        return self

    def __exit__(self, *_):
        self.lock.close()
        self.lock = None

    def recover(self):
        # Wait for the previous supervisor to reap its own process tree and flush logs.
        # If it still owns the lock, leave the attempt untouched until recovery succeeds.
        for row in self.store.abandoned_attempts():
            rid, aid = row["run_id"], row["attempt_id"]
            directory = self.store.attempt_dir(rid, aid)
            reasons = ["이전 worker가 종료되어 실행이 중단되었습니다."]
            if not directory.exists():
                self.store.interrupt(rid, aid, reasons, [])
                continue
            with take_lock(directory / "supervisor.lock", wait=10):
                if row["contents"] is not None:
                    try:
                        check_request_file(directory, row["contents"])
                    except (ValueError, OSError) as exc:
                        reasons.append(str(exc))
                self.store.interrupt(rid, aid, reasons, artifacts(directory))

    def step(self):
        if self.lock is None:
            raise RuntimeError("worker lock required")
        attempt = self.store.claim()
        if attempt is None:
            return False
        rid, aid, module = (attempt[k] for k in ("run_id", "attempt_id", "module"))
        directory = self.store.attempt_dir(rid, aid)
        status, reason, evaluation = "failed", None, None
        try:
            from .evaluation import accept_result
            run = self.store.get_run(rid)
            if run["mode"] == "real":
                entry = registration(module, self.store.root)
                if describe(entry) != run["registrations"][module]:
                    raise ValueError("계획 등록 이후 real 모듈 설정이 바뀌었습니다. 새 작업을 등록하세요.")
                command = entry["argv"]
            else:
                command = command_for(module, "fixture", self.store.root)
            request = prepare_request(self.store, run, attempt, directory)
            self.store.save_request(aid, request)
            if self.store.cancelling(aid):
                status, reason = "cancelled", "실행 전 취소"
            else:
                status, reason = invoke(command, directory, self.timeout, lambda: self.store.cancelling(aid))
                check_request_file(directory, request)
            if status == "completed":
                result = bounded_read(directory / "result.json", RESULT_LIMIT)
                evaluation = accept_result(request, result, directory)
        except Exception as exc:
            message = str(exc)
            reason = f"{reason}; {message}" if reason else message
        self.store.finish(aid, status, reason, evaluation, artifacts(directory))
        return True


def main():
    parser = argparse.ArgumentParser(description="Run queued integration module attempts")
    parser.add_argument("--data", type=Path, default=os.getenv("AIP_DATA", ".aip-data"))
    parser.add_argument("--timeout", type=float, default=120.0, help="wall time per analyzer CLI in seconds")
    parser.add_argument("--once", action="store_true", help="process at most one module attempt")
    args = parser.parse_args()
    with Worker(Store(args.data), timeout=args.timeout) as worker:
        while True:
            worked = worker.step()
            if args.once:
                return
            if not worked:
                time.sleep(0.25)


if __name__ == "__main__":
    main()
