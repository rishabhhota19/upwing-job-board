import { useState } from "react";
import {
  AlertTriangle,
  Building2,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  MapPin,
  ShieldCheck,
  ThumbsDown,
  X,
} from "lucide-react";
import type { JobItem, ReasonCode } from "../lib/types";

const REASONS: { code: ReasonCode; label: string }[] = [
  { code: "wrong_role", label: "Wrong role" },
  { code: "too_senior", label: "Too senior" },
  { code: "wrong_location", label: "Wrong location" },
  { code: "agency_spam", label: "Agency / spam" },
  { code: "low_fit", label: "Low skill fit" },
  { code: "excluded_company", label: "Exclude company" },
  { code: "other", label: "Other" },
];

function ScoreRing({ score }: { score: number | null }) {
  const val = score ?? 0;
  const r = 22;
  const c = 2 * Math.PI * r;
  const offset = c * (1 - Math.max(0, Math.min(100, val)) / 100);
  const stroke =
    score === null ? "#cbd5e1" : val > 80 ? "#10b981" : val >= 60 ? "#f59e0b" : "#94a3b8";
  return (
    <div className="relative h-14 w-14 shrink-0 flex items-center justify-center">
      <svg className="h-14 w-14 -rotate-90" viewBox="0 0 56 56">
        <circle cx="28" cy="28" r={r} fill="none" stroke="#e2e8f0" strokeWidth="5" />
        <circle
          cx="28"
          cy="28"
          r={r}
          fill="none"
          stroke={stroke}
          strokeWidth="5"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={offset}
          className="score-ring"
        />
      </svg>
      <span className={`absolute text-sm font-bold ${val > 80 ? "text-emerald-700" : "text-slate-700"}`}>
        {score === null ? "—" : val}
      </span>
    </div>
  );
}

interface Props {
  job: JobItem;
  onApply: (job: JobItem) => Promise<void>;
  onIrrelevant: (job: JobItem, reason: ReasonCode, note: string, blockCompany: boolean) => Promise<void>;
  onStatusChange: (job: JobItem, status: string) => Promise<void>;
}

