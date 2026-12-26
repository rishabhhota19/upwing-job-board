import { AlertCircle, Bot, CheckCircle2, Loader2, Play, ShieldAlert, X } from "lucide-react";
import type { TraceEvent } from "../lib/types";

interface Props {
  open: boolean;
  onClose: () => void;
  activeRunId: string | null;
  runStatus: string | null;
  events: TraceEvent[];
  captchaAlert: { url?: string; reason?: string } | null;
  onResumeCaptcha: () => Promise<void>;
  onCancelRun: () => Promise<void>;
}

const AGENTS = [
  { id: "job-search-agent", label: "Search Agent (DeepAgent)" },
  { id: "job-scoring-agent", label: "Scoring Agent (ReAct)" },
  { id: "writer-agent", label: "Writer Agent (ReAct)" },
];

export function TraceDrawer({
  open,
  onClose,
  activeRunId,
  runStatus,
  events,
  captchaAlert,
  onResumeCaptcha,
  onCancelRun,
}: Props) {
  if (!open) return null;

  const lastAgentState: Record<string, string> = {};
  for (const ev of events) {
    if (ev.event === "agent.state" && typeof ev.data.agent_id === "string") {
      lastAgentState[ev.data.agent_id] = String(ev.data.status || "working");
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/30 backdrop-blur-[1px]">
      <div className="flex h-full w-full max-w-lg flex-col bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <Bot className="h-5 w-5 text-indigo-600" />
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Live Agent Trace (A2A + SSE)</h2>
              <p className="font-mono text-[11px] text-slate-500">
                {activeRunId ? `${activeRunId} · ${runStatus ?? "idle"}` : "No active run"}
              </p>
            </div>
          </div>
          <button onClick={onClose} className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="grid grid-cols-3 gap-2 border-b border-slate-100 bg-slate-50 p-3">
          {AGENTS.map((a) => {
            const st = lastAgentState[a.id] || "idle";
            return (
              <div key={a.id} className="rounded-lg border border-slate-200 bg-white p-2 text-center">
                <p className="truncate text-[10px] font-semibold text-slate-700">{a.label}</p>
                <div className="mt-1 inline-flex items-center gap-1 text-[10px] font-medium">
                  {st === "working" || st === "resuming" ? (
                    <Loader2 className="h-3 w-3 animate-spin text-indigo-600" />
                  ) : st === "completed" ? (
                    <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                  ) : null}
                  <span className={st === "completed" ? "text-emerald-700" : st === "working" ? "text-indigo-700" : "text-slate-400"}>
                    {st}
                  </span>
                </div>
              </div>
            );
          })}
        </div>

        {captchaAlert && (
          <div className="m-4 rounded-xl border border-amber-300 bg-amber-50 p-4">
            <div className="flex items-start gap-2.5">
              <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
              <div className="flex-1 text-xs text-amber-900">
                <p className="font-semibold">Manual Action Required (Zero Bypass)</p>
                <p className="mt-1">{captchaAlert.reason || "Solve the CAPTCHA or log in inside the visible Chromium window."}</p>
                <div className="mt-3 flex gap-2">
                  <button
                    onClick={onResumeCaptcha}
                    className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-3 py-1.5 font-semibold text-white hover:bg-amber-700"
                  >
                    <Play className="h-3.5 w-3.5" /> I Solved It — Resume
                  </button>
                  <button
                    onClick={onCancelRun}
                    className="rounded-lg border border-amber-300 bg-white px-3 py-1.5 font-medium text-amber-800 hover:bg-amber-100"
                  >
                    Cancel Run
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        <div className="flex-1 space-y-2 overflow-y-auto p-4">
          {events.length === 0 ? (
            <p className="py-12 text-center text-xs text-slate-400">
              Click <strong>Run Job Search</strong> to stream live agent decisions, tool calls, and A2A handoffs.
            </p>
          ) : (
            events.map((ev, idx) => (
              <div
                key={idx}
                className={`rounded-lg border px-3 py-2 text-xs ${
                  ev.event === "error"
                    ? "border-rose-200 bg-rose-50 text-rose-800"
                    : ev.event === "captcha.required"
                    ? "border-amber-200 bg-amber-50 text-amber-800"
                    : ev.event === "run.completed"
                    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                    : "border-slate-200 bg-white text-slate-700"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1 font-mono text-[10px] font-semibold uppercase tracking-wide">
                    {ev.event === "error" && <AlertCircle className="h-3 w-3" />}
                    {ev.event}
                  </span>
                  <span className="font-mono text-[10px] text-slate-400">
                    {String(ev.data.ts || "").slice(11, 19)}
                  </span>
                </div>
                <p className="mt-1 break-words text-[11px]">
                  {String(ev.data.summary || ev.data.message || ev.data.title || JSON.stringify(ev.data))}
                </p>
              </div>
            ))
          )}
        </div>

        {runStatus === "running" && (
          <div className="border-t border-slate-200 p-3">
            <button
              onClick={onCancelRun}
              className="w-full rounded-lg border border-rose-200 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50"
            >
              Cancel Running Search
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
