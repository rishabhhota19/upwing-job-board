"""Run orchestration, CAPTCHA resume/cancel, and real-time SSE streaming endpoints."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..a2a.router import a2a_router
from ..a2a.schemas import A2ATaskEnvelope
from ..agents.runtime import register_all_agents
from ..db import get_conn, get_memory_version, json_loads, utc_now_iso
from ..events import event_bus, format_sse
from ..llm.model_probe import load_model_policy

router = APIRouter(prefix="/api/runs", tags=["runs"])


class CreateRunPayload(BaseModel):
    mode: Literal["full", "sync_only"] = "full"
    job_age_days: Optional[int] = None


class ResumeRunPayload(BaseModel):
    resolved: bool = True


@router.get("")
def list_runs(limit: int = 20):
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    return {
        "items": [
            {**dict(r), "interrupt": json_loads(r["interrupt_json"], None)}
            for r in rows
        ]
    }


@router.post("", status_code=201)
def create_run(payload: CreateRunPayload):
    register_all_agents()
    run_id = "run_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")[:19]
    mem_ver = get_memory_version()
    policy = load_model_policy() or {}
    now = utc_now_iso()

    with get_conn() as conn:
        conn.execute(
            "INSERT INTO runs(run_id, status, memory_snapshot_version, primary_model, started_at) VALUES (?, 'running', ?, ?, ?)",
            (run_id, mem_ver, policy.get("primary_model"), now),
        )

    event_bus.emit(run_id, "run.started", {
        "run_id": run_id,
        "mode": payload.mode,
        "memory_snapshot_version": mem_ver,
        "primary_model": policy.get("primary_model") or "PENDING_KEY",
    })

    if payload.mode == "sync_only":
        task = A2ATaskEnvelope(
            context_id=run_id,
            from_agent="dashboard",
            to_agent="writer-agent",
            skill_id="publish_and_sync",
            memory_snapshot_version=mem_ver,
            payload={"sync_only": True},
        )
    else:
        task = A2ATaskEnvelope(
            context_id=run_id,
            from_agent="dashboard",
            to_agent="job-search-agent",
            skill_id="discover_jobs",
            memory_snapshot_version=mem_ver,
            payload={"job_age_days": payload.job_age_days} if payload.job_age_days else {},
        )

    a2a_router.enqueue_task(task)
    a2a_router.start_context_async(run_id)
    return {"run_id": run_id, "status": "running", "memory_snapshot_version": mem_ver}


@router.get("/{run_id}")
def get_run(run_id: str):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Run not found.")
    return {
        **dict(row),
        "interrupt": json_loads(row["interrupt_json"], None),
        "tasks": a2a_router.list_tasks(run_id),
        "events": event_bus.history(run_id),
    }


@router.post("/{run_id}/resume")
def resume_run(run_id: str, payload: ResumeRunPayload):
    register_all_agents()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Run not found.")
        paused = conn.execute(
            "SELECT envelope_json FROM a2a_tasks WHERE context_id=? AND status='input_required' ORDER BY updated_at DESC LIMIT 1",
            (run_id,),
        ).fetchone()
        if not paused:
            return {"ok": False, "message": "No paused CAPTCHA/login task found for this run."}
        task_env = A2ATaskEnvelope.model_validate_json(paused["envelope_json"])
        task_env.payload["resume_after_captcha"] = bool(payload.resolved)
        task_env.status = "submitted"
        now = utc_now_iso()
        conn.execute(
            "UPDATE a2a_tasks SET status='submitted', envelope_json=?, updated_at=? WHERE task_id=?",
            (task_env.model_dump_json(), now, task_env.task_id),
        )
        conn.execute("UPDATE runs SET status='running', interrupt_json=NULL WHERE run_id=?", (run_id,))
    event_bus.emit(run_id, "agent.state", {
        "agent_id": task_env.to_agent,
        "status": "resuming",
        "task_id": task_env.task_id,
        "message": "User confirmed CAPTCHA/login resolved — resuming run.",
    })
    a2a_router.start_context_async(run_id)
    return {"ok": True, "run_id": run_id, "status": "running"}


@router.post("/{run_id}/cancel")
def cancel_run(run_id: str):
    a2a_router.request_cancel(run_id)
    with get_conn() as conn:
        conn.execute("UPDATE runs SET status='canceled', finished_at=? WHERE run_id=? AND status IN ('running','input_required','queued')", (utc_now_iso(), run_id))
    return {"ok": True, "run_id": run_id, "status": "canceled"}


@router.get("/{run_id}/events")
async def stream_run_events(run_id: str, request: Request):
    loop = asyncio.get_running_loop()
    q = event_bus.subscribe(run_id, loop)

    async def gen():
        try:
            # Replay buffered events so late-connecting drawers never miss early steps
            for item in event_bus.history(run_id):
                yield format_sse(item["event"], item["data"])
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield format_sse(item["event"], item["data"])
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            event_bus.unsubscribe(run_id, q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
