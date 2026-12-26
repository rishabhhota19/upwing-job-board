# 04 — Product Requirements Document (PRD)

> **Product:** Local Autonomous Multi-Agent **Job Search & Apply Board**  
> **Version:** 1.0 (Pre-Implementation Spec)  
> **Platform:** Local-first Windows Desktop Web App (`127.0.0.1:8765`, visible Chromium via Playwright)  
> **Companion Docs:** [01_FLOW_DIAGRAM.md](01_FLOW_DIAGRAM.md) · [02_TOOLS_LIST.md](02_TOOLS_LIST.md) · [03_AGENTS_AND_A2A.md](03_AGENTS_AND_A2A.md) · [05_LANGCHAIN_STACK_MINDMAP.md](05_LANGCHAIN_STACK_MINDMAP.md)

---

## 1. Problem Statement, Goals & Non-Goals

### 1.1 Problem
Job seekers targeting specific roles on Naukri lose hours daily manually filtering stale listings, noisy/promoted irrelevant postings (e.g., hardware RTL roles under `"AI Engineer"`), and contradictory experience/location badges (`0-5 Yrs` card badge vs `3+ yrs` inside JD text). Existing trackers neither read full JDs against a real resume nor learn from what a user repeatedly dismisses.

### 1.2 Goals
1. **One-time setup:** Upload resume once (`.pdf` / `.docx` / `.tex`) and enter expectations once (target roles, locations, YoE, CTC, notice period, included/excluded titles, API keys).
2. **Autonomous, memory-driven discovery & scoring:** 3 A2A-decoupled agents search Naukri via **visible Playwright Chromium** + **SerpApi**, read full JDs, score 0–100 strictly grounded in the resume, and filter **`score > 80`**.
3. **Human-safe Apply:** Clicking **Apply** opens the exact Naukri listing URL in the user's browser — the user submits manually.
4. **Closed-loop preference memory:** Clicking **Irrelevant** (with optional reason chip) is logged, converted into transparent, editable memory rules, and respected by all 3 agents on subsequent runs.
5. **Two-way Sheets + `.xlsx` mirror:** Export `score > 80` matches (clickable `=HYPERLINK` + description) to Google Sheets + local `.xlsx` mirror; edits to `Status` / `Notes` in Sheets sync back to the local dashboard.
6. **Naukri Optimizer:** Produce grounded profile headline, key-skills, and JD skill-gap guidance strictly without fabricating skills.
7. **Zero-leak privacy:** Free-tier LLMs never receive email, phone, address, CTC, or secrets.

### 1.3 Explicit Non-Goals
- **NO auto-apply** or automated form submission on Naukri.
- **NO Naukri password, session cookie, or credential storage** (user logs in manually if desired inside visible Chromium).
- **NO CAPTCHA bypass, stealth spoofing, or anti-bot evasion** (always pause via HITL `interrupt()`).
- **NO cloud hosting, multi-tenant auth, or telemetry**.
- **NO fake/hallucinated skills** added to resumes, scores, or Naukri Optimizer outputs.

---

## 2. User Personas & Core Journeys

- **Primary Persona:** Individual software/AI/data job seeker running the board locally on Windows to triage fresh Naukri jobs in <5 minutes/day.
- **Journey A — First-Time Onboarding:** Upload `.pdf`/`.docx`/`.tex` → verify PII redaction preview (email/phone/CTC visibly masked) → enter expectations → configure local API keys (`GEMINI_API_KEY`, `SERPAPI_API_KEY`, optional Service Account JSON + Sheet ID) → run live Gemini model probe.
- **Journey B — Daily Run:** Click `Run Job Search` → watch live SSE trace (visible Chromium opens Naukri; pause/resume modal if CAPTCHA appears) → inspect newly shortlisted **`score > 80`** cards.
- **Journey C — Apply or Dismiss:** Click **Apply** (opens exact Naukri URL; user applies manually; tracks status) OR click **Irrelevant** → pick reason (`wrong_role`, `too_senior`, `wrong_location`, `agency_spam`, `low_fit`, `excluded_company`, `other`) → rule saved in Memory panel.
- **Journey D — Two-Way Sheet Sync:** Update a row's `Status` to `Applied` or `Interview` in Google Sheets (mobile or desktop) → next run (or `Sync Sheets` button) mirrors it back into SQLite and Dashboard.
- **Journey E — Memory Audit & Override:** Open `Memory & Preferences` → inspect active soft/hard rules, see which jobs triggered each rule, edit/pause/delete any rule anytime.

---

## 3. Tech Stack & Dependency Manifest

