import { useState, type FormEvent } from "react";
import {
  Plus,
  Trash2,
  FileInput,
  Layers2,
  Play,
  SlidersHorizontal,
} from "lucide-react";
import { errorText, filePayload, post, type Mode, type Module } from "./api";
import { Notice } from "./shared";

const scenarios = {
  match: "필수 항목 일치",
  mismatch: "출력 불일치",
  mixed: "불일치와 미완료",
  incomplete: "필수 케이스 누락",
  unsupported: "미지원 관측",
  invalid: "요청 해시 오류",
  static_failure: "정적 분석 실패",
  timeout: "대상 시간 초과",
  signal: "대상 시그널 종료",
  analyzer_error: "분석기 오류",
  truncated: "출력 잘림",
  stderr: "표준 오류 차이",
};
type Draft = { key: number; id: string; text: string; file?: File };
function initialCases(mixed: boolean): Draft[] {
  const first = { key: 0, id: "case-01", text: "hello\n" };
  return mixed ? [first, { key: 1, id: "case-02", text: "\n" }] : [first];
}
export function NewRun({ demo }: { demo: boolean }) {
  const [mode, setMode] = useState<Mode>("fixture");
  const [scenario, setScenario] = useState(demo ? "mixed" : "match");
  const [targets, setTargets] = useState<
    Partial<Record<"original" | "reconstructed", File>>
  >({});
  const [cases, setCases] = useState(initialCases(demo));
  const [modules, setModules] = useState<Module[]>(["static", "dynamic"]);
  const [stderr, setStderr] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const updateCase = (key: number, patch: Partial<Draft>) =>
    setCases((old) => old.map((c) => (c.key === key ? { ...c, ...patch } : c)));
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      if (!modules.length)
        throw new Error("실행할 모듈을 하나 이상 선택해 주세요.");
      if (new Set(cases.map((c) => c.id)).size !== cases.length)
        throw new Error("케이스 ID가 중복되었습니다.");
      const body: Record<string, unknown> = {
        mode,
        scenario: mode === "real" ? "match" : scenario,
        modules,
        compare_stderr: stderr,
      };
      const { original, reconstructed } = targets;
      if (mode === "real" || original || reconstructed) {
        if (!original || !reconstructed)
          throw new Error("원본 파일과 재구현 파일을 모두 선택해 주세요.");
        if (Math.max(original.size, reconstructed.size) > 32 * 1024 * 1024)
          throw new Error("대상 파일당 32 MiB까지 등록할 수 있습니다.");
        body.targets = {
          original: {
            name: original.name,
            data_base64: await filePayload(original),
          },
          reconstructed: {
            name: reconstructed.name,
            data_base64: await filePayload(reconstructed),
          },
        };
      }
      body.cases = await Promise.all(
        cases.map(async (c) => {
          const input = c.file ?? new File([c.text], c.id);
          if (input.size > 1024 * 1024)
            throw new Error(c.id + "의 표준 입력이 1 MiB를 초과했습니다.");
          return { id: c.id, data_base64: await filePayload(input) };
        }),
      );
      const result = await post<{ run_id: string }>("/api/runs", body);
      location.hash = "/runs/" + encodeURIComponent(result.run_id);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="heading">
        <div>
          <p className="crumb">
            <a href="#/">실행 목록</a> / 등록
          </p>
          <h1>새 비교 작업</h1>
        </div>
      </div>
      <form className="run-form" onSubmit={submit} aria-busy={busy}>
        <section className="form-section">
          <header>
            <Layers2 />
            <h2>분석 대상</h2>
          </header>
          <div className="form-body">
            <fieldset>
              <legend>실행 모드</legend>
              <div className="choice-row">
                {(["fixture", "real"] as const).map((v) => (
                  <label
                    key={v}
                    className={"choice " + (mode === v ? "selected" : "")}
                  >
                    <input
                      type="radio"
                      name="mode"
                      checked={mode === v}
                      onChange={() => setMode(v)}
                    />
                    {v === "real" ? "실제 분석" : "모의 데이터"}
                  </label>
                ))}
              </div>
            </fieldset>
            <p className="hint">
              {mode === "fixture"
                ? "대상 파일을 비워 두면 기본 모의 대상을 사용합니다."
                : "Linux x86_64 ELF 콘솔 프로그램을 등록하세요. 실제 동적 분석에는 격리 runner가 필요합니다."}
            </p>
            <div className="two-col">
              {(["original", "reconstructed"] as const).map((k) => (
                <label key={k}>
                  {k === "original" ? "원본 파일" : "재구현 파일"}
                  <input
                    type="file"
                    required={mode === "real"}
                    onChange={(e) =>
                      setTargets({
                        ...targets,
                        [k]: e.currentTarget.files?.[0],
                      })
                    }
                  />
                </label>
              ))}
            </div>
            {mode === "fixture" && (
              <label>
                모의 시나리오
                <select
                  value={scenario}
                  onChange={(e) => setScenario(e.target.value)}
                >
                  {Object.entries(scenarios).map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
        </section>
        <section className="form-section">
          <header>
            <FileInput />
            <h2>테스트 입력</h2>
          </header>
          <div className="form-body">
            {cases.map((c) => (
              <div className="input-case" key={c.key}>
                <div className="case-head">
                  <label>
                    케이스 ID
                    <input
                      required
                      pattern="[A-Za-z0-9][A-Za-z0-9_.\-]*"
                      maxLength={64}
                      value={c.id}
                      onChange={(e) =>
                        updateCase(c.key, { id: e.target.value })
                      }
                    />
                  </label>
                  <button
                    className="icon-button"
                    type="button"
                    aria-label={c.id + " 삭제"}
                    onClick={() =>
                      setCases(cases.filter((i) => i.key !== c.key))
                    }
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
                <label>
                  표준 입력 (UTF-8)
                  <textarea
                    rows={2}
                    value={c.text}
                    disabled={!!c.file}
                    onChange={(e) =>
                      updateCase(c.key, { text: e.target.value })
                    }
                  />
                </label>
                <label>
                  바이트 입력 파일 (선택)
                  <input
                    type="file"
                    onChange={(e) =>
                      updateCase(c.key, { file: e.currentTarget.files?.[0] })
                    }
                  />
                </label>
              </div>
            ))}
            {!cases.length && (
              <p className="hint">
                입력 0건으로 등록합니다. 동적 분석을 요청하면 기능 판정은
                보류됩니다.
              </p>
            )}
            <button
              className="secondary"
              type="button"
              disabled={cases.length >= 128}
              onClick={() => {
                const key = Math.max(0, ...cases.map((c) => c.key)) + 1;
                setCases([
                  ...cases,
                  {
                    key,
                    id: "case-" + String(key + 1).padStart(2, "0"),
                    text: "",
                  },
                ]);
              }}
            >
              <Plus size={16} />
              케이스 추가
            </button>
          </div>
        </section>
        <section className="form-section">
          <header>
            <SlidersHorizontal />
            <h2>분석 및 비교 정책</h2>
          </header>
          <div className="form-body">
            <fieldset>
              <legend>실행할 모듈</legend>
              <div className="choice-row">
                {(["static", "dynamic"] as const).map((m) => (
                  <label key={m} className="inline">
                    <input
                      type="checkbox"
                      checked={modules.includes(m)}
                      onChange={(e) =>
                        setModules(
                          e.target.checked
                            ? [...modules, m]
                            : modules.filter((x) => x !== m),
                        )
                      }
                    />
                    {m === "static" ? "정적 구조 분석" : "동적 기능 비교"}
                  </label>
                ))}
              </div>
            </fieldset>
            <p className="hint">
              기본 비교 항목은 stdout 원본 바이트와 정상 종료 코드입니다.
            </p>
            <label className="inline">
              <input
                type="checkbox"
                checked={stderr}
                onChange={(e) => setStderr(e.target.checked)}
              />
              stderr도 비교
            </label>
          </div>
        </section>
        {error && <Notice>{error}</Notice>}
        <div className="form-actions">
          <a className="secondary" href="#/">
            돌아가기
          </a>
          <button className="primary" disabled={busy}>
            <Play size={16} />
            {busy ? "등록 중…" : "작업 등록"}
          </button>
        </div>
      </form>
    </>
  );
}
