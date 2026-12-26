"""Jobs listing, detail view, Apply & Irrelevant feedback loop endpoints."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..db import get_conn, json_loads
from ..events import event_bus
from ..memory.rule_engine import record_feedback_action

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class JobActionPayload(BaseModel):
    action: Literal["apply_opened", "applied", "interview", "offer", "rejected", "irrelevant"]
    reason_code: Optional[Literal["wrong_role", "too_senior", "wrong_location", "agency_spam", "low_fit", "excluded_company", "other"]] = None
    user_note: Optional[str] = None
    block_company: bool = False


def _serialize_job_row(r) -> dict:
    return {
        "job_id": r["job_id"],
        "source": r["source"],
        "title": r["title"],
        "company": r["company"],
        "location_badge": r["location_badge"],
        "location_jd_caveat": r["location_jd_caveat"],
        "exp_badge": r["exp_badge"],
        "exp_title_min": r["exp_title_min"],
        "exp_title_max": r["exp_title_max"],
        "exp_body_min": r["exp_body_min"],
        "exp_body_max": r["exp_body_max"],
        "salary_text": r["salary_text"],
        "posted_age_raw": r["posted_age_raw"],
        "posted_age_days": r["posted_age_days"],
        "is_promoted": bool(r["is_promoted"]),
        "apply_url": r["apply_url"],
        "jd_preview": (r["jd_text"] or "")[:360],
        "status": r["status"],
        "user_notes": r["user_notes"] or "",
        "applied_date": r["applied_date"],
        "sync_pending": bool(r["sync_pending"]),
        "score_total": r["score_total"],
        "score_base": r["score_base"],
        "preference_delta": r["preference_delta"],
        "dimensions": json_loads(r["dimensions_json"], {}),
        "matched_skills": json_loads(r["matched_skills_json"], []),
        "missing_skills": json_loads(r["missing_skills_json"], []),
        "evidence_quotes": json_loads(r["evidence_quotes_json"], []),
        "risk_flags": json_loads(r["risk_flags_json"], []),
        "applied_rule_ids": json_loads(r["applied_rule_ids_json"], []),
        "no_fake_skills_verified": bool(r["no_fake_skills_verified"]) if r["no_fake_skills_verified"] is not None else False,
        "model_used": r["model_used"],
        "first_seen_run_id": r["first_seen_run_id"],
        "updated_at": r["updated_at"],
    }


@router.get("")
def list_jobs(min_score: int = 0, status: str = "", q: str = "", sort: str = "score_desc"):
    with get_conn() as conn:
        latest_run_row = conn.execute("SELECT run_id FROM runs ORDER BY started_at DESC LIMIT 1").fetchone()
        latest_run_id = latest_run_row["run_id"] if latest_run_row else None
        rows = conn.execute(
            """
            SELECT j.*, s.score_base, s.preference_delta, s.score_total,
                   s.dimensions_json, s.matched_skills_json, s.missing_skills_json,
                   s.evidence_quotes_json, s.risk_flags_json, s.applied_rule_ids_json,
                   s.no_fake_skills_verified, s.model_used
            FROM jobs j
            LEFT JOIN job_scores s ON s.score_id = (
                SELECT score_id FROM job_scores js2
                WHERE js2.job_id = j.job_id
                ORDER BY js2.scored_at DESC, js2.score_id DESC
                LIMIT 1
            )
            ORDER BY COALESCE(s.score_total, -1) DESC, COALESCE(j.posted_age_days, 999) ASC, j.updated_at DESC
            """
        ).fetchall()

    items = []
    counts = {"top_80": 0, "latest_run": 0, "all": 0, "apply_opened": 0, "applied": 0, "interview": 0, "irrelevant": 0}
    ql = q.strip().lower()
    for r in rows:
        item = _serialize_job_row(r)
        item["is_new_latest"] = bool(latest_run_id and item["first_seen_run_id"] == latest_run_id)
        st = item["status"]
        sc = item["score_total"]
        counts["all"] += 1
        if item["is_new_latest"]:
            counts["latest_run"] += 1
        if sc is not None and sc > 80 and st != "irrelevant":
            counts["top_80"] += 1
        if st in counts:
            counts[st] += 1

        if status == "top_80":
            if not (sc is not None and sc > 80 and st != "irrelevant"):
                continue
        elif status == "latest_run":
            if not item["is_new_latest"]:
                continue
        elif status and st != status:
            continue
        if min_score > 0 and (sc is None or sc < min_score):
            continue
        if ql and ql not in f"{item['title']} {item['company']} {' '.join(item['matched_skills'])}".lower():
            continue
        items.append(item)

    if sort == "newest":
        items.sort(key=lambda x: (x["posted_age_days"] if x["posted_age_days"] is not None else 999, -(x["score_total"] or 0)))

    return {"items": items, "total": len(items), "counts_by_status": counts}


@router.get("/{job_id}")
def get_job(job_id: str):
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT j.*, s.score_base, s.preference_delta, s.score_total,
                   s.dimensions_json, s.matched_skills_json, s.missing_skills_json,
                   s.evidence_quotes_json, s.risk_flags_json, s.applied_rule_ids_json,
                   s.no_fake_skills_verified, s.model_used
            FROM jobs j
            LEFT JOIN job_scores s ON s.score_id = (
                SELECT score_id FROM job_scores js2
                WHERE js2.job_id = j.job_id
                ORDER BY js2.scored_at DESC, js2.score_id DESC
                LIMIT 1
            )
            WHERE j.job_id = ?
            """,
            (job_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Job not found.")
    data = _serialize_job_row(row)
    data["jd_text"] = row["jd_text"] or ""
    return data


@router.post("/{job_id}/action")
def job_action(job_id: str, payload: JobActionPayload):
    try:
        res = record_feedback_action(
            job_id=job_id,
            action=payload.action,
            reason_code=payload.reason_code,
            user_note=payload.user_note,
            block_company=payload.block_company,
            source="dashboard",
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    event_bus.emit("*", "memory.updated", {
        "memory_snapshot_version": res["memory_snapshot_version"],
        "rule_id": res["rule_created"]["rule_id"] if res.get("rule_created") else None,
        "summary": f"{payload.action} on {job_id}" + (f" ({payload.reason_code})" if payload.reason_code else ""),
    })
    return res
