import { useState } from "react";
import {
  ChevronRight,
  FlaskConical,
  Folders,
  ListFilter,
  Plus,
  Search,
  Workflow,
} from "lucide-react";
import { display, fmtTime, type Summary } from "./api";
import { Badge, Loading, ModeTag, Notice, useResource } from "./shared";

export function RunList() {
  const { data, error, reload } = useResource<Summary[]>("/api/runs", true);
  const [search, setSearch] = useState("");
  const [mode, setMode] = useState("all");
  const rows = data?.filter(
    (r) =>
      (mode === "all" || r.mode === mode) &&
      [r.run_id, r.original?.name, r.reconstructed?.name].some((v) =>
        v?.toLowerCase().includes(search.trim().toLowerCase()),
      ),
  );
  return (
    <>
      <div className="heading">
        <div>
          <h1>실행 목록</h1>
          <p className="lead">원본과 재구현본의 비교 작업을 조회합니다.</p>
        </div>
        <a className="primary" href="#/new">
          <Plus size={17} />새 비교 작업
        </a>
      </div>
      <div className="ledger">
        <div>
          <span>전체 작업</span>
          <strong>{data?.length ?? "—"}</strong>
        </div>
        <div>
          <span>실행 중</span>
          <strong>
            {data?.filter((r) => r.status === "running").length ?? "—"}
          </strong>
        </div>
        <div>
          <span>실제 분석</span>
          <strong>
            {data?.filter((r) => r.mode === "real").length ?? "—"}
          </strong>
        </div>
        <div>
          <span>모의 데이터</span>
          <strong>
            {data?.filter((r) => r.mode === "fixture").length ?? "—"}
          </strong>
        </div>
      </div>
      <section className="panel run-index">
        <div className="panel-title">
          <h2>
            <Folders size={20} />
            작업 기록
          </h2>
          <div className="tools">
            <label className="filter">
              <Search size={15} />
              <input
                type="search"
                aria-label="작업 ID 또는 파일명 검색"
                placeholder="작업 ID 또는 파일명"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
            <label className="filter">
              <ListFilter size={15} />
              <select
                aria-label="실행 모드 필터"
                value={mode}
                onChange={(e) => setMode(e.target.value)}
              >
                <option value="all">모든 모드</option>
                <option value="fixture">모의 데이터</option>
                <option value="real">실제 분석</option>
              </select>
            </label>
          </div>
        </div>
        {error && (
          <Notice>
            {error}{" "}
            <button className="text-btn" onClick={reload}>
              다시 불러오기
            </button>
          </Notice>
        )}
        {!data && !error && <Loading />}
        {data && (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "비교 대상 / 작업 ID",
                    "실행 모드",
                    "요청 모듈",
                    "실행 상태",
                    "기능 판정",
                    "등록 시각",
                    "",
                  ].map((h, i) => (
                    <th key={i} scope="col">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows?.map((r) => (
                  <tr key={r.run_id}>
                    <td>
                      <a className="row-title" href={"#/runs/" + r.run_id}>
                        {r.original?.name ?? "원본"} <span>/</span>{" "}
                        {r.reconstructed?.name ?? "재구현본"}
                      </a>
                      <code>{r.run_id}</code>
                    </td>
                    <td>
                      <ModeTag mode={r.mode} />
                    </td>
                    <td>{r.modules.map(display).join(", ")}</td>
                    <td>
                      <Badge value={r.status} />
                    </td>
                    <td>
                      {r.mode === "fixture" && r.fixture_verdict ? (
                        <>
                          <small>모의 </small>
                          <Badge value={r.fixture_verdict} />
                        </>
                      ) : (
                        <Badge value={r.verdict} />
                      )}
                    </td>
                    <td>{fmtTime(r.created_at)}</td>
                    <td>
                      <a
                        className="icon-button"
                        aria-label={"상세 열기 " + r.run_id}
                        href={"#/runs/" + r.run_id}
                      >
                        <ChevronRight size={17} />
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {rows?.length === 0 && (
          <div className="empty">
            <div className="empty-icon">
              <Workflow size={29} />
            </div>
            <h3>
              {data?.length
                ? "검색 결과가 없습니다"
                : "아직 등록한 작업이 없습니다"}
            </h3>
            {data?.length ? (
              <button
                className="secondary"
                onClick={() => {
                  setSearch("");
                  setMode("all");
                }}
              >
                필터 초기화
              </button>
            ) : (
              <>
                <p>
                  모의 입력 두 건으로 불일치와 미완료 근거를 살펴볼 수 있습니다.
                </p>
                <a className="secondary" href="#/new?demo=1">
                  <FlaskConical size={16} />
                  모의 예시 열기
                </a>
              </>
            )}
          </div>
        )}
      </section>
    </>
  );
}
