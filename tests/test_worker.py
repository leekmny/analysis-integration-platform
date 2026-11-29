import base64
import hashlib
import json
import socket
import struct
import subprocess
import sys
import threading
import time
import zipfile

import pytest

from backend.store import Store
from backend.worker import Worker, prepare_request


def elf():
    ident = b"\x7fELF\x02\x01\x01" + bytes(9)
    header = struct.pack("<16sHHIQQQIHHHHHH", ident, 2, 62, 1, 0x400078, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    segment = struct.pack("<IIQQQQQQ", 1, 5, 0, 0x400000, 0x400000, 121, 121, 4096)
    return header + segment + bytes([0xC3])


@pytest.fixture
def setup(tmp_path):
    store = Store(tmp_path)
    target = store.register_target("sample.elf", elf())["sha256"]
    return store, dict(original=target, reconstructed=target, cases=[{"id": "a", "stdin_b64": ""}],
                       modules=["dynamic"], mode="fixture")


def test_cancel_retry_and_restart(setup):
    store, args = setup
    run = store.create_run(**args)
    rid = run["run_id"]
    first = store.cancel(rid)
    assert first["status"] == first["attempts"][0]["status"] == "cancelled"
    second = store.retry(rid, "dynamic")
    assert len({a["attempt_id"] for a in second["attempts"]}) == 2
    with pytest.raises(RuntimeError):
        store.retry(rid, "dynamic")
    assert store.claim()
    with Worker(store):
        assert store.get_run(rid)["status"] == "interrupted"
    assert store.get_run(rid)["attempts"][0]["status"] == "cancelled"


def test_only_one_worker_owns_recovery(setup):
    store, args = setup
    run = store.create_run(**args)
    with Worker(store):
        store.claim()
        with pytest.raises(RuntimeError):
            with Worker(store):
                pass
        assert store.get_run(run["run_id"])["status"] == "running"


def test_new_worker_after_abrupt_process_exit(setup):
    store, args = setup
    rid = store.create_run(**(args | {"modules": ["static", "dynamic"]}))["run_id"]
    # Crash after claiming the first stage, before a committed result. This also
    # verifies that the lock is released by the OS without an __exit__ callback.
    script = (
        "import os,sys\n"
        "from backend.store import Store\n"
        "from backend.worker import Worker\n"
        "store = Store(sys.argv[1])\n"
        "with Worker(store):\n"
        "    assert store.claim()['module'] == 'static'\n"
        "    os._exit(17)\n"
    )
    proc = subprocess.run([sys.executable, "-c", script, str(store.root)], timeout=20)
    assert proc.returncode == 17
    assert store.get_run(rid)["attempts"][0]["status"] == "running"
    with Worker(store) as restarted:
        assert restarted.step()
        assert not restarted.step()
    run = store.get_run(rid)
    assert run["status"] == "interrupted"
    assert [a["status"] for a in run["attempts"]] == ["interrupted", "completed"]


def test_running_module_dies_with_worker_and_diagnostics_survive_restart(setup, tmp_path):
    from backend.adapters import FIXTURE
    from backend.reporting import archive, report

    store, args = setup
    run = store.create_run(**args)
    rid = run["run_id"]
    trusted = tmp_path / "test-analyzer.py"
    trusted.write_text(
        "import runpy,socket,subprocess,sys,time\n"
        "from pathlib import Path\n"
        "port = int(sys.argv.pop(1))\n"
        "runpy.run_path(sys.argv.pop(1),run_name='__main__')\n"
        "Path('request.json').write_text('{}')\n"
        "print('analyzer ready',flush=True)\n"
        "print('diagnostic',file=sys.stderr,flush=True)\n"
        "child = \"import socket,sys,time; s=socket.create_connection(('127.0.0.1',int(sys.argv[1]))); time.sleep(8)\"\n"
        "subprocess.Popen([sys.executable,'-c',child,str(port)])\n"
        "with socket.create_connection(('127.0.0.1', port)):\n"
        "    time.sleep(8)\n", encoding="utf-8")
    with socket.socket() as ready:
        ready.bind(("127.0.0.1", 0))
        ready.listen()
        ready.settimeout(10)
        script = ("import os,sys,threading\nfrom backend.store import Store\nimport backend.worker as w\n"
                  "def crash():\n    sys.stdin.buffer.read(1)\n    os._exit(17)\n"
                  "threading.Thread(target=crash,daemon=True).start()\n"
                  "w.command_for = lambda *args: [sys.executable, *sys.argv[2:]]\n"
                  "with w.Worker(Store(sys.argv[1])) as runner: runner.step()\n")
        owner = subprocess.Popen([sys.executable, "-c", script, str(store.root), str(trusted),
                                  str(ready.getsockname()[1]), str(FIXTURE)], stdin=subprocess.PIPE)
        try:
            with ready.accept()[0] as first, ready.accept()[0] as second:
                owner.stdin.close()
                assert owner.wait(timeout=5) == 17
                with Worker(store) as restarted:
                    assert not restarted.step()
                # Independent sockets owned by the analyzer and its descendant
                # prove both were reclaimed without relying on PID lookups.
                for connected in (first, second):
                    connected.settimeout(2)
                    try:
                        assert connected.recv(1) == b""
                    except ConnectionResetError:
                        pass  # Windows may close a terminated process's socket with RST.
        finally:
            owner.stdin.close()
            owner.wait(timeout=5)
    view = report(store.get_run(rid))
    attempt = view["attempts"][0]
    assert (attempt["status"], attempt["acceptance"], attempt["evaluation"]) == ("interrupted", "rejected", None)
    assert view["fixture_verdict"] == "inconclusive" and view["coverage"]["compared"] == 0
    with archive(store, view) as file, zipfile.ZipFile(file) as bundle:
        files = {f["path"]: bundle.read(f["archive_path"]) for f in attempt["files"]}
        assert b"analyzer ready" in files["analyzer.stdout.log"]
        assert b"diagnostic" in files["analyzer.stderr.log"]
        assert hashlib.sha256(files["request.json"]).hexdigest() == json.loads(files["result.json"])["request_sha256"]


def test_input_validation(setup):
    store, args = setup
    with pytest.raises(ValueError):
        store.register_target("text.elf", b"invalid")
    with pytest.raises(ValueError):
        store.register_target("header-only", elf()[:64])
    with pytest.raises(ValueError):
        store.register_target("x86", elf()[:18] + b"\x03\x00" + elf()[20:])
    with pytest.raises(ValueError):
        store.create_run(**(args | {"cases": args["cases"] * 2}))
    with pytest.raises(ValueError):
        store.create_run(**(args | {"cases": [{"id": "x", "stdin_b64": "$?"}]}))
    assert store.create_run(**(args | {"cases": []}))["cases"] == []


def test_role_names_are_immutable_for_identical_bytes(setup):
    store, args = setup
    store.register_target("later.elf", elf())
    run = store.create_run(**args, target_names={"original": "folder/reference.elf",
                                                "reconstructed": r"outputs\port.elf"})
    assert run["original"]["sha256"] == run["reconstructed"]["sha256"]
    assert run["original"]["name"] == "reference.elf"
    assert run["reconstructed"]["name"] == "port.elf"
    other = store.create_run(**args)
    assert other["original"]["name"] == other["reconstructed"]["name"] == "sample.elf"
    assert store.get_run(run["run_id"])["reconstructed"]["name"] == "port.elf"


def test_real_blocked_without_operator_configuration(setup, monkeypatch):
    monkeypatch.delenv("AIP_MODULE_CONFIG", raising=False)
    store, args = setup
    with pytest.raises(ValueError, match="real"):
        store.create_run(**(args | {"mode": "real"}))
    assert store.list_runs() == []


def test_registered_config_is_bound_to_run(setup, tmp_path, monkeypatch):
    store, args = setup
    registrar = tmp_path.parent / (tmp_path.name + ".modules.json")
    entry = {"version": "1", "argv": [sys.executable], "verified_by": "runner-review-1",
             "isolation": dict.fromkeys(("network_disabled", "resource_limits", "time_limit",
                                         "output_limit", "read_only_inputs", "bounded_workspace"), True)}
    monkeypatch.setenv("AIP_MODULE_CONFIG", str(registrar))
    # Exercise config validation and binding independent of the host OS. No real analyzer is launched.
    monkeypatch.setattr("backend.adapters.sys.platform", "linux")
    monkeypatch.setattr("backend.adapters.platform.machine", lambda: "x86_64")
    registrar.write_text(json.dumps({"dynamic": entry | {"isolation": {}}}), encoding="utf-8")
    with pytest.raises(ValueError):
        store.create_run(**(args | {"mode": "real"}))
    registrar.write_text(json.dumps({"dynamic": entry | {"settings": ["bad"]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="settings"):
        store.create_run(**(args | {"mode": "real"}))
    entry["settings"] = {"limits": {"stdout_bytes": 4096, "case_wall_ms": 1500}}
    registrar.write_text(json.dumps({"dynamic": entry}), encoding="utf-8")
    run = store.create_run(**(args | {"mode": "real"}))
    assert run["registrations"]["dynamic"]["settings"] == entry["settings"]
    preview_dir = tmp_path / "wire-preview"
    request = json.loads(prepare_request(store, run, run["attempts"][0], preview_dir))
    assert request["settings"]["options"] == entry["settings"]
    registrar.write_text(json.dumps({"dynamic": entry | {"version": "2"}}), encoding="utf-8")
    with Worker(store) as worker:
        worker.step()
    attempt = store.get_run(run["run_id"])["attempts"][0]
    assert attempt["status"] == "failed" and attempt["acceptance"] == "rejected"
    assert not store.attempt_dir(run["run_id"], attempt["attempt_id"]).exists()


def test_working_fixture_preserves_bytes_and_attempt_history(setup):
    store, args = setup
    stdin = b"\xff\x00\r\n"
    run = store.create_run(**(args | {"cases": [{"id": "b", "stdin_b64": base64.b64encode(stdin).decode()}]}))
    rid = run["run_id"]
    with Worker(store) as worker:
        assert worker.step()
        first = store.get_run(rid)["attempts"][0]
        assert first["status"] == "completed"
        assert first["acceptance"] == "accepted"
        directory = store.attempt_dir(rid, first["attempt_id"])
        request = json.loads((directory / "request.json").read_bytes())
        assert (directory / request["cases"][0]["input"]["path"]).read_bytes() == stdin
        previous = (directory / "result.json").read_bytes()
        store.retry(rid, "dynamic")
        assert worker.step()
        assert not worker.step()
        assert (directory / "result.json").read_bytes() == previous
        assert store.get_run(rid)["attempts"][0] == first


@pytest.mark.parametrize("exit_code,rewritten", [(4, False), (0, True)])
def test_unreliable_cli_preserves_original_request_and_diagnostics(setup, monkeypatch, exit_code, rewritten):
    store, args = setup
    rid = store.create_run(**args)["run_id"]
    from backend.adapters import FIXTURE
    script = ("import runpy,sys; from pathlib import Path; "
              "runpy.run_path(sys.argv.pop(1),run_name='__main__'); "
              + ("Path('request.json').write_text('{}'); " if rewritten else "")
              + f"sys.exit({exit_code})")
    monkeypatch.setattr("backend.worker.command_for", lambda *a: [sys.executable, "-c", script, str(FIXTURE)])
    with Worker(store) as worker:
        worker.step()
    attempt = store.get_run(rid)["attempts"][0]
    assert attempt["acceptance"] == "rejected"
    folder = store.attempt_dir(rid, attempt["attempt_id"])
    request = (folder / "request.json").read_bytes()
    original_hash = json.loads((folder / "result.json").read_bytes())["request_sha256"]
    assert hashlib.sha256(request).hexdigest() == original_hash
    assert {ref["path"] for ref in attempt["artifacts"]} == {
        "request.json", "result.json", "analyzer.stdout.log", "analyzer.stderr.log"
    }


@pytest.mark.parametrize("action,status", [("timeout", "timed_out"), ("cancel", "cancelled")])
def test_running_process_is_stopped(setup, monkeypatch, action, status):
    store, args = setup
    run = store.create_run(**args)
    rid = run["run_id"]
    script = "import time; print('started', flush=True); time.sleep(30)"
    monkeypatch.setattr("backend.worker.command_for", lambda *a: [sys.executable, "-c", script])
    with Worker(store, timeout=1.5 if action == "timeout" else 15) as worker:
        thread = threading.Thread(target=worker.step)
        thread.start()
        if action == "cancel":
            log = store.attempt_dir(rid, run["attempts"][0]["attempt_id"]) / "analyzer.stdout.log"
            until = time.monotonic() + 5
            while not log.exists() and time.monotonic() < until:
                time.sleep(0.01)
            assert store.cancel(rid)["status"] == "cancelling"
        thread.join(10)
        assert not thread.is_alive()
    assert store.get_run(rid)["status"] == status
    assert store.get_run(rid)["attempts"][0]["acceptance"] == "rejected"
