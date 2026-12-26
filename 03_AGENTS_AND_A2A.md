# 03 — Agents, Agent Cards & A2A Protocol Specification

> **Core Design Principle:** Three autonomous, **memory-equipped** agents communicate **strictly through JSON Agent Cards and A2A Task/Artifact Envelopes** routed by a local A2A Task Queue — **no hardcoded sequential Python pipeline** (`search() -> score() -> write()` is prohibited). Each agent autonomously calls its tools in a ReAct loop, consults persistent preference memory learned from user clicks (`Apply` / `Irrelevant`), and hands off work by invoking the `dispatch_a2a_task` tool.

---

## 1. Agent Topology Overview

| Agent ID | Runtime Framework | ReAct Loop Implementation | Primary Responsibility | Memory Namespaces Read / Write |
| :--- | :--- | :--- | :--- | :--- |
| **`job-search-agent`** | **`deepagents 0.2.8`** (`create_deep_agent` → `CompiledStateGraph`) | Middleware-augmented ReAct loop (`FilesystemMiddleware` + `SubAgentMiddleware` + `patch_tool_calls` + `StoreBackend`) | Plans role/location queries, spawns parallel Playwright & SerpApi scouts, handles CAPTCHA `interrupt()`, reads full JDs, dedups & filters dismissed roles, dispatches `raw_jds.v1` task. | **R:** `preferences`, `dismissed_jobs`, `company_signals`, `/memories/user_preferences.md`  \n**W:** `seen_jobs`, `run_notes` |
| **`job-scoring-agent`** | **`langgraph 1.0.5`** (`StateGraph` + `MessagesState`) | Explicit `llm.bind_tools(tools)` + `ToolNode(handle_tool_errors=...)` + `tools_condition` | Loads sanitized resume + learned memory, scores every JD 0–100 in coverage-verified batches (strictly resume-grounded, zero fake skills), dispatches `scored.v1` task. | **R:** `preferences`, `positive_signals`, `company_signals`, `sanitized_resume`  \n**W:** `score_audit` |
| **`writer-agent`** | **`langgraph 1.0.5`** (`StateGraph` + `MessagesState`) | Explicit `llm.bind_tools(tools)` + `ToolNode(handle_tool_errors=...)` + `tools_condition` | Filters **`score > 80`**, runs two-way Google Sheets + `.xlsx` mirror sync, refreshes `Naukri Optimizer` (grounded skill gaps), updates dashboard snapshot & SSE stream. | **R:** `preferences`, `dismissed_jobs`, `applied_jobs`, `sheet_sync_state`  \n**W:** `sheet_sync_state`, `optimizer_history` |

### Why `deepagents` Specifically for `job-search-agent`
Verified against installed `deepagents==0.2.8`:
- **`CompositeBackend`** routes:
  - default (ephemeral scratchpad) → `StateBackend`
  - `/memories/` (persistent cross-run feedback rules & search notes) → `StoreBackend` (backed by LangGraph `BaseStore`)
  - `/workspace/` (evicted raw JD HTML/JSON dumps) → `FilesystemBackend(root_dir="%LOCALAPPDATA%/UPwing/workspace", virtual_mode=True)`
- **`FilesystemMiddleware(tool_token_limit_before_evict=20000)`** automatically spills bulky Playwright JD dumps to disk/state so search context stays tiny and free-tier token quotas last.
- **`SubAgentMiddleware`** spawns ephemeral parallel `SubAgent` scouts (`naukri-playwright-scout`, `serpapi-scout`) via the built-in `task` tool when multiple target roles/locations are configured.
- **`patch_tool_calls`** automatically repairs dangling tool-call messages if a run pauses mid-execution (e.g., Naukri CAPTCHA/login `interrupt()`).
- **`interrupt_on`** integrates native LangGraph HITL pause/resume for human login/CAPTCHA resolution.

### Why Explicit `StateGraph` ReAct for `job-scoring-agent` & `writer-agent`
- Both agents have crisp, bounded toolsets and strict post-conditions (`100% JD ID coverage` + `no_fake_skills` validator for Scoring; `score > 80` gate + atomic `.xlsx` mirror + two-way Sheet merge for Writer).
- Wiring `llm.bind_tools(tools)` → `ToolNode(tools, handle_tool_errors=...)` → `tools_condition` gives full transparency for SSE step streaming, deterministic validation nodes, and exact A2A envelope emission without unnecessary subagent overhead.

