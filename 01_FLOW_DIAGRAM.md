# 01 — Flow Diagram & Runtime Architecture

> **Project:** Local Autonomous Multi-Agent **Job Search & Apply Board**  
> **Scope:** Local-first Windows/desktop web app with visible Chromium (Playwright), SerpApi, Google Sheets + `.xlsx` mirror, **3 memory-equipped ReAct agents** (A2A), and a user-driven **Apply / Irrelevant feedback loop**.  
> **Status:** Architecture finalized; keyless Naukri Playwright + env/stack probes are **live-verified** (`2026-12-26`). Gemini, SerpApi, and Google Sheets live calls are marked `PENDING_KEY` (see [02_TOOLS_LIST.md](02_TOOLS_LIST.md)).

---

## 1. End-to-End Architecture Flowchart

A clean high-level view of the whole system: **one-time setup → 3 autonomous A2A agents with shared memory → Sheets & Dashboard → manual Apply / Irrelevant feedback loop**.

```mermaid
flowchart TD
    SETUP["1. One-Time Setup\nResume (.pdf/.docx/.tex) + Expectations\n+ Local API Keys"] --> PII["PII Filter\nStrips email, phone, CTC"]
    PII --> RUN["2. Trigger Run\n(Local Dashboard)"]

    RUN -->|"A2A Task"| SEARCH["3. Job Search Agent\n(DeepAgent + Memory)"]
    SEARCH --> PW["Playwright\n(Visible Chromium, Naukri)"]
    SEARCH --> SA["SerpApi\n(Google Jobs + site:naukri.com)"]
    PW -.->|"CAPTCHA / login?\nPause for user"| USER_CAP["User Solves Manually\n& Clicks Resume"]
    USER_CAP -.-> PW

    SEARCH -->|"A2A Artifact:\nFull JDs"| SCORE["4. Job Scoring Agent\n(ReAct + Memory)\n0-100, grounded in resume"]
    SCORE -->|"A2A Artifact:\nScored Jobs"| WRITE["5. Writer Agent\n(ReAct + Memory)\nFilter score > 80"]

    WRITE --> SHEET["Google Sheets\n+ local .xlsx mirror\n(two-way status sync)"]
    WRITE --> OPT["Naukri Optimizer\n(headline & skill gaps)"]
    WRITE --> UI["Local Dashboard"]

    SHEET <-->|"User status edits"| UI
    UI -->|"Click Apply\n(opens exact Naukri URL)"| APPLY["User Applies Manually\n(No auto-apply)"]
    UI -->|"Click Irrelevant\n(+ reason)"| MEM[("Shared Memory\nSQLite + BaseStore\nDismissed IDs & Rules")]

    MEM -.->|"Skip / penalize\non next run"| SEARCH
    MEM -.-> SCORE
    MEM -.-> WRITE
```

---

## 2. Runtime Sequence Diagram

Covers one complete run, including the **CAPTCHA/login human pause**, **full JD reading**, **batch-grounded scoring**, **`score > 80` filtering**, **two-way Sheet sync**, **manual Apply**, and the **Irrelevant feedback loop** feeding the next run.

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as Local Dashboard
    participant API as FastAPI + A2A Router
    participant Mem as SQLite + BaseStore Memory
    participant S as Job Search Agent (DeepAgent)
    participant PW as Playwright (Visible Chromium)
    participant SA as SerpApi Tool
    participant Sc as Job Scoring Agent (ReAct)
    participant W as Writer Agent (ReAct)
    participant GS as Google Sheets + .xlsx

    Note over User,Mem: One-Time Onboarding (executed once, editable anytime)
    User->>UI: Upload resume (.pdf/.docx/.tex) + expectations + local API key config
    UI->>API: POST /api/profile/resume & /api/profile/expectations
    API->>API: PII Redaction Firewall (strip email, phone, address, CTC)
    API->>Mem: Save raw profile (local-only) + sanitized profile JSON

    Note over User,GS: Triggered Discovery Run
    User->>UI: Click "Run Job Search"
    UI->>API: POST /api/runs (opens SSE /api/runs/{id}/events)
    API->>Mem: Load latest memory_snapshot_version
    API->>S: Enqueue A2ATaskEnvelope(skill="discover_jobs")

    S->>Mem: Read /memories/user_preferences.md + dismissed job IDs
    par Parallel Subagent Scouts (SubAgentMiddleware)
        S->>PW: search_naukri_playwright(role, location, exp, jobAge=3)
        alt CAPTCHA or Login Gate Detected
            PW-->>S: challenge_detected=true (zero bypass)
            S-->>UI: LangGraph interrupt() -> SSE captcha.required
            User->>PW: Manually solves CAPTCHA / logs in inside visible Chromium
            User->>UI: Click "Resume Run"
            UI->>API: POST /api/runs/{id}/resume -> Command(resume=True)
            API->>PW: Continue reading rendered DOM
        end
        PW-->>S: Up to N deduped job cards (job_id, title, company, url, badge)
    and
        S->>SA: search_serpapi_google_jobs + site:naukri.com/job-listings
        SA-->>S: Secondary discovery URLs & metadata
    end

    loop For each candidate not dismissed/already-applied
        S->>PW: fetch_naukri_jd_playwright(url)
        PW-->>S: Full JD text (DOM + JSON-LD fallback; large payloads evicted to /workspace/)
    end

    S->>API: dispatch_a2a_task(to="job-scoring-agent", Artifact=raw_jds.v1)
    API-->>UI: SSE agent.state (Search done -> Scoring started)

    Sc->>Mem: recall_user_preferences(user_id)
    Sc->>Sc: read_sanitized_resume() (NO email, phone, CTC)
    loop Chunked full-batch scoring (coverage verified)
        Sc->>Sc: Score 0-100 strictly grounded in resume + capped preference delta
        Sc-->>UI: SSE job.scored (per job telemetry)
    end
    Sc->>API: dispatch_a2a_task(to="writer-agent", Artifact=scored.v1)

    W->>W: Filter score > 80 (strictly greater than 80 for Top Matches)
    W->>GS: sync_jobs_to_sheets(top_matches, all_scored) + atomic .xlsx mirror
    GS-->>W: Row counts, clickable =HYPERLINK() status, two-way user status diffs
    W->>Mem: pull_sheet_status_updates -> merge Sheet edits into SQLite
    W->>Mem: update_naukri_optimizer (headline/keywords/skill gaps; zero fake skills)
    W->>API: refresh_dashboard_snapshot() + A2AArtifact(run.summary_and_optimizer.v1)
    API-->>UI: SSE sheet.synced + run.completed

    Note over User,GS: Human Actions & Feedback Loop
    alt User clicks Apply on a card
        UI->>User: Opens exact Naukri job URL in default browser (user submits manually)
        UI->>API: POST /api/jobs/{id}/action {"action": "apply_opened"}
        API->>Mem: Log positive signal + status="apply_opened"
        API->>GS: Queue status sync to Sheet + .xlsx
    else User clicks Irrelevant (+ reason chip)
        UI->>API: POST /api/jobs/{id}/action {"action": "irrelevant", "reason": "too_senior"}
        API->>Mem: Append feedback_events + suppress job_id + update BaseStore /memories/
        API->>GS: Mark row "Irrelevant" on next sync
        API-->>UI: SSE memory.updated (editable rule visible in Memory panel)
    end