### 3.1 Backend (Verified Installed Versions on Python `3.13.5`)
| Layer | Package | Version | Role |
| :--- | :--- | :--- | :--- |
| LLM & Core | `langchain-core` | `1.4.7` | `@tool`, messages, `Runnable`, `BaseTool` |
| LLM Framework | `langchain` | `1.2.0` | `AgentMiddleware`, structured output strategies |
| Gemini Integration | `langchain-google-genai` | `4.1.2` | `ChatGoogleGenerativeAI`, `bind_tools` |
| Gemini SDK | `google-genai` | `1.75.0` | Underlying client (explicit key override required!) |
| Orchestration | `langgraph` | `1.0.5` | `StateGraph`, `ToolNode`, `tools_condition`, `interrupt()`, `BaseStore` |
| Checkpointing | `langgraph-checkpoint` | `2.1.1` | `InMemorySaver` (dev); pass `allowed_objects` explicitly |
| Persistent Saver *(to add)* | `langgraph-checkpoint-sqlite` | *latest compatible* | `SqliteSaver` / `SqliteStore` for prod cross-restart persistence |
| Deep Agent | `deepagents` | `0.2.8` | `create_deep_agent` for `job-search-agent` |
| Browser Automation | `playwright` | `1.60.0` | Visible Chromium (`chromium-1223` verified present) |
| Search API | `google-search-results` | `2.4.2` | Provides `from serpapi import GoogleSearch` |
| Google Sheets | `gspread` + `google-auth` | `6.2.1` / `2.53.0` | Service Account Sheets API sync |
| Excel Mirror | `openpyxl` | `3.1.5` | Atomic local `.xlsx` mirror |
| API / Server | `fastapi` + `uvicorn` + `pydantic` | `0.136.3` / `>=0.30` / `2.13.4` | Local REST + SSE server (`127.0.0.1:8765`) |
| HTTP & Env | `httpx` + `python-dotenv` | `0.28.1` / `>=1.0` | `/v1beta/models` probe & local `.env` loader |
| Resume Parsers | `pypdf` + `python-docx` | `6.4.0` / `1.2.0` | `.pdf` and `.docx` parsing (`.tex` via stdlib regex/AST stripper) |
| Storage | `sqlite3` (stdlib, WAL mode) | built-in | App data, A2A queues, feedback ledger |

### 3.2 Frontend (Single Local Bundle)
- **React 18/19 + Vite + TypeScript + Tailwind CSS** (built into `backend/static/` and served directly by FastAPI on `http://127.0.0.1:8765` — zero separate dev server needed for daily use).
- **Icons:** `lucide-react`. **State:** Lightweight React Query or Zustand + native `EventSource` for SSE.

---

## 4. Target Repository & Local Data Folder Layout

Keep **code** cleanly separated from **secrets, SQLite DB, and Playwright files** (especially when the repo lives inside OneDrive):

```text
upwing-job-board/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI app, localhost guard, SSE routes, static SPA mount
│   │   ├── config.py                # Paths (%LOCALAPPDATA%\UPwing), explicit env/keyring loader
│   │   ├── db.py                    # SQLite connection (WAL), schema migrations
│   │   ├── privacy/
│   │   │   ├── pii_redactor.py      # Email/phone/address/CTC stripping + assertions
│   │   │   └── resume_parser.py     # .pdf / .docx / .tex -> structured raw + sanitized JSON
│   │   ├── llm/
│   │   │   ├── model_probe.py       # Live /v1beta/models discovery + invoke/bind_tools benchmark
│   │   │   ├── model_router.py      # Dynamic fallback chain + 429 circuit breaker
│   │   │   └── content_utils.py     # extract_text() for list content blocks
│   │   ├── tools/
│   │   │   ├── playwright_naukri.py # Visible Chromium search + JD reader + CAPTCHA interrupt
│   │   │   ├── serpapi_tool.py      # google_jobs + site:naukri.com/job-listings + cache
│   │   │   ├── sheets_sync.py       # gspread + atomic openpyxl .xlsx two-way sync
│   │   │   ├── internal_tools.py    # resume, dedup, memory, optimizer, dashboard, dispatch_a2a
│   │   │   └── parsers.py           # jobAge parser, YoE title/body/hyphen-anomaly regex
│   │   ├── a2a/
│   │   │   ├── schemas.py           # Pydantic A2ATaskEnvelope & A2AArtifactEnvelope
│   │   │   ├── registry.py          # Loads agents/cards/*.json
│   │   │   └── router.py            # SQLite queue dispatcher + idempotency + dead-letter
│   │   ├── agents/
│   │   │   ├── cards/               # job-search-agent.card.json, job-scoring-agent.card.json, writer-agent.card.json
│   │   │   ├── search_agent.py      # deepagents.create_deep_agent + CompositeBackend + SubAgents
│   │   │   ├── scoring_agent.py     # StateGraph + bind_tools + ToolNode + tools_condition
│   │   │   └── writer_agent.py      # StateGraph + bind_tools + ToolNode + tools_condition
│   │   ├── memory/
│   │   │   ├── store.py             # BaseStore setup (InMemoryStore / SqliteStore) + /memories/ sync
│   │   │   └── rule_engine.py       # Feedback ingestion -> bounded soft rules -> version bump
│   │   └── api/
│   │       ├── routes_profile.py
│   │       ├── routes_runs.py       # POST /api/runs, /resume, SSE /events
│   │       ├── routes_jobs.py       # list/filter, Apply, Irrelevant feedback
│   │       ├── routes_memory.py     # CRUD learned rules
│   │       ├── routes_sheets.py     # manual pull/push sync + .xlsx download
│   │       └── routes_settings.py   # API key health checks (masked!), model re-probe
│   ├── requirements.txt
│   └── tests/                       # Unit tests (PII, YoE parser, rubric, A2A schemas, formula escape)
├── frontend/
│   ├── src/
│   │   ├── pages/                   # Onboarding, JobBoard, Optimizer, Memory, Settings
│   │   ├── components/              # JobCard, IrrelevantPopover, CaptchaModal, AgentTraceDrawer
│   │   └── lib/api.ts               # REST client + EventSource SSE wrapper
│   └── package.json
├── .gitignore                       # Blocks .env, *.json secrets, *.db, *.xlsx
└── README.md

# Local Runtime Data Directory (OUTSIDE OneDrive & Git)
%LOCALAPPDATA%\UPwing\
├── secrets\
│   ├── .env                         # GEMINI_API_KEY, SERPAPI_API_KEY, GOOGLE_SHEET_ID
│   └── service-account.json         # Never committed, never logged
├── app.db                           # SQLite app database (WAL mode)
├── langgraph.db                     # Persistent SqliteSaver / SqliteStore checkpoints
├── model_policy.json                # Last live /v1beta/models benchmark + fallback chain
├── workspace\                       # DeepAgent evicted JD dumps (auto-pruned >7d)
└── exports\
    └── job_board_mirror.xlsx        # Atomic local .xlsx mirror
```

