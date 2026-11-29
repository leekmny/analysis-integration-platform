"""Transactional run queue and content-addressed input snapshots."""

import base64
import hashlib
import json
import os
import re
import sqlite3
import struct
import tempfile
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .adapters import SCENARIOS, describe, registration


ACTIVE = {"queued", "running", "cancelling"}
MAX_TARGET = 32 * 1024 * 1024
MAX_INPUT = 1024 * 1024
MAX_CASES = 128
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", re.ASCII)


def now():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def display_name(name: str) -> str:
    basename = re.split(r"[/\\]", name)[-1].strip()
    if not basename or len(basename) > 255 or any(ord(c) < 32 for c in basename):
        raise ValueError("대상 파일 이름이 유효하지 않습니다.")
    return basename


def validate_elf(data: bytes):
    if not 64 <= len(data) <= MAX_TARGET:
        raise ValueError("대상은 64바이트 이상 32 MiB 이하의 ELF여야 합니다.")
    ident, kind, machine, version, entry, phoff, _, _, header, stride, count, *_ = struct.unpack_from(
        "<16sHHIQQQIHHHHHH", data
    )
    valid_ident = ident[:7] == b"\x7fELF\x02\x01\x01" and ident[7] in (0, 3)
    if not valid_ident or kind not in (2, 3) or machine != 62 or version != 1 or header != 64:
        raise ValueError("Linux x86_64용 ELF 실행 파일(ET_EXEC 또는 PIE)이 필요합니다.")
    if stride != 56 or phoff < header or not count or phoff + stride * count > len(data):
        raise ValueError("ELF 프로그램 헤더가 손상되었습니다.")
    executable = False
    for index in range(count):
        segment, flags, offset, addr, _, size, memory, _ = struct.unpack_from(
            "<IIQQQQQQ", data, phoff + index * stride
        )
        if segment == 1:
            if size > memory or offset + size > len(data):
                raise ValueError("ELF 로드 구간이 파일 범위를 벗어났습니다.")
            if flags & 1 and addr <= entry < addr + size and entry:
                executable = True
    if not executable:
        raise ValueError("ELF 진입점이 실행 가능한 로드 구간에 없습니다.")


