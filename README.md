<div align="center">

<img src="docs/assets/hero-banner.svg" alt="UPwing — Autonomous Multi-Agent Job Search & Apply Board" width="100%" />

<br />

[![CI](https://github.com/rishabhhota19/upwing-job-board/actions/workflows/ci.yml/badge.svg)](https://github.com/rishabhhota19/upwing-job-board/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![LangGraph 1.0.5](https://img.shields.io/badge/LangGraph-1.0.5-1C3C3C?logo=langchain&logoColor=white)
![DeepAgents 0.2.8](https://img.shields.io/badge/DeepAgents-0.2.8-FB923C)
![Gemini Free-Tier](https://img.shields.io/badge/Gemini-Live%20Fallback%20Router-4285F4?logo=google&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.136-009688?logo=fastapi&logoColor=white)
![React + Vite](https://img.shields.io/badge/React%20%2B%20Vite-Tailwind%20CSS-61DAFB?logo=react&logoColor=0f172a)
![Playwright](https://img.shields.io/badge/Playwright-Visible%20Chromium-2EAD33?logo=playwright&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-10B981)

<br />

**A local-first, autonomous multi-agent Job Search & Apply OS** that searches Naukri live, reads full job descriptions, scores roles strictly grounded in your resume (`0–100`), exports **`score > 80`** matches, and **learns from every `Apply` / `Irrelevant` click** via persistent agent memory.

**Zero auto-apply · Zero password storage · Zero CAPTCHA bypass · Zero PII leaked to free-tier LLMs**

<br />

[![Live Demo](https://img.shields.io/badge/Live%20Demo-upwing--job--board.onrender.com-10B981?style=for-the-badge&logo=render&logoColor=white)](https://upwing-job-board.onrender.com)
[![GitHub Repo](https://img.shields.io/badge/GitHub-rishabhhota19%2Fupwing--job--board-181717?style=for-the-badge&logo=github)](https://github.com/rishabhhota19/upwing-job-board)

<br />

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/rishabhhota19/upwing-job-board)

*Live public showcase (`SHOWCASE_MODE=true`, synthetic demo data + encrypted `GEMINI_API_KEY` — personal Google Sheets OAuth excluded; first visit may take ~30–60s to wake Render free tier).*

</div>

---

## ✨ Live Showcase Preview

> All screenshots below show **100% synthetic demo data** (`POST /api/demo/load` / `SHOWCASE_MODE=true`) — zero personal resume data or secrets.

### 1. Job Board & Grounded Score Breakdown (`score > 80` Shortlist)
<img src="docs/assets/dashboard.png" alt="UPwing Job Board with score ring and Why this score rubric breakdown" width="100%" />

### 2. Naukri Profile Optimizer (Zero Fabricated Skills)
<img src="docs/assets/optimizer.png" alt="UPwing Naukri Optimizer headlines, verified skills, and JD skill gaps" width="100%" />

### 3. Persistent Agent Memory & A2A Agent Cards
<img src="docs/assets/memory-a2a.png" alt="UPwing Memory rules and 3 registered A2A Agent Cards" width="100%" />

---

## 🏗️ Architecture Flowchart

```mermaid
flowchart TD
    SETUP["1. One-Time Setup\nResume (.pdf/.docx/.tex) + Expectations\n+ Local API Keys"] --> PII["PII Redaction Firewall\nStrips email, phone, address, CTC"]
    PII --> RUN["2. Trigger Run\n(Dashboard / SSE)"]

    RUN -->|"A2A Task Envelope"| SEARCH["3. Job Search Agent\nDeepAgent (create_deep_agent)\nSubAgents + /memories/ + /workspace/"]
    SEARCH --> PW["Playwright\n(Visible Chromium, Naukri)"]
    SEARCH --> SA["SerpApi\n(google_jobs + site:naukri.com)"]
    PW -.->|"CAPTCHA / Login?\nHITL interrupt()"| USER_CAP["User Solves Manually\n& Clicks Resume"]
    USER_CAP -.-> PW

    SEARCH -->|"A2A Artifact:\nraw_jds.v1"| SCORE["4. Job Scoring Agent\nLangGraph StateGraph ReAct\n0–100 + no_fake_skills"]
    SCORE -->|"A2A Artifact:\nscored.v1"| WRITE["5. Writer & Sync Agent\nLangGraph StateGraph ReAct\nFilter score > 80"]

    WRITE --> SHEET["Google Sheets + .xlsx Mirror\n(Optional local integration)"]
    WRITE --> OPT["Naukri Optimizer\n(Headlines & JD gaps)"]
    WRITE --> UI["Live Dashboard\n(React + Vite + SSE)"]

    UI -->|"Click Apply ↗\n(exact Naukri URL)"| APPLY["Manual Submit\n(No auto-apply)"]
    UI -->|"Click Irrelevant\n(+ reason chip)"| MEM[("Persistent Memory\nSQLite + BaseStore\nDismissed IDs & Rules")]

    MEM -.->|"Skip seen / penalize\non next run"| SEARCH
    MEM -.-> SCORE
    MEM -.-> WRITE
```

---

## 🤖 3 Autonomous A2A Agents (No Hardcoded Pipeline)

All inter-agent handoffs are decoupled via **JSON Agent Cards** (`backend/app/agents/cards/*.card.json`) and SQLite-persisted **`A2ATaskEnvelope` / `A2AArtifactEnvelope`** records routed dynamically by [`a2a/router.py`](backend/app/a2a/router.py).

| Agent | Runtime | Key Capabilities | Guardrails |
| :--- | :--- | :--- | :--- |
| **`job-search-agent`** | `deepagents 0.2.8` (`create_deep_agent`) | `CompositeBackend` (`StateBackend` + `StoreBackend` at `/memories/` + `FilesystemBackend` at `/workspace/`), parallel `SubAgent` scouts (`naukri-playwright-scout`, `serpapi-scout`), `patch_tool_calls`, pagination for **new unseen jobs** | Visible Chromium only, zero CAPTCHA bypass, skips all previously seen/dismissed IDs, enforces every Preference page filter |
| **`job-scoring-agent`** | `langgraph 1.0.5` (`StateGraph` ReAct) | `bind_tools` + `ToolNode` + `tools_condition`, chunked `with_structured_output(BatchScoreResult)`, ID-coverage retries, bounded `[-20, +20]` memory delta | Strict PII firewall on resume/expectations, deterministic `no_fake_skills` validator, local-only CTC/notice checks |
| **`writer-agent`** | `langgraph 1.0.5` (`StateGraph` ReAct) | Generates grounded **Naukri Optimizer** *first*, exports **`score > 80`** matches to `.xlsx` mirror + optional Google Sheets (`=HYPERLINK()`), broadcasts SSE `run.completed` | Formula-injection escaping (`=`, `+`, `-`, `@`), atomic temp-file `.xlsx` swap, protects user-owned Sheet columns |

---

## 🔁 Closed-Loop Preference Memory

Clicking **Irrelevant** (with reason chip: `wrong_role`, `too_senior`, `wrong_location`, `agency_spam`, `low_fit`, `excluded_company`, `other`) or **Apply ↗** writes directly to SQLite `feedback_events` → synthesizes transparent, editable rules in `learned_rules` → syncs LangGraph `BaseStore` & `/memories/user_preferences.md` → bumps `memory_snapshot_version`:

| Signal | Immediate Action | Repeated Pattern Behavior |
| :--- | :--- | :--- |
| **`Irrelevant` (`wrong_role`)** | Suppresses `job_id` permanently | `-5` soft rule → promotes to `-10` / `-15` on repeat clicks |
| **`Irrelevant` (`excluded_company` / Block)** | Hard-blocks normalized company | Skipped before JD fetch; `score_total = 0` |
| **`Irrelevant` (`too_senior` / `wrong_location`)** | Logs extracted YoE / relocation caveat | Applies bounded `-8` to `-10` rule |
| **`Apply ↗` / `Interview`** | Records positive archetype signal | Gentle `+2` to `+5` boost (never fabricates skills) |
| **Edit / Pause / Delete in UI** | Instant override in **Memory & A2A** | Zero black-box drift; user always wins |

---

## 🛠️ Real-World Engineering Quirks Solved

Every mitigation below came from live empirical verification (see [`02_TOOLS_LIST.md`](02_TOOLS_LIST.md)):

- **`GOOGLE_API_KEY` precedence hazard:** `google-genai` silently shadows `GEMINI_API_KEY` when both exist. Fixed via `suppress_shadow_env_keys()` + explicit `google_api_key=` passing.
- **Gemini `list` content blocks:** 6/6 live-verified models (`gemini-4-helium`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, etc.) return `AIMessage.content` as `list[dict]` with `thoughtSignature` metadata — normalized cleanly by `extract_text()`.
- **Slow reasoning models & dead endpoints:** Parallel HTTPX pre-filter across live `/v1beta/models` skips `429`/`404`/`503`/empty models while granting **`120s` timeouts** for `gemini-4-helium` & `gemini-3.6-flash` with automatic fallback rotation.
- **Naukri SPA hydration & `data-job-id`:** Waits explicitly for `a[href*='job-listings']`, reads `data-job-id` from grandparent `.srp-jobtuple-wrapper`, falls back to `@type: "JobPosting"` JSON-LD when CSS hashes rotate.
- **Badge vs JD contradictions:** Parses YoE from card badge, title, and full JD body (catching hyphen-stripped `"68 years"` → `6–8 yrs`) and surfaces hidden relocation notes (e.g., `"Hyderabad preferred"` on a `Bengaluru` badge).
- **Canonical IDs vs PII regex:** Fixed `PHONE_RE` so 12-digit Naukri IDs (`naukri:251226009099`) never trip `phone_detected`, while stray HR phone numbers inside public JD prose are still redacted.
- **Repeat runs always fetch fresh jobs:** Tracks all previously seen `job_id`s, searches **all** target roles & locations (paginating up to 5 pages), obeys `work_modes`, `included_titles`, `excluded_titles`, `max_job_age_days`, and `yoe_upper_buffer`, and badges fresh discoveries with **`NEW`**.

---

## 🚀 Quick Start

### Option A — Local Desktop (Full Stack + Optional Google Sheets)
```bash
git clone https://github.com/rishabhhota19/upwing-job-board.git
cd upwing-job-board

# Backend deps (Python 3.13+)
pip install -r backend/requirements.txt
playwright install chromium

# Frontend build
cd frontend && npm ci && npm run build && cd ..

# Launch on http://127.0.0.1:8765
# Windows: double-click start.bat or run .\start.ps1
cd backend && python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```
1. Open **`http://127.0.0.1:8765`**.
2. Click **Load Live Demo Board** to explore instantly with synthetic data — *or* open **Profile & Setup** to upload your `.pdf`/`.docx`/`.tex` resume and **APIs & Sheets** to paste your `GEMINI_API_KEY` (and optional `SERPAPI_API_KEY`).

### Option B — Docker / Live Cloud Showcase (No Google OAuth Needed)
```bash
docker build -t upwing-job-board .
docker run -p 8765:8765 \
  -e SHOWCASE_MODE=true \
  -e GEMINI_API_KEY="your-google-ai-studio-key" \
  upwing-job-board
```
Or click **Deploy to Render** at the top of this README — Render reads [`render.yaml`](render.yaml) automatically and prompts for **`GEMINI_API_KEY`** inside encrypted Environment Variables. Personal Google Sheets OAuth credentials are **intentionally excluded** from showcase deployments.

---

## 🔐 Privacy & Security Matrix

| Asset | Committed to Git? | Sent to Free-Tier Gemini? | Written to Sheets / `.xlsx`? |
| :--- | :---: | :---: | :---: |
| `GEMINI_API_KEY`, `SERPAPI_API_KEY` | **NEVER** (GitHub / Host encrypted secrets only) | Auth header only | **NEVER** |
| Google OAuth / Service Account JSON | **NEVER** (excluded from showcase) | **NEVER** | Auth only (local mode) |
| Resume email, phone, address | **NEVER** | **STRIPPED** | **NEVER** |
| Current / Expected CTC | **NEVER** | **NEVER** (local-only check) | **NEVER** |
| Naukri passwords / cookies | **NEVER STORED** | **NEVER** | **NEVER** |

All local runtime state (`secrets/.env`, `app.db`, `langgraph.db`, `.xlsx` exports) defaults to `%LOCALAPPDATA%\UPwing\` — outside OneDrive and outside Git.

---

## 📚 Architecture & Dev Docs

- [`01_FLOW_DIAGRAM.md`](01_FLOW_DIAGRAM.md) — Simplified flowchart, sequence diagram, state machine & feedback matrix
- [`02_TOOLS_LIST.md`](02_TOOLS_LIST.md) — `@tool` specs, guardrails, live-verified quirks & Gemini benchmark table
- [`03_AGENTS_AND_A2A.md`](03_AGENTS_AND_A2A.md) — JSON Agent Cards, A2A Task/Artifact schemas & memory loop
- [`04_PRD.md`](04_PRD.md) — Full dev-level PRD, SQLite DDL, Sheet schema, REST/SSE contract & acceptance criteria
- [`05_LANGCHAIN_STACK_MINDMAP.md`](05_LANGCHAIN_STACK_MINDMAP.md) — LangChain + LangGraph + DeepAgents mind map & usage matrix

---

<div align="center">

Built by **[Rishabh Hota](https://github.com/rishabhhota19)** · MIT License · Contributions welcome

</div>
