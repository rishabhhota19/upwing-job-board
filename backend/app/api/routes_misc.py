"""Memory rules, Optimizer, Google Sheets sync, and A2A inspection routes."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..a2a.registry import list_agent_cards
from ..a2a.router import a2a_router
from ..config import get_xlsx_mirror_path
from ..db import bump_memory_version, get_conn, get_memory_version, json_loads, utc_now_iso
from ..memory.store import sync_preferences_markdown
from ..tools.internal_tools import generate_naukri_optimizer_snapshot
from ..tools.sheets_sync import pull_status_updates_core, sync_sheets_core, write_xlsx_mirror

router = APIRouter(prefix="/api", tags=["memory_sheets_a2a"])


class RulePatchPayload(BaseModel):
    pattern: Optional[str] = None
    delta: Optional[int] = Field(default=None, ge=-20, le=20)
    enabled: Optional[bool] = None


class SheetSyncRequest(BaseModel):
    direction: Literal["both", "pull", "push"] = "both"


@router.get("/memory/rules")
def list_memory_rules():
    with get_conn() as conn:
        rules = [
            {
                **dict(r),
                "enabled": bool(r["enabled"]),
                "user_edited": bool(r["user_edited"]),
                "source_job_ids": json_loads(r["source_job_ids_json"], []),
            }
            for r in conn.execute("SELECT * FROM learned_rules ORDER BY enabled DESC, triggered_count DESC, updated_at DESC").fetchall()
        ]
        dismissed = [
            dict(r) for r in conn.execute(
                "SELECT job_id, title, company, updated_at FROM jobs WHERE status='irrelevant' ORDER BY updated_at DESC LIMIT 50"
            ).fetchall()
        ]
        ver = get_memory_version(conn)
    return {"memory_snapshot_version": ver, "rules": rules, "dismissed_jobs": dismissed, "dismissed_count": len(dismissed)}


@router.patch("/memory/rules/{rule_id}")
def patch_memory_rule(rule_id: str, payload: RulePatchPayload):
    now = utc_now_iso()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM learned_rules WHERE rule_id=?", (rule_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Rule not found.")
        pattern = payload.pattern.strip() if payload.pattern is not None else row["pattern"]
        delta = int(payload.delta) if payload.delta is not None else row["delta"]
        enabled = (1 if payload.enabled else 0) if payload.enabled is not None else row["enabled"]
        conn.execute(
            "UPDATE learned_rules SET pattern=?, delta=?, enabled=?, user_edited=1, updated_at=? WHERE rule_id=?",
            (pattern, delta, enabled, now, rule_id),
        )
        ver = bump_memory_version(conn)
    sync_preferences_markdown()
    return {"ok": True, "rule_id": rule_id, "memory_snapshot_version": ver}


@router.delete("/memory/rules/{rule_id}")
def delete_memory_rule(rule_id: str):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM learned_rules WHERE rule_id=?", (rule_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Rule not found.")
        ver = bump_memory_version(conn)
    sync_preferences_markdown()
    return {"ok": True, "memory_snapshot_version": ver}


@router.post("/memory/restore/{job_id}")
def restore_dismissed_job(job_id: str):
    with get_conn() as conn:
        cur = conn.execute("UPDATE jobs SET status='archived', updated_at=? WHERE job_id=? AND status='irrelevant'", (utc_now_iso(), job_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Dismissed job not found.")
        ver = bump_memory_version(conn)
    sync_preferences_markdown()
    return {"ok": True, "memory_snapshot_version": ver}


@router.get("/optimizer/latest")
def get_optimizer_latest():
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM naukri_optimizer_snapshots ORDER BY snapshot_id DESC LIMIT 1").fetchone()
    if not row:
        return {"has_snapshot": False, "snapshot": None}
    return {
        "has_snapshot": True,
        "snapshot": {
            "run_id": row["run_id"],
            "headline_options": json_loads(row["headline_options_json"], []),
            "verified_key_skills": json_loads(row["verified_key_skills_json"], []),
            "summary_suggestions": json_loads(row["summary_suggestions_json"], []),
            "recurring_jd_gaps": json_loads(row["recurring_jd_gaps_json"], []),
            "created_at": row["created_at"],
        },
    }


@router.post("/optimizer/refresh")
def refresh_optimizer():
    snap = generate_naukri_optimizer_snapshot("manual_refresh")
    return {"ok": True, "snapshot": snap}


@router.post("/sheets/sync")
def trigger_sheet_sync(payload: SheetSyncRequest):
    if payload.direction == "pull":
        return pull_status_updates_core()
    return sync_sheets_core()


@router.get("/sheets/mirror.xlsx")
def download_xlsx_mirror():
    path = get_xlsx_mirror_path()
    if not path.exists():
        write_xlsx_mirror(path)
    return FileResponse(
        path=str(path),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename="job_board_mirror.xlsx",
    )


@router.get("/a2a/agents")
def get_a2a_agents():
    return {"agents": list_agent_cards()}


@router.get("/a2a/tasks")
def get_a2a_tasks(context_id: Optional[str] = None):
    return {
        "tasks": a2a_router.list_tasks(context_id=context_id),
        "artifacts": a2a_router.list_artifacts(context_id=context_id),
    }


@router.post("/demo/load")
def load_demo_board():
    """Seed synthetic demo data (zero real user PII) for live showcasing."""
    from ..demo_seed import seed_demo_data
    return seed_demo_data()
