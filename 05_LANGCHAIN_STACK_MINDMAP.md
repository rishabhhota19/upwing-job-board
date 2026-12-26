# 05 — LangChain, LangGraph & DeepAgents Stack Mind Map

> **Purpose:** Visual mind map and exact primitive-level mapping showing how **`langchain-core 1.4.7`**, **`langchain 1.2.0`**, **`langchain-google-genai 4.1.2`**, **`langgraph 1.0.5`**, and **`deepagents 0.2.8`** fit together in the local multi-agent **Job Search & Apply Board** — including what we deliberately **skipped**.  
> **All package versions and API signatures verified directly in this Python `3.13.5` environment (`2026-12-26`).**

---

## 1. Visual Mind Map (Mermaid `flowchart LR`)

*(Rendered using `flowchart LR` for guaranteed compatibility across GitHub, VS Code, and Antigravity Mermaid renderers.)*

```mermaid
flowchart LR
    ROOT(("Job Search & Apply Board\nAgentic Stack\n(Python 3.13.5)"))

    %% ── Branch 1: LangChain Core & Gemini ──
    B1["langchain-core 1.4.7\n& google-genai"]
    ROOT --> B1
    B1 --> B1a["@tool + Pydantic args_schema\n(Playwright, SerpApi, Sheets, Internal)"]
    B1 --> B1b["ChatGoogleGenerativeAI\n(langchain-google-genai 4.1.2\n+ google-genai 1.75.0)"]
    B1 --> B1c["Explicit google_api_key override\n(beats GOOGLE_API_KEY shadow!)"]
    B1 --> B1d["bind_tools() + with_structured_output()\n(tool calling + Scoring batch JSON)"]
    B1 --> B1e["extract_text() normalizer\n(guards list content blocks)"]
    B1 --> B1f["Messages: System / Human / AI / Tool"]

    %% ── Branch 2: LangChain 1.2.0 ──
    B2["langchain 1.2.0\nMiddleware & Contracts"]
    ROOT --> B2
    B2 --> B2a["AgentMiddleware base\n(hook point for logging & PII check)"]
    B2 --> B2b["ToolStrategy / ProviderStrategy\n(structured output in deepagents)"]
    B2 --> B2c["InterruptOnConfig\n(CAPTCHA / login HITL pause config)"]
    B2 --> B2d["SKIPPED: legacy AgentExecutor\n& LLMChain (deprecated)"]

    %% ── Branch 3: LangGraph 1.0.5 ──
    B3["langgraph 1.0.5\n& Checkpoint 2.1.1"]
    ROOT --> B3
    B3 --> B3a["StateGraph + MessagesState\n+ add_messages reducer\n(Scoring & Writer Agents)"]
    B3 --> B3b["ToolNode(handle_tool_errors=...)\n+ tools_condition ReAct loop"]
    B3 --> B3c["interrupt() + Command(resume=...)\n(Visible Chromium CAPTCHA pause)"]
    B3 --> B3d["RetryPolicy & StreamWriter\n(retries + SSE live telemetry)"]
    B3 --> B3e["ToolRuntime / InjectedStore\n(safe memory injection into tools)"]
    B3 --> B3f["Checkpointer:\nInMemorySaver (dev) -> SqliteSaver (prod)\nJsonPlusSerializer(allowed_objects=...)"]
    B3 --> B3g["Long-Term Memory:\nInMemoryStore / BaseStore\n(feedback rules & dismissed jobs)"]

    %% ── Branch 4: DeepAgents 0.2.8 ──
    B4["deepagents 0.2.8\nJob Search Agent ONLY"]
    ROOT --> B4
    B4 --> B4a["create_deep_agent()\n-> CompiledStateGraph"]
    B4 --> B4b["CompositeBackend Routing:\nStateBackend (scratchpad)\nStoreBackend (/memories/)\nFilesystemBackend (/workspace/)"]
    B4 --> B4c["FilesystemMiddleware\n(tool_token_limit_before_evict=20000\nprevents JD context overflow)"]
    B4 --> B4d["SubAgentMiddleware (task tool):\nnaukri-playwright-scout\nserpapi-scout (parallel!)"]
    B4 --> B4e["patch_tool_calls middleware\n(repairs dangling calls after pause)"]
    B4 --> B4f["interrupt_on\n(native HITL on challenge_detected)"]

    %% ── Branch 5: Custom A2A + Feedback Overlay ──
    B5["Custom Local Overlay\n(A2A + Privacy + Feedback)"]
    ROOT --> B5
    B5 --> B5a["JSON Agent Cards\n(agents/cards/*.card.json)"]
    B5 --> B5b["A2ATaskEnvelope &\nA2AArtifactEnvelope (Pydantic)"]
    B5 --> B5c["SQLite A2A Router\n(no hardcoded sequential edges!)"]
    B5 --> B5d["PII Firewall + no_fake_skills\n(deterministic Python gates)"]
    B5 --> B5e["Irrelevant / Apply Feedback Loop\n(SQLite <-> BaseStore <-> /memories/)"]

    %% ── Styling ──
    classDef rootNode fill:#0f172a,stroke:#38bdf8,stroke-width:3px,color:#f8fafc
    classDef coreNode fill:#1e3a8a,stroke:#60a5fa,stroke-width:2px,color:#eff6ff
    classDef lcNode fill:#312e81,stroke:#818cf8,stroke-width:2px,color:#eef2ff
    classDef lgNode fill:#065f46,stroke:#34d399,stroke-width:2px,color:#ecfdf5
    classDef daNode fill:#7c2d12,stroke:#fb923c,stroke-width:2px,color:#fff7ed
    classDef a2aNode fill:#581c87,stroke:#c084fc,stroke-width:2px,color:#faf5ff
    classDef leafNode fill:#f8fafc,stroke:#94a3b8,stroke-width:1px,color:#0f172a

    class ROOT rootNode
    class B1 coreNode
    class B2 lcNode
    class B3 lgNode
    class B4 daNode
    class B5 a2aNode
    class B1a,B1b,B1c,B1d,B1e,B1f,B2a,B2b,B2c,B2d,B3a,B3b,B3c,B3d,B3e,B3f,B3g,B4a,B4b,B4c,B4d,B4e,B4f,B5a,B5b,B5c,B5d,B5e leafNode
```

