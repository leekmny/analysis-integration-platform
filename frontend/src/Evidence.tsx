import { useState } from "react";
import { Download, FileCode2 } from "lucide-react";
import {
  display,
  type Attempt,
  type CaseInput,
  type CaseResult,
  type Preview,
  type Side,
} from "./api";
import { Badge, Loading, Notice, useResource } from "./shared";

export function EvidenceView({
  title,
  url,
  testId,
}: {
  title: string;
  url?: string;
  testId?: string;
}) {
  return (
    <div className="artifact" data-testid={testId}>
      <div className="artifact-head">
        <b>{title}</b>
        {url && (
          <a href={url} download>
            <Download size={14} />
            원시 파일
          </a>
        )}
      </div>
      {url ? (
        <FilePreview key={url} url={url} />
      ) : (
        <p className="hint">확인할 수 있는 근거가 없습니다.</p>
      )}
    </div>
  );
}
function FilePreview({ url }: { url: string }) {
  const [hex, setHex] = useState(false);
  const { data, error, reload } = useResource<Preview>(
    url + (url.includes("?") ? "&" : "?") + "preview=true",
  );
  if (error)
    return (
      <Notice>
        {error}{" "}
        <button className="text-btn" onClick={reload}>
          다시 조회
        </button>
      </Notice>
    );
  if (!data) return <Loading />;
  return (
    <>
      <div className="preview-line">
        <span>{data.size.toLocaleString()} bytes</span>
        <button className="text-btn" onClick={() => setHex(!hex)}>
          {hex ? "텍스트 보기" : "16진수 보기"}
        </button>
      </div>
      <pre>{data.size === 0 ? "(빈 파일)" : hex ? data.hex : data.text}</pre>
      {data.truncated && (
        <small>
          앞부분만 표시합니다. 원시 파일에서 전체 바이트를 확인하세요.
        </small>
      )}
      <details className="hash">
        <summary>SHA-256</summary>
        <code>{data.sha256}</code>
      </details>
    </>
  );
}
function SideView({
  title,
  side,
  attempt,
  testId,
}: {
  title: string;
  side: Side;
  attempt: Attempt;
  testId: string;
}) {
  const t = side.termination;
  return (
    <section className="side">
      <h4>
        <FileCode2 size={16} />
        {title}
      </h4>
      <dl className="kv">
        <dt>종료 상태</dt>
        <dd>
          {t ? display(t.kind) : "근거 누락"}
          {t?.code != null ? " (" + t.code + ")" : ""}
        </dd>
        {t?.stdout_truncated && (
          <>
            <dt>stdout</dt>
            <dd>출력 잘림</dd>
          </>
        )}
        {t?.stderr_truncated && (
          <>
            <dt>stderr</dt>
            <dd>출력 잘림</dd>
          </>
        )}
      </dl>
      {(["stdout", "stderr", "exit"] as const).map((k) => (
        <EvidenceView
          key={k}
          testId={testId + "-" + k}
          title={k === "exit" ? "종료 기록" : k}
          url={
            side[k]
              ? attempt.files.find((f) => f.path === side[k]?.path)?.url
              : undefined
          }
        />
      ))}
    </section>
  );
}
export function CaseEvidence({
  row,
  attempt,
  input,
}: {
  row: CaseResult;
  attempt: Attempt;
  input?: CaseInput;
}) {
  return (
    <section className="panel evidence-panel" aria-label="케이스 근거">
      <div className="panel-title">
        <h2>케이스 근거</h2>
        <Badge value={row.verdict} />
      </div>
      <div className="panel-content">
        <div className="subhead">
          <h3>{row.id}</h3>
          <code>{attempt.attempt_id}</code>
        </div>
        {row.reasons.length > 0 && (
          <p className="reason">{row.reasons.join(" / ")}</p>
        )}
        <div className="comparison-items">
          {Object.entries(row.items).map(([k, v]) => (
            <span key={k}>
              {display(k)} <Badge value={v} />
            </span>
          ))}
        </div>
        <EvidenceView title="표준 입력" url={input?.input_url} />
        <div className="two-col">
          <SideView
            title="원본"
            side={row.original}
            attempt={attempt}
            testId="original"
          />
          <SideView
            title="재구현본"
            side={row.reconstruction}
            attempt={attempt}
            testId="reconstruction"
          />
        </div>
      </div>
    </section>
  );
}
