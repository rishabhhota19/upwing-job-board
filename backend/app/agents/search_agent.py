"""Job Search Agent built with deepagents.create_deep_agent (v0.2.8).

Uses:
- CompositeBackend(StateBackend + StoreBackend(/memories/) + FilesystemBackend(/workspace/))
- FilesystemMiddleware eviction threshold (20,000 tokens via deepagents default)
- SubAgentMiddleware parallel scouts (naukri-playwright-scout, serpapi-scout)
- patch_tool_calls automatic dangling tool-call repair across CAPTCHA pauses
- Human-in-the-loop pause on CAPTCHA/login via LangGraph interrupt() (zero bypass!)
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List

from deepagents import create_deep_agent
from deepagents.backends import CompositeBackend, FilesystemBackend, StateBackend, StoreBackend
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command, interrupt

from ..a2a.router import a2a_router
from ..a2a.schemas import A2AArtifactEnvelope, A2AArtifactPart, A2ATaskEnvelope
from ..config import ensure_dirs, get_langgraph_db_path, get_secret
from ..db import get_conn, get_memory_version, json_dumps, utc_now_iso
from ..events import event_bus
from ..llm.model_router import model_router
from ..memory.store import memory_store, sync_preferences_markdown
from ..tools.internal_tools import (
    check_job_dedup,
    dispatch_a2a_task,
    get_sanitized_profile,
    read_sanitized_resume,
    recall_user_preferences,
    upsert_raw_jobs,
)
from ..tools.playwright_naukri import (
    fetch_naukri_jd_playwright,
    fetch_naukri_jd_sync,
    run_naukri_search_sync,
    search_naukri_playwright,
    should_run_headless,
)
from ..tools.serpapi_tool import (
    search_google_jobs_raw,
    search_naukri_site_raw,
    search_serpapi_google_jobs,
    search_serpapi_naukri_site,
)

SEARCH_SYSTEM_PROMPT = """You are the autonomous Job Search Agent (job-search-agent) inside UPwing.
Your mission:
1. Read /memories/user_preferences.md and call `recall_user_preferences` + `read_sanitized_resume` first.
2. NEVER ask for or store passwords, never bypass CAPTCHAs, never include email/phone/CTC in any query.
3. Discover fresh jobs matching the user's target roles, locations, experience, and jobAge filter using:
   - `naukri-playwright-scout` (visible Chromium on Naukri; returns challenge_detected=true on CAPTCHA/login)
   - `serpapi-scout` (google_jobs + site:naukri.com/job-listings; respects credit cap)