---

## 5. Functional Requirements

| ID | Requirement | Priority |
| :--- | :--- | :---: |
| **FR-01** | Upload `.pdf`, `.docx`, or `.tex` resume once; extract text, parse structured sections, display side-by-side **Raw (local only) vs PII-Stripped (LLM-safe)** preview before saving. | P0 |
| **FR-02** | One-time Expectations form: target roles, locations/work mode, YoE, current/expected CTC (local-only!), notice period, included titles, excluded titles, max job age (`1/3/7/15/30` days), daily run cap. | P0 |
| **FR-03** | Secure key management UI & loader: read keys from `%LOCALAPPDATA%\UPwing\secrets\.env` or OS keyring; **never display raw values** (only `SET`/`MISSING` + health status); detect & warn if `GOOGLE_API_KEY` shadows `GEMINI_API_KEY`. | P0 |
| **FR-04** | Live Gemini `/v1beta/models` probe verifying `invoke`, `bind_tools`, structured output, and free-tier fallback chain; re-runnable from Settings. | P0 |
| **FR-05** | `job-search-agent` built with `deepagents.create_deep_agent`, `CompositeBackend` (`/memories/` `StoreBackend`), `FilesystemMiddleware` (`tool_token_limit_before_evict=20000`), and parallel `SubAgent` scouts (`naukri-playwright-scout`, `serpapi-scout`). | P0 |
| **FR-06** | Visible Chromium Playwright Naukri tool (`headless=False`): hydration wait, `.srp-jobtuple-wrapper[data-job-id]`, `jobAge` filter, full JD read (DOM + JSON-LD fallback), zero stealth/bypass, HITL `interrupt()` pause/resume on CAPTCHA/login. | P0 |
| **FR-07** | SerpApi tool (`google_jobs` + `site:naukri.com/job-listings` using `google-search-results`), 6-hour SQLite query cache, per-run credit cap, canonical URL dedup. | P0 |
| **FR-08** | `job-scoring-agent` (LangGraph `StateGraph` + `bind_tools` + `ToolNode` + `tools_condition`) scoring JDs 0–100 in coverage-verified batches (5–8 JDs), strictly resume-grounded with `no_fake_skills` validator. | P0 |
| **FR-09** | `writer-agent` (LangGraph `StateGraph` + `bind_tools` + `ToolNode` + `tools_condition`) filtering **`score > 80`**, running Sheets + atomic `.xlsx` mirror sync, updating Naukri Optimizer, and triggering SSE dashboard refresh. | P0 |
| **FR-10** | A2A protocol layer: JSON Agent Cards under `agents/cards/`, Pydantic `A2ATaskEnvelope` / `A2AArtifactEnvelope`, SQLite task router (no hardcoded sequential edges), idempotency keys, retries. | P0 |
| **FR-11** | Clickable **Apply** button on Dashboard opens the exact Naukri URL in the OS default browser and records `apply_opened` (zero auto-apply). | P0 |
| **FR-12** | Clickable **Irrelevant** button with optional reason chip (`wrong_role`, `too_senior`, `wrong_location`, `agency_spam`, `low_fit`, `excluded_company`, `other`) + optional `Block this company` checkbox; immediately suppresses job and updates `feedback_events` + `BaseStore` + `/memories/`. | P0 |
| **FR-13** | **Memory & Preferences** editor UI showing every learned rule, trigger count, source jobs, confidence, `Edit` / `Pause` / `Delete` controls. | P0 |
| **FR-14** | Two-way Google Sheets sync: clickable `=HYPERLINK(...)` link, formula-injection escaping, agent-owned vs user-owned column protection, offline fallback to `.xlsx` with pending sync queue. | P0 |
| **FR-15** | **Naukri Optimizer** view & Sheet tab: resume-grounded headline variants, key skills already verified on resume, summary improvements, and missing JD skills labeled *only highlight if genuinely acquired*. | P1 |
| **FR-16** | Real-time **Agent Trace Drawer** via SSE showing active agent, tool calls (sanitized), tokens/model used, fallback rotations, and CAPTCHA pause alerts. | P1 |
| **FR-17** | Manual `Sync Sheets Now` & `Download .xlsx Mirror` buttons on Dashboard. | P1 |
| **FR-18** | Export/Import local backup of preferences & memory rules (JSON, zero secrets). | P2 |

