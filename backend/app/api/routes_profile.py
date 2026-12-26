"""Profile & Expectations endpoints (one-time resume upload + PII firewall preview)."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from ..db import get_conn, json_dumps, json_loads, utc_now_iso
from ..privacy.resume_parser import parse_resume

router = APIRouter(prefix="/api/profile", tags=["profile"])


class ExpectationsPayload(BaseModel):
    target_roles: List[str] = Field(default_factory=lambda: ["AI Engineer"])
    locations: List[str] = Field(default_factory=lambda: ["Bengaluru"])
    work_modes: List[str] = Field(default_factory=lambda: ["Remote", "Hybrid", "Work from office"])
    years_experience: float = Field(default=2.0, ge=0, le=35)
    yoe_upper_buffer: float = Field(default=1.5, ge=0, le=10)
    current_ctc_lpa: Optional[float] = Field(default=None, ge=0, le=500)
    expected_ctc_lpa: Optional[float] = Field(default=None, ge=0, le=500)
    notice_period_days: Optional[int] = Field(default=30, ge=0, le=365)
    included_titles: List[str] = Field(default_factory=list)
    excluded_titles: List[str] = Field(default_factory=list)
    max_job_age_days: int = Field(default=3, ge=1, le=30)
    max_jd_reads_per_run: int = Field(default=25, ge=1, le=60)
    max_serpapi_calls_per_run: int = Field(default=6, ge=0, le=30)


@router.get("")
def get_profile(include_private: bool = False):
    with get_conn() as conn:
        prof = conn.execute("SELECT * FROM profile WHERE user_id='default'").fetchone()
        exp = conn.execute("SELECT * FROM expectations WHERE user_id='default'").fetchone()

    sanitized = json_loads(prof["resume_sanitized_json"], None) if prof else None
    redaction_report = json_loads(prof["pii_redaction_report_json"], None) if prof else None

    exp_out = None
    if exp:
        exp_out = {
            "target_roles": json_loads(exp["target_roles_json"], []),
            "locations": json_loads(exp["locations_json"], []),
            "work_modes": json_loads(exp["work_modes_json"], []),
            "years_experience": exp["years_experience"],
            "yoe_upper_buffer": exp["yoe_upper_buffer"],
            "current_ctc_lpa": exp["current_ctc_lpa"] if include_private else ("MASKED" if exp["current_ctc_lpa"] is not None else None),
            "expected_ctc_lpa": exp["expected_ctc_lpa"] if include_private else ("MASKED" if exp["expected_ctc_lpa"] is not None else None),
            "notice_period_days": exp["notice_period_days"],
            "included_titles": json_loads(exp["included_titles_json"], []),
            "excluded_titles": json_loads(exp["excluded_titles_json"], []),
            "max_job_age_days": exp["max_job_age_days"],
            "max_jd_reads_per_run": exp["max_jd_reads_per_run"],
            "max_serpapi_calls_per_run": exp["max_serpapi_calls_per_run"],
            "updated_at": exp["updated_at"],
        }

    return {
        "has_resume": bool(sanitized),
        "has_expectations": bool(exp_out),
        "resume_filename": prof["resume_filename"] if prof else None,
        "sanitized_preview": sanitized,
        "pii_redaction_report": redaction_report,
        "expectations": exp_out,
        "updated_at": prof["updated_at"] if prof else None,
    }


@router.post("/resume")
async def upload_resume(file: UploadFile = File(...)):
    filename = file.filename or "resume.pdf"
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Resume exceeds 10 MB limit.")
    try:
        parsed = parse_resume(filename, content)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to parse resume: {type(e).__name__}: {str(e)[:200]}")

    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO profile(user_id, resume_filename, resume_raw_text, resume_sanitized_json, pii_redaction_report_json, updated_at)
            VALUES ('default', ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                resume_filename=excluded.resume_filename,
                resume_raw_text=excluded.resume_raw_text,
                resume_sanitized_json=excluded.resume_sanitized_json,
                pii_redaction_report_json=excluded.pii_redaction_report_json,
                updated_at=excluded.updated_at
            """,
            (
                parsed["resume_filename"],
                parsed["resume_raw_text"],
                json_dumps(parsed["resume_sanitized_json"]),
                json_dumps(parsed["pii_redaction_report"]),
                now,
            ),
        )
    return {
        "ok": True,
        "resume_filename": parsed["resume_filename"],
        "resume_sanitized_json": parsed["resume_sanitized_json"],
        "pii_redaction_report": parsed["pii_redaction_report"],
    }


@router.put("/expectations")
def save_expectations(payload: ExpectationsPayload):
    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO expectations(
                user_id, target_roles_json, locations_json, work_modes_json,
                years_experience, yoe_upper_buffer, current_ctc_lpa, expected_ctc_lpa,
                notice_period_days, included_titles_json, excluded_titles_json,
                max_job_age_days, max_jd_reads_per_run, max_serpapi_calls_per_run, updated_at
            ) VALUES ('default', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                target_roles_json=excluded.target_roles_json,
                locations_json=excluded.locations_json,
                work_modes_json=excluded.work_modes_json,
                years_experience=excluded.years_experience,
                yoe_upper_buffer=excluded.yoe_upper_buffer,
                current_ctc_lpa=excluded.current_ctc_lpa,
                expected_ctc_lpa=excluded.expected_ctc_lpa,
                notice_period_days=excluded.notice_period_days,
                included_titles_json=excluded.included_titles_json,
                excluded_titles_json=excluded.excluded_titles_json,
                max_job_age_days=excluded.max_job_age_days,
                max_jd_reads_per_run=excluded.max_jd_reads_per_run,
                max_serpapi_calls_per_run=excluded.max_serpapi_calls_per_run,
                updated_at=excluded.updated_at
            """,
            (
                json_dumps([r.strip() for r in payload.target_roles if r.strip()]),
                json_dumps([l.strip() for l in payload.locations if l.strip()]),
                json_dumps([w.strip() for w in payload.work_modes if w.strip()]),
                payload.years_experience,
                payload.yoe_upper_buffer,
                payload.current_ctc_lpa,
                payload.expected_ctc_lpa,
                payload.notice_period_days,
                json_dumps([t.strip() for t in payload.included_titles if t.strip()]),
                json_dumps([t.strip() for t in payload.excluded_titles if t.strip()]),
                payload.max_job_age_days,
                payload.max_jd_reads_per_run,
                payload.max_serpapi_calls_per_run,
                now,
            ),
        )
    return {"ok": True, "updated_at": now}
