"""Local HTTP interface. Module processes are launched only by backend.worker."""
import base64
import binascii
import json
import os
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

from .demo import sample_target
from .reporting import archive, checked_copy, locate_attempt_file, render_html, report, summary
from .store import MAX_CASES, MAX_INPUT, MAX_TARGET, Store


Module = Literal["static", "dynamic"]
Mode = Literal["fixture", "real"]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Target(Payload):
    name: str = Field(min_length=1, max_length=255)
    data_base64: str = Field(max_length=4 * ((MAX_TARGET + 2) // 3))


class Targets(Payload):
    original: Target
    reconstructed: Target


class Input(Payload):
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    data_base64: str = Field(max_length=4 * ((MAX_INPUT + 2) // 3))


class RunSpec(Payload):
    mode: Mode = "fixture"
    modules: list[Module] = Field(min_length=1, max_length=2)
    targets: Targets | None = None
    cases: list[Input] = Field(max_length=MAX_CASES)
    compare_stderr: bool = False
    scenario: str = "match"


class Retry(Payload):
    module: Module


def decode_target(target):
    try:
        return base64.b64decode(target.data_base64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("대상 파일의 Base64 인코딩이 잘못되었습니다.") from exc


def db(request: Request):
    return request.app.state.store


Database = Annotated[Store, Depends(db)]


def stream_download(file, name, media_type, close):
    def chunks():
        while chunk := file.read(64 * 1024):
            yield chunk
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
               "X-Content-Type-Options": "nosniff"}
    return StreamingResponse(chunks(), media_type=media_type, headers=headers, background=BackgroundTask(close))


def evidence_response(path, ref, preview):
    stack = ExitStack()
    try:
        stream = stack.enter_context(checked_copy(path, ref))
        if preview:
            prefix = stream.read(4096)
            stack.close()
            return JSONResponse({"text": prefix.decode("utf-8", errors="replace"), "hex": prefix.hex(" "),
                                 "truncated": len(prefix) < ref["size"], "size": ref["size"], "sha256": ref["sha256"]})
        return stream_download(stream, path.name, "application/octet-stream", stack.close)
    except BaseException:
        stack.close()
        raise


def create_app(store=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.store = store if store is not None else Store(Path(os.getenv("AIP_DATA", ".aip-data")))
        yield

    app = FastAPI(title="Analysis Integration Platform", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(ValueError)
    async def invalid(_, exc):
        return JSONResponse({"detail": str(exc)}, 422)

    @app.exception_handler(RuntimeError)
    async def conflict(_, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    @app.exception_handler(KeyError)
    async def missing(_, exc):
        return JSONResponse({"detail": str(exc)}, 404)

    @app.get("/api/runs")
    def list_runs(database: Database):
        return [summary(run) for run in database.list_runs()]

    @app.post("/api/runs", status_code=201)
    def create_run(spec: RunSpec, database: Database):
        if spec.targets is None and spec.mode != "fixture":
            raise ValueError("real 실행에는 원본과 재구현 ELF가 필요합니다.")
        targets = {}
        target_names = {}
        for role in ("original", "reconstructed"):
            if spec.targets:
                upload = getattr(spec.targets, role)
                name, data = upload.name, decode_target(upload)
            else:
                name, data = f"fixture-{role}.elf", sample_target(role.encode())
            targets[role] = database.register_target(name, data)["sha256"]
            target_names[role] = name
        run = database.create_run(**targets, target_names=target_names,
                                  cases=[{"id": c.id, "stdin_b64": c.data_base64} for c in spec.cases],
                                  modules=spec.modules, mode=spec.mode, compare_stderr=spec.compare_stderr,
                                  scenario=spec.scenario)
        return {"run_id": run["run_id"]}

    @app.get("/api/runs/{run_id}")
    def detail(run_id: str, database: Database):
        return report(database.get_run(run_id))

    @app.post("/api/runs/{run_id}/cancel")
    def cancel(run_id: str, database: Database):
        return summary(database.cancel(run_id))

    @app.post("/api/runs/{run_id}/retry")
    def retry(run_id: str, retry: Retry, database: Database):
        return summary(database.retry(run_id, retry.module))

    @app.get("/api/runs/{run_id}/inputs/{case_id}")
    def get_input(run_id: str, case_id: str, database: Database, preview: bool = False):
        for case in database.get_run(run_id)["cases"]:
            if case["id"] == case_id:
                return evidence_response(database.blob_path(case["sha256"]), case, preview)
        raise KeyError("계획에서 입력을 찾을 수 없습니다.")

    @app.get("/api/runs/{run_id}/attempts/{attempt_id}/files/{relative:path}")
    def get_file(run_id: str, attempt_id: str, relative: str, database: Database, preview: bool = False):
        path, ref = locate_attempt_file(database, report(database.get_run(run_id)), attempt_id, relative)
        return evidence_response(path, ref, preview)

    @app.get("/api/runs/{run_id}/export/{kind}")
    def export(run_id: str, kind: Literal["json", "html", "zip"], request: Request, database: Database):
        view = report(database.get_run(run_id))
        name = f"report-{view['run_id']}.{kind}"
        headers = {"Content-Disposition": f'attachment; filename="{name}"'}
        if kind == "html":
            return HTMLResponse(render_html(view, str(request.base_url)), headers=headers)
        if kind == "json":
            return Response(json.dumps(view, ensure_ascii=False, indent=2), media_type="application/json", headers=headers)
        bundle = archive(database, view)
        return stream_download(bundle, name, "application/zip", bundle.close)

    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


app = create_app()