---

## 6. Grounded 0–100 Scoring Rubric

| Dimension | Max Points | Grounding Rule |
| :--- | :---: | :--- |
| **Role & Title Fit** | `20` | Matches included target titles vs penalizes excluded/unrelated families (e.g., RTL Hardware). |
| **Core Skills Overlap** | `35` | Verified match between JD mandatory/preferred skills and **sanitized resume tokens/bullets**. Missing must-haves deduct proportionally. |
| **Experience Alignment** | `20` | Evaluated against **parsed JD body YoE** + title YoE + card badge (handles Naukri badge-vs-body contradictions and hyphen-stripped `"68 years"`!). Hard penalty (`-15` to `-25`) if JD strictly demands `> target_yoe + 2`. |
| **Location & Work Mode** | `15` | Matches preferred cities/remote. Checks JD body for hidden relocation caveats (e.g., `"Hyderabad preferred"` on a `Bengaluru` badge). |
| **Project / Domain Evidence** | `10` | Bonus for concrete shipped projects/achievements on resume aligning with JD responsibilities. |
| **Base Total** | **`100`** | Clamped `[0, 100]` |
| **Learned Preference Delta** | `[-20, +20]` | Derived from editable `BaseStore` rules (`Apply` boosts `+2..+5`, `Irrelevant` penalties `-5..-15`). Never fabricates skills! |
| **Final Score** | **`[0, 100]`** | **`score > 80`** → exported to `Top Matches (>80)` tab & highlighted in Dashboard. |

**Deterministic Validator (`no_fake_skills`):** Every string in `matched_skills_verified` must fuzzy-match (normalized token/alias table) against the sanitized resume text. Unmatched items are automatically moved to `missing_skills_gap`, logged as a warning, and the score is recalculated if needed.

---

## 7. SQLite Data Model (`%LOCALAPPDATA%\UPwing\app.db`)