```

---

## 3. Job Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> discovered: Playwright / SerpApi card
    discovered --> skipped_dedup: Seen / dismissed / excluded title
    discovered --> captcha_paused: Naukri challenge / login gate
    captcha_paused --> discovered: User solves manually + Resume
    captcha_paused --> aborted: User cancels run

    discovered --> jd_fetched: Full JD extracted (DOM / JSON-LD)
    jd_fetched --> scored: Grounded 0-100 rubric completed

    scored --> shortlisted: score > 80
    scored --> archived: score <= 80

    shortlisted --> apply_opened: User clicks Apply (external browser)
    archived --> apply_opened: User manually opens anyway

    apply_opened --> applied: User marks Applied (UI or Sheet)
    applied --> interview: Two-way sync (UI or Sheet)
    interview --> offer: Two-way sync (UI or Sheet)
    applied --> rejected: Two-way sync (UI or Sheet)
    interview --> rejected: Two-way sync (UI or Sheet)

    shortlisted --> irrelevant: User clicks Irrelevant (+ reason)
    archived --> irrelevant: User clicks Irrelevant (+ reason)
    irrelevant --> memory_updated: Write feedback_events + BaseStore rule
    memory_updated --> [*]
    offer --> [*]
    rejected --> [*]
    skipped_dedup --> [*]
    aborted --> [*]
```

---

## 4. Feedback Loop Memory Effects (User Action → Next Run)

| User Action in Dashboard | Immediate Persistence | Rule Synthesis | Search Agent Effect | Scoring Agent Effect | Writer Agent Effect |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Click `Irrelevant` (`wrong_role`)** | `feedback_events` + `jobs.status='irrelevant'` | After 1 click: suppress `job_id`. After ≥2 similar titles: add negative title pattern (user-editable). | Skips matching title pattern before opening JD page (saves quota & time). | Soft penalty `-8` to `-15` (capped; cites rule ID in rationale). | Excludes from `Top Matches (>80)`; logs rule in `Feedback & Memory` tab. |
| **Click `Irrelevant` (`too_senior`)** | `feedback_events` + extracted JD YoE | Tightens effective max-YoE tolerance inside preference memory. | Tightens query filter / pre-filter on parsed JD & title YoE. | Applies hard cap or penalty when JD body YoE exceeds target + buffer. | Flags mismatch badge on `All Scored` if score dropped. |
| **Click `Irrelevant` (`excluded_company`)** | `feedback_events` + normalized company name | Adds company to soft/hard blocklist based on reason checkbox. | Drops company cards immediately after listing scrape. | Forces `0` / skip if somehow passed through. | Suppresses from Sheet top matches; records in `Feedback & Memory`. |
| **Click `Irrelevant` (`wrong_location`)** | `feedback_events` + city/mode mismatch | Updates location/remote affinity preference rule. | Refines `l=` / work-mode filters in Naukri & SerpApi queries. | Penalizes hidden JD relocation lines (e.g., `"Hyderabad preferred"` on a `Bengaluru` badge). | Surfaces location warning tag in Sheet note column. |
| **Click `Apply` (manual submit)** | `feedback_events` (`positive`) + `status='apply_opened'` | Extracts positive signals (role archetype, recurring core skills already on resume). | Mildly prioritizes similar query facets in future runs. | Small boost `+2` to `+5` (capped; zero fake skills). | Syncs `Apply Opened` to Google Sheet + `.xlsx`; feeds `Naukri Optimizer`. |
| **Sheet Status Edit (`Applied` / `Interview` / `Rejected`)** | `pull_sheet_status_updates()` diffs Sheet vs SQLite | `updated_at` LWW merge; user-owned Sheet columns always win. | Skips already-applied/rejected `job_id`s on future runs. | Preserves historical score snapshot untouched. | Mirrors updated status to SQLite, `.xlsx`, and Dashboard via SSE. |
| **Edit/Delete Rule in Memory Panel** | Updates `learned_rules` + `BaseStore` + `/memories/` | Increments `memory_snapshot_version` atomically. | Reads fresh snapshot on next run. | Reads fresh snapshot on next run. | Rewrites `Feedback & Memory` tab on next sync. |
