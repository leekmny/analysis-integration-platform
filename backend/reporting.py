"""Read model shared by the browser, exported reports and the evidence archive."""
import hashlib
import html
import json
import shutil
import stat
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote
from urllib.parse import urljoin

from contracts.validate import safe_path
from .evaluation import summarize


def report(run: dict) -> dict:
    rid = run["run_id"]
    base = f"/api/runs/{rid}"
    attempts = []
    evaluations = []
    for attempt in run["attempts"]:
        aid = attempt["attempt_id"]
        evaluation = attempt.get("evaluation")
        evaluations.append(evaluation or {
            "attempt_id": aid, "module": attempt["module"], "mode": run["mode"],
            "status": "rejected", "module_status": attempt["status"], "cases": [],
        })
        refs = {f["path"]: f for f in attempt.get("artifacts", [])}
        refs.update({f["path"]: f for f in (evaluation or {}).get("evidence", [])})
        files = []
        for index, (path, ref) in enumerate(refs.items()):
            # Numeric evidence names also preserve Linux paths that collide on Windows.
            member = f"evidence/{index:04d}.bin" if path.startswith("evidence/") else path
            files.append(dict(ref, url=f"{base}/attempts/{aid}/files/{quote(path)}",
                              archive_path=f"attempts/{aid}/{member}"))
        attempts.append(dict(attempt, files=files))
    cases = [dict(case, input_url=f"{base}/inputs/{quote(case['id'], safe='')}",
                  archive_path=f"inputs/{index:04d}.bin") for index, case in enumerate(run["cases"])]
    conclusion = summarize(run["modules"], run["mode"], [c["id"] for c in cases], evaluations)
    policy_bytes = json.dumps(run["policy"], sort_keys=True, separators=(",", ":")).encode("utf-8")
    return dict(run, **conclusion, attempts=attempts, cases=cases, case_count=len(cases),
                policy_sha256=hashlib.sha256(policy_bytes).hexdigest())


def summary(run):
    result = report(run)
    return {k: v for k, v in result.items() if k not in {"cases", "attempts"}}


def locate_attempt_file(store, view, aid, relative):
    for attempt in view["attempts"]:
        if attempt["attempt_id"] == aid:
            for ref in attempt["files"]:
                if ref["path"] == relative:
                    return safe_path(store.attempt_dir(view["run_id"], aid), relative), ref
    raise KeyError("등록된 시도 근거를 찾을 수 없습니다.")


@contextmanager
def checked_copy(path: Path, ref: dict):
    """Serve exactly the bytes that passed verification, even if the source changes."""
    with tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as copy:
        digest = hashlib.sha256()
        size = 0
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.is_junction():
                raise RuntimeError("일반 파일 형태의 원시 근거만 조회할 수 있습니다.")
            with path.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
                    size += len(chunk)
                    if size > ref["size"]:
                        break
                    copy.write(chunk)
        except OSError as exc:
            raise RuntimeError("저장된 근거 파일을 열 수 없습니다.") from exc
        if size != ref["size"] or digest.hexdigest() != ref["sha256"]:
            raise RuntimeError("저장 시점과 근거의 크기 또는 SHA-256이 다릅니다.")
        copy.seek(0)
        yield copy


