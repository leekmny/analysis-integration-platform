"""Worker-owned module lifetime. This helper never accepts commands from HTTP."""

import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path


LOG_LIMIT = 1024 * 1024


def take_lock(path, wait=0):
    lock = path.open("a+b")
    deadline = time.monotonic() + wait
    while True:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lock
        except OSError as exc:
            if time.monotonic() >= deadline:
                lock.close()
                raise RuntimeError(f"잠금이 사용 중입니다: {path.name}") from exc
            time.sleep(0.05)


def capture(pipe, destination):
    remaining = LOG_LIMIT
    truncated = False
    with pipe:
        while data := pipe.read1(65536):
            destination.write(data[:remaining])
            truncated |= len(data) > remaining
            remaining = max(0, remaining - len(data))
        if truncated:
            destination.write(b"\n[AIP: analyzer log truncated at 1 MiB]\n")


@contextmanager
def module_process(command):
    pipes = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if os.name == "nt":
        from windows_job import Job
        # The stdlib-only gate uses the actual interpreter (no venv redirector).
        # It creates children only after it has joined our kill-on-close job.
        gate = [sys._base_executable, __file__, "--tool", *command]
        process = subprocess.Popen(gate, stdin=subprocess.PIPE, **pipes)
        try:
            with Job() as job:
                job.attach(process)
                process.stdin.write(b"G")
                process.stdin.close()
                yield process
        finally:
            process.stdin.close()
            process.wait()
    else:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, start_new_session=True, **pipes)
        try:
            yield process
        finally:
            # The session leader has not been reaped, so its PID/PGID cannot
            # have been reassigned to an unrelated process group.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


def exited(process):
    if os.name == "nt":
        return process.poll() is not None
    return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def supervise(command):
    # The worker only sends the launch byte after we own this lock. If it dies
    # before the handshake, EOF prevents a late launch after recovery.
    with take_lock(Path("supervisor.lock")):
        os.write(1, b"R")
        if os.read(0, 1) != b"G":
            return 1
        lost_owner = threading.Event()

        def monitor():
            try:
                os.read(0, 1)
            finally:
                lost_owner.set()

        threading.Thread(target=monitor, daemon=True).start()
        with open("analyzer.stdout.log", "xb", buffering=0) as out, open("analyzer.stderr.log", "xb", buffering=0) as err:
            readers = []
            try:
                with module_process(command) as process:
                    for pipe, log in [(process.stdout, out), (process.stderr, err)]:
                        thread = threading.Thread(target=capture, args=(pipe, log), daemon=True)
                        thread.start()
                        readers.append(thread)
                    while not exited(process) and not lost_owner.wait(0.05):
                        pass
                return process.returncode if process.returncode >= 0 else 128 - process.returncode
            except OSError as exc:
                err.write(str(exc).encode("utf-8", errors="replace"))
                return 127
            finally:
                for reader in readers:
                    reader.join(3)


if __name__ == "__main__":
    if sys.argv[1] == "--tool":
        # The main supervisor places this Windows process into a job before GO.
        sys.exit(subprocess.call(sys.argv[2:], stdin=subprocess.DEVNULL) if os.read(0, 1) == b"G" else 1)
    sys.exit(supervise(sys.argv[1:]))