```sql
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE profile (
    user_id TEXT PRIMARY KEY DEFAULT 'default',
    resume_filename TEXT,
    resume_raw_text TEXT,              -- LOCAL ONLY, never sent to LLM
    resume_sanitized_json TEXT,        -- PII-stripped JSON safe for LLM
    pii_redaction_report_json TEXT,    -- Counts only (e.g., {"emails_removed": 1})
    updated_at TEXT NOT NULL
);

CREATE TABLE expectations (
    user_id TEXT PRIMARY KEY DEFAULT 'default',
    target_roles_json TEXT NOT NULL,
    locations_json TEXT NOT NULL,
    work_modes_json TEXT NOT NULL,
    years_experience REAL NOT NULL,
    yoe_upper_buffer REAL DEFAULT 1.5,
    current_ctc_lpa REAL,              -- LOCAL ONLY, never sent to LLM
    expected_ctc_lpa REAL,             -- LOCAL ONLY, never sent to LLM
    notice_period_days INTEGER,        -- LOCAL ONLY unless non-sensitive flag enabled
    included_titles_json TEXT NOT NULL,
    excluded_titles_json TEXT NOT NULL,
    max_job_age_days INTEGER DEFAULT 3,
    max_jd_reads_per_run INTEGER DEFAULT 30,
    max_serpapi_calls_per_run INTEGER DEFAULT 6,
    updated_at TEXT NOT NULL
);

CREATE TABLE runs (
    run_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,              -- queued|running|input_required|completed|failed|canceled
    memory_snapshot_version INTEGER NOT NULL,
    primary_model TEXT,
    jobs_discovered INTEGER DEFAULT 0,
    jobs_scored INTEGER DEFAULT 0,
    top_matches_count INTEGER DEFAULT 0,
    serpapi_calls_used INTEGER DEFAULT 0,
    error_summary TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE jobs (
    job_id TEXT PRIMARY KEY,           -- canonical e.g. 'naukri:231226030918'
    source TEXT NOT NULL,              -- playwright | serpapi_gjobs | serpapi_site | merged
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    company_norm TEXT NOT NULL,
    location_badge TEXT,
    location_jd_caveat TEXT,
    exp_badge TEXT,
    exp_title_min REAL,
    exp_title_max REAL,
    exp_body_min REAL,
    exp_body_max REAL,
    salary_text TEXT,
    posted_age_raw TEXT,
    posted_age_days INTEGER,
    is_promoted INTEGER DEFAULT 0,
    apply_url TEXT NOT NULL,
    jd_text TEXT,
    jd_hash TEXT,
    status TEXT NOT NULL DEFAULT 'discovered',
    user_notes TEXT DEFAULT '',
    applied_date TEXT,
    sheet_row_hash TEXT,
    sync_pending INTEGER DEFAULT 0,
    first_seen_run_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE job_scores (
    score_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(job_id),
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    score_base INTEGER NOT NULL,
    preference_delta INTEGER NOT NULL,
    score_total INTEGER NOT NULL,
    dimensions_json TEXT NOT NULL,
    matched_skills_json TEXT NOT NULL,
    missing_skills_json TEXT NOT NULL,
    evidence_quotes_json TEXT NOT NULL,
    risk_flags_json TEXT NOT NULL,
    applied_rule_ids_json TEXT NOT NULL,
    no_fake_skills_verified INTEGER NOT NULL,
    model_used TEXT NOT NULL,
    scored_at TEXT NOT NULL
);

CREATE TABLE feedback_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(job_id),
    action TEXT NOT NULL,              -- apply_opened | applied | interview | rejected | irrelevant
    reason_code TEXT,                  -- wrong_role|too_senior|wrong_location|agency_spam|low_fit|excluded_company|other
    user_note TEXT,
    block_company INTEGER DEFAULT 0,
    source TEXT NOT NULL,              -- dashboard | sheet_sync
    created_at TEXT NOT NULL
);

CREATE TABLE learned_rules (
    rule_id TEXT PRIMARY KEY,
    rule_type TEXT NOT NULL,           -- title_exclude_soft|title_exclude_hard|company_block|yoe_cap|location_penalty|positive_boost
    pattern TEXT NOT NULL,
    delta INTEGER NOT NULL,            -- -20..+20 (or hard skip flag)
    confidence REAL NOT NULL,
    enabled INTEGER DEFAULT 1,
    source_job_ids_json TEXT NOT NULL,
    triggered_count INTEGER DEFAULT 0,
    user_edited INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE a2a_tasks (
    task_id TEXT PRIMARY KEY,
    context_id TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    parent_task_id TEXT,
    from_agent TEXT NOT NULL,
    to_agent TEXT NOT NULL,
    skill_id TEXT NOT NULL,
    status TEXT NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL,
    memory_snapshot_version INTEGER NOT NULL,
    envelope_json TEXT NOT NULL,
    retry_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE a2a_artifacts (
    artifact_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES a2a_tasks(task_id),
    context_id TEXT NOT NULL,
    producer_agent TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    envelope_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE naukri_optimizer_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    headline_options_json TEXT NOT NULL,
    verified_key_skills_json TEXT NOT NULL,
    summary_suggestions_json TEXT NOT NULL,
    recurring_jd_gaps_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

---

## 8. Google Sheets & `.xlsx` Mirror Schema

### 8.1 Tabs
1. **`Top Matches (>80)`** — Strictly `score_total > 80` and not `irrelevant`. Sorted by `score_total DESC`, `posted_age_days ASC`.
2. **`All Scored`** — All scored jobs from the last 30 days (including `≤80` and risk-flagged rows).
3. **`Naukri Optimizer`** — Resume-grounded headline drafts, verified skills checklist, summary tweaks, recurring JD skill gaps.
4. **`Feedback & Memory`** — Active learned rules (mirrors `learned_rules`), dismissed job count, positive signals.
5. **`Run Log`** — Run ID, timestamps, counts, SerpApi credits used, Gemini model used, warnings.

### 8.2 Columns for `Top Matches (>80)` & `All Scored` (Two-Way Ownership)
| Col | Header | Owner | Notes / Formula |
| :---: | :--- | :---: | :--- |
| `A` | `Job ID` | Agent | Canonical key (`naukri:231226030918`) — upsert match key |
| `B` | `Score` | Agent | Final `0–100` integer (conditional color scale) |
| `C` | `Base / Pref Δ` | Agent | e.g., `82 / +2` |
| `D` | `Title` | Agent | Formula-injection escaped |
| `E` | `Company` | Agent | Formula-injection escaped |
| `F` | `Apply Link` | Agent | `=HYPERLINK("https://www.naukri.com/job-listings-...", "Open Naukri")` (`USER_ENTERED`) |
| `G` | `Location (Badge)` | Agent | Naukri card location |
| `H` | `JD Location Caveat` | Agent | Hidden relocation notes extracted from JD body |
| `I` | `Exp (Badge / JD)` | Agent | e.g., `0-5 Yrs / JD: 1-3 yrs` |
| `J` | `Salary` | Agent | Public listing text only (never user CTC!) |
| `K` | `Posted Age` | Agent | e.g., `3d` |
| `L` | `Matched Skills` | Agent | Verified resume skills only |
| `M` | `Missing Skills` | Agent | Gap list |
| `N` | `JD Summary & Risks` | Agent | Concise 2–3 line description + mismatch flags |
| `O` | **`Status`** | **User (Two-Way)** | Dropdown: `New`, `Apply Opened`, `Applied`, `Interview`, `Offer`, `Rejected`, `Irrelevant` |
| `P` | **`Applied Date`** | **User (Two-Way)** | ISO date `YYYY-MM-DD` |
| `Q` | **`User Notes`** | **User (Two-Way)** | Free text; never overwritten by Agent |
| `R` | `Last Updated` | System | UTC ISO timestamp for LWW conflict resolution |

---

## 9. Local Backend REST API & SSE Contract (`http://127.0.0.1:8765`)