---

## 2. JSON Agent Cards

Every agent publishes a machine-readable Agent Card under `agents/cards/*.json`, served locally at `GET /api/a2a/agents`.

### 2.1 `job-search-agent.card.json`

```json
{
  "agent_id": "job-search-agent",
  "name": "Job Search Agent",
  "version": "1.0.0",
  "description": "Deep autonomous discovery agent that searches live Naukri listings via visible Playwright Chromium and SerpApi, reads full job descriptions, applies learned negative-feedback filters, pauses on CAPTCHA/login, and dispatches verified JD batches via A2A.",
  "runtime": {
    "framework": "deepagents",
    "version": "0.2.8",
    "constructor": "create_deep_agent",
    "model_tier": "primary_flash",
    "fallback_chain_ref": "model_policy.json"
  },
  "transport": {
    "protocol": "a2a-local-v1",
    "endpoint": "local://a2a/job-search-agent",
    "health_url": "http://127.0.0.1:8765/api/a2a/agents/job-search-agent"
  },
  "capabilities": {
    "streaming": true,
    "push_notifications": true,
    "state_transition_history": true,
    "persistent_memory": true,
    "human_in_the_loop_interrupt": true,
    "parallel_subagents": true
  },
  "skills": [
    {
      "id": "discover_jobs",
      "name": "Multi-Source Job Discovery & Full JD Reader",
      "description": "Queries Naukri (visible Chromium) and SerpApi (google_jobs + site:naukri.com/job-listings), deduplicates canonical job IDs, skips dismissed/applied jobs, reads full JDs, and routes raw_jds.v1 to job-scoring-agent.",
      "input_modes": ["application/json"],
      "output_modes": ["application/json", "text/markdown"],
      "accepted_task_schemas": ["search.request.v1"],
      "emitted_artifact_schemas": ["job_batch.raw_jds.v1"]
    }
  ],
  "tools": [
    "search_naukri_playwright",
    "fetch_naukri_jd_playwright",
    "search_serpapi_google_jobs",
    "search_serpapi_naukri_site",
    "read_sanitized_resume",
    "recall_user_preferences",
    "check_job_dedup",
    "dispatch_a2a_task"
  ],
  "subagents": [
    {
      "name": "naukri-playwright-scout",
      "tools": ["search_naukri_playwright", "fetch_naukri_jd_playwright", "check_job_dedup"]
    },
    {
      "name": "serpapi-scout",
      "tools": ["search_serpapi_google_jobs", "search_serpapi_naukri_site", "check_job_dedup"]
    }
  ],
  "memory_namespaces": {
    "read": [
      ["preferences", "{user_id}", "negative_rules"],
      ["preferences", "{user_id}", "dismissed_jobs"],
      ["preferences", "{user_id}", "company_signals"],
      ["preferences", "{user_id}", "positive_signals"]
    ],
    "write": [
      ["state", "{user_id}", "seen_jobs"],
      ["runs", "{run_id}", "search_notes"]
    ],
    "store_backend_prefix": "/memories/"
  },
  "guardrails": {
    "headless": false,
    "captcha_bypass": false,
    "password_storage": false,
    "pii_allowed_in_prompts": false,
    "max_serpapi_calls_per_run": 6,
    "max_jd_reads_per_run": 30,
    "tool_token_eviction_limit": 20000
  },
  "auth": {
    "scheme": "localhost-session-token"
  },
  "sla": {
    "soft_timeout_seconds": 300,
    "max_retries": 1
  }
}
```

### 2.2 `job-scoring-agent.card.json`

