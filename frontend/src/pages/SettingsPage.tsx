import { useEffect, useState } from "react";
import { AlertTriangle, Check, CheckCircle2, Copy, KeyRound, Loader2, Upload } from "lucide-react";
import { api } from "../lib/api";
import type { ModelPolicy, SettingsStatus } from "../lib/types";

interface Props {
  onStatusChanged: () => Promise<void>;
}

export function SettingsPage({ onStatusChanged }: Props) {
  const [status, setStatus] = useState<SettingsStatus | null>(null);
  const [geminiKey, setGeminiKey] = useState("");
  const [serpKey, setSerpKey] = useState("");
  const [sheetId, setSheetId] = useState("");
  const [saving, setSaving] = useState(false);
  const [probing, setProbing] = useState(false);
  const [probeRes, setProbeRes] = useState<ModelPolicy | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [saBusy, setSaBusy] = useState(false);
  const [saMsg, setSaMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const load = async () => {
    const s = await api.getSettings();
    setStatus(s);
    if (s.model_policy) setProbeRes(s.model_policy);
  };

  useEffect(() => {
    load();
  }, []);

  const saveKeys = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setMsg(null);
    try {
      const res = await api.updateKeys({
        gemini_api_key: geminiKey || undefined,
        serpapi_api_key: serpKey || undefined,
        google_sheet_id: sheetId || undefined,
      });
      setStatus({ ...status!, ...res.status });
      setGeminiKey("");
      setSerpKey("");
      setSheetId("");
      setMsg({ kind: "ok", text: "Saved securely to local secrets/.env (outside OneDrive & git). Keys are never echoed back." });
      await onStatusChanged();
    } catch (err) {
      setMsg({ kind: "err", text: err instanceof Error ? err.message : "Failed to save keys." });
    } finally {
      setSaving(false);
    }
  };

  const uploadSA = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setSaBusy(true);
    setSaMsg(null);
    setMsg(null);
    try {
      const res = await api.uploadServiceAccount(file);
      const okText = res.message || `Google credentials '${file.name}' saved!`;
      setSaMsg({ kind: "ok", text: okText });
      setMsg({ kind: "ok", text: okText });
      await load();
      await onStatusChanged();
    } catch (err) {
      const errText = err instanceof Error ? err.message : "Invalid service account JSON.";
      setSaMsg({ kind: "err", text: errText });
      setMsg({ kind: "err", text: errText });
    } finally {
      setSaBusy(false);
    }
  };

  const runProbe = async () => {
    setProbing(true);
    setMsg(null);
    try {
      const res = await api.probeModels();
      setProbeRes(res);
      setMsg(
        res.ok
          ? { kind: "ok", text: `Live probe passed! Primary model: ${res.primary_model}. Fallback chain ready.` }
          : { kind: "err", text: res.error || "Probe failed — check GEMINI_API_KEY." }
      );
      await load();
      await onStatusChanged();
    } catch (err) {
      setMsg({ kind: "err", text: err instanceof Error ? err.message : "Probe error." });
    } finally {
      setProbing(false);
    }
  };

  const connectOAuth = async () => {
    setSaMsg(null);
    try {
      const res = await api.startGoogleOAuth();
      window.open(res.auth_url, "_blank", "noopener,noreferrer");
      setSaMsg({
        kind: "ok",
        text: "Google consent window opened! After clicking Allow, return here and click 'Refresh Status'.",
      });
    } catch (err) {
      setSaMsg({ kind: "err", text: err instanceof Error ? err.message : "Could not start Google OAuth." });
    }
  };

  const disconnectOAuth = async () => {
    await api.disconnectGoogleOAuth();
    setSaMsg({ kind: "ok", text: "OAuth token disconnected." });
    await load();
    await onStatusChanged();
  };

  const badge = (v?: string) => (
    <span
      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
        v === "SET" ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200" : "bg-slate-100 text-slate-500"
      }`}
    >
      {v || "MISSING"}
    </span>
  );

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">API Keys &amp; Google Integration</h1>
        <p className="mt-1 text-sm text-slate-600">
          Stored strictly outside OneDrive in <code className="rounded bg-slate-200/70 px-1.5 py-0.5 text-xs">{status?.secrets_dir || "%LOCALAPPDATA%\\UPwing\\secrets"}</code>. Raw secrets are never returned to the browser.
        </p>
      </div>

      {status?.google_api_key_shadow_warning && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-300 bg-amber-50 p-4 text-xs text-amber-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div>
            <strong>GOOGLE_API_KEY detected in your OS environment.</strong> By default <code>google-genai</code> prefers{" "}
            <code>GOOGLE_API_KEY</code> over <code>GEMINI_API_KEY</code>. UPwing automatically passes your{" "}
            <code>GEMINI_API_KEY</code> explicitly to bypass this hazard.
          </div>
        </div>
      )}

      {msg && (
        <div
          className={`rounded-xl border px-4 py-3 text-xs font-medium ${
            msg.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-rose-200 bg-rose-50 text-rose-800"
          }`}
        >
          {msg.text}
        </div>
      )}

      <form onSubmit={saveKeys} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <KeyRound className="h-4 w-4 text-indigo-600" /> API Keys &amp; Sheet ID
        </h2>

        <label className="block text-xs">
          <div className="flex items-center justify-between">
            <span className="font-medium text-slate-700">Gemini API Key (Google AI Studio)</span>
            {badge(status?.gemini_key)}
          </div>
          <input
            type="password"
            value={geminiKey}
            onChange={(e) => setGeminiKey(e.target.value)}
            placeholder="Paste new GEMINI_API_KEY (leave blank to keep existing)"
            className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
          />
        </label>

        <label className="block text-xs">
          <div className="flex items-center justify-between">
            <span className="font-medium text-slate-700">SerpApi Key (google_jobs + site:naukri.com)</span>
            {badge(status?.serpapi_key)}
          </div>
          <input
            type="password"
            value={serpKey}
            onChange={(e) => setSerpKey(e.target.value)}
            placeholder="Paste SERPAPI_API_KEY (optional — Playwright works standalone)"
            className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
          />
        </label>

        <label className="block text-xs">
          <div className="flex items-center justify-between">
            <span className="font-medium text-slate-700">Google Sheet URL or ID</span>
            {badge(status?.google_sheet_id)}
          </div>
          <input
            type="text"
            value={sheetId}
            onChange={(e) => setSheetId(e.target.value)}
            placeholder="https://docs.google.com/spreadsheets/d/.../edit OR bare ID"
            className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
          />
        </label>

        <button
          type="submit"
          disabled={saving}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {saving ? "Saving securely..." : "Save Keys Locally"}
        </button>
      </form>

      {/* Google Sheets Credentials (OAuth 2.0 or Service Account) */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Google Sheets Auth (OAuth 2.0 or Service Account)</h2>
            <p className="text-xs text-slate-500">
              Upload a fresh OAuth 2.0 Client JSON (<code>web</code> / <code>installed</code>) OR a Service Account JSON. Local{" "}
              <code className="rounded bg-slate-100 px-1 py-0.5 text-[11px]">.xlsx</code> mirror always works offline.
            </p>
          </div>
          {status?.oauth_connected
            ? badge("SET")
            : status?.service_account_json === "SET"
            ? badge("SET")
            : status?.oauth_client_json === "SET"
            ? (
              <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-700 ring-1 ring-amber-200">
                CONNECT NEEDED
              </span>
            )
            : badge("MISSING")}
        </div>

        <label className="mt-3 flex cursor-pointer items-center justify-center gap-2 rounded-lg border-2 border-dashed border-slate-300 bg-slate-50 px-4 py-4 text-xs font-medium text-slate-700 hover:border-indigo-400">
          {saBusy ? <Loader2 className="h-4 w-4 animate-spin text-indigo-500" /> : <Upload className="h-4 w-4 text-indigo-500" />}
          {saBusy
            ? "Validating & saving Google credentials..."
            : status?.oauth_client_json === "SET" || status?.service_account_json === "SET"
            ? "Replace OAuth Client / Service Account JSON"
            : "Upload OAuth Client JSON or Service Account JSON"}
          <input type="file" accept=".json" onChange={uploadSA} className="hidden" />
        </label>

        {saMsg && (
          <div
            className={`mt-3 rounded-lg border px-3 py-2 text-xs font-medium ${
              saMsg.kind === "ok"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-rose-200 bg-rose-50 text-rose-800"
            }`}
          >
            {saMsg.text}
          </div>
        )}

        {status?.oauth_client_json === "SET" && (
          <div className="mt-3 space-y-2.5 rounded-lg border border-indigo-200 bg-indigo-50/60 p-3.5 text-xs text-indigo-950">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>
                OAuth client ready (<strong>{status.oauth_client_type}</strong>).{" "}
                {status.oauth_connected ? (
                  <span className="font-semibold text-emerald-700">Connected!</span>
                ) : (
                  <span className="text-amber-700">Click Connect to authorize Sheets.</span>
                )}
              </span>
              <div className="flex gap-2">
                {!status.oauth_connected ? (
                  <button
                    type="button"
                    onClick={connectOAuth}
                    className="rounded-lg bg-indigo-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-indigo-700"
                  >
                    Connect Google Account
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={disconnectOAuth}
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Disconnect
                  </button>
                )}
                <button
                  type="button"
                  onClick={async () => {
                    await load();
                    await onStatusChanged();
                  }}
                  className="rounded-lg border border-indigo-300 bg-white px-2.5 py-1.5 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100"
                >
                  Refresh Status
                </button>
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 rounded bg-white px-2.5 py-1.5 text-[11px]">
              <span>
                Authorized Redirect URI (add in Google Cloud for <code>web</code> clients):{" "}
                <code className="font-mono font-semibold text-slate-800">{status.oauth_redirect_uri}</code>
              </span>
              <button
                type="button"
                onClick={() => {
                  navigator.clipboard.writeText(status.oauth_redirect_uri);
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1500);
                }}
                className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-0.5 text-[10px] font-medium text-slate-700"
              >
                {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                {copied ? "Copied" : "Copy"}
              </button>
            </div>
          </div>
        )}

        {status?.service_account_email && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
            <span>
              Share your target Sheet as <strong>Editor</strong> with:{" "}
              <code className="font-mono font-semibold">{status.service_account_email}</code>
            </span>
            <button
              onClick={() => {
                navigator.clipboard.writeText(status.service_account_email!);
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              }}
              className="inline-flex items-center gap-1 rounded bg-white px-2 py-1 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-200"
            >
              {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
        )}
      </section>

      {/* Live /v1beta/models Benchmark */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Live Gemini Model Probe &amp; Fallback Chain</h2>
            <p className="text-xs text-slate-500">
              Queries live <code>/v1beta/models</code>, verifies <code>invoke</code>, <code>bind_tools</code>, and structured JSON.
            </p>
          </div>
          <button
            onClick={runProbe}
            disabled={probing}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {probing && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {probing ? "Probing live models..." : "Probe Gemini Models"}
          </button>
        </div>

        {probeRes?.primary_model && (
          <div className="mt-4 flex flex-wrap items-center gap-2 rounded-lg bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            <span>
              Primary: <strong className="font-mono">{probeRes.primary_model}</strong> · Scoring:{" "}
              <strong className="font-mono">{probeRes.scoring_model}</strong> · Fallback chain:{" "}
              <span className="font-mono">{(probeRes.fallback_chain || []).join(" → ")}</span>
            </span>
          </div>
        )}

        {probeRes?.results && probeRes.results.length > 0 && (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-[11px] uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-2">Model</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">invoke</th>
                  <th className="px-3 py-2">bind_tools</th>
                  <th className="px-3 py-2">JSON</th>
                  <th className="px-3 py-2">Content Type</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {probeRes.results.map((r) => (
                  <tr key={r.model}>
                    <td className="px-3 py-2 font-mono text-[11px]">{r.model}</td>
                    <td className="px-3 py-2">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          r.status === "PASS" ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"
                        }`}
                      >
                        {r.status}
                      </span>
                    </td>
                    <td className="px-3 py-2 font-mono">{r.invoke_ms ? `${r.invoke_ms}ms` : "—"}</td>
                    <td className="px-3 py-2">{r.bind_tools_ok ? `OK (${r.bind_tools_ms}ms)` : "—"}</td>
                    <td className="px-3 py-2">{r.structured_ok ? "OK" : "—"}</td>
                    <td className="px-3 py-2 font-mono text-[11px]">{r.content_type || r.error?.slice(0, 40) || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