All requests require `Origin` / `Host` loopback verification (`127.0.0.1` / `localhost`) + local session CSRF token injected into the served HTML.

### 9.1 REST Endpoints
| Method & Path | Request Body / Params | Response (`200` / `201`) |
| :--- | :--- | :--- |
| `GET /api/health` | — | `{ok, version, db_ok, playwright_ok, model_policy_ready}` |
| `POST /api/profile/resume` | `multipart/form-data` (`.pdf`/`.docx`/`.tex`) | `{resume_sanitized_json, pii_redaction_report}` |
| `GET /api/profile` | — | `{has_resume, expectations, sanitized_preview}` (CTC masked unless explicit toggle) |
| `PUT /api/profile/expectations` | Expectations JSON | `{ok, updated_at}` |
| `GET /api/settings/status` | — | `{gemini_key: "SET", google_api_key_shadow_warning: true, serpapi_key: "MISSING", sheets_ready: false, model_policy}` |
| `POST /api/settings/keys` | Write-only masked update to `%LOCALAPPDATA%\UPwing\secrets\.env` | `{ok, status}` (never echoes secret values) |
| `POST /api/settings/probe-models` | — | Live `/v1beta/models` benchmark results + active fallback chain |
| `POST /api/runs` | `{mode?: "full" \| "sync_only", job_age_days?: 3}` | `201 {run_id, status: "queued"}` |
| `GET /api/runs/{run_id}` | — | Run metrics, agent statuses, active interrupt (if any) |
| `POST /api/runs/{run_id}/resume` | `{resolved: true}` | Resumes LangGraph `Command(resume=...)` after manual CAPTCHA/login |
| `POST /api/runs/{run_id}/cancel` | — | Cancels active run cleanly |
| `GET /api/runs/{run_id}/events` | SSE (`text/event-stream`) | Live event stream (see §9.2) |
| `GET /api/jobs` | `?min_score=0&status=&q=&sort=score_desc` | `{items: [...], total, counts_by_status}` |
| `GET /api/jobs/{job_id}` | — | Full job + JD + score breakdown + applied rules |
| `POST /api/jobs/{job_id}/action` | `{action: "apply_opened" \| "applied" \| "interview" \| "offer" \| "rejected" \| "irrelevant", reason_code?, user_note?, block_company?}` | `{ok, job_status, open_url?, rule_created?, memory_snapshot_version}` |
| `GET /api/memory/rules` | — | `{memory_snapshot_version, rules: [...], dismissed_count}` |
| `PATCH /api/memory/rules/{rule_id}` | `{pattern?, delta?, enabled?}` | `{ok, memory_snapshot_version}` |
| `DELETE /api/memory/rules/{rule_id}` | — | `{ok, memory_snapshot_version}` |
| `GET /api/optimizer/latest` | — | Latest `naukri_optimizer_snapshots` record |
| `POST /api/sheets/sync` | `{direction: "both" \| "pull" \| "push"}` | `{ok, pushed_rows, pulled_updates, xlsx_path, remote_ok}` |
| `GET /api/sheets/mirror.xlsx` | — | File download (`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`) |
| `GET /api/a2a/agents` | — | All 3 JSON Agent Cards |
| `GET /api/a2a/tasks` | `?context_id=` | Task & Artifact envelope trace list |