```json
{
  "agent_id": "job-scoring-agent",
  "name": "Job Scoring Agent",
  "version": "1.0.0",
  "description": "Autonomous LangGraph ReAct agent that reads full job descriptions and a PII-stripped resume, applies learned preference memory (capped soft delta), validates 100% batch coverage and zero fabricated skills, and dispatches scored.v1 artifacts via A2A.",
  "runtime": {
    "framework": "langgraph",
    "version": "1.0.5",
    "pattern": "StateGraph + bind_tools + ToolNode + tools_condition",
    "model_tier": "reasoning_or_primary_flash",
    "fallback_chain_ref": "model_policy.json"
  },
  "transport": {
    "protocol": "a2a-local-v1",
    "endpoint": "local://a2a/job-scoring-agent",
    "health_url": "http://127.0.0.1:8765/api/a2a/agents/job-scoring-agent"
  },
  "capabilities": {
    "streaming": true,
    "push_notifications": true,
    "state_transition_history": true,
    "persistent_memory": true,
    "human_in_the_loop_interrupt": false,
    "parallel_subagents": false
  },
  "skills": [
    {
      "id": "score_job_batch",
      "name": "Grounded Resume-to-JD Confidence Scoring",
      "description": "Evaluates candidate JDs in verified batches of 5-8 on a 0-100 rubric using only verified resume evidence plus bounded user-preference memory adjustments. Dispatches scored.v1 to writer-agent.",
      "input_modes": ["application/json"],
      "output_modes": ["application/json"],
      "accepted_task_schemas": ["job_batch.raw_jds.v1"],
      "emitted_artifact_schemas": ["job_batch.scored.v1"]
    }
  ],
  "tools": [
    "read_sanitized_resume",
    "recall_user_preferences",
    "write_job_scores_batch",
    "dispatch_a2a_task"
  ],
  "memory_namespaces": {
    "read": [
      ["preferences", "{user_id}", "negative_rules"],
      ["preferences", "{user_id}", "positive_signals"],
      ["preferences", "{user_id}", "company_signals"]
    ],
    "write": [
      ["audit", "{run_id}", "score_rationale"]
    ]
  },
  "guardrails": {
    "pii_allowed_in_prompts": false,
    "ctc_allowed_in_prompts": false,
    "no_fake_skills_validator": true,
    "batch_size": 6,
    "require_full_id_coverage": true,
    "max_preference_delta_abs": 20,
    "shortlist_threshold_note": "Tags >80; Writer Agent enforces export gate"
  },
  "auth": {
    "scheme": "localhost-session-token"
  },
  "sla": {
    "soft_timeout_seconds": 180,
    "max_retries": 2
  }
}
```

### 2.3 `writer-agent.card.json`

```json
{
  "agent_id": "writer-agent",
  "name": "Writer & Sync Agent",
  "version": "1.0.0",
  "description": "Autonomous LangGraph ReAct agent that filters score > 80 matches, performs two-way Google Sheets + local .xlsx mirror synchronization, refreshes resume-grounded Naukri Optimizer recommendations, and emits dashboard refresh SSE events.",
  "runtime": {
    "framework": "langgraph",
    "version": "1.0.5",
    "pattern": "StateGraph + bind_tools + ToolNode + tools_condition",
    "model_tier": "primary_flash",
    "fallback_chain_ref": "model_policy.json"
  },
  "transport": {
    "protocol": "a2a-local-v1",
    "endpoint": "local://a2a/writer-agent",
    "health_url": "http://127.0.0.1:8765/api/a2a/agents/writer-agent"
  },
  "capabilities": {
    "streaming": true,
    "push_notifications": true,
    "state_transition_history": true,
    "persistent_memory": true,
    "human_in_the_loop_interrupt": false,
    "parallel_subagents": false
  },
  "skills": [
    {
      "id": "publish_and_sync",
      "name": "Top-Match Export, Two-Way Sheet Sync & Naukri Optimizer",
      "description": "Filters score > 80, writes clickable Naukri links and descriptions to Google Sheets + .xlsx mirror, reconciles user-edited statuses back into SQLite, updates Naukri Optimizer without fabricating skills, and triggers dashboard refresh.",
      "input_modes": ["application/json"],
      "output_modes": ["application/json", "text/markdown"],
      "accepted_task_schemas": ["job_batch.scored.v1", "sheet.pull_only.v1"],
      "emitted_artifact_schemas": ["run.summary_and_optimizer.v1"]
    }
  ],
  "tools": [
    "read_sanitized_resume",
    "recall_user_preferences",
    "pull_sheet_status_updates",
    "sync_jobs_to_sheets",
    "update_naukri_optimizer",
    "refresh_dashboard_snapshot",
    "record_user_feedback"
  ],
  "memory_namespaces": {
    "read": [
      ["preferences", "{user_id}", "negative_rules"],
      ["preferences", "{user_id}", "dismissed_jobs"],
      ["state", "{user_id}", "applied_jobs"],
      ["state", "{user_id}", "sheet_sync_state"]
    ],
    "write": [
      ["state", "{user_id}", "sheet_sync_state"],
      ["optimizer", "{user_id}", "snapshots"]
    ]
  },
  "guardrails": {
    "top_match_min_score_exclusive": 80,
    "formula_injection_escape": true,
    "atomic_xlsx_write": true,
    "respect_user_owned_sheet_columns": true,
    "no_fake_skills_in_optimizer": true,
    "pii_allowed_in_sheet": false
  },
  "auth": {
    "scheme": "localhost-session-token"
  },
  "sla": {
    "soft_timeout_seconds": 120,
    "max_retries": 2
  }
}
```

