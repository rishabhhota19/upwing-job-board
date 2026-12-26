"""SQLite-backed A2A Task Queue & Router (no hardcoded sequential pipeline).

Every handoff between agents passes through enqueue_task() / save_artifact()
and is dispatched dynamically by looking up the target handler in _HANDLERS.
"""

from __future__ import annotations

import threading
import traceback
from typing import Any, Callable, Dict, List, Optional

from ..db import get_conn, json_dumps, json_loads, utc_now_iso
from ..events import event_bus
from .registry import get_agent_card
from .schemas import A2AArtifactEnvelope, A2ATaskEnvelope

AgentHandler = Callable[[A2ATaskEnvelope, List[A2AArtifactEnvelope]], None]


class A2ARouter:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._handlers: Dict[str, AgentHandler] = {}
        self._cancel_flags: set[str] = set()

    def register(self, agent_id: str, handler: AgentHandler) -> None:
        with self._lock:
            self._handlers[agent_id] = handler

    def request_cancel(self, context_id: str) -> None:
        with self._lock:
            self._cancel_flags.add(context_id)

    def is_canceled(self, context_id: str) -> bool:
        with self._lock:
            return context_id in self._cancel_flags

    def clear_cancel(self, context_id: str) -> None:
        with self._lock:
            self._cancel_flags.discard(context_id)

    def save_artifact(self, artifact: A2AArtifactEnvelope) -> A2AArtifactEnvelope:
        now = utc_now_iso()
        with get_conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO a2a_artifacts(artifact_id, task_id, context_id, producer_agent, artifact_type, checksum_sha256, envelope_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    artifact.artifact_id,
                    artifact.task_id,
                    artifact.context_id,
                    artifact.producer_agent,
                    artifact.artifact_type,
                    artifact.checksum_sha256,
                    artifact.model_dump_json(),
                    now,
                ),
            )
        return artifact

    def get_artifacts(self, artifact_ids: List[str]) -> List[A2AArtifactEnvelope]:
        if not artifact_ids:
            return []
        placeholders = ",".join("?" for _ in artifact_ids)
        with get_conn() as conn:
            rows = conn.execute(
                f"SELECT envelope_json FROM a2a_artifacts WHERE artifact_id IN ({placeholders})",
                artifact_ids,
            ).fetchall()
        return [A2AArtifactEnvelope.model_validate_json(r["envelope_json"]) for r in rows]

    def enqueue_task(self, task: A2ATaskEnvelope) -> tuple[A2ATaskEnvelope, bool]:
        """Persist task idempotently. Returns (task, created_new)."""
        if not get_agent_card(task.to_agent):
            raise ValueError(f"Unknown target agent '{task.to_agent}' (no Agent Card registered).")
        now = utc_now_iso()
        with get_conn() as conn:
            existing = conn.execute(
                "SELECT envelope_json FROM a2a_tasks WHERE idempotency_key=?",
                (task.idempotency_key,),
            ).fetchone()
            if existing:
                return A2ATaskEnvelope.model_validate_json(existing["envelope_json"]), False
            conn.execute(
                "INSERT INTO a2a_tasks(task_id, context_id, trace_id, parent_task_id, from_agent, to_agent, skill_id, status, idempotency_key, memory_snapshot_version, envelope_json, retry_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task.task_id,
                    task.context_id,
                    task.trace_id,
                    task.parent_task_id,
                    task.from_agent,
                    task.to_agent,
                    task.skill_id,
                    task.status,
                    task.idempotency_key,
                    task.memory_snapshot_version,
                    task.model_dump_json(),
                    task.retry_count,
                    now,
                    now,
                ),
            )
        return task, True

    def update_status(self, task_id: str, status: str, error: Optional[Dict[str, Any]] = None) -> None:
        now = utc_now_iso()
        with get_conn() as conn:
            row = conn.execute("SELECT envelope_json FROM a2a_tasks WHERE task_id=?", (task_id,)).fetchone()
            if not row:
                return
            env = A2ATaskEnvelope.model_validate_json(row["envelope_json"])
            env.status = status  # type: ignore[assignment]
            env.error = error
            env.updated_at = env.updated_at.fromisoformat(now.replace("Z", "+00:00"))
            conn.execute(
                "UPDATE a2a_tasks SET status=?, envelope_json=?, updated_at=? WHERE task_id=?",
                (status, env.model_dump_json(), now, task_id),
            )

    def dispatch_pending_loop(self, context_id: str) -> None:
        """Drain queued 'submitted' A2A tasks for context_id dynamically until idle or paused."""
        while True:
            if self.is_canceled(context_id):
                with get_conn() as conn:
                    conn.execute("UPDATE runs SET status='canceled', finished_at=? WHERE run_id=?", (utc_now_iso(), context_id))
                event_bus.emit(context_id, "error", {"code": "RUN_CANCELED", "message": "Run canceled by user.", "recoverable": False})
                return

            with get_conn() as conn:
                row = conn.execute(
                    "SELECT envelope_json FROM a2a_tasks WHERE context_id=? AND status='submitted' ORDER BY created_at ASC LIMIT 1",
                    (context_id,),
                ).fetchone()
                if not row:
                    return
                task = A2ATaskEnvelope.model_validate_json(row["envelope_json"])

            handler = self._handlers.get(task.to_agent)
            if not handler:
                err = {"code": "NO_HANDLER", "message": f"No runtime handler registered for {task.to_agent}"}
                self.update_status(task.task_id, "failed", error=err)
                event_bus.emit(context_id, "error", {"agent_id": task.to_agent, **err, "recoverable": False})
                return

            self.update_status(task.task_id, "working")
            event_bus.emit(context_id, "agent.state", {
                "agent_id": task.to_agent,
                "status": "working",
                "task_id": task.task_id,
                "message": f"{task.to_agent} picked up skill '{task.skill_id}' from {task.from_agent}.",
            })

            try:
                artifacts = self.get_artifacts(task.input_artifact_ids)
                handler(task, artifacts)
                # Handler may have left task in input_required (CAPTCHA pause!)
                with get_conn() as conn:
                    cur = conn.execute("SELECT status FROM a2a_tasks WHERE task_id=?", (task.task_id,)).fetchone()
                    cur_status = cur["status"] if cur else "working"
                if cur_status == "input_required":
                    return
                if cur_status == "working":
                    self.update_status(task.task_id, "completed")
                event_bus.emit(context_id, "agent.state", {
                    "agent_id": task.to_agent,
                    "status": "completed",
                    "task_id": task.task_id,
                    "message": f"{task.to_agent} finished '{task.skill_id}'.",
                })
            except Exception as e:
                err = {
                    "code": getattr(e, "code", type(e).__name__),
                    "message": str(e)[:400],
                    "trace": traceback.format_exc()[-600:],
                }
                self.update_status(task.task_id, "failed", error=err)
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE runs SET status='failed', error_summary=?, finished_at=? WHERE run_id=?",
                        (err["message"], utc_now_iso(), context_id),
                    )
                event_bus.emit(context_id, "error", {
                    "code": err["code"],
                    "agent_id": task.to_agent,
                    "message": err["message"],
                    "recoverable": True,
                })
                return

    def start_context_async(self, context_id: str) -> threading.Thread:
        self.clear_cancel(context_id)
        t = threading.Thread(target=self.dispatch_pending_loop, args=(context_id,), daemon=True, name=f"a2a-{context_id}")
        t.start()
        return t

    def list_tasks(self, context_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        with get_conn() as conn:
            if context_id:
                rows = conn.execute(
                    "SELECT envelope_json FROM a2a_tasks WHERE context_id=? ORDER BY created_at ASC LIMIT ?",
                    (context_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT envelope_json FROM a2a_tasks ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [json_loads(r["envelope_json"], {}) for r in rows]

    def list_artifacts(self, context_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        with get_conn() as conn:
            if context_id:
                rows = conn.execute(
                    "SELECT envelope_json FROM a2a_artifacts WHERE context_id=? ORDER BY created_at ASC LIMIT ?",
                    (context_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT envelope_json FROM a2a_artifacts ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [json_loads(r["envelope_json"], {}) for r in rows]


a2a_router = A2ARouter()