### 9.2 SSE Event Types (`GET /api/runs/{run_id}/events`)
| Event Name | Payload Shape | UI Reaction |
| :--- | :--- | :--- |
| `run.started` | `{run_id, memory_snapshot_version, primary_model}` | Open trace banner |
| `agent.state` | `{agent_id, status, task_id, message}` | Highlight active agent pill |
| `tool.call` | `{agent_id, tool, status, duration_ms, summary}` | Append sanitized log line |
| `captcha.required` | `{run_id, url, reason}` | Pop blocking banner: *"Solve CAPTCHA/Login in Chromium, then click Resume"* |
| `job.discovered` | `{job_id, title, company, source}` | Increment discovered counter |
| `job.scored` | `{job_id, score_total, shortlist}` | Update progress & live card list |
| `sheet.synced` | `{top_rows, all_rows, pulled_updates, remote_ok, xlsx_path}` | Show green sync badge / offline warning |
| `memory.updated` | `{memory_snapshot_version, rule_id, summary}` | Refresh Memory panel count |
| `run.completed` | `{run_id, discovered, scored, shortlisted, duration_s}` | Reload board & show summary toast |
| `error` | `{code, agent_id?, message, recoverable}` | Display actionable error (e.g., `ALL_MODELS_QUOTA_EXHAUSTED`) |

---

## 10. UI / UX Specification (5 Views)

1. **Onboarding Wizard (first launch only):** 3-step stepper — (1) Upload Resume + live PII Redaction Diff, (2) Expectations Form, (3) Local API Keys & Live Gemini Model Probe.
2. **Job Board (default home):**
   - Top bar: `Run Job Search` primary CTA, `Sync Sheets`, `Download .xlsx`, live status indicator, filter tabs (`Top Matches >80`, `All Scored`, `Apply Opened`, `Applied`, `Irrelevant`).
   - Job Card: Score ring (`>80` emerald), Title, Company, Location badge + amber caveat chip if JD body disagrees, YoE badge vs JD YoE chip, `Posted Age`, top verified skills chips + gap count, concise JD summary, primary **`Apply ↗`** (opens exact Naukri URL in new browser tab + logs `apply_opened`), secondary **`Irrelevant`** (opens compact reason-chip popover + `Block this company` unchecked by default), expandable `Why this score?` drawer showing resume evidence quotes & applied memory rule IDs.
3. **Agent Trace Drawer (slide-over):** Real-time SSE timeline across `Search` → `Scoring` → `Writer`, A2A task envelope inspector, active Gemini model & fallback badge, persistent CAPTCHA Pause/Resume action banner.
4. **Naukri Optimizer:** Copy-ready Headline options, Verified Key Skills checklist, Summary bullets, and JD Skill-Gap frequency chart (with explicit disclaimer: *add only genuine skills*).
5. **Memory & Settings:** Editable table of `learned_rules` (toggle, edit pattern/penalty, delete, view triggered jobs), Dismissed Jobs list, masked API key health checks (`GOOGLE_API_KEY` shadow warning), `Re-probe Gemini Models` button, JSON backup/export.

---

## 11. Privacy, Security & Compliance Checklist

- [ ] Loopback-only binding (`127.0.0.1:8765`), strict `Host`/`Origin` check, session CSRF token.
- [ ] Secrets stored in `%LOCALAPPDATA%\UPwing\secrets\` (outside OneDrive/Git) or Windows Credential Manager; zero secret logging verified by unit test with canary strings.
- [ ] `pii_redactor.py` runs deterministically before every LLM call (regex + structure rules for email, Indian/international phone numbers, pin codes/addresses, CTC markers) with hard assertion `assert pii_scan(payload) == []`.
- [ ] Zero Naukri passwords/cookies stored; visible Chromium only; zero CAPTCHA bypass.
- [ ] Formula-injection escaping (`'`, `=`, `+`, `-`, `@`, `\t`, `\r`) before every Google Sheets / `.xlsx` write.
- [ ] `no_fake_skills` validator runs deterministically on every score batch & Optimizer snapshot.

---

## 12. Non-Functional Requirements

- **Latency:** Cold run (20–30 JDs, free-tier Gemini) completes in **< 4 minutes** excluding human CAPTCHA pause.
- **Token Budget:** `FilesystemMiddleware` evicts tool outputs >`20,000` tokens; Scoring batches sized to 5–8 JDs to stay safely inside free-tier RPM/TPM limits.
- **Reliability:** Crashes/quota exhaustion mid-run preserve scraped JDs & checkpoints; restartable without burning duplicate SerpApi credits (6h cache).
- **Windows Safety:** Atomic `.xlsx` writes with `PermissionError` retry; SQLite WAL outside OneDrive.
- **Accessibility:** Full keyboard navigation on job cards, popover dismissal via `Esc`, ≥4.5:1 contrast.

---

## 13. Acceptance Criteria (Given / When / Then)