---

## 2. Layer-by-Layer Architecture Tree (Quick Scan)

```text
Job Search & Apply Board
├── Layer 0: Deterministic Guardrails & Local Data (Non-LLM)
│   ├── PII Redaction Firewall (strips email, phone, address, CTC)
│   ├── no_fake_skills Validator + Formula-Injection Escaper
│   ├── SQLite (WAL) in %LOCALAPPDATA%\UPwing\app.db
│   └── Model Router (live /v1beta/models + 429 circuit breaker)
│
├── Layer 1: langchain-core 1.4.7 + langchain-google-genai 4.1.2 (google-genai 1.75.0)
│   ├── @tool + Pydantic args_schema   ──► 3 external + 8 internal tools
│   ├── ChatGoogleGenerativeAI         ──► explicit google_api_key=GEMINI_API_KEY
│   ├── bind_tools()                   ──► tool-calling for all 3 agents
│   ├── with_structured_output()       ──► BatchScoreResult coverage-checked JSON
│   └── extract_text()                 ──► normalizes str | list content blocks
│
├── Layer 2: langchain 1.2.0
│   ├── AgentMiddleware                ──► cross-cutting hooks (inside create_deep_agent)
│   ├── ToolStrategy / ProviderStrategy──► typed response_format if needed
│   └── InterruptOnConfig              ──► pause policy passed to deepagents
│
├── Layer 3: langgraph 1.0.5 + langgraph-checkpoint 2.1.1
│   ├── StateGraph / MessagesState     ──► Job Scoring Agent & Writer Agent
│   ├── ToolNode + tools_condition     ──► ReAct loop with error recovery
│   ├── interrupt() + Command(resume)  ──► Visible Chromium CAPTCHA/login pause
│   ├── StreamWriter                   ──► Live SSE tool/agent events
│   ├── BaseStore (InMemory/Sqlite)    ──► Cross-run feedback memory namespaces
│   └── Checkpointer (InMemory/Sqlite) ──► Thread state + allowed_objects allowlist
│
├── Layer 4: deepagents 0.2.8 (built ON LangGraph!)
│   ├── create_deep_agent()            ──► Job Search Agent (CompiledStateGraph)
│   ├── CompositeBackend               ──► StateBackend + StoreBackend(/memories/) + FilesystemBackend(/workspace/)
│   ├── FilesystemMiddleware           ──► auto-evicts tool outputs > 20,000 tokens
│   ├── SubAgentMiddleware (`task`)    ──► parallel naukri-playwright-scout & serpapi-scout
│   └── patch_tool_calls               ──► heals dangling tool calls across CAPTCHA pauses
│
└── Layer 5: Local A2A Overlay (decouples the 3 CompiledStateGraphs)
    ├── JSON Agent Cards               ──► capabilities, skills, tools, guardrails
    ├── A2ATaskEnvelope / Artifact     ──► schema-validated, SHA-256 checksummed, pii_redacted=true
    ├── SQLite A2A Task Router         ──► NO hardcoded search() -> score() -> write()
    └── Feedback Loop                  ──► Irrelevant / Apply clicks -> learned_rules -> all 3 agents
```