---

## 3. A2A Task & Artifact Envelope Schemas

### 3.1 `A2ATaskEnvelope` (Pydantic v2 Contract)

```python
TaskStatus = Literal[
    "submitted",
    "working",
    "input_required",   # e.g., CAPTCHA / login pause
    "completed",
    "failed",
    "canceled",
]

class A2ATaskEnvelope(BaseModel):
    protocol: Literal["a2a-local-v1"] = "a2a-local-v1"
    task_id: str                        # UUIDv7 / ULID
    context_id: str                     # Run ID grouping all tasks in one trigger
    trace_id: str                       # Distributed trace correlation ID
    parent_task_id: str | None = None
    from_agent: str                     # "dashboard" | "job-search-agent" | "job-scoring-agent"
    to_agent: str                       # Verified against Agent Card registry
    skill_id: str
    status: TaskStatus = "submitted"
    priority: Literal["low", "normal", "high"] = "normal"
    idempotency_key: str                # sha256(context_id + to_agent + skill_id + input_checksum)
    memory_snapshot_version: int        # Ensures all 3 agents see consistent preference version
    input_artifact_ids: list[str] = []
    payload: dict[str, Any] = {}        # Lightweight control params; large data goes in Artifacts
    error: dict[str, Any] | None = None
    retry_count: int = 0
    created_at: datetime
    updated_at: datetime
```

### 3.2 `A2AArtifactEnvelope` (Pydantic v2 Contract)

```python
class A2AArtifactPart(BaseModel):
    kind: Literal["data", "text", "file_ref"]
    mime_type: str = "application/json"
    content: dict[str, Any] | str

class A2AArtifactEnvelope(BaseModel):
    protocol: Literal["a2a-local-v1"] = "a2a-local-v1"
    artifact_id: str
    task_id: str
    context_id: str
    producer_agent: str
    artifact_type: Literal[
        "job_batch.raw_jds.v1",
        "job_batch.scored.v1",
        "feedback.irrelevant.v1",
        "run.summary_and_optimizer.v1",
    ]
    schema_version: str = "1.0.0"
    pii_redacted: Literal[True] = True
    parts: list[A2AArtifactPart]
    checksum_sha256: str
    provenance: dict[str, Any]          # model_used, tool_versions, memory_snapshot_version
    created_at: datetime
```

---

## 4. Concrete Example Envelopes

### 4.1 Search Agent → Scoring Agent (`job_batch.raw_jds.v1`)

