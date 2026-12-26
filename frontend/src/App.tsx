import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  Brain,
  Download,
  FileSpreadsheet,
  LayoutDashboard,
  Lock,
  Play,
  RefreshCw,
  Search,
  Settings,
  Sparkles,
  UserCheck,
} from "lucide-react";
import { AccessGate } from "./components/AccessGate";
import { JobCard } from "./components/JobCard";
import { TraceDrawer } from "./components/TraceDrawer";
import { api } from "./lib/api";
import type { JobItem, ProfileResponse, ReasonCode, SettingsStatus, TraceEvent } from "./lib/types";
import { MemoryPage } from "./pages/MemoryPage";
import { OnboardingPage } from "./pages/OnboardingPage";
import { OptimizerPage } from "./pages/OptimizerPage";
import { SettingsPage } from "./pages/SettingsPage";

type View = "board" | "setup" | "optimizer" | "memory" | "settings";

const FILTER_TABS = [
  { id: "top_80", label: "Top Matches (>80)" },
  { id: "latest_run", label: "New (Latest Run)" },
  { id: "", label: "All Scored & Seen" },
  { id: "apply_opened", label: "Apply Opened" },
  { id: "applied", label: "Applied" },
  { id: "interview", label: "Interview" },
  { id: "irrelevant", label: "Irrelevant" },
];

