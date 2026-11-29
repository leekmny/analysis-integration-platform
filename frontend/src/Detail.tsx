import { useState } from "react";
import {
  Braces,
  ChevronRight,
  ClipboardList,
  Download,
  FileText,
  GitCompareArrows,
  History,
  Layers2,
  Package,
  Repeat2,
  Square,
  Workflow,
} from "lucide-react";
import {
  display,
  errorText,
  fmtTime,
  post,
  type Attempt,
  type Module,
  type Report,
  type Snapshot,
} from "./api";
import { Badge, Loading, ModeTag, Notice, useResource } from "./shared";
import { CaseEvidence, EvidenceView } from "./Evidence";

function SnapshotView({ name, target }: { name: string; target: Snapshot }) {
  return (
    <div className="snapshot">
      <span>{name}</span>
      <strong>{target.name}</strong>
      <code>{target.sha256}</code>
      <small>{target.size.toLocaleString()} bytes</small>
    </div>
  );
}
function AttemptDetails({ a }: { a: Attempt }) {
  const [selected, setSelected] = useState("");
  const file = a.files.find((f) => f.path === selected);
  return (
    <details className="attempt">
      <summary>
        <History size={16} />
        <strong>{display(a.module)} 분석</strong>
        <Badge value={a.status} />
        <span>수용 상태 {display(a.acceptance)}</span>
        <code>{a.attempt_id}</code>
      </summary>
      <div className="attempt-body">
        <dl className="kv">
          <dt>프로세스 실행</dt>
          <dd>{display(a.status)}</dd>
          <dt>분석기 보고</dt>
          <dd>
            {a.evaluation?.module_status
              ? display(a.evaluation.module_status)
              : "미보고"}
          </dd>
          <dt>결과 수용</dt>
          <dd>{display(a.acceptance)}</dd>
          <dt>등록</dt>
          <dd>{fmtTime(a.created_at)}</dd>
          <dt>시작</dt>
          <dd>{fmtTime(a.started_at)}</dd>
          <dt>종료</dt>
          <dd>{fmtTime(a.finished_at)}</dd>
        </dl>
        {a.reason && <p className="reason">{a.reason}</p>}
        {a.evaluation?.reasons?.map((r, i) => (
          <p className="reason" key={i}>
            {r}
          </p>
        ))}
        <h4>분석기 및 실행 환경</h4>
        <pre>
          {JSON.stringify(
            {
              tool: a.evaluation?.tool ?? null,
              environment: a.evaluation?.environment ?? null,
            },
            null,
            2,
          )}
        </pre>
        <h4>요청, 결과 및 로그</h4>
        {a.files.length ? (
          <ul className="file-list">
            {a.files.map((f) => (
              <li key={f.path}>
                <button
                  className="text-btn"
                  onClick={() => setSelected(f.path)}
                >
                  {f.path}
                </button>
                <small>{f.size.toLocaleString()} bytes</small>
              </li>
            ))}
          </ul>
        ) : (
          <p className="hint">등록된 파일이 없습니다.</p>
        )}
        {file && (
          <EvidenceView key={file.url} title={file.path} url={file.url} />
        )}
      </div>
    </details>
  );
}
export function Detail({ id }: { id: string }) {
  const url = "/api/runs/" + encodeURIComponent(id);
  const { data: r, error, reload } = useResource<Report>(url, true);
  const [selection, choose] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  async function action(kind: "retry" | "cancel", module?: Module) {
    setBusy(true);
    setActionError("");
    try {
      await post(url + "/" + kind, module ? { module } : undefined);
      reload();
    } catch (e) {
      setActionError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  if (!r)
    return error ? (
      <Notice>
        {error}{" "}
        <button className="text-btn" onClick={reload}>
          다시 조회
        </button>
      </Notice>
    ) : (
      <Loading />
    );
  const rows = r.attempts.flatMap((a) =>
    (a.evaluation?.cases || []).map((row) => ({
      key: a.attempt_id + "#" + row.id,
      a,
      row,
    })),
  );
  const selected = rows.find((e) => e.key === selection);
  const active = [
    "queued",
    "running",
    "cancelling",
    "pending",
    "cancel_requested",
  ].includes(r.status);
  const staticAttempts = r.attempts.filter((a) => a.module === "static");
  return (
    <>
      <div className="heading">
        <div>
          <p className="crumb">
            <a href="#/">실행 목록</a> / 상세
          </p>
          <h1>실행 상세</h1>
          <code className="run-id">{r.run_id}</code>
        </div>
        <div className="actions">
          <ModeTag mode={r.mode} />
          <Badge value={r.status} />
        </div>
      </div>
      {(error || actionError) && <Notice>{actionError || error}</Notice>}
      <section className="result-strip">
        <div>
          <span>동적 기능 판정</span>
          <strong>{display(r.verdict)}</strong>
        </div>
        {r.mode === "fixture" && (
          <div data-testid="fixture-verdict">
            <span>모의 판정</span>
            <strong>{display(r.fixture_verdict)}</strong>
          </div>
        )}
        <div>
          <span>보고서 완성도</span>
          <strong>
            {r.completeness === "partial"
              ? "부분 완료"
              : display(r.completeness)}
          </strong>
        </div>
      </section>
      <div className="detail-grid">
        <div>
          <section className="panel">
            <div className="panel-title">
              <h2>
                <GitCompareArrows size={20} />
                비교 대상
              </h2>
            </div>
            <div className="two-col split panel-content">
              <SnapshotView name="원본" target={r.original} />
              <SnapshotView name="재구현본" target={r.reconstructed} />
            </div>
          </section>
          <section className="panel">
            <div className="panel-title">
              <h2>
                <ClipboardList size={20} />
                {r.mode === "fixture"
                  ? "모의 동적 검사 범위"
                  : "동적 검사 범위"}
              </h2>
            </div>
            <div className="coverage">
              {(["planned", "executed", "compared", "incomplete"] as const).map(
                (k, i) => (
                  <div key={k}>
                    <span>{["계획", "실행", "비교", "미완료"][i]}</span>
                    <strong>{r.coverage[k]}</strong>
                  </div>
                ),
              )}
            </div>
            <div className="panel-content">
              <h3>적용 규칙</h3>
              <p className="rule">{display(r.rule)}</p>
              {r.fixture_rule && r.rule !== r.fixture_rule && (
                <p className="rule">
                  모의 판정 기준 — {display(r.fixture_rule)}
                </p>
              )}
              <p className="hint">
                정책 {r.policy.version} / stdout, 정상 종료 코드
                {r.policy.compare_stderr
                  ? ", stderr 비교"
                  : " 비교 / stderr 보존"}
              </p>
            </div>
            {rows.length > 0 ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>케이스</th>
                      <th>시도 ID</th>
                      <th>판정</th>
                      <th>근거</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map(({ key, row, a }) => (
                      <tr
                        className={selection === key ? "selected-row" : ""}
                        key={key}
                      >
                        <td>{row.id}</td>
                        <td>
                          <code title={a.attempt_id}>
                            {a.attempt_id.slice(0, 8)}
                          </code>
                        </td>
                        <td>
                          <Badge value={row.verdict} />
                        </td>
                        <td>
                          <button
                            className="text-btn"
                            aria-label={
                              "케이스 열기 " + row.id + " " + a.attempt_id
                            }
                            onClick={() => {
                              choose(key);
                              window.setTimeout(
                                () =>
                                  document
                                    .getElementById("case-evidence")
                                    ?.scrollIntoView({ block: "start" }),
                                0,
                              );
                            }}
                          >
                            근거 보기
                            <ChevronRight size={15} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="section-note">
                {r.modules.includes("dynamic")
                  ? "수용된 케이스 결과가 없습니다."
                  : "동적 분석을 요청하지 않았습니다."}
              </p>
            )}
            {r.cases.some((c) => !rows.some((x) => x.row.id === c.id)) && (
              <div className="panel-content">
                <h4>결과를 기다리는 입력 또는 누락된 입력</h4>
                {r.cases
                  .filter((c) => !rows.some((x) => x.row.id === c.id))
                  .map((c) => (
                    <details key={c.id}>
                      <summary>{c.id}</summary>
                      <EvidenceView title="표준 입력" url={c.input_url} />
                    </details>
                  ))}
              </div>
            )}
          </section>
          {selected && (
            <div id="case-evidence">
              <CaseEvidence
                row={selected.row}
                attempt={selected.a}
                input={r.cases.find((c) => c.id === selected.row.id)}
              />
            </div>
          )}
          <section className="panel">
            <div className="panel-title">
              <h2>
                <Workflow size={20} />
                정적 구조 비교
              </h2>
            </div>
            <div className="panel-content">
              {!staticAttempts.length ? (
                <p className="hint">정적 분석을 요청하지 않았습니다.</p>
              ) : (
                staticAttempts.map((a) => {
                  const s = a.evaluation?.static;
                  const f = a.files.find((f) => f.path === s?.evidence?.path);
                  return (
                    <div key={a.attempt_id}>
                      <div className="subhead">
                        <code>{a.attempt_id}</code>
                        <Badge value={a.status} />
                      </div>
                      {s ? (
                        <>
                          <pre>
                            {typeof s.summary === "string"
                              ? s.summary
                              : JSON.stringify(s.summary, null, 2)}
                          </pre>
                          {f && (
                            <details>
                              <summary>구조 비교 근거</summary>
                              <EvidenceView title={f.path} url={f.url} />
                            </details>
                          )}
                        </>
                      ) : (
                        <p className="hint">
                          {a.reason || "수용된 정적 결과가 없습니다."}
                        </p>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </section>
          <section className="panel">
            <div className="panel-title">
              <h2>
                <Layers2 size={20} />
                단계별 실행 이력
              </h2>
            </div>
            {r.attempts.map((a) => (
              <AttemptDetails key={a.attempt_id} a={a} />
            ))}
          </section>
        </div>
        <aside>
          <section className="panel">
            <div className="panel-title">
              <h2>작업 관리</h2>
            </div>
            <div className="panel-content">
              <dl className="stacked">
                <dt>등록 시각</dt>
                <dd>{fmtTime(r.created_at)}</dd>
                <dt>요청 모듈</dt>
                <dd>{r.modules.map(display).join(", ")}</dd>
                {r.mode === "fixture" && (
                  <>
                    <dt>모의 시나리오</dt>
                    <dd>
                      <code>{r.scenario}</code>
                    </dd>
                  </>
                )}
              </dl>
              {active ? (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => {
                    if (
                      window.confirm("대기 또는 실행 중인 시도를 취소할까요?")
                    )
                      void action("cancel");
                  }}
                >
                  <Square size={14} />
                  실행 취소
                </button>
              ) : (
                r.modules.map((m) => (
                  <button
                    className="secondary"
                    key={m}
                    disabled={busy}
                    onClick={() => action("retry", m)}
                  >
                    <Repeat2 size={15} />
                    {display(m)} 재시도
                  </button>
                ))
              )}
            </div>
          </section>
          <section className="panel">
            <div className="panel-title">
              <h2>
                <Download size={18} />
                내보내기
              </h2>
            </div>
            <div className="downloads">
              {(["json", "html", "zip"] as const).map((k, i) => {
                const Icon = [Braces, FileText, Package][i];
                return (
                  <a key={k} href={url + "/export/" + k} download>
                    <Icon size={16} />
                    {["JSON 보고서", "HTML 보고서", "근거 묶음 (ZIP)"][i]}
                    <Download size={14} />
                  </a>
                );
              })}
            </div>
          </section>
        </aside>
      </div>
    </>
  );
}