```json
{
  "task": {
    "protocol": "a2a-local-v1",
    "task_id": "01JGS8K2M4X9Q7T1R5N2V8B6CD",
    "context_id": "run_20261226_235500",
    "trace_id": "tr_91a4f02c",
    "parent_task_id": "01JGS8J9A0B1C2D3E4F5G6H7IJ",
    "from_agent": "job-search-agent",
    "to_agent": "job-scoring-agent",
    "skill_id": "score_job_batch",
    "status": "submitted",
    "priority": "normal",
    "idempotency_key": "sha256:4f8d...c19a",
    "memory_snapshot_version": 14,
    "input_artifact_ids": ["art_raw_01"],
    "payload": {"batch_count": 2, "job_count": 12, "skipped_by_memory": 7},
    "retry_count": 0,
    "created_at": "2026-12-26T18:25:12Z",
    "updated_at": "2026-12-26T18:25:12Z"
  },
  "artifact": {
    "artifact_id": "art_raw_01",
    "task_id": "01JGS8J9A0B1C2D3E4F5G6H7IJ",
    "context_id": "run_20261226_235500",
    "producer_agent": "job-search-agent",
    "artifact_type": "job_batch.raw_jds.v1",
    "schema_version": "1.0.0",
    "pii_redacted": true,
    "parts": [
      {
        "kind": "data",
        "mime_type": "application/json",
        "content": {
          "jobs": [
            {
              "job_id": "naukri:231226030918",
              "source": "playwright+serpapi",
              "title": "AI Engineer",
              "company": "Talent Join",
              "location_badge": "Remote (Hiring office: Bengaluru)",
              "location_jd_caveat": "Candidates currently based in Hyderabad preferred",
              "exp_badge": "0-5 Yrs",
              "exp_from_title": null,
              "exp_from_jd_body": [1, 3],
              "salary_text": "9-15 Lacs PA",
              "posted_age_raw": "3 days ago",
              "posted_age_days": 3,
              "is_promoted": false,
              "apply_url": "https://www.naukri.com/job-listings-ai-engineer-talent-join-bengaluru-0-to-5-years-231226030918",
              "jd_text": "Full extracted JD text (2,122 chars)..."
            }
          ]
        }
      }
    ],
    "checksum_sha256": "sha256:9c21...b844",
    "provenance": {
      "model_used": "PENDING_KEY",
      "playwright_version": "1.60.0",
      "memory_snapshot_version": 14
    },
    "created_at": "2026-12-26T18:25:12Z"
  }
}
```

### 4.2 Scoring Agent → Writer Agent (`job_batch.scored.v1`)

```json
{
  "artifact_id": "art_scored_01",
  "task_id": "01JGS8K2M4X9Q7T1R5N2V8B6CD",
  "context_id": "run_20261226_235500",
  "producer_agent": "job-scoring-agent",
  "artifact_type": "job_batch.scored.v1",
  "schema_version": "1.0.0",
  "pii_redacted": true,
  "parts": [
    {
      "kind": "data",
      "mime_type": "application/json",
      "content": {
        "scored_jobs": [
          {
            "job_id": "naukri:231226030918",
            "score_total": 84,
            "score_base": 82,
            "preference_delta": 2,
            "dimension_scores": {
              "role_title_fit": 20,
              "core_skills_overlap": 29,
              "experience_alignment": 15,
              "location_mode_fit": 8,
              "project_domain_evidence": 10
            },
            "matched_skills_verified": ["Python", "LangChain", "LangGraph", "RAG", "FastAPI"],
            "missing_skills_gap": ["Deepgram", "LiveKit/WebSockets"],
            "resume_evidence_quotes": ["Built multi-agent LangGraph RAG service using FastAPI"],
            "jd_risk_flags": ["JD body asks 3+ yrs in one bullet vs 0-5 badge", "Hyderabad preferred note"],
            "applied_memory_rules": ["pos_rule_langgraph_agent"],
            "no_fake_skills_verified": true,
            "shortlist_eligible": true
          }
        ],
        "coverage_check": {"input_count": 12, "output_count": 12, "missing_ids": []}
      }
    }
  ],
  "checksum_sha256": "sha256:aa19...701e",
  "provenance": {
    "model_used": "PENDING_KEY",
    "fallback_invoked": false,
    "memory_snapshot_version": 14
  },
  "created_at": "2026-12-26T18:25:48Z"
}
```

### 4.3 Dashboard → Memory & Agents (`feedback.irrelevant.v1`)