export default function App() {
  const [authChecked, setAuthChecked] = useState(false);
  const [gateEnabled, setGateEnabled] = useState(false);
  const [passwordConfigured, setPasswordConfigured] = useState(false);
  const [authenticated, setAuthenticated] = useState(true);

  const [view, setView] = useState<View>("board");
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [tab, setTab] = useState("top_80");
  const [query, setQuery] = useState("");
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [settings, setSettings] = useState<SettingsStatus | null>(null);
  const [memoryVersion, setMemoryVersion] = useState(1);

  const [traceOpen, setTraceOpen] = useState(false);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [runStatus, setRunStatus] = useState<string | null>(null);
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [captchaAlert, setCaptchaAlert] = useState<{ url?: string; reason?: string } | null>(null);
  const [syncBusy, setSyncBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const esRef = useRef<EventSource | null>(null);

  const notify = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 4000);
  };

  const loadJobs = useCallback(async () => {
    const res = await api.listJobs({ status: tab, q: query });
    setJobs(res.items);
    setCounts(res.counts_by_status);
  }, [tab, query]);

  const loadMeta = useCallback(async () => {
    const [p, s, m] = await Promise.all([api.getProfile(), api.getSettings(), api.getMemory()]);
    setProfile(p);
    setSettings(s);
    setMemoryVersion(m.memory_snapshot_version);
  }, []);

  const checkAuth = useCallback(async () => {
    try {
      const a = await api.authStatus();
      setGateEnabled(a.gate_enabled);
      setPasswordConfigured(a.password_configured);
      setAuthenticated(a.authenticated);
    } catch {
      setAuthenticated(false);
    } finally {
      setAuthChecked(true);
    }
  }, []);

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    if (authChecked && authenticated) {
      loadMeta();
    }
  }, [authChecked, authenticated, loadMeta]);

  useEffect(() => {
    if (authChecked && authenticated) {
      loadJobs();
    }
  }, [authChecked, authenticated, loadJobs]);

  useEffect(() => {
    return () => {
      esRef.current?.close();
    };
  }, []);

  const attachSSE = (runId: string) => {
    esRef.current?.close();
    const es = new EventSource(`/api/runs/${encodeURIComponent(runId)}/events`);
    esRef.current = es;
    const names = [
      "run.started",
      "agent.state",
      "tool.call",
      "captcha.required",
      "job.discovered",
      "job.scored",
      "sheet.synced",
      "memory.updated",
      "run.completed",
      "error",
    ];
    for (const name of names) {
      es.addEventListener(name, (e) => {
        try {
          const data = JSON.parse((e as MessageEvent).data);
          setEvents((prev) => [...prev.slice(-200), { event: name, data }]);
          if (name === "captcha.required") {
            setRunStatus("input_required");
            setCaptchaAlert({ url: data.url, reason: data.reason });
          } else if (name === "run.completed") {
            setRunStatus("completed");
            setCaptchaAlert(null);
            loadJobs();
            loadMeta();
            notify(`Run finished: ${data.shortlisted ?? 0} top matches (>80).`);
          } else if (name === "error") {
            setRunStatus("failed");
            notify(`Run error: ${data.message}`);
          } else if (name === "job.scored") {
            loadJobs();
          }
        } catch {
          // ignore parse error
        }
      });
    }
  };

  const startRun = async () => {
    if (!profile?.has_resume) {
      setView("setup");
      notify("Upload your resume once before starting a job search.");
      return;
    }
    setEvents([]);
    setCaptchaAlert(null);
    setRunStatus("running");
    setTraceOpen(true);
    try {
      const res = await api.createRun("full");
      setActiveRunId(res.run_id);
      attachSSE(res.run_id);
    } catch (err) {
      setRunStatus("failed");
      notify(err instanceof Error ? err.message : "Could not start run.");
    }
  };

  const handleResumeCaptcha = async () => {
    if (!activeRunId) return;
    await api.resumeRun(activeRunId);
    setCaptchaAlert(null);
    setRunStatus("running");
  };

  const handleCancelRun = async () => {
    if (!activeRunId) return;
    await api.cancelRun(activeRunId);
    setCaptchaAlert(null);
    setRunStatus("canceled");
  };

  const handleSyncSheets = async () => {
    setSyncBusy(true);
    try {
      const res = await api.syncSheets("both");
      notify(
        res.remote_ok
          ? `Synced Sheets (${res.top_rows} top / ${res.all_rows} all, ${res.pulled_updates} pulled) + .xlsx mirror.`
          : `Local .xlsx mirror updated (${res.top_rows} top rows). Remote Sheets skipped: ${res.remote_error || "not configured"}.`
      );
      await loadJobs();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Sync failed.");
    } finally {
      setSyncBusy(false);
    }
  };

  const handleApply = async (job: JobItem) => {
    window.open(job.apply_url, "_blank", "noopener,noreferrer");
    const res = await api.jobAction(job.job_id, { action: "apply_opened" });
    setMemoryVersion(res.memory_snapshot_version);
    notify(`Opened Naukri listing for ${job.company}. Submit manually — logged positive signal.`);
    await loadJobs();
  };

  const handleIrrelevant = async (job: JobItem, reason: ReasonCode, note: string, blockCompany: boolean) => {
    const res = await api.jobAction(job.job_id, {
      action: "irrelevant",
      reason_code: reason,
      user_note: note || undefined,
      block_company: blockCompany,
    });
    setMemoryVersion(res.memory_snapshot_version);
    notify(
      res.rule_created
        ? `Learned rule '${res.rule_created.pattern}' (${res.rule_created.delta}) — editable in Memory.`
        : "Job marked Irrelevant & suppressed for future runs."
    );
    await loadJobs();
  };

  const handleStatusChange = async (job: JobItem, status: string) => {
    if (["apply_opened", "applied", "interview", "offer", "rejected", "irrelevant"].includes(status)) {
      await api.jobAction(job.job_id, { action: status });
      await loadJobs();
    }
  };

  const handleLoadDemo = async () => {
    const res = await api.loadDemo();
    setMemoryVersion(res.memory_snapshot_version);
    notify(`Loaded ${res.jobs_seeded} synthetic demo jobs — try Apply, Irrelevant, and Why this score!`);
    await loadMeta();
    await loadJobs();
  };

  const navItems: { id: View; label: string; icon: React.ReactNode; dot?: boolean }[] = [
    { id: "board", label: "Job Board", icon: <LayoutDashboard className="h-4 w-4" /> },
    { id: "setup", label: "Profile & Setup", icon: <UserCheck className="h-4 w-4" />, dot: !profile?.has_resume },
    { id: "optimizer", label: "Naukri Optimizer", icon: <Sparkles className="h-4 w-4" /> },
    { id: "memory", label: "Memory & A2A", icon: <Brain className="h-4 w-4" /> },
    {
      id: "settings",
      label: "APIs & Sheets",
      icon: <Settings className="h-4 w-4" />,
      dot: settings?.gemini_key !== "SET",
    },
  ];

  if (!authChecked) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#0B1120] text-xs text-slate-400">
        Loading UPwing...
      </div>
    );
  }

  if (gateEnabled && !authenticated) {
    return (
      <AccessGate
        passwordConfigured={passwordConfigured}
        onUnlocked={async () => {
          await checkAuth();
          await loadMeta();
          await loadJobs();
        }}
      />
    );
  }

  return (
    <div className="flex min-h-screen bg-[#F4F6FA]">
      {/* Sidebar */}
      <aside className="sticky top-0 flex h-screen w-60 shrink-0 flex-col bg-[#0B1120] text-slate-200">
        <div className="border-b border-slate-800 px-5 py-5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500 font-bold text-slate-950">
              U
            </div>
            <div>
              <p className="text-sm font-bold tracking-tight text-white">UPwing Board</p>
              <p className="text-[10px] text-slate-400">Local Multi-Agent Naukri OS</p>
            </div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {navItems.map((n) => (
            <button
              key={n.id}
              onClick={() => setView(n.id)}
              className={`flex w-full items-center justify-between rounded-lg px-3 py-2.5 text-xs font-medium transition ${
                view === n.id ? "bg-indigo-600 text-white shadow-sm" : "text-slate-300 hover:bg-slate-800 hover:text-white"
              }`}
            >
              <span className="flex items-center gap-2.5">
                {n.icon}
                {n.label}
              </span>
              {n.dot && <span className="h-2 w-2 rounded-full bg-amber-400" title="Setup needed" />}
            </button>
          ))}
        </nav>

        <div className="space-y-2 border-t border-slate-800 p-4 text-[11px] text-slate-400">
          <div className="flex justify-between">
            <span>Memory</span>
            <span className="font-mono text-emerald-400">v{memoryVersion}</span>
          </div>
          <div className="flex justify-between">
            <span>Gemini</span>
            <span className={settings?.gemini_key === "SET" ? "text-emerald-400" : "text-amber-400"}>
              {settings?.gemini_key === "SET" ? settings.model_policy?.primary_model || "KEY SET" : "MISSING"}
            </span>
          </div>
          <div className="flex justify-between">
            <span>Sheets</span>
            <span className={settings?.sheets_ready ? "text-emerald-400" : "text-slate-500"}>
              {settings?.sheets_ready ? "READY" : ".xlsx only"}
            </span>
          </div>
          <p className="pt-1 text-[10px] text-slate-500">
            Zero auto-apply · No passwords · Loopback only
          </p>
          {gateEnabled && (
            <button
              onClick={async () => {
                await api.logout();
                setAuthenticated(false);
              }}
              className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-700 py-1.5 text-[11px] font-medium text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              <Lock className="h-3 w-3" /> Lock Board
            </button>
          )}
        </div>
      </aside>

      {/* Main content */}
      <main className="min-w-0 flex-1 p-6 lg:p-8">
        {toast && (
          <div className="fixed bottom-5 right-5 z-50 max-w-sm rounded-xl bg-slate-900 px-4 py-3 text-xs font-medium text-white shadow-xl">
            {toast}
          </div>
        )}

        {view === "board" && (
          <div className="mx-auto max-w-5xl space-y-6">
            <header className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h1 className="text-2xl font-bold tracking-tight text-slate-900">Job Search &amp; Apply Board</h1>
                <p className="mt-1 text-xs text-slate-500">
                  Clicking <strong>Apply</strong> opens the exact Naukri page (manual submit). Clicking <strong>Irrelevant</strong> teaches agent memory.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  onClick={() => setTraceOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <Activity className={`h-3.5 w-3.5 ${runStatus === "running" ? "text-indigo-600" : "text-slate-400"}`} />
                  Trace
                </button>
                <button
                  onClick={handleSyncSheets}
                  disabled={syncBusy}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
                  {syncBusy ? "Syncing..." : "Sync Sheets"}
                </button>
                <a
                  href="/api/sheets/mirror.xlsx"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  .xlsx
                </a>
                <button
                  onClick={startRun}
                  disabled={runStatus === "running"}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
                >
                  {runStatus === "running" ? (
                    <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Play className="h-3.5 w-3.5" />
                  )}
                  {runStatus === "running" ? "Running Agents..." : "Run Job Search"}
                </button>
              </div>
            </header>

            {/* Quick Setup Banner */}
            {(!profile?.has_resume || settings?.gemini_key !== "SET") && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-xs text-indigo-900">
                <span>
                  <strong>First-time setup:</strong>{" "}
                  {!profile?.has_resume && "Upload your resume & expectations. "}
                  {settings?.gemini_key !== "SET" && "Add your Gemini API key (plus optional SerpApi & Google Sheets) inside APIs & Sheets."}
                </span>
                <div className="flex gap-2">
                  {!profile?.has_resume && (
                    <button onClick={() => setView("setup")} className="rounded-lg bg-indigo-600 px-3 py-1 font-semibold text-white hover:bg-indigo-700">
                      Open Setup
                    </button>
                  )}
                  {settings?.gemini_key !== "SET" && (
                    <button onClick={() => setView("settings")} className="rounded-lg border border-indigo-300 bg-white px-3 py-1 font-semibold text-indigo-700 hover:bg-indigo-100">
                      Enter APIs
                    </button>
                  )}
                </div>
              </div>
            )}

            {/* Stats */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {[
                ["Top Matches (>80)", counts.top_80 ?? 0, "text-emerald-700"],
                ["Total Seen", counts.all ?? 0, "text-slate-900"],
                ["Applied / Opened", (counts.applied ?? 0) + (counts.apply_opened ?? 0), "text-indigo-700"],
                ["Irrelevant Learned", counts.irrelevant ?? 0, "text-rose-700"],
              ].map(([label, val, color]) => (
                <div key={String(label)} className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
                  <p className="text-[11px] font-medium text-slate-500">{label}</p>
                  <p className={`mt-1 text-2xl font-bold ${color}`}>{val}</p>
                </div>
              ))}
            </div>

            {/* Filters + search */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap gap-1.5">
                {FILTER_TABS.map((t) => (
                  <button
                    key={t.id || "all"}
                    onClick={() => setTab(t.id)}
                    className={`rounded-full px-3 py-1.5 text-xs font-medium transition ${
                      tab === t.id
                        ? "bg-slate-900 text-white"
                        : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50"
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
              <div className="relative w-full sm:w-64">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Filter title, company, skill..."
                  className="w-full rounded-lg border border-slate-200 bg-white py-2 pl-8 pr-3 text-xs focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>

            {/* Job cards */}
            <div className="space-y-3">
              {jobs.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center">
                  <p className="text-sm font-semibold text-slate-700">No jobs in this view yet</p>
                  <p className="mt-1 text-xs text-slate-500">
                    Complete Profile &amp; Setup + API Keys, then click <strong>Run Job Search</strong> — or load a synthetic demo board to explore immediately.
                  </p>
                  <button
                    onClick={handleLoadDemo}
                    className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    <Sparkles className="h-3.5 w-3.5 text-emerald-400" /> Load Live Demo Board
                  </button>
                </div>
              ) : (
                jobs.map((job) => (
                  <JobCard
                    key={job.job_id}
                    job={job}
                    onApply={handleApply}
                    onIrrelevant={handleIrrelevant}
                    onStatusChange={handleStatusChange}
                  />
                ))
              )}
            </div>
          </div>
        )}

        {view === "setup" && (
          <OnboardingPage
            profile={profile}
            onUpdated={loadMeta}
            onGoSettings={() => setView("settings")}
          />
        )}
        {view === "optimizer" && <OptimizerPage />}
        {view === "memory" && <MemoryPage />}
        {view === "settings" && <SettingsPage onStatusChanged={loadMeta} />}
      </main>

      <TraceDrawer
        open={traceOpen}
        onClose={() => setTraceOpen(false)}
        activeRunId={activeRunId}
        runStatus={runStatus}
        events={events}
        captchaAlert={captchaAlert}
        onResumeCaptcha={handleResumeCaptcha}
        onCancelRun={handleCancelRun}
      />
    </div>
  );
}
