export type Module = "static" | "dynamic";
export type Mode = "fixture" | "real";
export interface Ref {
  path: string;
  sha256: string;
  size: number;
}
export interface FileLink extends Ref {
  url: string;
}
export interface Snapshot {
  name: string;
  size: number;
  sha256: string;
}
export interface CaseInput {
  id: string;
  input_url: string;
  sha256: string;
  size: number;
}
export interface Termination {
  kind: string;
  code: number | null;
  stdout_truncated: boolean;
  stderr_truncated: boolean;
}
export interface Side {
  stdout: Ref | null;
  stderr: Ref | null;
  exit: Ref | null;
  termination: Termination | null;
}
export interface CaseResult {
  id: string;
  input: Ref;
  executed: boolean;
  complete: boolean;
  verdict: string;
  reasons: string[];
  items: Record<string, string>;
  original: Side;
  reconstruction: Side;
}
export interface Evaluation {
  module_status?: string | null;
  cases?: CaseResult[];
  static?: { summary: unknown; evidence: Ref } | null;
  tool?: unknown;
  environment?: unknown;
  reasons?: string[];
}
export interface Attempt {
  attempt_id: string;
  module: Module;
  status: string;
  reason: string | null;
  acceptance: string;
  evaluation: Evaluation | null;
  files: FileLink[];
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}
export interface Summary {
  run_id: string;
  status: string;
  mode: Mode;
  modules: Module[];
  created_at: string;
  verdict: string;
  fixture_verdict: string | null;
  case_count: number;
  original: Snapshot;
  reconstructed: Snapshot;
}
export interface Report extends Summary {
  cases: CaseInput[];
  policy: { version: string; compare_stderr: boolean };
  scenario: string;
  attempts: Attempt[];
  coverage: {
    planned: number;
    executed: number;
    compared: number;
    incomplete: number;
  };
  completeness: string;
  rule: string;
  fixture_rule: string | null;
}
export interface Preview {
  text: string;
  hex: string;
  truncated: boolean;
  size: number;
  sha256: string;
}
export async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let reason = res.statusText;
    try {
      const body = await res.json();
      reason =
        typeof body.detail === "string"
          ? body.detail
          : JSON.stringify(body.detail ?? body);
    } catch {
      /* A proxy failure may have no JSON body. */
    }
    throw new Error(`요청 실패 (${res.status}) · ${reason}`);
  }
  return res.json();
}
export const post = <T>(url: string, data?: unknown) =>
  request<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
export async function filePayload(file: File): Promise<string> {
  const data = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < data.length; i += 32768) {
    binary += String.fromCharCode(...data.subarray(i, i + 32768));
  }
  return btoa(binary);
}
export function display(value: unknown): string {
  if (value == null || value === "") return "대기 중";
  const key = String(value);
  return labels[key] ?? key;
}
const labels: Record<string, string> = {
  static: "정적",
  dynamic: "동적",
  real: "실제 분석",
  fixture: "모의 데이터",
  queued: "대기",
  pending: "대기",
  running: "실행 중",
  cancelling: "취소 중",
  cancelled: "취소됨",
  complete: "완료",
  completed: "완료",
  succeeded: "성공",
  failed: "실패",
  interrupted: "중단됨",
  timed_out: "시간 초과",
  not_evaluated: "미평가",
  mismatch: "불일치",
  consistent_on_tested_inputs: "검사한 입력에서 일치",
  inconclusive: "판정 보류",
  match: "일치",
  incomparable: "비교 불가",
  accepted: "수용",
  partial: "부분 수용",
  rejected: "거부",
  not_received: "미수신",
  incomplete: "미완료",
  not_attempted: "미시도",
  unsupported: "미지원",
  analyzer_error: "분석기 오류",
  blocked: "차단",
  timeout: "시간 초과",
  signal: "시그널 종료",
  exit: "정상 종료",
  exit_code: "종료 코드",
  fixture_only: "모의 결과는 실제 기능 판정에서 제외합니다.",
  dynamic_not_requested: "동적 분석을 요청하지 않았습니다.",
  verified_item_mismatch:
    "유효한 비교 근거에서 필수 항목의 차이가 확인되었습니다.",
  all_required_items_match:
    "계획한 모든 입력에서 필수 비교 항목이 일치했습니다.",
  module_failed_or_unsupported: "모듈 실패 또는 미지원으로 판정할 수 없습니다.",
  missing_comparable_evidence: "모든 필수 항목을 비교할 근거가 아직 없습니다.",
};
export const fmtTime = (s: string | null) =>
  s
    ? new Date(s).toLocaleString("ko-KR", {
        year: "numeric",
        month: "numeric",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : "—";
export function errorText(e: unknown) {
  return e instanceof Error ? e.message : String(e);
}