```json
{
  "artifact_id": "art_fb_0042",
  "task_id": "fb_20261226_190102",
  "context_id": "feedback_stream",
  "producer_agent": "dashboard",
  "artifact_type": "feedback.irrelevant.v1",
  "schema_version": "1.0.0",
  "pii_redacted": true,
  "parts": [
    {
      "kind": "data",
      "mime_type": "application/json",
      "content": {
        "job_id": "naukri:231226929618",
        "action": "irrelevant",
        "reason_code": "wrong_role",
        "user_note": "Hardware RTL role showing up under AI Engineer search",
        "extracted_signals": {
          "title_tokens": ["rtl", "design", "camera", "verification"],
          "company_norm": "qualcomm",
          "suppress_company": false
        },
        "learned_rule_created": {
          "rule_id": "neg_title_rtl_verification",
          "scope": "title_exclude_soft",
          "pattern": "rtl design|design verification",
          "penalty": -15,
          "confidence": 0.9,
          "user_editable": true
        },
        "memory_snapshot_version": 15
      }
    }
  ],
  "checksum_sha256": "sha256:7d02...f411",
  "provenance": {"actor": "user", "ui_action": "irrelevant_button"},
  "created_at": "2026-12-26T19:01:02Z"
}
```

---

## 5. Persistent Memory & Learning Loop Design

### 5.1 LangGraph `BaseStore` Namespace Hierarchy
- `("preferences", user_id, "negative_rules")` — Learned soft/hard title, keyword, seniority, and location penalties.
- `("preferences", user_id, "positive_signals")` — Boosted archetypes derived from manual `Apply` clicks & `Interview` statuses.
- `("preferences", user_id, "dismissed_jobs")` — Exact `job_id` suppressions (never re-fetched or re-scored).
- `("preferences", user_id, "company_signals")` — Per-company irrelevant/apply tallies (only hard-blocks if user explicitly selects `Block this company`).
- `("state", user_id, "seen_jobs")` — Rolling 90-day dedup registry.
- `("state", user_id, "applied_jobs")` — Synced with Google Sheet user-owned columns.
- `("state", user_id, "sheet_sync_state")` — Last row hash, `last_synced_at`, offline queue.
- `("optimizer", user_id, "snapshots")` — Versioned Naukri Optimizer headline/skill suggestions.

### 5.2 Rule Synthesis & Anti-Drift Safeguards
1. **Immediate job suppression:** Every `Irrelevant` click immediately adds `job_id` to `dismissed_jobs` (`ttl=None`).
2. **Soft rule induction:** One click records a candidate signal (`confidence=0.45`, penalty `-5`); ≥2 clicks sharing the same `reason_code` + token/pattern promote it to an active soft rule (`-8` to `-15`).
3. **Bounded impact:** Total `preference_delta` across all rules is strictly clamped to **`[-20, +20]`** so learned bias can never silently zero out a genuinely strong new role unless explicitly excluded by the user.
4. **No silent auto-blocking of companies or core target titles:** Hard exclusions (`block company` / `exclude title`) require explicit confirmation checkbox in the popover or Settings.
5. **100% Inspectable & Reversible:** Every rule is displayed in the Dashboard **Memory & Preferences** panel with `triggered_count`, `source_job_ids`, `Edit`, `Pause`, and `Delete` actions.
6. **Zero hallucinated resume skills:** Even when `Naukri Optimizer` notices recurring missing skills across high-scoring JDs, it outputs them strictly under **"Skills to Learn / Highlight ONLY if You Have Them"** — never mutates the resume truth table.

---

## 6. Reliability, Concurrency & HITL Interrupts

- **No Static Pipeline:** `A2ARouter` pulls queued `submitted` envelopes from SQLite `a2a_tasks` and invokes the target `CompiledStateGraph` matching `to_agent` in `agents/cards/`. Dead-letter queue catches envelopes exceeding `max_retries`.
- **Idempotency:** Duplicate `idempotency_key` submissions return the existing task ID without re-calling Playwright/SerpApi/Sheets.
- **Checkpointer Threading:** `thread_id = f"{context_id}:{agent_id}"`. In dev (`langgraph-checkpoint 2.1.1`), `InMemorySaver` runs with `JsonPlusSerializer(allowed_objects="messages")`; in production, install `langgraph-checkpoint-sqlite` and switch to `SqliteSaver` + `SqliteStore` inside `%LOCALAPPDATA%\UPwing\langgraph.db`.
- **CAPTCHA / Login Pause:** When `fetch_naukri_jd_playwright` or `search_naukri_playwright` returns `challenge_detected=True`, Search Agent triggers `interrupt({"kind": "captcha_required", "url": url, "tab_hint": "Visible Chromium window"})`. State persists at checkpoint; `patch_tool_calls` guarantees clean resumption when UI posts `Command(resume={"resolved": True})`.
