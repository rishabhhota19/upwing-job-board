"""Internal @tool wrappers shared across the 3 autonomous agents."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from typing import Any, Dict, List, Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ..a2a.router import a2a_router
from ..a2a.schemas import A2AArtifactEnvelope, A2AArtifactPart, A2ATaskEnvelope
from ..db import get_conn, get_memory_version, json_dumps, json_loads, utc_now_iso
from ..events import event_bus
from ..memory.rule_engine import evaluate_preference_rules, record_feedback_action
from ..privacy.pii_redactor import assert_no_pii, redact_obj
from .parsers import check_title_excluded, no_fake_skills_check, sha256_text


def get_sanitized_profile() -> Dict[str, Any]:
    with get_conn() as conn:
        prof = conn.execute("SELECT * FROM profile WHERE user_id='default'").fetchone()
        exp = conn.execute("SELECT * FROM expectations WHERE user_id='default'").fetchone()

    resume = json_loads(prof["resume_sanitized_json"], {}) if prof else {}
    expectations_safe = {}
    if exp:
        # NEVER expose current_ctc_lpa or expected_ctc_lpa to free-tier LLMs!
        expectations_safe = {
            "target_roles": json_loads(exp["target_roles_json"], []),
            "locations": json_loads(exp["locations_json"], []),
            "work_modes": json_loads(exp["work_modes_json"], []),
            "years_experience": exp["years_experience"],
            "yoe_upper_buffer": exp["yoe_upper_buffer"],
            "included_titles": json_loads(exp["included_titles_json"], []),
            "excluded_titles": json_loads(exp["excluded_titles_json"], []),
            "max_job_age_days": exp["max_job_age_days"],
            "max_jd_reads_per_run": exp["max_jd_reads_per_run"],
            "max_serpapi_calls_per_run": exp["max_serpapi_calls_per_run"],
        }
    return {"resume": resume, "expectations": expectations_safe}


@tool("read_sanitized_resume")
def read_sanitized_resume() -> str:
    """Return the PII-stripped resume JSON and non-private expectations (NO email, phone, address, or CTC)."""
    data = get_sanitized_profile()
    if not data["resume"]:
        return json.dumps({"ok": False, "error": "No resume uploaded yet. Complete Onboarding first."})
    if not data["resume"].get("pii_redacted"):
        return json.dumps({"ok": False, "error": "Resume is not marked pii_redacted=true."})
    payload = json.dumps({"ok": True, "tool": "read_sanitized_resume", "data": data}, ensure_ascii=False)
    assert_no_pii(payload)
    return payload


@tool("recall_user_preferences")
def recall_user_preferences() -> str:
    """Recall active learned preference rules, dismissed job IDs, and positive signals from memory."""
    with get_conn() as conn:
        rules = [
            dict(r) for r in conn.execute(
                "SELECT rule_id, rule_type, pattern, delta, confidence, triggered_count FROM learned_rules WHERE enabled=1 ORDER BY triggered_count DESC, updated_at DESC"
            ).fetchall()
        ]
        dismissed = [
            r["job_id"] for r in conn.execute(
                "SELECT job_id FROM jobs WHERE status='irrelevant' ORDER BY updated_at DESC LIMIT 200"
            ).fetchall()
        ]
        applied = [
            r["job_id"] for r in conn.execute(
                "SELECT job_id FROM jobs WHERE status IN ('apply_opened','applied','interview','offer','rejected') ORDER BY updated_at DESC LIMIT 200"
            ).fetchall()
        ]
        blocked_cos = [
            r["pattern"] for r in conn.execute(
                "SELECT pattern FROM learned_rules WHERE enabled=1 AND rule_type='company_block' AND delta <= -20"
            ).fetchall()
        ]
        ver = get_memory_version(conn)
    return json.dumps({
        "ok": True,
        "tool": "recall_user_preferences",
        "data": {
            "memory_snapshot_version": ver,
            "active_rules": rules,
            "dismissed_job_ids": dismissed,
            "already_tracked_job_ids": applied,
            "blocked_companies": blocked_cos,
        },
    }, ensure_ascii=False)


class DedupCheckInput(BaseModel):
    job_ids: List[str] = Field(default_factory=list)


@tool("check_job_dedup", args_schema=DedupCheckInput)
def check_job_dedup(job_ids: List[str]) -> str:
    """Check which candidate job_ids should be skipped (already dismissed, applied, rejected, or excluded company)."""
    if not job_ids:
        return json.dumps({"ok": True, "skip_ids": [], "keep_ids": []})
    placeholders = ",".join("?" for _ in job_ids)
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT job_id, status FROM jobs WHERE job_id IN ({placeholders})",
            job_ids,
        ).fetchall()
    existing_status = {r["job_id"]: r["status"] for r in rows}
    skip_statuses = {"irrelevant", "apply_opened", "applied", "interview", "offer", "rejected"}
    skip_ids = [jid for jid in job_ids if existing_status.get(jid) in skip_statuses]
    keep_ids = [jid for jid in job_ids if jid not in skip_ids]
    return json.dumps({"ok": True, "skip_ids": skip_ids, "keep_ids": keep_ids, "existing_status": existing_status})


def upsert_raw_jobs(run_id: str, jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Persist newly discovered raw jobs and JDs into SQLite; strictly obey included/excluded titles."""
    prof = get_sanitized_profile()
    excluded_titles = prof["expectations"].get("excluded_titles", [])
    included_titles = [t.strip().lower() for t in (prof["expectations"].get("included_titles") or []) if str(t).strip()]
    now = utc_now_iso()
    saved: List[Dict[str, Any]] = []
    with get_conn() as conn:
        for j in jobs:
            jid = j.get("job_id")
            if not jid or not j.get("apply_url"):
                continue
            if check_title_excluded(j.get("title", ""), excluded_titles):
                continue
            if included_titles and not any(t in (j.get("title") or "").lower() for t in included_titles):
                continue
            existing = conn.execute("SELECT status, jd_text FROM jobs WHERE job_id=?", (jid,)).fetchone()
            if existing and existing["status"] in ("irrelevant", "apply_opened", "applied", "interview", "offer", "rejected"):
                continue
            jd_text = j.get("jd_text") or (existing["jd_text"] if existing else "") or j.get("snippet", "")
            status = existing["status"] if existing else ("jd_fetched" if len(jd_text) > 200 else "discovered")
            conn.execute(
                """
                INSERT INTO jobs(
                    job_id, source, title, company, company_norm, location_badge, location_jd_caveat,
                    exp_badge, exp_title_min, exp_title_max, exp_body_min, exp_body_max,
                    salary_text, posted_age_raw, posted_age_days, is_promoted, apply_url,
                    jd_text, jd_hash, status, first_seen_run_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    jd_text=CASE WHEN length(excluded.jd_text) > length(COALESCE(jobs.jd_text,'')) THEN excluded.jd_text ELSE jobs.jd_text END,
                    location_jd_caveat=COALESCE(excluded.location_jd_caveat, jobs.location_jd_caveat),
                    exp_body_min=COALESCE(excluded.exp_body_min, jobs.exp_body_min),
                    exp_body_max=COALESCE(excluded.exp_body_max, jobs.exp_body_max),
                    status=CASE WHEN jobs.status IN ('discovered','jd_fetched') THEN excluded.status ELSE jobs.status END,
                    updated_at=excluded.updated_at
                """,
                (
                    jid, j.get("source", "playwright"), j.get("title", "Untitled"),
                    j.get("company", "Unknown"), j.get("company_norm", "unknown"),
                    j.get("location_badge", ""), j.get("location_jd_caveat"),
                    j.get("exp_badge", ""), j.get("exp_title_min"), j.get("exp_title_max"),
                    j.get("exp_body_min"), j.get("exp_body_max"),
                    j.get("salary_text", ""), j.get("posted_age_raw", ""),
                    j.get("posted_age_days"), 1 if j.get("is_promoted") else 0,
                    j["apply_url"], jd_text, sha256_text(jd_text), status,
                    run_id, now, now,
                ),
            )
            saved.append({**j, "jd_text": jd_text})
        conn.execute("UPDATE runs SET jobs_discovered = jobs_discovered + ? WHERE run_id=?", (len(saved), run_id))
    return saved


