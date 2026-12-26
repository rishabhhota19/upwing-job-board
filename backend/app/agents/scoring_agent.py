"""Job Scoring Agent — explicit LangGraph StateGraph ReAct loop.

Built with llm.bind_tools(tools) + ToolNode(handle_tool_errors=...) + tools_condition,
batch structured output (5-8 JDs/batch) with 100% ID coverage assertion + missing-ID retry,
and deterministic no_fake_skills verification.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Annotated, Any, Dict, List, TypedDict

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

from ..a2a.router import a2a_router
from ..a2a.schemas import A2AArtifactEnvelope, A2AArtifactPart, A2ATaskEnvelope, BatchScoreResult
from ..config import get_langgraph_db_path
from ..db import get_memory_version
from ..events import event_bus
from ..llm.content_utils import extract_text, safe_json_loads
from ..llm.model_router import model_router
from ..privacy.pii_redactor import assert_no_pii, redact_text
from ..tools.internal_tools import (
    dispatch_a2a_task,
    get_sanitized_profile,
    persist_verified_scores,
    read_sanitized_resume,
    recall_user_preferences,
)

BATCH_SIZE = 6

SCORING_SYSTEM_PROMPT = """You are the Job Scoring Agent (job-scoring-agent) in UPwing.
Score every job strictly grounded in the sanitized resume (NO fake skills, NO assumptions).
Rubric (0-100 base):
- role_title_fit: 0-20
- core_skills_overlap: 0-35 (ONLY skills genuinely evidenced in resume!)
- experience_alignment: 0-20 (compare full JD body YoE vs user YoE; watch badge vs JD mismatch)
- location_mode_fit: 0-15 (flag JD relocation caveats like 'Hyderabad preferred')
- project_domain_evidence: 0-10
Return ONLY matching job_ids provided in the input batch."""


class ScoringState(TypedDict):
    messages: Annotated[List[BaseMessage], add_messages]
    run_id: str
    memory_snapshot_version: int


def build_scoring_react_graph(model_name: str | None = None):
    """Explicit LangGraph ReAct graph using bind_tools + ToolNode + tools_condition."""
    tools = [read_sanitized_resume, recall_user_preferences, dispatch_a2a_task]
    llm = model_router.build_llm(model_name=model_name, temperature=0.0, prefer_scoring=True).bind_tools(tools)

    def agent_node(state: ScoringState) -> Dict[str, Any]:
        msgs = [SystemMessage(content=SCORING_SYSTEM_PROMPT)] + list(state["messages"])
        resp = llm.invoke(msgs)
        return {"messages": [resp]}

    graph = StateGraph(ScoringState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(tools, handle_tool_errors=True))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    graph.add_edge("tools", "agent")

    conn = sqlite3.connect(str(get_langgraph_db_path()), check_same_thread=False)
    return graph.compile(checkpointer=SqliteSaver(conn))


def _score_batch_with_gemini(batch: List[Dict[str, Any]], resume_json: Dict[str, Any], expectations: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
    def _clean_pub(val: Any, limit: int = 2600) -> str:
        return redact_text(str(val or "")[:limit], strip_ctc=False, strip_address=False)[0]

    compact_jobs = [
        {
            "job_id": j["job_id"],
            "title": _clean_pub(j.get("title"), 200),
            "company": _clean_pub(j.get("company"), 150),
            "location_badge": _clean_pub(j.get("location_badge"), 150),
            "location_jd_caveat": _clean_pub(j.get("location_jd_caveat"), 250),
            "exp_badge": _clean_pub(j.get("exp_badge"), 80),
            "exp_body_min": j.get("exp_body_min"),
            "exp_body_max": j.get("exp_body_max"),
            "jd_text": _clean_pub(j.get("jd_text") or j.get("snippet", ""), 2600),
        }
        for j in batch
    ]
    user_exp_public = {
        "target_roles": expectations.get("target_roles", []),
        "locations": expectations.get("locations", []),
        "work_modes": expectations.get("work_modes", []),
        "years_experience": expectations.get("years_experience", 0),
    }
    resume_payload = {
        "skills": resume_json.get("skills", []),
        "years_experience_estimate": resume_json.get("years_experience_estimate"),
        "summary": resume_json.get("summary", ""),
        "experience_bullets": resume_json.get("experience_bullets", [])[:20],
        "project_bullets": resume_json.get("project_bullets", [])[:15],
    }
    # Strict PII firewall on user's private data AND full serialized payload
    assert_no_pii(json.dumps(resume_payload, ensure_ascii=False), label="resume")
    assert_no_pii(json.dumps(user_exp_public, ensure_ascii=False), label="expectations")
    prompt = json.dumps({
        "task": "Score every job in `jobs` using the 0-100 rubric strictly grounded in `resume`.",
        "user_expectations_public": user_exp_public,
        "resume": resume_payload,
        "jobs": compact_jobs,
    }, ensure_ascii=False)
    assert_no_pii(prompt, label="scoring_prompt")

    def _invoke(llm, model_name: str):
        try:
            structured = llm.with_structured_output(BatchScoreResult)
            res = structured.invoke([SystemMessage(content=SCORING_SYSTEM_PROMPT), HumanMessage(content=prompt)])
            if isinstance(res, BatchScoreResult):
                return [s.model_dump() for s in res.scores]
        except Exception:
            pass
        # Fallback to plain text + safe_json_loads (handles list content blocks!)
        raw_resp = llm.invoke([
            SystemMessage(content=SCORING_SYSTEM_PROMPT + "\nRespond with valid JSON: {\"scores\": [...]}"),
            HumanMessage(content=prompt),
        ])
        parsed = safe_json_loads(raw_resp.content, {})
        if isinstance(parsed, dict) and isinstance(parsed.get("scores"), list):
            return parsed["scores"]
        if isinstance(parsed, list):
            return parsed
        raise ValueError(f"Could not parse scoring JSON from {model_name}: {extract_text(raw_resp.content)[:180]}")

    return model_router.call_with_fallback(_invoke, prefer_scoring=True)


def handle_scoring_task(task: A2ATaskEnvelope, artifacts: List[A2AArtifactEnvelope]) -> None:
    run_id = task.context_id
    jobs: List[Dict[str, Any]] = []
    for art in artifacts:
        if art.artifact_type == "job_batch.raw_jds.v1":
            for part in art.parts:
                if isinstance(part.content, dict):
                    jobs.extend(part.content.get("jobs", []))

    prof = get_sanitized_profile()
    resume = prof["resume"]
    expectations = prof["expectations"]

    # Step 1: Run ReAct graph to read resume & preferences via bind_tools + ToolNode + tools_condition
    model_used = "PENDING_KEY"
    try:
        chosen = model_router.pick_model(prefer_scoring=True)
        graph = build_scoring_react_graph(model_name=chosen)
        cfg = {"configurable": {"thread_id": f"{run_id}:job-scoring-agent"}}
        graph.invoke(
            {
                "messages": [HumanMessage(content="Call read_sanitized_resume and recall_user_preferences to inspect grounded candidate context, then reply READY.")],
                "run_id": run_id,
                "memory_snapshot_version": get_memory_version(),
            },
            config=cfg,
        )
        model_used = chosen
    except Exception as e:
        event_bus.emit(run_id, "tool.call", {
            "agent_id": "job-scoring-agent",
            "tool": "scoring_react_warmup",
            "status": "warning",
            "summary": str(e)[:140],
        })

    # Step 2: Coverage-verified chunked batch scoring (retry missing IDs up to 2x!)
    collected_scores: Dict[str, Dict[str, Any]] = {}
    if jobs:
        for i in range(0, len(jobs), BATCH_SIZE):
            batch = jobs[i : i + BATCH_SIZE]
            pending = {j["job_id"]: j for j in batch}
            for attempt in range(3):
                if not pending:
                    break
                scored_list, used_m = _score_batch_with_gemini(list(pending.values()), resume, expectations)
                model_used = used_m
                for sc in scored_list:
                    jid = sc.get("job_id")
                    if jid in pending:
                        collected_scores[jid] = sc
                        del pending[jid]
                if pending:
                    event_bus.emit(run_id, "tool.call", {
                        "agent_id": "job-scoring-agent",
                        "tool": "coverage_retry",
                        "status": "warning",
                        "summary": f"Attempt {attempt + 1}: retrying {len(pending)} missing job IDs.",
                    })

    summary = persist_verified_scores(run_id, list(collected_scores.values()), model_used=model_used)
    mem_ver = get_memory_version()

    # Step 3: Emit A2A Artifact (job_batch.scored.v1) -> writer-agent
    art = A2AArtifactEnvelope(
        task_id=task.task_id,
        context_id=run_id,
        producer_agent="job-scoring-agent",
        artifact_type="job_batch.scored.v1",
        parts=[A2AArtifactPart(kind="data", mime_type="application/json", content={
            "scored_jobs": summary["scored_jobs"],
            "coverage_check": {
                "input_count": len(jobs),
                "output_count": len(collected_scores),
                "missing_ids": [j["job_id"] for j in jobs if j["job_id"] not in collected_scores],
            },
            "fake_skills_caught": summary["fake_skills_caught"],
        })],
        provenance={"model_used": model_used, "memory_snapshot_version": mem_ver},
    )
    a2a_router.save_artifact(art)

    next_task = A2ATaskEnvelope(
        context_id=run_id,
        trace_id=task.trace_id,
        parent_task_id=task.task_id,
        from_agent="job-scoring-agent",
        to_agent="writer-agent",
        skill_id="publish_and_sync",
        memory_snapshot_version=mem_ver,
        input_artifact_ids=[art.artifact_id],
        payload={"scored_count": len(summary["scored_jobs"]), "top_matches_count": summary["top_matches_count"]},
    )
    a2a_router.enqueue_task(next_task)