def render_html(view, base_url=None):
    def esc(value):
        return html.escape(str(value), quote=True)

    def link(ref, label=None):
        href = (urljoin(base_url, ref.get("url") or ref["input_url"])
                if base_url else quote(ref["archive_path"]))
        return f'<a href="{esc(href)}">{esc(label or ref["path"])}</a>'

    def details(value):
        return "<pre>" + esc(json.dumps(value, ensure_ascii=False, indent=2)) + "</pre>"

    rid = view["run_id"]
    parts = [
        '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
        f'<title>분석 보고서 · {esc(rid)}</title>',
        '<style>body{font:16px/1.65 system-ui,sans-serif;max-width:72rem;margin:3rem auto;padding:0 1em;color:#192a34}'
        'section{border-top:1px solid #aaa;margin:2em 0}code,pre{overflow-wrap:anywhere;white-space:pre-wrap}'
        'td,th{text-align:left;padding:.4em;border-bottom:1px solid #ccc}a{color:#175a7a}</style>',
        f'<h1>분석 보고서</h1><p><code>{esc(rid)}</code> · {esc(view["created_at"])}</p>',
        f'<p>실행 모드 <strong>{esc(view["mode"])}</strong> · 작업 상태 {esc(view["status"])}'
        f' · 보고서 완성도 {esc(view["completeness"])}</p>',
        f'<h2>동적 기능 판정</h2><p>{esc(view["verdict"])}</p>',
    ]
    if view["mode"] == "fixture":
        parts.append(f'<p><strong>모의 데이터</strong> · 모의 판정 {esc(view["fixture_verdict"])}'
                     f' · 모의 규칙 {esc(view["fixture_rule"])}</p>')
    parts.extend([f'<p>기능 판정 규칙 {esc(view["rule"])}</p><h2>검사 범위</h2>',
                  details({"실제": view["real_coverage"], "모의": view["fixture_coverage"]}),
                  '<h2>대상과 비교 정책</h2>', details({k: view[k] for k in ("original","reconstructed","policy","policy_sha256")}),
                  '<h2>계획한 입력</h2><ul>'])
    for case in view["cases"]:
        parts.append(f'<li>{link(case,case["id"])} · {case["size"]} B · <code>{esc(case["sha256"])}</code></li>')
    parts.append('</ul><h2>시도별 결과와 근거</h2>')
    for attempt in view["attempts"]:
        ev = attempt.get("evaluation") or {}
        by_path = {f["path"]: f for f in attempt["files"]}
        parts.extend([f'<section><h3>{esc(attempt["module"])} · {esc(attempt["attempt_id"])}</h3>',
                      f'<p>실행 {esc(attempt["status"])} · 분석기 {esc(ev.get("module_status") or "미보고")}'
                      f' · 결과 수용 {esc(attempt["acceptance"])}</p>',
                      details({"실행 사유": attempt.get("reason"), "수용 사유": ev.get("reasons", []),
                               "도구": ev.get("tool"), "환경": ev.get("environment")})])
        if ev.get("static"):
            parts.append('<h4>정적 구조 비교</h4>' + details(ev["static"]))
        for case in ev.get("cases", []):
            parts.extend([f'<h4>{esc(case["id"])} · {esc(case["verdict"])}</h4>',
                          details({"비교 항목": case["items"], "미완료 사유": case["reasons"]})])
            for side, label in (("original","원본"), ("reconstruction","재구현")):
                observation = case.get(side) or {}
                parts.append(f'<p>{label} {esc(observation.get("termination"))} ')
                for key in ("stdout","stderr","exit"):
                    ref = observation.get(key)
                    if ref and ref["path"] in by_path:
                        parts.append(link(by_path[ref["path"]],key) + " ")
                parts.append('</p>')
        parts.append('<details><summary>원시 근거와 분석기 로그</summary><ul>')
        for ref in by_path.values():
            parts.append(f'<li>{link(ref)} · {ref["size"]} B · <code>{esc(ref["sha256"])}</code></li>')
        parts.append('</ul></details></section>')
    return "".join(parts) + "</html>"


def archive(store, view):
    output = tempfile.TemporaryFile()
    try:
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("report.json", json.dumps(view, ensure_ascii=False, indent=2))
            bundle.writestr("report.html", render_html(view))
            sources = [(store.blob_path(c["sha256"]), c) for c in view["cases"]]
            for attempt in view["attempts"]:
                root = store.attempt_dir(view["run_id"], attempt["attempt_id"])
                sources.extend((safe_path(root, f["path"]), f) for f in attempt["files"])
            for path, ref in sources:
                with checked_copy(path, ref) as stream, bundle.open(ref["archive_path"], "w") as dest:
                    shutil.copyfileobj(stream, dest)
        output.seek(0)
        return output
    except BaseException:
        output.close()
        raise
