import { useEffect, useState } from "react";
import { CheckCircle2, Lock, ShieldCheck, Upload } from "lucide-react";
import { api } from "../lib/api";
import type { ProfileResponse } from "../lib/types";

interface Props {
  profile: ProfileResponse | null;
  onUpdated: () => Promise<void>;
  onGoSettings: () => void;
}

export function OnboardingPage({ profile, onUpdated, onGoSettings }: Props) {
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const [roles, setRoles] = useState("AI Engineer, GenAI Engineer, LLM Engineer");
  const [locations, setLocations] = useState("Bengaluru, Remote");
  const [workModes, setWorkModes] = useState<string[]>(["Remote", "Hybrid", "Work from office"]);
  const [yoe, setYoe] = useState("2");
  const [buffer, setBuffer] = useState("1.5");
  const [currentCtc, setCurrentCtc] = useState("");
  const [expectedCtc, setExpectedCtc] = useState("");
  const [noticeDays, setNoticeDays] = useState("30");
  const [included, setIncluded] = useState("");
  const [excluded, setExcluded] = useState("RTL Design, Hardware, Sales, BPO, Intern");
  const [jobAge, setJobAge] = useState("3");
  const [maxJds, setMaxJds] = useState("25");
  const [maxSerp, setMaxSerp] = useState("6");

  useEffect(() => {
    const e = profile?.expectations;
    if (e) {
      setRoles(e.target_roles.join(", "));
      setLocations(e.locations.join(", "));
      setWorkModes(e.work_modes);
      setYoe(String(e.years_experience));
      setBuffer(String(e.yoe_upper_buffer));
      if (typeof e.current_ctc_lpa === "number") setCurrentCtc(String(e.current_ctc_lpa));
      if (typeof e.expected_ctc_lpa === "number") setExpectedCtc(String(e.expected_ctc_lpa));
      if (e.notice_period_days !== null) setNoticeDays(String(e.notice_period_days));
      setIncluded(e.included_titles.join(", "));
      setExcluded(e.excluded_titles.join(", "));
      setJobAge(String(e.max_job_age_days));
      setMaxJds(String(e.max_jd_reads_per_run));
      setMaxSerp(String(e.max_serpapi_calls_per_run));
    }
  }, [profile]);

  const splitCsv = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

  const handleFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setMsg(null);
    try {
      const res = await api.uploadResume(file);
      setMsg({ kind: "ok", text: `Uploaded ${res.resume_filename}. PII firewall verified & saved locally.` });
      await onUpdated();
    } catch (err) {
      setMsg({ kind: "err", text: err instanceof Error ? err.message : "Upload failed." });
    } finally {
      setUploading(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setMsg(null);
    try {
      await api.saveExpectations({
        target_roles: splitCsv(roles),
        locations: splitCsv(locations),
        work_modes: workModes,
        years_experience: Number(yoe) || 0,
        yoe_upper_buffer: Number(buffer) || 1.5,
        current_ctc_lpa: currentCtc ? Number(currentCtc) : null,
        expected_ctc_lpa: expectedCtc ? Number(expectedCtc) : null,
        notice_period_days: noticeDays ? Number(noticeDays) : null,
        included_titles: splitCsv(included),
        excluded_titles: splitCsv(excluded),
        max_job_age_days: Number(jobAge) || 3,
        max_jd_reads_per_run: Number(maxJds) || 25,
        max_serpapi_calls_per_run: Number(maxSerp) || 6,
      });
      setMsg({ kind: "ok", text: "Expectations saved! CTC stays strictly local and is never sent to free-tier LLMs." });
      await onUpdated();
    } catch (err) {
      setMsg({ kind: "err", text: err instanceof Error ? err.message : "Save failed." });
    } finally {
      setSaving(false);
    }
  };

  const toggleMode = (mode: string) =>
    setWorkModes((prev) => (prev.includes(mode) ? prev.filter((m) => m !== mode) : [...prev, mode]));

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">One-Time Setup: Resume &amp; Expectations</h1>
        <p className="mt-1 text-sm text-slate-600">
          Upload your resume once and set your search expectations. Our PII firewall strips email, phone, address, and CTC before any LLM call.
        </p>
      </div>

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

      {/* Step 1: Resume Upload + PII Report */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">1. Upload Resume (.pdf, .docx, or .tex)</h2>
            <p className="text-xs text-slate-500">Raw text stays strictly in local SQLite; agents only see the redacted copy.</p>
          </div>
          {profile?.has_resume && (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700">
              <CheckCircle2 className="h-3.5 w-3.5" /> {profile.resume_filename}
            </span>
          )}
        </div>

        <label className="mt-4 flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 p-6 transition hover:border-indigo-400 hover:bg-indigo-50/40">
          <Upload className="h-6 w-6 text-indigo-500" />
          <span className="mt-2 text-xs font-semibold text-slate-700">
            {uploading ? "Parsing & redacting PII..." : "Click to choose .pdf, .docx, or .tex resume"}
          </span>
          <input type="file" accept=".pdf,.docx,.tex,.txt" onChange={handleFile} className="hidden" />
        </label>

        {profile?.sanitized_preview && (
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-3.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-emerald-800">
                <ShieldCheck className="h-4 w-4" /> PII Firewall Redaction Report
              </div>
              <dl className="mt-2 grid grid-cols-2 gap-1.5 text-[11px] text-emerald-900">
                {Object.entries(profile.pii_redaction_report || {}).map(([k, v]) => (
                  <div key={k} className="flex justify-between rounded bg-white/80 px-2 py-1">
                    <span className="text-slate-600">{k.replace(/_/g, " ")}</span>
                    <span className="font-mono font-semibold">{v}</span>
                  </div>
                ))}
              </dl>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
              <p className="text-xs font-semibold text-slate-900">Verified Skills Extracted ({profile.sanitized_preview.skills.length})</p>
              <div className="mt-2 flex flex-wrap gap-1">
                {profile.sanitized_preview.skills.slice(0, 18).map((s) => (
                  <span key={s} className="rounded bg-white px-2 py-0.5 text-[11px] text-slate-700 ring-1 ring-slate-200">
                    {s}
                  </span>
                ))}
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Step 2: Expectations */}
      <form onSubmit={handleSave} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-sm font-semibold text-slate-900">2. Search Expectations &amp; Guardrails</h2>

        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-xs">
            <span className="font-medium text-slate-700">Target Roles (comma-separated)</span>
            <input value={roles} onChange={(e) => setRoles(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none" />
          </label>
          <label className="block text-xs">
            <span className="font-medium text-slate-700">Locations (comma-separated)</span>
            <input value={locations} onChange={(e) => setLocations(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none" />
          </label>
          <label className="block text-xs">
            <span className="font-medium text-slate-700">Years of Experience</span>
            <input type="number" step="0.5" value={yoe} onChange={(e) => setYoe(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none" />
          </label>
          <label className="block text-xs">
            <span className="font-medium text-slate-700">Notice Period (days)</span>
            <input type="number" value={noticeDays} onChange={(e) => setNoticeDays(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none" />
          </label>
          <label className="block text-xs">
            <span className="font-medium text-slate-700">Included Title Keywords (optional)</span>
            <input value={included} onChange={(e) => setIncluded(e.target.value)} placeholder="e.g. AI, ML, Agentic" className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none" />
          </label>
          <label className="block text-xs">
            <span className="font-medium text-slate-700">Excluded Titles (hard skip)</span>
            <input value={excluded} onChange={(e) => setExcluded(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none" />
          </label>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-800">
            <Lock className="h-3.5 w-3.5 text-emerald-600" /> Local-Only Private Fields (NEVER sent to free-tier LLMs or Google Sheets)
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            <label className="block text-xs">
              <span className="text-slate-600">Current CTC (LPA)</span>
              <input type="number" step="0.5" value={currentCtc} onChange={(e) => setCurrentCtc(e.target.value)} placeholder="Optional" className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none" />
            </label>
            <label className="block text-xs">
              <span className="text-slate-600">Expected CTC (LPA)</span>
              <input type="number" step="0.5" value={expectedCtc} onChange={(e) => setExpectedCtc(e.target.value)} placeholder="Optional" className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none" />
            </label>
          </div>
        </div>

        <div className="grid gap-4 md:grid-cols-4">
          <label className="block text-xs">
            <span className="font-medium text-slate-700">Max Job Age (days)</span>
            <select value={jobAge} onChange={(e) => setJobAge(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs">
              <option value="1">1 day</option>
              <option value="3">3 days</option>
              <option value="7">7 days</option>
              <option value="15">15 days</option>
              <option value="30">30 days</option>
            </select>
          </label>
          <label className="block text-xs">
            <span className="font-medium text-slate-700">YoE Upper Buffer</span>
            <input type="number" step="0.5" value={buffer} onChange={(e) => setBuffer(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs" />
          </label>
          <label className="block text-xs">
            <span className="font-medium text-slate-700">Max JD Reads / Run</span>
            <input type="number" value={maxJds} onChange={(e) => setMaxJds(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs" />
          </label>
          <label className="block text-xs">
            <span className="font-medium text-slate-700">Max SerpApi Calls</span>
            <input type="number" value={maxSerp} onChange={(e) => setMaxSerp(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs" />
          </label>
        </div>

        <div className="flex flex-wrap gap-2">
          {["Remote", "Hybrid", "Work from office"].map((m) => (
            <button
              type="button"
              key={m}
              onClick={() => toggleMode(m)}
              className={`rounded-full px-3 py-1 text-xs font-medium ${
                workModes.includes(m) ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-600"
              }`}
            >
              {m}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-2">
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
          >
            {saving ? "Saving..." : "Save Expectations"}
          </button>
          <button
            type="button"
            onClick={onGoSettings}
            className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Next: Enter API Keys &amp; Google Sheets →
          </button>
        </div>
      </form>
    </div>
  );
}
