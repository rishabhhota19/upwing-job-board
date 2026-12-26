import type {
  AgentCard,
  JobItem,
  LearnedRule,
  ModelPolicy,
  OptimizerSnapshot,
  ProfileResponse,
  ReasonCode,
  SettingsStatus,
} from "./types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      msg = err.detail || err.error || msg;
    } catch {
      msg = await res.text();
    }
    throw new Error(msg);
  }
  return res.json();
}

export const api = {
  authStatus: () =>
    req<{ gate_enabled: boolean; password_configured: boolean; authenticated: boolean; mailer_ready: boolean; owner_email_hint: string }>("/api/auth/status"),

  unlock: (password: string) =>
    req<{ ok: boolean; authenticated: boolean }>("/api/auth/unlock", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    }),

  logout: () => req<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),

  requestAccess: (payload: {
    name: string;
    email: string;
    company: string;
    role_type: "Recruiter / HR" | "Hiring Manager" | "Founder / CTO" | "Engineer / Peer" | "Other";
    reason: string;
    note?: string;
  }) =>
    req<{ ok: boolean; email_sent: boolean; channel: string; mailto_url: string; message: string }>(
      "/api/auth/request-access",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    ),

  health: () => req<{ ok: boolean; version: string; playwright_ok: boolean; model_policy_ready: boolean }>("/api/health"),

  getProfile: (includePrivate = false) =>
    req<ProfileResponse>(`/api/profile?include_private=${includePrivate}`),

  uploadResume: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ ok: boolean; resume_filename: string; resume_sanitized_json: ProfileResponse["sanitized_preview"]; pii_redaction_report: Record<string, number> }>(
      "/api/profile/resume",
      { method: "POST", body: fd }
    );
  },

  saveExpectations: (payload: Record<string, unknown>) =>
    req<{ ok: boolean; updated_at: string }>("/api/profile/expectations", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  getSettings: () => req<SettingsStatus>("/api/settings/status"),

  updateKeys: (payload: {
    gemini_api_key?: string;
    serpapi_api_key?: string;
    google_sheet_id?: string;
    google_service_account_json_path?: string;
  }) =>
    req<{ ok: boolean; status: SettingsStatus }>("/api/settings/keys", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  uploadServiceAccount: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ ok: boolean; kind?: string; client_email?: string; redirect_uri?: string; message?: string; status: SettingsStatus }>(
      "/api/settings/google-credentials",
      { method: "POST", body: fd }
    );
  },

  startGoogleOAuth: () =>
    req<{ ok: boolean; auth_url: string; redirect_uri: string }>("/api/settings/google/oauth/start"),

  disconnectGoogleOAuth: () =>
    req<{ ok: boolean; status: SettingsStatus }>("/api/settings/google/oauth/disconnect", { method: "POST" }),

  probeModels: () =>
    req<ModelPolicy>("/api/settings/probe-models", { method: "POST" }),

  listJobs: (params: { status?: string; min_score?: number; q?: string; sort?: string }) => {
    const sp = new URLSearchParams();
    if (params.status) sp.set("status", params.status);
    if (params.min_score) sp.set("min_score", String(params.min_score));
    if (params.q) sp.set("q", params.q);
    if (params.sort) sp.set("sort", params.sort);
    return req<{ items: JobItem[]; total: number; counts_by_status: Record<string, number> }>(`/api/jobs?${sp}`);
  },

  jobAction: (
    jobId: string,
    payload: { action: string; reason_code?: ReasonCode; user_note?: string; block_company?: boolean }
  ) =>
    req<{ ok: boolean; job_status: string; open_url?: string; rule_created?: LearnedRule | null; memory_snapshot_version: number }>(
      `/api/jobs/${encodeURIComponent(jobId)}/action`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    ),

  createRun: (mode: "full" | "sync_only" = "full", jobAgeDays?: number) =>
    req<{ run_id: string; status: string; memory_snapshot_version: number }>("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode, job_age_days: jobAgeDays }),
    }),

  listRuns: () =>
    req<{ items: Array<{ run_id: string; status: string; jobs_discovered: number; jobs_scored: number; top_matches_count: number; primary_model: string | null; started_at: string; interrupt?: { url?: string; reason?: string } | null }> }>("/api/runs"),

  resumeRun: (runId: string) =>
    req<{ ok: boolean }>(`/api/runs/${encodeURIComponent(runId)}/resume`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ resolved: true }),
    }),

  cancelRun: (runId: string) =>
    req<{ ok: boolean }>(`/api/runs/${encodeURIComponent(runId)}/cancel`, { method: "POST" }),

  getMemory: () =>
    req<{
      memory_snapshot_version: number;
      rules: LearnedRule[];
      dismissed_jobs: Array<{ job_id: string; title: string; company: string; updated_at: string }>;
      dismissed_count: number;
    }>("/api/memory/rules"),

  patchRule: (ruleId: string, payload: { pattern?: string; delta?: number; enabled?: boolean }) =>
    req<{ ok: boolean; memory_snapshot_version: number }>(`/api/memory/rules/${encodeURIComponent(ruleId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  deleteRule: (ruleId: string) =>
    req<{ ok: boolean; memory_snapshot_version: number }>(`/api/memory/rules/${encodeURIComponent(ruleId)}`, {
      method: "DELETE",
    }),

  restoreDismissed: (jobId: string) =>
    req<{ ok: boolean }>(`/api/memory/restore/${encodeURIComponent(jobId)}`, { method: "POST" }),

  getOptimizer: () =>
    req<{ has_snapshot: boolean; snapshot: OptimizerSnapshot | null }>("/api/optimizer/latest"),

  refreshOptimizer: () =>
    req<{ ok: boolean; snapshot: OptimizerSnapshot }>("/api/optimizer/refresh", { method: "POST" }),

  syncSheets: (direction: "both" | "pull" | "push" = "both") =>
    req<{ ok: boolean; remote_ok: boolean; remote_error?: string; pulled_updates: number; top_rows: number; all_rows: number; xlsx_path: string }>(
      "/api/sheets/sync",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ direction }),
      }
    ),

  getA2AAgents: () => req<{ agents: AgentCard[] }>("/api/a2a/agents"),
  loadDemo: () => req<{ ok: boolean; run_id: string; jobs_seeded: number; memory_snapshot_version: number }>("/api/demo/load", { method: "POST" }),
  getA2ATasks: (contextId?: string) =>
    req<{ tasks: Array<Record<string, unknown>>; artifacts: Array<Record<string, unknown>> }>(
      `/api/a2a/tasks${contextId ? `?context_id=${encodeURIComponent(contextId)}` : ""}`
    ),
};