1. **PII Firewall:** *Given* a resume containing an email, `+91` phone, and `18 LPA` current CTC, *When* the user uploads it and triggers a run, *Then* the sanitized JSON and every recorded LLM prompt payload contain zero matches for those values.
2. **`GOOGLE_API_KEY` Shadow Protection:** *Given* both `GOOGLE_API_KEY` (invalid) and `GEMINI_API_KEY` (valid) exist in env, *When* the app probes `/v1beta/models` or invokes an agent, *Then* it explicitly authenticates with `GEMINI_API_KEY`, succeeds, and surfaces a warning in Settings.
3. **CAPTCHA Pause (Zero Bypass):** *Given* Playwright detects a CAPTCHA/login screen on Naukri, *When* the run executes, *Then* Chromium stays visible, the run enters `input_required` via `interrupt()`, SSE emits `captcha.required`, and clicking `Resume` after manual resolution continues cleanly via `patch_tool_calls`.
4. **Full JD Grounding & No Fake Skills:** *Given* a card says `0-5 Yrs / Bengaluru` but the JD body requires `3+ yrs` and mentions `Hyderabad preferred`, *When* Scoring Agent finishes, *Then* risk flags capture both mismatches and every item in `matched_skills_verified` exists in the sanitized resume.
5. **Top-Match Gate (`score > 80`):** *Given* scored jobs with scores `79`, `80`, and `81`, *When* Writer Agent syncs, *Then* **only `81`** appears in `Top Matches (>80)` while all three appear in `All Scored`.
6. **Manual Apply:** *Given* the user clicks `Apply` on a job card, *When* the click executes, *Then* the exact Naukri URL opens in the default browser, status transitions to `apply_opened`, and zero automated form submission occurs.
7. **Irrelevant Feedback Loop:** *Given* the user clicks `Irrelevant` (`wrong_role`) on `"RTL Design(Camera)-Sr engineer"`, *When* the next run executes, *Then* that `job_id` is skipped before JD fetch, the learned rule appears in `Memory & Preferences`, and disabling/deleting the rule increments `memory_snapshot_version` and reverses its effect.
8. **Two-Way Sheet Sync:** *Given* the user changes `Status` from `New` to `Interview` in Google Sheets, *When* `Sync Sheets` runs, *Then* local SQLite and the Dashboard reflect `Interview` without overwriting `User Notes` or `Applied Date`.
9. **A2A Decoupling:** *Given* the codebase is audited, *When* tracing agent execution, *Then* no hardcoded `search() -> score() -> write()` sequential call exists; handoffs occur via persisted `A2ATaskEnvelope` / `A2AArtifactEnvelope` records.

---

## 14. Phased Implementation Checklist

- [ ] **Phase 0 — Live Feasibility Gate (with real keys):** Supply `GEMINI_API_KEY`, `SERPAPI_API_KEY`, Service Account JSON + `GOOGLE_SHEET_ID` outside OneDrive; populate the `PENDING_KEY` benchmark table in `02_TOOLS_LIST.md`; verify `list` content blocks, SerpApi `google_jobs` + `site:naukri.com`, A2A tool-calling, and Sheet export/readback live.
- [ ] **Phase 1 — Foundation & Tools:** Install `langgraph-checkpoint-sqlite`; scaffold repo; build SQLite migrations, `pii_redactor.py`, `resume_parser.py`, `model_probe.py` / `model_router.py`, `content_utils.py`, and all 3 `@tool` modules with unit tests.
- [ ] **Phase 2 — Agents, A2A & Memory:** Create `agents/cards/*.json`, `a2a/router.py`, `memory/store.py` + `rule_engine.py`, `search_agent.py` (`deepagents`), `scoring_agent.py` (`StateGraph`), `writer_agent.py` (`StateGraph`). Verify `no_fake_skills`, ID coverage, and `interrupt()`/`Command(resume)`.
- [ ] **Phase 3 — Sync & Optimizer:** Wire Google Sheets + atomic `.xlsx` mirror, formula-injection escaping, two-way LWW merge, offline queue, and grounded `Naukri Optimizer`.
- [ ] **Phase 4 — FastAPI/SSE + Dashboard UI:** Build REST/SSE routes, localhost security guard, React/Vite/Tailwind 5-view UI, `Apply`/`Irrelevant` flows, Agent Trace Drawer, CAPTCHA banner, Memory Editor.
- [ ] **Phase 5 — End-to-End QA & Cleanup:** Run 15-job live smoke run, verify feedback loop across two consecutive runs, confirm zero secret leaks in logs/git/DB sanitized views, remove scratch test artifacts.

---

## 15. Open Decisions & Risks

| Item | Status | Impact / Mitigation |
| :--- | :--- | :--- |
| Live Gemini model benchmark & `list` content block shape | `PENDING_KEY` | Run Phase 0 probe immediately once valid `GEMINI_API_KEY` is provided. |
| SerpApi free-tier quota (`100/mo` standard) | `PENDING_KEY` | 6-hour SQLite cache + 6 calls/run cap; Playwright works standalone if SerpApi credits run out. |
| Naukri selector drift | Low–Medium | Hashed CSS suffixes mitigated by substring selectors + `@type: "JobPosting"` JSON-LD fallback. |
| `langgraph-checkpoint-sqlite` install | Not installed yet | Required before prod persistence; dev falls back cleanly to `InMemorySaver`/`InMemoryStore`. |
| User choice on `.tex` resume complexity | Low | Strip LaTeX commands (`\textbf`, `\href`, `\resumeItem`, comments `%`) before PII redaction; validate on real sample. |