def persist_verified_scores(run_id: str, raw_scores: List[Dict[str, Any]], model_used: str) -> Dict[str, Any]:
    """Deterministically enforce no_fake_skills, bounded preference delta, and persist scores."""
    prof = get_sanitized_profile()
    resume_text = prof["resume"].get("sanitized_text", "")
    now = utc_now_iso()
    persisted: List[Dict[str, Any]] = []
    fake_skills_caught: List[Dict[str, Any]] = []

    with get_conn() as conn:
        exp_local = conn.execute("SELECT years_experience, yoe_upper_buffer, expected_ctc_lpa, notice_period_days FROM expectations WHERE user_id='default'").fetchone()
        for item in raw_scores:
            jid = item["job_id"]
            job_row = conn.execute("SELECT * FROM jobs WHERE job_id=?", (jid,)).fetchone()
            if not job_row:
                continue
            dims = item.get("dimension_scores", {})
            score_base = sum(int(dims.get(k, 0)) for k in ("role_title_fit", "core_skills_overlap", "experience_alignment", "location_mode_fit", "project_domain_evidence"))
            score_base = max(0, min(100, score_base))

            # Deterministic no_fake_skills validator
            verified, rejected = no_fake_skills_check(item.get("matched_skills", []), resume_text)
            missing = list(item.get("missing_skills", []))
            if rejected:
                fake_skills_caught.append({"job_id": jid, "rejected": rejected})
                for rsk in rejected:
                    if rsk not in missing:
                        missing.append(rsk)

            pref_delta, applied_rules, hard_block = evaluate_preference_rules(dict(job_row))
            risk_flags = list(item.get("jd_risk_flags", []))

            # Local-only preference enforcement (CTC & notice period NEVER sent to any LLM!)
            if exp_local:
                target_yoe = float(exp_local["years_experience"] or 0)
                buf = float(exp_local["yoe_upper_buffer"] if exp_local["yoe_upper_buffer"] is not None else 1.5)
                jd_min = job_row["exp_body_min"] if job_row["exp_body_min"] is not None else job_row["exp_title_min"]
                if jd_min is not None and jd_min > target_yoe + buf:
                    risk_flags.append(f"Over YoE preference: JD requires {jd_min:g}+ yrs (target {target_yoe:g}+{buf:g})")
                    pref_delta = max(-20, pref_delta - 10)
                if exp_local["notice_period_days"] and int(exp_local["notice_period_days"]) > 15:
                    if "immediate joiner" in (job_row["jd_text"] or "").lower():
                        risk_flags.append(f"Notice conflict: JD asks immediate joiner (profile: {exp_local['notice_period_days']}d)")
                if exp_local["expected_ctc_lpa"] is not None and job_row["salary_text"]:
                    import re as _re
                    m_sal = _re.findall(r"(\d+(?:\.\d+)?)", str(job_row["salary_text"]))
                    if m_sal and any(tok in str(job_row["salary_text"]).lower() for tok in ("lac", "lakh", "lpa")):
                        sal_max = max(float(x) for x in m_sal)
                        if 0 < sal_max < float(exp_local["expected_ctc_lpa"]):
                            risk_flags.append("Listed salary max below expected CTC (local-only check)")

            if hard_block:
                score_total = 0
            else:
                score_total = max(0, min(100, score_base + pref_delta))

            if job_row["location_jd_caveat"] and not any("location" in f.lower() or "relocat" in f.lower() or "preferred" in f.lower() for f in risk_flags):
                risk_flags.append(f"JD location caveat: {job_row['location_jd_caveat']}")
            if rejected:
                risk_flags.append(f"Validator stripped ungrounded skills: {', '.join(rejected)}")

            conn.execute(
                """
                INSERT INTO job_scores(
                    job_id, run_id, score_base, preference_delta, score_total,
                    dimensions_json, matched_skills_json, missing_skills_json,
                    evidence_quotes_json, risk_flags_json, applied_rule_ids_json,
                    no_fake_skills_verified, model_used, scored_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    jid, run_id, score_base, pref_delta, score_total,
                    json_dumps(dims), json_dumps(verified), json_dumps(missing),
                    json_dumps(item.get("resume_evidence_quotes", [])),
                    json_dumps(risk_flags), json_dumps(applied_rules), model_used, now,
                ),
            )
            new_status = "shortlisted" if score_total > 80 else "archived"
            conn.execute(
                "UPDATE jobs SET status=CASE WHEN status IN ('discovered','jd_fetched','scored','shortlisted','archived') THEN ? ELSE status END, updated_at=?, sync_pending=1 WHERE job_id=?",
                (new_status, now, jid),
            )
            row_out = {
                "job_id": jid,
                "score_total": score_total,
                "score_base": score_base,
                "preference_delta": pref_delta,
                "dimension_scores": dims,
                "matched_skills_verified": verified,
                "missing_skills_gap": missing,
                "resume_evidence_quotes": item.get("resume_evidence_quotes", []),
                "jd_risk_flags": risk_flags,
                "applied_memory_rules": applied_rules,
                "no_fake_skills_verified": True,
                "shortlist_eligible": score_total > 80,
            }
            persisted.append(row_out)
            event_bus.emit(run_id, "job.scored", {
                "job_id": jid,
                "score_total": score_total,
                "shortlist": score_total > 80,
            })

        top_count = sum(1 for x in persisted if x["shortlist_eligible"])
        conn.execute(
            "UPDATE runs SET jobs_scored = jobs_scored + ?, top_matches_count = top_matches_count + ? WHERE run_id=?",
            (len(persisted), top_count, run_id),
        )

    return {"scored_jobs": persisted, "fake_skills_caught": fake_skills_caught, "top_matches_count": sum(1 for x in persisted if x["shortlist_eligible"])}


def generate_naukri_optimizer_snapshot(run_id: str) -> Dict[str, Any]:
    """Generate resume-grounded Naukri Optimizer suggestions (zero fabricated skills!)."""
    prof = get_sanitized_profile()
    resume = prof["resume"]
    skills = resume.get("skills", [])
    roles = prof["expectations"].get("target_roles", [])
    yoe = prof["expectations"].get("years_experience", resume.get("years_experience_estimate") or 0)

    with get_conn() as conn:
        rows = conn.execute(
            "SELECT missing_skills_json, matched_skills_json FROM job_scores WHERE score_total >= 65 ORDER BY scored_at DESC LIMIT 40"
        ).fetchall()

    gap_counts: Counter = Counter()
    match_counts: Counter = Counter()
    for r in rows:
        for sk in json_loads(r["missing_skills_json"], []):
            gap_counts[sk] += 1
        for sk in json_loads(r["matched_skills_json"], []):
            match_counts[sk] += 1

    primary_role = roles[0] if roles else "AI / ML Engineer"
    top_verified = [s for s, _ in match_counts.most_common(12)] or skills[:12]
    # Strictly confirm every headline skill exists on the resume
    top_verified, _ = no_fake_skills_check(top_verified, resume.get("sanitized_text", ""))
    if not top_verified:
        top_verified = skills[:10]

    s1 = ", ".join(top_verified[:4]) if top_verified else "Python, ML, APIs"
    headlines = [
        f"{primary_role} | {yoe:g}+ Yrs | {s1}",
        f"{primary_role} specializing in {s1} | Building Production AI Systems",
        f"Hands-on {primary_role} ({s1}) | Immediate Impact on Applied Projects",
    ]
    summary_suggestions = [
        f"Lead your Naukri summary with verified keywords appearing most in strong matches: {', '.join(top_verified[:6]) or 'your top resume skills'}.",
        "Quantify project impact (latency, accuracy, throughput, or cost savings) using metrics already on your resume.",
        "Keep exact role title variants in your Naukri Key Skills (without inflating years or listing unlearned tools).",
    ]
    recurring_gaps = [{"skill": k, "count": v, "note": "Add ONLY if you have real hands-on experience"} for k, v in gap_counts.most_common(10)]

    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO naukri_optimizer_snapshots(run_id, headline_options_json, verified_key_skills_json, summary_suggestions_json, recurring_jd_gaps_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, json_dumps(headlines), json_dumps(top_verified), json_dumps(summary_suggestions), json_dumps(recurring_gaps), now),
        )
    return {
        "run_id": run_id,
        "headline_options": headlines,
        "verified_key_skills": top_verified,
        "summary_suggestions": summary_suggestions,
        "recurring_jd_gaps": recurring_gaps,
        "created_at": now,
    }


class UpdateOptimizerInput(BaseModel):
    run_id: str


@tool("update_naukri_optimizer", args_schema=UpdateOptimizerInput)
def update_naukri_optimizer(run_id: str) -> str:
    """Update the Naukri Optimizer snapshot using ONLY verified resume skills and recurring high-score JD gaps."""
    snap = generate_naukri_optimizer_snapshot(run_id)
    return json.dumps({"ok": True, "tool": "update_naukri_optimizer", "data": snap}, ensure_ascii=False)


class RefreshDashboardInput(BaseModel):
    run_id: str
    discovered: int = 0
    scored: int = 0
    shortlisted: int = 0


@tool("refresh_dashboard_snapshot", args_schema=RefreshDashboardInput)
def refresh_dashboard_snapshot(run_id: str, discovered: int = 0, scored: int = 0, shortlisted: int = 0) -> str:
    """Mark the run completed and broadcast SSE run.completed to refresh the local dashboard."""
    now = utc_now_iso()
    with get_conn() as conn:
        row = conn.execute("SELECT jobs_discovered, jobs_scored, top_matches_count FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row:
            discovered = discovered or row["jobs_discovered"]
            scored = scored or row["jobs_scored"]
            shortlisted = shortlisted or row["top_matches_count"]
        conn.execute(
            "UPDATE runs SET status='completed', finished_at=? WHERE run_id=?",
            (now, run_id),
        )
    event_bus.emit(run_id, "run.completed", {
        "run_id": run_id,
        "discovered": discovered,
        "scored": scored,
        "shortlisted": shortlisted,
    })
    return json.dumps({"ok": True, "tool": "refresh_dashboard_snapshot", "data": {"run_id": run_id, "shortlisted": shortlisted}})


class RecordFeedbackInput(BaseModel):
    job_id: str
    action: str
    reason_code: Optional[str] = None
    user_note: Optional[str] = None


@tool("record_user_feedback", args_schema=RecordFeedbackInput)
def record_user_feedback(job_id: str, action: str, reason_code: Optional[str] = None, user_note: Optional[str] = None) -> str:
    """Log user feedback (apply_opened / irrelevant) and update preference memory rules."""
    res = record_feedback_action(job_id=job_id, action=action, reason_code=reason_code, user_note=user_note)
    return json.dumps(res, ensure_ascii=False)


class DispatchA2AInput(BaseModel):
    context_id: str
    trace_id: str
    parent_task_id: str
    from_agent: str
    to_agent: str
    skill_id: str
    artifact_type: str
    artifact_data: Dict[str, Any]


@tool("dispatch_a2a_task", args_schema=DispatchA2AInput)
def dispatch_a2a_task(
    context_id: str,
    trace_id: str,
    parent_task_id: str,
    from_agent: str,
    to_agent: str,
    skill_id: str,
    artifact_type: str,
    artifact_data: Dict[str, Any],
) -> str:
    """Persist a PII-redacted A2A Artifact and enqueue an A2A Task Envelope for another agent."""
    safe_data, _ = redact_obj(artifact_data, strip_ctc=True)
    mem_ver = get_memory_version()
    art = A2AArtifactEnvelope(
        task_id=parent_task_id,
        context_id=context_id,
        producer_agent=from_agent,
        artifact_type=artifact_type,  # type: ignore[arg-type]
        parts=[A2AArtifactPart(kind="data", mime_type="application/json", content=safe_data)],
        provenance={"memory_snapshot_version": mem_ver},
    )
    a2a_router.save_artifact(art)
    task = A2ATaskEnvelope(
        context_id=context_id,
        trace_id=trace_id,
        parent_task_id=parent_task_id,
        from_agent=from_agent,
        to_agent=to_agent,
        skill_id=skill_id,
        memory_snapshot_version=mem_ver,
        input_artifact_ids=[art.artifact_id],
        payload={"artifact_type": artifact_type},
    )
    saved_task, created = a2a_router.enqueue_task(task)
    event_bus.emit(context_id, "tool.call", {
        "agent_id": from_agent,
        "tool": "dispatch_a2a_task",
        "status": "ok",
        "summary": f"Dispatched {artifact_type} -> {to_agent} (task={saved_task.task_id}, new={created})",
    })
    return json.dumps({
        "ok": True,
        "tool": "dispatch_a2a_task",
        "task_id": saved_task.task_id,
        "artifact_id": art.artifact_id,
        "to_agent": to_agent,
        "created_new": created,
    })