---

## 3. Exact Primitive Usage Matrix

| Primitive | Package & Version | Used By | Exact Role in This Project | Why Chosen (or Alternative Rejected) |
| :--- | :--- | :--- | :--- | :--- |
| `@tool` + `args_schema` | `langchain-core 1.4.7` | All 3 agents | Wraps Playwright, SerpApi, Sheets, resume, memory, dedup, optimizer, and `dispatch_a2a_task` with Pydantic validation. | Single strongly typed contract shared by `bind_tools()` and `ToolNode`. |
| `ChatGoogleGenerativeAI` | `langchain-google-genai 4.1.2` | All 3 agents | Free-tier Gemini driver with explicit `google_api_key=GEMINI_API_KEY`. | Avoids `google-genai 1.75.0` silently choosing `GOOGLE_API_KEY` (live-verified quirk!). |
| `bind_tools()` | `langchain-core 1.4.7` | Scoring, Writer (and internally in Search) | Enables native Gemini function calling in ReAct loops. | Required to avoid fragile prompt-based ReAct text parsing. |
| `with_structured_output()` | `langchain-core 1.4.7` | Scoring Agent | Validates `BatchScoreResult` Pydantic schema for 5–8 JDs/batch. | Catches truncated JSON & enables automated missing-ID retry. |
| `AgentMiddleware` | `langchain 1.2.0` | Search Agent | Foundation used by `FilesystemMiddleware`, `SubAgentMiddleware`, and custom PII/logging hooks. | Composable hooks without rewriting the graph loop. |
| `StateGraph` + `MessagesState` + `add_messages` | `langgraph 1.0.5` | Scoring & Writer Agents | Explicit, minimal ReAct graph state with custom fields (`run_id`, `memory_snapshot_version`, `coverage_ok`). | Total transparency for SSE events, validation gates, and deterministic checks. |
| `ToolNode` (`handle_tool_errors`) | `langgraph 1.0.5` | Scoring & Writer Agents | Executes tool calls and feeds structured error JSON back to the LLM instead of crashing the run. | Lets agents recover from transient tool/validation errors gracefully. |
| `tools_condition` | `langgraph 1.0.5` | Scoring & Writer Agents | Routes `AIMessage` → `tools` if `tool_calls` present, else → post-validator / `END`. | Standard, minimal LangGraph ReAct conditional edge. |
| `interrupt()` + `Command(resume=...)` | `langgraph 1.0.5` | Search Agent (Playwright tool) | Freezes graph cleanly on CAPTCHA/login detection and resumes once user solves manually. | Native zero-bypass HITL pause with persisted state. |
| `RetryPolicy` | `langgraph 1.0.5` | Graph nodes | Bounded retries for transient `503` / network timeouts (bypassed for daily `429` quotas). | Keeps retry logic declarative instead of nested `try/except`. |
| `StreamWriter` | `langgraph 1.0.5` | All 3 agents | Streams structured `agent.state`, `tool.call`, and `job.scored` events to FastAPI SSE. | Low-latency UI progress without polling SQLite. |
| `ToolRuntime` / `InjectedStore` | `langgraph 1.0.5` | Memory & Search tools | Injects `BaseStore` into `@tool`s cleanly without exposing store handles in LLM JSON schemas. | Prevents prompt pollution and keeps tool args minimal. |
| `InMemorySaver` → `SqliteSaver` | `langgraph-checkpoint 2.1.1` *(+ `langgraph-checkpoint-sqlite` to install)* | All 3 agents | Thread-level checkpointing (`{run_id}:{agent_id}`) enabling pause/resume across restarts. | Install `langgraph-checkpoint-sqlite` before prod; pass explicit `allowed_objects` to silence `JsonPlusSerializer` warning. |
| `InMemoryStore` → `SqliteStore` (`BaseStore`) | `langgraph 1.0.5` | All 3 agents + API | Cross-run long-term memory namespaces (`preferences`, `dismissed_jobs`, `company_signals`, `positive_signals`). | Survives run boundaries — powers the `Irrelevant` / `Apply` feedback loop! |
| `create_deep_agent` | `deepagents 0.2.8` | **Job Search Agent** | Builds the deep discovery `CompiledStateGraph` with planning, memory backend, eviction, subagents, and tool-call repair. | Search has open-ended multi-source fan-out and giant raw JD payloads — ideal deep-agent workload. |
| `CompositeBackend` + `StateBackend` + `StoreBackend` + `FilesystemBackend` | `deepagents 0.2.8` | Job Search Agent | Routes ephemeral notes → state, `/memories/` → persistent `BaseStore`, `/workspace/` → local disk outside OneDrive. | Clean separation between scratch, persistent user preferences, and heavy evicted JD files. |
| `FilesystemMiddleware` (`tool_token_limit_before_evict=20000`) | `deepagents 0.2.8` | Job Search Agent | Automatically spills oversized Naukri DOM/JD responses to `/workspace/` and hands agent a reference handle. | Protects free-tier Gemini TPM/context limits from exploding on verbose pages. |
| `SubAgentMiddleware` (`SubAgent`) | `deepagents 0.2.8` | Job Search Agent | Spawns isolated `naukri-playwright-scout` & `serpapi-scout` subagents via `task` tool in parallel. | Keeps search planning thread uncluttered while fanning out across roles/sources. |
| `patch_tool_calls` | `deepagents 0.2.8` | Job Search Agent | Repairs orphaned/dangling tool-call messages if execution stops mid-turn on CAPTCHA/error. | Prevents Gemini API `400` errors on unmatched function-call/response turns upon resume. |
| **Rejected:** `AgentExecutor` / `LLMChain` | legacy LangChain | — | **Not used.** | Deprecated; lacks native HITL `interrupt()`, durable checkpointing, and `BaseStore` memory. |
| **Rejected:** Hardcoded Python pipeline | plain Python | — | **Not used** for agent orchestration. | Violates A2A autonomy requirement; agents hand off via `dispatch_a2a_task` envelopes instead. |
| **Rejected:** `CompiledSubAgent` for Scoring/Writer | `deepagents 0.2.8` | — | **Optional future option, not primary.** | Primary handoff stays explicit A2A envelopes so Scoring & Writer can also be invoked independently (e.g., `sheet.pull_only.v1` or re-score after rule edits!). |