export function JobCard({ job, onApply, onIrrelevant, onStatusChange }: Props) {
  const [expanded, setExpanded] = useState(false);
  const [showPopover, setShowPopover] = useState(false);
  const [reason, setReason] = useState<ReasonCode>("wrong_role");
  const [note, setNote] = useState("");
  const [blockCo, setBlockCo] = useState(false);
  const [busy, setBusy] = useState(false);

  const isTop = (job.score_total ?? 0) > 80 && job.status !== "irrelevant";
  const bodyExp =
    job.exp_body_min !== null || job.exp_body_max !== null
      ? `JD: ${job.exp_body_min ?? "?"}–${job.exp_body_max ?? "+"} yrs`
      : null;

  const submitIrrelevant = async () => {
    setBusy(true);
    try {
      await onIrrelevant(job, reason, note, blockCo);
      setShowPopover(false);
      setNote("");
      setBlockCo(false);
    } finally {
      setBusy(false);
    }
  };

  return (
    <article
      className={`relative rounded-xl border bg-white p-5 shadow-sm transition hover:shadow-md ${
        isTop ? "border-emerald-200 ring-1 ring-emerald-50" : "border-slate-200"
      } ${job.status === "irrelevant" ? "opacity-70" : ""}`}
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
        <ScoreRing score={job.score_total} />

        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold text-slate-900">{job.title}</h3>
            {isTop && (
              <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-200">
                Top Match &gt;80
              </span>
            )}
            {job.is_new_latest && (
              <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 ring-1 ring-indigo-200">
                NEW
              </span>
            )}
            {job.is_promoted && (
              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-500">
                Promoted
              </span>
            )}
            {job.preference_delta !== null && job.preference_delta !== 0 && (
              <span
                className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                  job.preference_delta > 0 ? "bg-indigo-50 text-indigo-700" : "bg-rose-50 text-rose-700"
                }`}
              >
                Memory {job.preference_delta > 0 ? `+${job.preference_delta}` : job.preference_delta}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">
            <span className="inline-flex items-center gap-1 font-medium text-slate-800">
              <Building2 className="h-3.5 w-3.5 text-slate-400" />
              {job.company}
            </span>
            {job.location_badge && (
              <span className="inline-flex items-center gap-1">
                <MapPin className="h-3.5 w-3.5 text-slate-400" />
                {job.location_badge}
              </span>
            )}
            {(job.exp_badge || bodyExp) && (
              <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-700">
                {job.exp_badge || "—"}
                {bodyExp && <span className="text-slate-500">({bodyExp})</span>}
              </span>
            )}
            {job.salary_text && <span className="font-medium text-slate-700">{job.salary_text}</span>}
            {(job.posted_age_days !== null || job.posted_age_raw) && (
              <span className="inline-flex items-center gap-1 text-slate-500">
                <CalendarClock className="h-3.5 w-3.5" />
                {job.posted_age_days !== null ? `${job.posted_age_days}d ago` : job.posted_age_raw}
              </span>
            )}
          </div>

          {job.location_jd_caveat && (
            <div className="inline-flex items-center gap-1.5 rounded-lg bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800 ring-1 ring-amber-200">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
              <span className="truncate">JD caveat: {job.location_jd_caveat}</span>
            </div>
          )}

          <p className="line-clamp-2 text-xs leading-relaxed text-slate-600">{job.jd_preview || "No JD preview fetched yet."}</p>

          <div className="flex flex-wrap gap-1.5 pt-1">
            {job.matched_skills.slice(0, 6).map((sk) => (
              <span
                key={sk}
                className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700"
              >
                <CheckCircle2 className="h-3 w-3" />
                {sk}
              </span>
            ))}
            {job.missing_skills.slice(0, 3).map((sk) => (
              <span
                key={sk}
                className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] text-slate-500"
                title="Missing from resume"
              >
                + {sk}
              </span>
            ))}
            {job.no_fake_skills_verified && (
              <span className="inline-flex items-center gap-1 rounded-md bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700">
                <ShieldCheck className="h-3 w-3" />
                Grounded
              </span>
            )}
          </div>
        </div>

        <div className="flex shrink-0 flex-row items-center gap-2 sm:flex-col sm:items-end">
          <button
            onClick={() => onApply(job)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-700"
            title="Opens the exact Naukri job page so you can submit manually"
          >
            Apply <ExternalLink className="h-3.5 w-3.5" />
          </button>

          <div className="relative">
            <button
              onClick={() => setShowPopover((s) => !s)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700"
            >
              <ThumbsDown className="h-3.5 w-3.5" />
              Irrelevant
            </button>

            {showPopover && (
              <div className="absolute right-0 top-10 z-30 w-72 rounded-xl border border-slate-200 bg-white p-4 shadow-xl">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-900">Why is this irrelevant?</span>
                  <button onClick={() => setShowPopover(false)} className="text-slate-400 hover:text-slate-600">
                    <X className="h-4 w-4" />
                  </button>
                </div>
                <p className="mb-2.5 text-[11px] text-slate-500">
                  Saved to agent memory so future searches &amp; scores adapt. Editable anytime.
                </p>
                <div className="mb-3 flex flex-wrap gap-1.5">
                  {REASONS.map((r) => (
                    <button
                      key={r.code}
                      onClick={() => setReason(r.code)}
                      className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                        reason === r.code
                          ? "bg-rose-600 text-white"
                          : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                      }`}
                    >
                      {r.label}
                    </button>
                  ))}
                </div>
                <input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="Optional note..."
                  className="mb-2.5 w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
                />
                <label className="mb-3 flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={blockCo}
                    onChange={(e) => setBlockCo(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  Block <strong>{job.company}</strong> in future runs
                </label>
                <button
                  disabled={busy}
                  onClick={submitIrrelevant}
                  className="w-full rounded-lg bg-rose-600 py-1.5 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                >
                  {busy ? "Saving to memory..." : "Mark Irrelevant & Teach Agents"}
                </button>
              </div>
            )}
          </div>

          <select
            value={job.status}
            onChange={(e) => onStatusChange(job, e.target.value)}
            aria-label="Job status"
            className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-700 focus:border-indigo-500 focus:outline-none"
          >
            <option value="shortlisted">Shortlisted</option>
            <option value="archived">Archived</option>
            <option value="discovered">Discovered</option>
            <option value="apply_opened">Apply Opened</option>
            <option value="applied">Applied</option>
            <option value="interview">Interview</option>
            <option value="offer">Offer</option>
            <option value="rejected">Rejected</option>
            <option value="irrelevant">Irrelevant</option>
          </select>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-2.5">
        <button
          onClick={() => setExpanded((e) => !e)}
          className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-800"
        >
          {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          Why this score?
        </button>
        <span className="font-mono text-[10px] text-slate-400">
          {job.job_id} · {job.source}
        </span>
      </div>

      {expanded && (
        <div className="mt-3 grid gap-3 rounded-lg bg-slate-50 p-3.5 text-xs text-slate-700 md:grid-cols-2">
          <div className="space-y-1.5">
            <p className="font-semibold text-slate-900">Rubric Breakdown (Base: {job.score_base ?? "—"})</p>
            {[
              ["Role & Title Fit", job.dimensions.role_title_fit, 20],
              ["Core Skills Overlap", job.dimensions.core_skills_overlap, 35],
              ["Experience Alignment", job.dimensions.experience_alignment, 20],
              ["Location & Mode", job.dimensions.location_mode_fit, 15],
              ["Project Evidence", job.dimensions.project_domain_evidence, 10],
            ].map(([label, val, max]) => (
              <div key={String(label)} className="flex items-center gap-2">
                <span className="w-36 text-[11px] text-slate-600">{label}</span>
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-200">
                  <div
                    className="h-full rounded-full bg-indigo-500"
                    style={{ width: `${Math.min(100, ((Number(val) || 0) / Number(max)) * 100)}%` }}
                  />
                </div>
                <span className="w-10 text-right font-mono text-[11px]">
                  {val ?? 0}/{max}
                </span>
              </div>
            ))}
          </div>
          <div className="space-y-2">
            <div>
              <p className="font-semibold text-slate-900">Resume Evidence Quotes</p>
              {job.evidence_quotes.length ? (
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-slate-600">
                  {job.evidence_quotes.map((q, i) => (
                    <li key={i}>{q}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-[11px] text-slate-400">No quotes recorded.</p>
              )}
            </div>
            {job.risk_flags.length > 0 && (
              <div>
                <p className="font-semibold text-amber-800">Risk &amp; Mismatch Flags</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-amber-700">
                  {job.risk_flags.map((f, i) => (
                    <li key={i}>{f}</li>
                  ))}
                </ul>
              </div>
            )}
            {job.applied_rule_ids.length > 0 && (
              <p className="text-[11px] text-indigo-700">
                <strong>Applied memory rules:</strong> {job.applied_rule_ids.join(", ")}
              </p>
            )}
          </div>
        </div>
      )}
    </article>
  );
}
