import { useEffect, useState } from "react";
import { Check, Copy, RefreshCw, Sparkles } from "lucide-react";
import { api } from "../lib/api";
import type { OptimizerSnapshot } from "../lib/types";

export function OptimizerPage() {
  const [snap, setSnap] = useState<OptimizerSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);

  const load = async () => {
    const res = await api.getOptimizer();
    setSnap(res.snapshot);
  };

  useEffect(() => {
    load();
  }, []);

  const refresh = async () => {
    setBusy(true);
    try {
      const res = await api.refreshOptimizer();
      setSnap(res.snapshot);
    } finally {
      setBusy(false);
    }
  };

  const copy = (txt: string, idx: number) => {
    navigator.clipboard.writeText(txt);
    setCopiedIdx(idx);
    setTimeout(() => setCopiedIdx(null), 1500);
  };

  const maxGap = Math.max(1, ...(snap?.recurring_jd_gaps.map((g) => g.count) || [1]));

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Naukri Profile Optimizer</h1>
          <p className="mt-1 text-sm text-slate-600">
            Strictly grounded in your uploaded resume — zero fabricated skills.
          </p>
        </div>
        <button
          onClick={refresh}
          disabled={busy}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
          Regenerate Snapshot
        </button>
      </div>

      {!snap ? (
        <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
          No optimizer snapshot yet. Upload your resume and click <strong>Regenerate Snapshot</strong> (or run a Job Search).
        </div>
      ) : (
        <>
          <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Sparkles className="h-4 w-4 text-indigo-600" /> Headline Options
            </h2>
            <div className="mt-3 space-y-2.5">
              {snap.headline_options.map((h, i) => (
                <div key={i} className="flex items-center justify-between gap-3 rounded-lg bg-slate-50 px-3.5 py-2.5">
                  <span className="text-xs font-medium text-slate-800">{h}</span>
                  <button
                    onClick={() => copy(h, i)}
                    className="inline-flex shrink-0 items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:text-indigo-600"
                  >
                    {copiedIdx === i ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                    {copiedIdx === i ? "Copied" : "Copy"}
                  </button>
                </div>
              ))}
            </div>
          </section>

          <section className="grid gap-5 md:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-sm font-semibold text-slate-900">Verified Key Skills (On Your Resume)</h2>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {snap.verified_key_skills.map((s) => (
                  <span key={s} className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 ring-1 ring-emerald-200">
                    {s}
                  </span>
                ))}
              </div>
              <h3 className="mt-5 text-xs font-semibold text-slate-900">Summary Suggestions</h3>
              <ul className="mt-2 list-disc space-y-1.5 pl-4 text-xs text-slate-600">
                {snap.summary_suggestions.map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ul>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
              <h2 className="text-sm font-semibold text-slate-900">Recurring JD Skill Gaps</h2>
              <p className="mt-1 text-[11px] text-amber-700">
                Add to Naukri <strong>only</strong> if you genuinely have hands-on experience.
              </p>
              <div className="mt-3 space-y-2.5">
                {snap.recurring_jd_gaps.length === 0 ? (
                  <p className="text-xs text-slate-400">No recurring gaps yet — run a job search to analyze JDs.</p>
                ) : (
                  snap.recurring_jd_gaps.map((g) => (
                    <div key={g.skill}>
                      <div className="mb-1 flex justify-between text-xs">
                        <span className="font-medium text-slate-700">{g.skill}</span>
                        <span className="font-mono text-slate-500">{g.count} JDs</span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                        <div className="h-full rounded-full bg-amber-500" style={{ width: `${(g.count / maxGap) * 100}%` }} />
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