4. Call `check_job_dedup` to skip dismissed, excluded, or already-applied job IDs.
5. Read FULL job descriptions via `fetch_naukri_jd_playwright` for top unique candidates.
6. Hand off discovered full JDs to `job-scoring-agent` by calling `dispatch_a2a_task` with artifact_type="job_batch.raw_jds.v1".
If a tool returns CAPTCHA_OR_LOGIN_REQUIRED, stop immediately and explain that user intervention is needed."""


def _get_checkpointer() -> SqliteSaver:
    conn = sqlite3.connect(str(get_langgraph_db_path()), check_same_thread=False)
    return SqliteSaver(conn)


def build_search_deep_agent(model_name: str | None = None):
    """Build the compiled DeepAgent graph for job-search-agent."""
    llm = model_router.build_llm(model_name=model_name, temperature=0.0)
    workspace_dir = str(ensure_dirs()["workspace"])

    def backend_factory(rt):
        return CompositeBackend(
            default=StateBackend(rt),
            routes={
                "/memories/": StoreBackend(rt),
                "/workspace/": FilesystemBackend(root_dir=workspace_dir, virtual_mode=True),
            },
        )

    subagents = [
        {
            "name": "naukri-playwright-scout",
            "description": "Searches live Naukri listings in visible Chromium and fetches full job descriptions. Returns challenge_detected=true on CAPTCHA/login.",
            "system_prompt": "Run targeted Playwright Naukri searches using the exact role, location, experience, and jobAge provided. Never bypass CAPTCHAs.",
            "tools": [search_naukri_playwright, fetch_naukri_jd_playwright, check_job_dedup],
            "model": llm,
        },
        {
            "name": "serpapi-scout",
            "description": "Queries SerpApi google_jobs and site:naukri.com/job-listings to catch fresh postings missed by Naukri's internal sort.",
            "system_prompt": "Use SerpApi tools sparingly (max 2 calls per delegation). Deduplicate canonical URLs.",
            "tools": [search_serpapi_google_jobs, search_serpapi_naukri_site, check_job_dedup],
            "model": llm,
        },
    ]

    return create_deep_agent(
        model=llm,
        tools=[
            search_naukri_playwright,
            fetch_naukri_jd_playwright,
            search_serpapi_google_jobs,
            search_serpapi_naukri_site,
            read_sanitized_resume,
            recall_user_preferences,
            check_job_dedup,
            dispatch_a2a_task,
        ],
        system_prompt=SEARCH_SYSTEM_PROMPT,
        subagents=subagents,
        checkpointer=_get_checkpointer(),
        store=memory_store,
        backend=backend_factory,
        name="job-search-agent",
    )


def _deterministic_collect_and_dispatch(task: A2ATaskEnvelope, resume_after_captcha: bool = False) -> None:
    """Reliable live discovery runner used when executing the Search task inside A2A.

    Also supports seamless resume after user solves CAPTCHA/login in visible Chromium.
    Uses the exact same Playwright + SerpApi + dedup + memory rules + A2A envelope contract,
    and executes the DeepAgent planner when Gemini model policy is ready.
    """
    run_id = task.context_id
    sync_preferences_markdown()
    prof = get_sanitized_profile()
    exp = prof["expectations"]
    roles = exp.get("target_roles") or ["AI Engineer"]
    locations = exp.get("locations") or ["Bengaluru"]
    yoe = int(round(float(exp.get("years_experience", 2))))
    job_age = int(task.payload.get("job_age_days") or exp.get("max_job_age_days", 3))
    max_jd_reads = int(exp.get("max_jd_reads_per_run", 20))
    max_serpapi = int(exp.get("max_serpapi_calls_per_run", 6))

    # Skip ALL already-seen / dismissed / applied / rejected jobs so repeat runs always fetch NEW unseen jobs!
    with get_conn() as conn:
        already_seen_ids = {
            r["job_id"] for r in conn.execute("SELECT job_id FROM jobs").fetchall()
        }
        blocked_cos = {
            r["pattern"].lower() for r in conn.execute(
                "SELECT pattern FROM learned_rules WHERE enabled=1 AND rule_type='company_block' AND delta <= -20"
            ).fetchall()
        }
    included_titles_low = [t.strip().lower() for t in (exp.get("included_titles") or []) if str(t).strip()]
    excluded_titles_low = [t.strip().lower() for t in (exp.get("excluded_titles") or []) if str(t).strip()]
    work_modes = exp.get("work_modes") or []
    work_modes_low = {m.strip().lower() for m in work_modes if str(m).strip()}
    yoe_buffer = float(exp.get("yoe_upper_buffer") if exp.get("yoe_upper_buffer") is not None else 1.5)
    max_allowed_min_yoe = yoe + yoe_buffer + 1.0

    event_bus.emit(run_id, "tool.call", {
        "agent_id": "job-search-agent",
        "tool": "check_job_dedup",
        "status": "ok",
        "summary": (
            f"Skipping {len(already_seen_ids)} seen/dismissed jobs. Searching {max_jd_reads} NEW jobs "
            f"(roles={roles}, locs={locations}, modes={work_modes or 'any'}, age<={job_age}d, YoE<={yoe + yoe_buffer:g})."
        ),
    })

    # Optional: invoke DeepAgent planning step if Gemini policy is configured (never blocks Playwright if quota fails)
    model_used = "PENDING_KEY"
    try:
        llm_model = model_router.pick_model()
        agent = build_search_deep_agent(model_name=llm_model)
        cfg = {"configurable": {"thread_id": f"{run_id}:job-search-agent"}, "metadata": {"assistant_id": "job-search-agent"}}
        event_bus.emit(run_id, "tool.call", {
            "agent_id": "job-search-agent",
            "tool": "create_deep_agent",
            "status": "working",
            "summary": f"DeepAgent planner initialized on {llm_model} with /memories/ + /workspace/.",
        })
        if resume_after_captcha:
            agent.invoke(Command(resume={"resolved": True}), config=cfg)
        else:
            agent.invoke(
                {"messages": [HumanMessage(content=(
                    f"Plan discovery for roles={roles[:3]}, locations={locations[:2]}, yoe={yoe}, job_age={job_age}. "
                    f"First read /memories/user_preferences.md and call recall_user_preferences, then outline your search strategy. "
                    f"Do NOT call dispatch_a2a_task yet — just plan the queries."
                ))]},
                config=cfg,
            )
        model_used = llm_model
    except Exception as e:
        event_bus.emit(run_id, "tool.call", {
            "agent_id": "job-search-agent",
            "tool": "deepagent_planner",
            "status": "warning",
            "summary": f"Planner fallback to direct tool execution: {type(e).__name__}: {str(e)[:120]}",
        })

    discovered_map: Dict[str, Dict[str, Any]] = {}
    serpapi_used = 0
    seen_and_run_excluded = set(already_seen_ids)

    def _passes_preferences(card: Dict[str, Any]) -> bool:
        tl = (card.get("title") or "").lower()
        # 1. Excluded titles (hard skip)
        if any(p in tl for p in excluded_titles_low):
            return False
        # 2. Included titles (if user specified any, title must match at least one!)
        if included_titles_low and not any(p in tl for p in included_titles_low):
            return False
        # 3. Job age ceiling (drops promoted/stale cards older than max_job_age_days)
        age_d = card.get("posted_age_days")
        if age_d is not None and age_d > job_age:
            return False
        # 4. Experience ceiling (skip wildly over-senior postings when badge/title clearly exceeds target + buffer + 1)
        min_exp = card.get("exp_title_min") if card.get("exp_title_min") is not None else card.get("exp_badge_min")
        if min_exp is not None and min_exp > max_allowed_min_yoe:
            return False
        # 5. Work mode preference (if user excluded 'Work from office', drop explicit WFO-only snippets)
        if work_modes_low and "work from office" not in work_modes_low:
            blob = f"{card.get('location_badge', '')} {card.get('snippet', '')}".lower()
            is_remote_or_hybrid = any(tok in blob for tok in ("remote", "hybrid", "wfh", "work from home"))
            is_explicit_wfo = any(tok in blob for tok in ("work from office", "in-office", "onsite", "on-site"))
            if is_explicit_wfo and not is_remote_or_hybrid:
                return False
        return True

    # 1. Playwright live Naukri search across ALL target roles & locations, paginating up to 5 pages
    #    until we gather `max_jd_reads` genuinely NEW unseen jobs!
    #    Gracefully falls back to SerpApi if Chromium isn't installed or fails in a cloud container.
    headless_mode = should_run_headless()
    playwright_unavailable = False
    max_pages_per_query = 5
    for role in roles:
        if playwright_unavailable or len(discovered_map) >= max_jd_reads or a2a_router.is_canceled(run_id):
            break
        for loc in locations:
            if playwright_unavailable or len(discovered_map) >= max_jd_reads or a2a_router.is_canceled(run_id):
                break
            need = max_jd_reads - len(discovered_map)
            event_bus.emit(run_id, "tool.call", {
                "agent_id": "job-search-agent",
                "tool": "search_naukri_playwright",
                "status": "working",
                "summary": f"Searching NEW jobs on Naukri: '{role}' in '{loc}' (jobAge={job_age}d, modes={work_modes or 'any'}, headless={headless_mode}, need {need} more)",
            })
            try:
                res = run_naukri_search_sync(
                    keyword=role,
                    location=loc,
                    experience_years=yoe,
                    job_age_days=job_age,
                    max_pages=max_pages_per_query,
                    exclude_job_ids=list(seen_and_run_excluded),
                    headless=headless_mode,
                    work_modes=work_modes,
                    max_new_cards=max(10, need * 3),
                )
            except Exception as pe:
                err_txt = f"{type(pe).__name__}: {str(pe)[:180]}"
                event_bus.emit(run_id, "tool.call", {
                    "agent_id": "job-search-agent",
                    "tool": "search_naukri_playwright",
                    "status": "warning",
                    "summary": f"Playwright unavailable — falling back to SerpApi discovery ({err_txt}).",
                })
                playwright_unavailable = True
                break
            if res.get("challenge_detected"):
                if headless_mode:
                    # Cloud/headless mode has no visible window for manual CAPTCHA solving (zero bypass!):
                    # stop calling Playwright and continue cleanly via SerpApi discovery.
                    event_bus.emit(run_id, "tool.call", {
                        "agent_id": "job-search-agent",
                        "tool": "search_naukri_playwright",
                        "status": "warning",
                        "summary": "Naukri gated the cloud IP (no visible browser to solve manually; zero bypass). Switching to SerpApi.",
                    })
                    playwright_unavailable = True
                    break
                payload = {"kind": "captcha_required", "url": res.get("challenge_url"), "reason": "Naukri CAPTCHA or login wall detected in visible Chromium. Solve manually, then click Resume."}
                a2a_router.update_status(task.task_id, "input_required")
                with get_conn() as conn:
                    conn.execute("UPDATE runs SET status='input_required', interrupt_json=? WHERE run_id=?", (json_dumps(payload), run_id))
                event_bus.emit(run_id, "captcha.required", {"run_id": run_id, **payload})
                return

            new_here = 0
            for card in res.get("cards", []):
                if card["company_norm"] in blocked_cos or not _passes_preferences(card):
                    continue
                if card["job_id"] in seen_and_run_excluded or card["job_id"] in discovered_map:
                    continue
                discovered_map[card["job_id"]] = card
                seen_and_run_excluded.add(card["job_id"])
                new_here += 1
                event_bus.emit(run_id, "job.discovered", {
                    "job_id": card["job_id"],
                    "title": card["title"],
                    "company": card["company"],
                    "source": "playwright",
                })
                if len(discovered_map) >= max_jd_reads:
                    break
            event_bus.emit(run_id, "tool.call", {
                "agent_id": "job-search-agent",
                "tool": "search_naukri_playwright",
                "status": "ok",
                "summary": f"'{role}' / '{loc}': found {new_here} new jobs matching preferences (total new={len(discovered_map)}/{max_jd_reads}).",
            })

    # 2. SerpApi secondary discovery across ALL roles (fills remaining slots with unseen jobs)
    if len(discovered_map) < max_jd_reads and get_secret("SERPAPI_API_KEY"):
        for role in roles:
            if len(discovered_map) >= max_jd_reads or serpapi_used >= max_serpapi or a2a_router.is_canceled(run_id):
                break
            loc = locations[0]
            try:
                gj = search_google_jobs_raw(f"{role} {loc}", location=loc, chips=f"date_posted:{job_age}days" if job_age <= 3 else "date_posted:week")
                if not gj.get("from_cache"):
                    serpapi_used += 1
                for card in gj.get("cards", []):
                    if card["job_id"] in already_seen_ids or card["company_norm"] in blocked_cos or not _passes_preferences(card):
                        continue
                    if card["job_id"] in discovered_map:
                        discovered_map[card["job_id"]]["source"] = "merged"
                    elif len(discovered_map) < max_jd_reads:
                        discovered_map[card["job_id"]] = card
                        seen_and_run_excluded.add(card["job_id"])
                        event_bus.emit(run_id, "job.discovered", {"job_id": card["job_id"], "title": card["title"], "company": card["company"], "source": "serpapi_gjobs"})
            except Exception as se:
                event_bus.emit(run_id, "tool.call", {"agent_id": "job-search-agent", "tool": "search_serpapi_google_jobs", "status": "warning", "summary": str(se)[:160]})

            if len(discovered_map) < max_jd_reads and serpapi_used < max_serpapi:
                try:
                    rec = "qdr:d" if job_age <= 1 else ("qdr:w" if job_age <= 7 else "qdr:m")
                    ns = search_naukri_site_raw(role=role, location=loc, recency=rec, num=20)
                    if not ns.get("from_cache"):
                        serpapi_used += 1
                    for card in ns.get("cards", []):
                        if card["job_id"] in already_seen_ids or card["company_norm"] in blocked_cos or not _passes_preferences(card):
                            continue
                        if card["job_id"] in discovered_map:
                            discovered_map[card["job_id"]]["source"] = "merged"
                        elif len(discovered_map) < max_jd_reads:
                            discovered_map[card["job_id"]] = card
                            seen_and_run_excluded.add(card["job_id"])
                            event_bus.emit(run_id, "job.discovered", {"job_id": card["job_id"], "title": card["title"], "company": card["company"], "source": "serpapi_site"})
                except Exception as se:
                    event_bus.emit(run_id, "tool.call", {"agent_id": "job-search-agent", "tool": "search_serpapi_naukri_site", "status": "warning", "summary": str(se)[:160]})
    elif not get_secret("SERPAPI_API_KEY"):
        event_bus.emit(run_id, "tool.call", {
            "agent_id": "job-search-agent",
            "tool": "serpapi",
            "status": "skipped",
            "summary": "SERPAPI_API_KEY not set — continuing with Playwright Naukri discovery only.",
        })

    if not discovered_map:
        event_bus.emit(run_id, "tool.call", {
            "agent_id": "job-search-agent",
            "tool": "search_summary",
            "status": "warning",
            "summary": f"0 brand-new jobs left within last {job_age}d across {roles}. Tip: increase Max Job Age (e.g. 7 or 15 days) or add more roles.",
        })

    # 3. Full JD reading via Chromium for Naukri URLs lacking full JD text
    candidates = list(discovered_map.values())[:max_jd_reads]
    for card in candidates:
        if a2a_router.is_canceled(run_id):
            return
        if playwright_unavailable:
            break
        if "naukri.com/job-listings" in card["apply_url"].lower() and len(card.get("jd_text", "")) < 250:
            try:
                jd = fetch_naukri_jd_sync(card["apply_url"], location_badge=card.get("location_badge", ""), headless=headless_mode)
                if jd.get("challenge_detected"):
                    if headless_mode:
                        # No visible browser in cloud mode (zero bypass!): stop further Naukri JD hits
                        # and score collected cards from their snippets / SerpApi descriptions.
                        event_bus.emit(run_id, "tool.call", {
                            "agent_id": "job-search-agent",
                            "tool": "fetch_naukri_jd_playwright",
                            "status": "warning",
                            "summary": "Naukri gated JD page from cloud IP (zero bypass). Stopping further JD fetches; scoring from collected snippets/SerpApi.",
                        })
                        playwright_unavailable = True
                        break
                    payload = {"kind": "captcha_required", "url": jd.get("challenge_url"), "reason": "Naukri CAPTCHA detected while reading a job description. Solve manually, then click Resume."}
                    a2a_router.update_status(task.task_id, "input_required")
                    with get_conn() as conn:
                        conn.execute("UPDATE runs SET status='input_required', interrupt_json=? WHERE run_id=?", (json_dumps(payload), run_id))
                    event_bus.emit(run_id, "captcha.required", {"run_id": run_id, **payload})
                    return
                if jd.get("ok"):
                    card["jd_text"] = jd["jd_text"]
                    card["exp_body_min"] = jd.get("exp_body_min")
                    card["exp_body_max"] = jd.get("exp_body_max")
                    card["location_jd_caveat"] = jd.get("location_jd_caveat")
                    if jd.get("header_company") and card["company"] == "Unknown":
                        card["company"] = jd["header_company"]
            except Exception as je:
                event_bus.emit(run_id, "tool.call", {"agent_id": "job-search-agent", "tool": "fetch_naukri_jd_playwright", "status": "warning", "summary": f"{card['job_id']}: {str(je)[:100]}"})

    with get_conn() as conn:
        conn.execute("UPDATE runs SET serpapi_calls_used=?, primary_model=? WHERE run_id=?", (serpapi_used, model_used, run_id))

    saved_jobs = upsert_raw_jobs(run_id, candidates)

    # 4. Dispatch A2A Artifact (job_batch.raw_jds.v1) -> job-scoring-agent (NO direct Python call!)
    mem_ver = get_memory_version()
    art = A2AArtifactEnvelope(
        task_id=task.task_id,
        context_id=run_id,
        producer_agent="job-search-agent",
        artifact_type="job_batch.raw_jds.v1",
        parts=[A2AArtifactPart(kind="data", mime_type="application/json", content={"jobs": saved_jobs})],
        provenance={"model_used": model_used, "serpapi_calls_used": serpapi_used, "memory_snapshot_version": mem_ver},
    )
    a2a_router.save_artifact(art)

    next_task = A2ATaskEnvelope(
        context_id=run_id,
        trace_id=task.trace_id,
        parent_task_id=task.task_id,
        from_agent="job-search-agent",
        to_agent="job-scoring-agent",
        skill_id="score_job_batch",
        memory_snapshot_version=mem_ver,
        input_artifact_ids=[art.artifact_id],
        payload={"job_count": len(saved_jobs)},
    )
    a2a_router.enqueue_task(next_task)


def handle_search_task(task: A2ATaskEnvelope, artifacts: List[A2AArtifactEnvelope]) -> None:
    resume = bool(task.payload.get("resume_after_captcha"))
    _deterministic_collect_and_dispatch(task, resume_after_captcha=resume)
