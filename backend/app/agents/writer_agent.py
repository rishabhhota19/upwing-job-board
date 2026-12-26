"""Writer & Sync Agent — explicit LangGraph StateGraph ReAct loop.

Built with llm.bind_tools(tools) + ToolNode(handle_tool_errors=...) + tools_condition.
Filters score > 80 strictly, runs two-way Google Sheets + atomic .xlsx mirror sync,
updates resume-grounded Naukri Optimizer, and triggers SSE dashboard refresh.
"""

from __future__ import annotations

import sqlite3
from typing import Annotated, Any, Dict, List, TypedDict

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

from ..a2a.router import a2a_router
from ..a2a.schemas import A2AArtifactEnvelope, A2AArtifactPart, A2ATaskEnvelope
from ..config import get_langgraph_db_path
from ..db import get_memory_version
from ..events import event_bus
from ..llm.model_router import model_router
from ..memory.store import sync_preferences_markdown
from ..tools.internal_tools import (
    generate_naukri_optimizer_snapshot,
    read_sanitized_resume,
    recall_user_preferences,
    refresh_dashboard_snapshot,
    update_naukri_optimizer,
)
from ..tools.sheets_sync import pull_sheet_status_updates, sync_jobs_to_sheets, sync_sheets_core

WRITER_SYSTEM_PROMPT = """You are the Writer & Sync Agent (writer-agent) in UPwing.
Your job (in this exact order so the Sheet gets fresh Optimizer content):
1. Pull user-owned status edits from Google Sheets (`pull_sheet_status_updates`).
2. Refresh the Naukri Optimizer (`update_naukri_optimizer`) without fabricating any skill.
3. Export top matches (STRICTLY score > 80) + All Scored + Optimizer + Memory + Run Log (`sync_jobs_to_sheets`).
4. Broadcast completion (`refresh_dashboard_snapshot`)."""


class WriterState(TypedDict):
    messages: Annotated[List[BaseMessage], add_messages]
    run_id: str
    memory_snapshot_version: int


def build_writer_react_graph(model_name: str | None = None):
    tools = [
        read_sanitized_resume,
        recall_user_preferences,
        pull_sheet_status_updates,
        sync_jobs_to_sheets,
        update_naukri_optimizer,
        refresh_dashboard_snapshot,
    ]
    llm = model_router.build_llm(model_name=model_name, temperature=0.0).bind_tools(tools)

    def agent_node(state: WriterState) -> Dict[str, Any]:
        msgs = [SystemMessage(content=WRITER_SYSTEM_PROMPT)] + list(state["messages"])
        resp = llm.invoke(msgs)
        return {"messages": [resp]}

    graph = StateGraph(WriterState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(tools, handle_tool_errors=True))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    graph.add_edge("tools", "agent")

    conn = sqlite3.connect(str(get_langgraph_db_path()), check_same_thread=False)
    return graph.compile(checkpointer=SqliteSaver(conn))


def handle_writer_task(task: A2ATaskEnvelope, artifacts: List[A2AArtifactEnvelope]) -> None:
    run_id = task.context_id
    sync_preferences_markdown()

    # Let the ReAct agent run autonomously when model policy is configured
    react_completed = False
    model_used = "deterministic_fallback"
    try:
        chosen = model_router.pick_model()
        graph = build_writer_react_graph(model_name=chosen)
        cfg = {"configurable": {"thread_id": f"{run_id}:writer-agent"}}
        graph.invoke(
            {
                "messages": [HumanMessage(content=(
                    f"Run sync workflow for run_id='{run_id}' in this exact order: "
                    f"first call update_naukri_optimizer(run_id='{run_id}'), "
                    f"then call sync_jobs_to_sheets(), "
                    f"then call refresh_dashboard_snapshot(run_id='{run_id}')."
                ))],
                "run_id": run_id,
                "memory_snapshot_version": get_memory_version(),
            },
            config=cfg,
        )
        react_completed = True
        model_used = chosen
    except Exception as e:
        event_bus.emit(run_id, "tool.call", {
            "agent_id": "writer-agent",
            "tool": "writer_react",
            "status": "warning",
            "summary": f"Using deterministic sync path: {str(e)[:140]}",
        })

    # Guarantee deterministic post-conditions once (avoid double-syncing if ReAct already ran)
    if not react_completed:
        opt_res = generate_naukri_optimizer_snapshot(run_id)
        sync_res = sync_sheets_core()
        refresh_dashboard_snapshot.invoke({"run_id": run_id})
    else:
        from ..db import get_conn, json_loads
        with get_conn() as conn:
            row = conn.execute("SELECT headline_options_json FROM naukri_optimizer_snapshots ORDER BY snapshot_id DESC LIMIT 1").fetchone()
            run_row = conn.execute("SELECT status, top_matches_count FROM runs WHERE run_id=?", (run_id,)).fetchone()
        opt_res = {"headline_options": json_loads(row["headline_options_json"], []) if row else []}
        sync_res = sync_sheets_core(dry_run=True)
        if not run_row or run_row["status"] != "completed":
            sync_res = sync_sheets_core()
            opt_res = generate_naukri_optimizer_snapshot(run_id)
            refresh_dashboard_snapshot.invoke({"run_id": run_id})

    event_bus.emit(run_id, "sheet.synced", {
        "top_rows": sync_res.get("top_rows", 0),
        "all_rows": sync_res.get("all_rows", 0),
        "pulled_updates": sync_res.get("pulled_updates", 0),
        "remote_ok": sync_res.get("remote_ok", False),
        "xlsx_path": sync_res.get("xlsx_path", ""),
        "remote_error": sync_res.get("remote_error"),
    })

    art = A2AArtifactEnvelope(
        task_id=task.task_id,
        context_id=run_id,
        producer_agent="writer-agent",
        artifact_type="run.summary_and_optimizer.v1",
        parts=[A2AArtifactPart(kind="data", mime_type="application/json", content={
            "sheet_sync": sync_res,
            "optimizer_headlines": opt_res.get("headline_options", []),
        })],
        provenance={"model_used": model_used, "memory_snapshot_version": get_memory_version()},
    )
    a2a_router.save_artifact(art)