---

## 4. How All 3 Layers Execute Together (One Run)

1. **FastAPI** validates the user's run request, reads `memory_snapshot_version`, and inserts an `A2ATaskEnvelope` for `job-search-agent`.
2. **`A2ARouter`** invokes the **`deepagents`** `CompiledStateGraph` (`job-search-agent`):
   - Reads `/memories/user_preferences.md` via `StoreBackend` (`BaseStore`).
   - Fans out via `SubAgentMiddleware` (`task` tool) to `naukri-playwright-scout` and `serpapi-scout`.
   - `FilesystemMiddleware` evicts large JD responses (>20k tokens) to `/workspace/`.
   - On CAPTCHA, `interrupt()` pauses graph; after manual solve + `Command(resume=...)`, `patch_tool_calls` heals turn history and continues.
   - Calls `dispatch_a2a_task` → writes `A2AArtifactEnvelope(job_batch.raw_jds.v1)` for `job-scoring-agent`.
3. **`A2ARouter`** invokes the **`langgraph`** `StateGraph` (`job-scoring-agent`):
   - `bind_tools` + `ToolNode` + `tools_condition` calls `read_sanitized_resume` & `recall_user_preferences`.
   - Evaluates 5–8 JDs/batch via `with_structured_output(BatchScoreResult)`, passes `no_fake_skills` + ID coverage check.
   - Calls `dispatch_a2a_task` → writes `A2AArtifactEnvelope(job_batch.scored.v1)` for `writer-agent`.
4. **`A2ARouter`** invokes the **`langgraph`** `StateGraph` (`writer-agent`):
   - `bind_tools` + `ToolNode` + `tools_condition` filters `score > 80`, calls `pull_sheet_status_updates`, `sync_jobs_to_sheets` (+ `.xlsx` mirror), `update_naukri_optimizer`, `refresh_dashboard_snapshot`.
   - Streams `sheet.synced` & `run.completed` via `StreamWriter` → FastAPI SSE → React Dashboard.

---

## 5. Extension Guide (Adding New Sources or Agents)

- **Add a new job source (e.g., Greenhouse / Lever / Wellfound):** Create one new `@tool`, add it to a new `SubAgent` spec inside `SubAgentMiddleware` on `job-search-agent` — **Scoring, Writer, Sheet schema, and Feedback Loop need zero changes** as long as it emits canonical `job_id` + `apply_url` + `jd_text`.
- **Add a new autonomous agent (e.g., Interview Prep Agent):** Author `agents/cards/interview-prep-agent.card.json`, build a `StateGraph` with `ToolNode` + `tools_condition`, register it in `a2a/registry.py`, and route `applied` / `interview` status events to it via `A2ATaskEnvelope`.
- **Upgrade dev → persistent prod:** Install `langgraph-checkpoint-sqlite`, swap `InMemorySaver` / `InMemoryStore` → `SqliteSaver` / `SqliteStore` pointing at `%LOCALAPPDATA%\UPwing\langgraph.db`, and keep `allowed_objects` explicitly pinned in `JsonPlusSerializer`.