class Store:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "blobs").mkdir(exist_ok=True)
        self.db_path = self.root / "runs.sqlite3"
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS targets (
                    sha256 TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL,
                    status TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS attempts (
                    attempt_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(run_id),
                    module TEXT NOT NULL, status TEXT NOT NULL,
                    acceptance TEXT NOT NULL DEFAULT 'pending', reason TEXT,
                    evaluation TEXT, artifacts TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT
                );
                CREATE INDEX IF NOT EXISTS attempts_run ON attempts(run_id);
                CREATE INDEX IF NOT EXISTS attempts_status ON attempts(status);
                CREATE TABLE IF NOT EXISTS attempt_requests (
                    attempt_id TEXT PRIMARY KEY REFERENCES attempts(attempt_id), contents BLOB NOT NULL
                );
            """)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.db_path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def blob_path(self, digest: str):
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("유효한 SHA-256 값이 필요합니다.")
        return self.root / "blobs" / digest

    def _snapshot(self, data):
        digest = hashlib.sha256(data).hexdigest()
        path = self.blob_path(digest)
        if not path.exists():
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                try:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                except BaseException:
                    handle.close()
                    temporary.unlink(missing_ok=True)
                    raise
            try:
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        return {"sha256": digest, "size": len(data)}

    def register_target(self, name: str, data: bytes):
        validate_elf(data)
        name = display_name(name)
        meta = self._snapshot(data)
        with self.connection(write=True) as db:
            db.execute("INSERT OR IGNORE INTO targets VALUES (?, ?, ?)", (meta["sha256"], name, meta["size"]))
            return self._target(db, meta["sha256"])

    def list_targets(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT name, sha256, size FROM targets ORDER BY rowid DESC")]

    @staticmethod
    def _target(db, digest):
        row = db.execute("SELECT name, sha256, size FROM targets WHERE sha256=?", (digest,)).fetchone()
        if row is None:
            raise KeyError(f"등록된 대상이 없습니다: {digest}")
        return dict(row)

    @staticmethod
    def _enqueue(db, rid, module):
        db.execute("INSERT INTO attempts(attempt_id,run_id,module,status,created_at) VALUES(?,?,?,'queued',?)",
                   (str(uuid.uuid4()), rid, module, now()))

    def create_run(self, *, original, reconstructed, cases, modules, mode, compare_stderr=False,
                   scenario="match", target_names: dict[str, str] | None = None):
        if not modules or any(m not in {"static", "dynamic"} for m in modules) or len(set(modules)) != len(modules):
            raise ValueError("static, dynamic 중 서로 다른 모듈을 한 개 이상 선택하세요.")
        if mode not in {"real", "fixture"} or type(compare_stderr) is not bool:
            raise ValueError("실행 모드 또는 stderr 정책이 유효하지 않습니다.")
        if scenario not in SCENARIOS or (mode == "real" and scenario != "match"):
            raise ValueError("모의 시나리오가 유효하지 않습니다.")
        registrations = ({m: describe(registration(m, self.root)) for m in modules}
                         if mode == "real" else {})
        if len(cases) > MAX_CASES:
            raise ValueError(f"한 작업에 최대 {MAX_CASES}개의 케이스를 등록할 수 있습니다.")
        inputs, ids = [], set()
        for case in cases:
            cid = case["id"]
            if not IDENTIFIER.fullmatch(cid) or cid in ids:
                raise ValueError(f"중복된 ID 또는 잘못된 케이스 ID: {cid!r}")
            ids.add(cid)
            encoded = case["stdin_b64"]
            if len(encoded) > 4 * ((MAX_INPUT + 2) // 3):
                raise ValueError("케이스 입력의 최대 크기는 1 MiB입니다.")
            try:
                raw = base64.b64decode(encoded, validate=True)
            except ValueError as exc:
                raise ValueError(f"{cid}: 잘못된 base64 입력입니다.") from exc
            if len(raw) > MAX_INPUT:
                raise ValueError("케이스 입력의 최대 크기는 1 MiB입니다.")
            inputs.append({"id": cid, **self._snapshot(raw)})
        rid = str(uuid.uuid4())
        with self.connection(write=True) as db:
            targets = {"original": self._target(db, original), "reconstructed": self._target(db, reconstructed)}
            for role, name in (target_names or {}).items():
                if role not in targets:
                    raise ValueError(f"알 수 없는 대상 역할: {role}")
                targets[role]["name"] = display_name(name)
            snapshot = dict(mode=mode, modules=list(modules), **targets, cases=inputs,
                            policy={"version": "0.1.0", "compare_stderr": compare_stderr}, scenario=scenario,
                            registrations=registrations)
            db.execute("INSERT INTO runs VALUES(?,?,'queued',?)", (rid, json.dumps(snapshot), now()))
            for module in modules:
                self._enqueue(db, rid, module)
        return self.get_run(rid)

    def attempt_dir(self, run_id, attempt_id):
        # IDs from a route must never participate in arbitrary path traversal.
        if any(str(uuid.UUID(value)) != value for value in (run_id, attempt_id)):
            raise ValueError("유효한 UUID가 필요합니다.")
        return self.root / "attempts" / run_id / attempt_id

    @staticmethod
    def _run(db, rid):
        row = db.execute("SELECT * FROM runs WHERE run_id=?", (rid,)).fetchone()
        if row is None:
            raise KeyError(rid)
        attempts = [dict(a) for a in db.execute("SELECT * FROM attempts WHERE run_id=? ORDER BY rowid", (rid,))]
        for attempt in attempts:
            attempt["artifacts"] = json.loads(attempt["artifacts"])
            if attempt["evaluation"] is not None:
                attempt["evaluation"] = json.loads(attempt["evaluation"])
        return {**json.loads(row["snapshot"]), "run_id": rid, "status": row["status"],
                "created_at": row["created_at"], "attempts": attempts}

    def get_run(self, run_id):
        with self.connection() as db:
            db.execute("BEGIN")
            return self._run(db, run_id)

    def list_runs(self):
        with self.connection() as db:
            db.execute("BEGIN")
            return [self._run(db, r[0]) for r in db.execute("SELECT run_id FROM runs ORDER BY rowid DESC")]

    @staticmethod
    def _refresh(db, rid):
        latest = dict(db.execute("SELECT module,status FROM attempts WHERE run_id=? ORDER BY rowid", (rid,)))
        order = ("cancelling", "running", "queued", "failed", "timed_out", "interrupted", "cancelled", "completed")
        status = next(value for value in order if value in latest.values())
        db.execute("UPDATE runs SET status=? WHERE run_id=?", (status, rid))

    def retry(self, run_id, module):
        with self.connection(write=True) as db:
            run = self._run(db, run_id)
            if module not in run["modules"]:
                raise ValueError("최초 계획에 포함된 모듈만 재시도할 수 있습니다.")
            if run["status"] in ACTIVE:
                raise RuntimeError("진행 중인 작업은 재시도할 수 없습니다.")
            if run["mode"] == "real":
                registration(module, self.root)
            self._enqueue(db, run_id, module)
            self._refresh(db, run_id)
        return self.get_run(run_id)

    def cancel(self, run_id):
        with self.connection(write=True) as db:
            self._run(db, run_id)
            db.execute("""UPDATE attempts SET status='cancelled', acceptance='rejected',
                       reason='실행 전 취소', finished_at=? WHERE run_id=? AND status='queued'""", (now(), run_id))
            db.execute("UPDATE attempts SET status='cancelling' WHERE run_id=? AND status='running'", (run_id,))
            self._refresh(db, run_id)
        return self.get_run(run_id)

    def claim(self):
        with self.connection(write=True) as db:
            row = db.execute("SELECT attempt_id,run_id,module FROM attempts WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
            if row is None:
                return None
            db.execute("UPDATE attempts SET status='running', started_at=? WHERE attempt_id=?", (now(), row["attempt_id"]))
            self._refresh(db, row["run_id"])
            return dict(row)

    def cancelling(self, aid):
        with self.connection() as db:
            return db.execute("SELECT status FROM attempts WHERE attempt_id=?", (aid,)).fetchone()[0] == "cancelling"

    def finish(self, aid, status, reason=None, evaluation=None, artifacts=()):
        with self.connection(write=True) as db:
            row = db.execute("SELECT run_id,status FROM attempts WHERE attempt_id=?", (aid,)).fetchone()
            if not row or row["status"] not in {"running", "cancelling"}:
                raise RuntimeError("종료된 실행 시도를 수정할 수 없습니다.")
            if row["status"] == "cancelling":
                status, reason, evaluation = "cancelled", "사용자가 실행을 취소했습니다.", None
            acceptance = evaluation["status"] if evaluation is not None else "rejected"
            db.execute("""UPDATE attempts SET status=?, reason=?, acceptance=?, evaluation=?, artifacts=?,
                       finished_at=? WHERE attempt_id=?""",
                       (status, reason, acceptance, json.dumps(evaluation) if evaluation is not None else None,
                        json.dumps(artifacts), now(), aid))
            self._refresh(db, row["run_id"])

    def save_request(self, aid, contents):
        with self.connection(write=True) as db:
            db.execute("INSERT INTO attempt_requests VALUES(?,?)", (aid, contents))

    def abandoned_attempts(self):
        with self.connection() as db:
            return db.execute("""SELECT a.run_id, a.attempt_id, r.contents FROM attempts a
                              LEFT JOIN attempt_requests r USING(attempt_id)
                              WHERE a.status IN ('running','cancelling')""").fetchall()

    def interrupt(self, run_id, aid, reasons, artifacts):
        with self.connection(write=True) as db:
            db.execute("""UPDATE attempts SET status='interrupted', acceptance='rejected', finished_at=?,
                       reason=?, artifacts=?, evaluation=NULL
                       WHERE attempt_id=? AND status IN ('running','cancelling')""",
                       (now(), " ".join(reasons), json.dumps(artifacts), aid))
            self._refresh(db, run_id)
