import { useEffect, useState } from "react";
import {
  AlertCircle,
  CircleDashed,
  FlaskConical,
  ScanLine,
} from "lucide-react";
import { display, errorText, request, type Mode } from "./api";

export function Badge({ value }: { value: string | null }) {
  const tone = ["mismatch", "failed", "rejected", "analyzer_error"].includes(
    value || "",
  )
    ? "bad"
    : [
          "match",
          "accepted",
          "complete",
          "completed",
          "succeeded",
          "consistent_on_tested_inputs",
        ].includes(value || "")
      ? "good"
      : ["inconclusive", "partial", "incomplete", "running", "queued"].includes(
            value || "",
          )
        ? "warn"
        : "";
  return <span className={"badge " + tone}>{display(value)}</span>;
}
export function ModeTag({ mode }: { mode: Mode }) {
  const Icon = mode === "fixture" ? FlaskConical : ScanLine;
  return (
    <span className={"mode " + mode}>
      <Icon size={14} aria-hidden="true" />
      {display(mode)}
    </span>
  );
}
export function Notice({ children }: { children: React.ReactNode }) {
  return (
    <div className="notice" role="alert">
      <AlertCircle size={18} />
      <span>{children}</span>
    </div>
  );
}
export function Loading() {
  return (
    <p className="loading" role="status">
      <CircleDashed size={17} /> 불러오는 중…
    </p>
  );
}

export function useResource<T>(url: string, poll = false) {
  const [state, set] = useState<{ data?: T; error?: string }>({});
  const [version, bump] = useState(0);
  useEffect(() => {
    let live = true;
    let timer: number | undefined;
    const controller = new AbortController();
    set({});
    async function update() {
      try {
        const data = await request<T>(url, { signal: controller.signal });
        if (live) set({ data });
      } catch (e) {
        if (live) set((old) => ({ ...old, error: errorText(e) }));
      } finally {
        if (live && poll) timer = window.setTimeout(update, 1600);
      }
    }
    void update();
    return () => {
      live = false;
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [url, poll, version]);
  return { ...state, reload: () => bump((n) => n + 1) };
}
