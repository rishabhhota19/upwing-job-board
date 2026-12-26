import { useState } from "react";
import { CheckCircle2, KeyRound, Loader2, Lock, Mail, Send, ShieldCheck, UserPlus, X } from "lucide-react";
import { api } from "../lib/api";

type RoleType = "Recruiter / HR" | "Hiring Manager" | "Founder / CTO" | "Engineer / Peer" | "Other";

const ROLE_OPTIONS: RoleType[] = [
  "Recruiter / HR",
  "Hiring Manager",
  "Founder / CTO",
  "Engineer / Peer",
  "Other",
];

const REASON_OPTIONS = [
  "Hiring for an AI / ML role",
  "Evaluating your portfolio",
  "Interested in collaboration",
  "Exploring the architecture",
];

interface Props {
  passwordConfigured: boolean;
  onUnlocked: () => Promise<void>;
}

export function AccessGate({ passwordConfigured, onUnlocked }: Props) {
  const [password, setPassword] = useState("");
  const [unlockBusy, setUnlockBusy] = useState(false);
  const [unlockErr, setUnlockErr] = useState<string | null>(null);

  const [showReq, setShowReq] = useState(false);
  const [roleType, setRoleType] = useState<RoleType>("Recruiter / HR");
  const [reason, setReason] = useState(REASON_OPTIONS[0]);
  const [name, setName] = useState("");
  const [company, setCompany] = useState("");
  const [email, setEmail] = useState("");
  const [note, setNote] = useState("");
  const [reqBusy, setReqBusy] = useState(false);
  const [reqErr, setReqErr] = useState<string | null>(null);
  const [reqDone, setReqDone] = useState<{ message: string; email_sent: boolean; mailto_url: string } | null>(null);

  const handleUnlock = async (e: React.FormEvent) => {
    e.preventDefault();
    setUnlockBusy(true);
    setUnlockErr(null);
    try {
      await api.unlock(password);
      await onUnlocked();
    } catch (err) {
      setUnlockErr(err instanceof Error ? err.message : "Incorrect password.");
    } finally {
      setUnlockBusy(false);
    }
  };

  const handleRequestSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setReqBusy(true);
    setReqErr(null);
    try {
      const res = await api.requestAccess({
        name: name.trim(),
        email: email.trim(),
        company: company.trim(),
        role_type: roleType,
        reason,
        note: note.trim(),
      });
      setReqDone(res);
    } catch (err) {
      setReqErr(err instanceof Error ? err.message : "Could not send request.");
    } finally {
      setReqBusy(false);
    }
  };

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden bg-[#0B1120] p-5">
      {/* Subtle radial glow background */}
      <div className="pointer-events-none absolute -left-32 -top-32 h-96 w-96 rounded-full bg-indigo-600/20 blur-3xl" />
      <div className="pointer-events-none absolute -bottom-32 -right-32 h-96 w-96 rounded-full bg-emerald-500/15 blur-3xl" />

      <div className="relative z-10 w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/90 p-7 shadow-2xl backdrop-blur">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500 text-lg font-extrabold text-slate-950">
            U
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight text-white">UPwing Board</h1>
            <p className="text-xs text-slate-400">Private Multi-Agent Job Search OS</p>
          </div>
        </div>

        <div className="mt-5 flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-[11px] text-slate-300">
          <Lock className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
          <span>Protected live showcase — enter your access password or request one in 10 seconds.</span>
        </div>

        <form onSubmit={handleUnlock} className="mt-5 space-y-3">
          <label className="block text-xs font-medium text-slate-300">
            Access Password
            <div className="relative mt-1.5">
              <KeyRound className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={passwordConfigured ? "Enter access password" : "Owner hasn't set password yet"}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 py-2.5 pl-9 pr-3 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
              />
            </div>
          </label>

          {unlockErr && (
            <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {unlockErr}
            </p>
          )}

          <button
            type="submit"
            disabled={unlockBusy || !passwordConfigured}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-emerald-500 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
          >
            {unlockBusy && <Loader2 className="h-4 w-4 animate-spin" />}
            Enter UPwing
          </button>
        </form>

        <div className="my-5 flex items-center gap-3 text-[11px] text-slate-500">
          <div className="h-px flex-1 bg-slate-800" />
          <span>Don&apos;t have a password?</span>
          <div className="h-px flex-1 bg-slate-800" />
        </div>

        <button
          type="button"
          onClick={() => {
            setReqDone(null);
            setReqErr(null);
            setShowReq(true);
          }}
          className="flex w-full items-center justify-center gap-2 rounded-lg border border-indigo-500/40 bg-indigo-500/10 py-2.5 text-xs font-semibold text-indigo-300 transition hover:bg-indigo-500/20"
        >
          <UserPlus className="h-4 w-4" />
          Request Access (Quick Email to Rishabh)
        </button>

        <p className="mt-5 flex items-center justify-center gap-1.5 text-[10px] text-slate-500">
          <ShieldCheck className="h-3.5 w-3.5 text-emerald-500" />
          Zero personal resume data · Zero auto-apply · Encrypted session
        </p>
      </div>

      {/* Quick-Click Request Access Modal */}
      {showReq && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between">
              <div>
                <h2 className="text-base font-bold text-slate-900">Request Access</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Quick-click who you are &amp; your company — Rishabh will email you the password.
                </p>
              </div>
              <button
                onClick={() => setShowReq(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {reqDone ? (
              <div className="mt-5 space-y-4 text-center">
                <CheckCircle2 className="mx-auto h-10 w-10 text-emerald-500" />
                <div>
                  <p className="text-sm font-semibold text-slate-900">
                    {reqDone.email_sent ? "Email Sent to Rishabh!" : "Request Saved!"}
                  </p>
                  <p className="mt-1 text-xs text-slate-600">{reqDone.message}</p>
                </div>
                {!reqDone.email_sent && (
                  <a
                    href={reqDone.mailto_url}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
                  >
                    <Mail className="h-3.5 w-3.5" /> Open Email App to Send
                  </a>
                )}
                <button
                  onClick={() => setShowReq(false)}
                  className="block w-full rounded-lg border border-slate-200 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Back to Login
                </button>
              </div>
            ) : (
              <form onSubmit={handleRequestSubmit} className="mt-4 space-y-3.5">
                <div>
                  <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                    1. Who are you?
                  </span>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {ROLE_OPTIONS.map((r) => (
                      <button
                        type="button"
                        key={r}
                        onClick={() => setRoleType(r)}
                        className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                          roleType === r
                            ? "bg-indigo-600 text-white shadow-sm"
                            : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                        }`}
                      >
                        {r}
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                    2. Why do you need access?
                  </span>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {REASON_OPTIONS.map((opt) => (
                      <button
                        type="button"
                        key={opt}
                        onClick={() => setReason(opt)}
                        className={`rounded-full px-3 py-1 text-[11px] font-medium transition ${
                          reason === opt
                            ? "bg-emerald-600 text-white shadow-sm"
                            : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                        }`}
                      >
                        {opt}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2.5">
                  <label className="block text-xs">
                    <span className="font-medium text-slate-700">Your Name *</span>
                    <input
                      required
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="e.g. Priya Sharma"
                      className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
                    />
                  </label>
                  <label className="block text-xs">
                    <span className="font-medium text-slate-700">Company *</span>
                    <input
                      required
                      value={company}
                      onChange={(e) => setCompany(e.target.value)}
                      placeholder="e.g. Acme AI"
                      className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
                    />
                  </label>
                </div>

                <label className="block text-xs">
                  <span className="font-medium text-slate-700">Your Email (to receive the password) *</span>
                  <input
                    required
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@company.com"
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                </label>

                <label className="block text-xs">
                  <span className="font-medium text-slate-700">Quick Note (optional)</span>
                  <input
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="Role link or brief note..."
                    className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
                  />
                </label>

                {reqErr && (
                  <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                    {reqErr}
                  </p>
                )}

                <button
                  type="submit"
                  disabled={reqBusy}
                  className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 py-2.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {reqBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                  {reqBusy ? "Sending request..." : "Send Email Request"}
                </button>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
