import { useEffect, useState } from "react";
import { Bot, Brain, RotateCcw, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import type { AgentCard, LearnedRule } from "../lib/types";

export function MemoryPage() {
  const [version, setVersion] = useState(1);
  const [rules, setRules] = useState<LearnedRule[]>([]);
  const [dismissed, setDismissed] = useState<Array<{ job_id: string; title: string; company: string; updated_at: string }>>([]);
  const [cards, setCards] = useState<AgentCard[]>([]);

  const load = async () => {
    const [m, a] = await Promise.all([api.getMemory(), api.getA2AAgents()]);
    setVersion(m.memory_snapshot_version);
    setRules(m.rules);
    setDismissed(m.dismissed_jobs);
    setCards(a.agents);
  };

  useEffect(() => {
    load();
  }, []);

  const toggleRule = async (r: LearnedRule) => {
    await api.patchRule(r.rule_id, { enabled: !r.enabled });
    await load();
  };

  const updateDelta = async (r: LearnedRule, delta: number) => {
    await api.patchRule(r.rule_id, { delta });
    await load();
  };

  const deleteRule = async (id: string) => {
    await api.deleteRule(id);
    await load();
  };

  const restore = async (jobId: string) => {
    await api.restoreDismissed(jobId);
    await load();
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Agent Memory &amp; Feedback Rules</h1>
          <p className="mt-1 text-sm text-slate-600">
            Every click on <strong>Irrelevant</strong> or <strong>Apply</strong> updates these transparent rules across all 3 agents. Edit or delete anytime.
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700 ring-1 ring-indigo-200">
          <Brain className="h-3.5 w-3.5" /> Memory Snapshot v{version}
        </span>
      </div>

      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-100 px-5 py-3.5">
          <h2 className="text-sm font-semibold text-slate-900">Learned Rules ({rules.length})</h2>
        </div>
        {rules.length === 0 ? (
          <p className="p-6 text-center text-xs text-slate-400">
            No learned rules yet. Mark a job Irrelevant (or Apply) on the Job Board to start training your local memory loop.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-[11px] uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Active</th>
                  <th className="px-4 py-2.5">Type</th>
                  <th className="px-4 py-2.5">Pattern</th>
                  <th className="px-4 py-2.5">Score Δ</th>
                  <th className="px-4 py-2.5">Confidence</th>
                  <th className="px-4 py-2.5">Hits</th>
                  <th className="px-4 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rules.map((r) => (
                  <tr key={r.rule_id} className={!r.enabled ? "opacity-50" : ""}>
                    <td className="px-4 py-2.5">
                      <input type="checkbox" checked={r.enabled} onChange={() => toggleRule(r)} className="rounded border-slate-300" />
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-slate-600">{r.rule_type}</td>
                    <td className="px-4 py-2.5 font-medium text-slate-900">{r.pattern}</td>
                    <td className="px-4 py-2.5">
                      <input
                        type="number"
                        min={-20}
                        max={20}
                        defaultValue={r.delta}
                        onBlur={(e) => {
                          const v = Number(e.target.value);
                          if (!Number.isNaN(v) && v !== r.delta) updateDelta(r, Math.max(-20, Math.min(20, v)));
                        }}
                        className="w-16 rounded border border-slate-200 px-1.5 py-0.5 font-mono text-xs"
                      />
                    </td>
                    <td className="px-4 py-2.5 font-mono">{r.confidence.toFixed(2)}</td>
                    <td className="px-4 py-2.5 font-mono">{r.triggered_count}</td>
                    <td className="px-4 py-2.5 text-right">
                      <button onClick={() => deleteRule(r.rule_id)} className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600" title="Delete rule">
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold text-slate-900">Dismissed Jobs ({dismissed.length})</h2>
        {dismissed.length === 0 ? (
          <p className="mt-2 text-xs text-slate-400">No dismissed jobs yet.</p>
        ) : (
          <div className="mt-3 divide-y divide-slate-100">
            {dismissed.map((d) => (
              <div key={d.job_id} className="flex items-center justify-between py-2 text-xs">
                <div>
                  <span className="font-medium text-slate-800">{d.title}</span>
                  <span className="ml-2 text-slate-500">· {d.company}</span>
                </div>
                <button
                  onClick={() => restore(d.job_id)}
                  className="inline-flex items-center gap-1 rounded border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                >
                  <RotateCcw className="h-3 w-3" /> Restore
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <Bot className="h-4 w-4 text-indigo-600" /> Registered A2A Agent Cards ({cards.length})
        </h2>
        <div className="grid gap-4 md:grid-cols-3">
          {cards.map((c) => (
            <div key={c.agent_id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[11px] font-semibold text-indigo-600">{c.agent_id}</span>
                <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                  {c.runtime.framework} {c.runtime.version}
                </span>
              </div>
              <h3 className="mt-1 text-sm font-semibold text-slate-900">{c.name}</h3>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-600">{c.description}</p>
              <p className="mt-2 font-mono text-[10px] text-slate-400">{c.tools.length} tools registered</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
