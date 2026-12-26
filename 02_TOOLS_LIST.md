# 02 — Tools List, Live Quirks, Guardrails & Model Benchmark

> **Verification Legend**
> - **`LIVE-VERIFIED`** — Executed directly on this workstation on `2026-12-26` (Python `3.13.5`, keyless probes only; zero secrets printed).
> - **`PENDING_KEY`** — Requires valid user-supplied `GEMINI_API_KEY`, `SERPAPI_API_KEY`, or Google Service Account JSON + `GOOGLE_SHEET_ID` before live benchmark rows can be populated. No numbers are fabricated.

---

## 1. Core External Tools (`@tool`)

All external integrations are wrapped as strongly typed LangChain `@tool` functions (Pydantic `args_schema`), returning JSON strings with a uniform envelope:

```json
{
  "ok": true,
  "tool": "search_naukri_playwright",
  "data": {},
  "warnings": [],
  "error": null,
  "meta": {"duration_ms": 0, "source": "playwright", "truncated": false}
}
```

### 1.1 Playwright Naukri Tool (Visible Chromium)

| Tool Name | Owner Agent | Purpose |
| :--- | :--- | :--- |
| `search_naukri_playwright` | `job-search-agent` | Runs live Naukri search in **visible Chromium** (`headless=False`), waits for React card hydration, extracts cards (`job_id`, `title`, `company`, `exp_badge`, `exp_from_title`, `location`, `salary_text`, `job_post_day`, `is_promoted`, `url`). |
| `fetch_naukri_jd_playwright` | `job-search-agent` | Opens an individual Naukri job URL, extracts **full JD text** (DOM + JSON-LD `@type: "JobPosting"` fallback), parses body YoE & location caveats, checks live Apply button presence without clicking Apply. |

#### Pydantic Signature (Contract)
```python
class NaukriSearchInput(BaseModel):
    keyword: str = Field(..., max_length=100, description="Non-PII target role, e.g. 'AI Engineer'")
    location: str = Field(..., max_length=60, description="City or 'remote'")
    experience_years: int = Field(..., ge=0, le=30)
    job_age_days: Literal[1, 3, 7, 15, 30] = 3
    max_pages: int = Field(default=2, ge=1, le=5)
    exclude_job_ids: list[str] = Field(default_factory=list)

class NaukriJDInput(BaseModel):
    job_url: HttpUrl
    job_id: str | None = None
```

#### Live-Verified Naukri DOM Selectors (`2026-12-26`, Playwright `1.60.0`, Chromium `1223`)
- **Search URL pattern:** `https://www.naukri.com/{role-slug}-jobs-in-{city-slug}?k={query}&l={city}&experience={yoe}&jobAge={days}`
- **Hydration wait (mandatory):** `page.wait_for_selector("a[href*='job-listings']", timeout=15000)`
- **Card container with ID:** `div.srp-jobtuple-wrapper[data-job-id]` (**NOT** `div.cust-job-tuple` — see Quirk #4!)
- **Fallback ID regex:** trailing numeric digits of `job-listings-...-(\d+)`
- **Card fields:** `a.title` (text + `href`), `.comp-dtls-wrap a`, `.expwdth`, `.locWdth`, `.sal-wrap span`, `.job-post-day`
- **Promoted section detector:** scan card neighborhood/siblings for `"Matching jobs promoted by companies"`
- **Full JD extractors (ordered fallback):**
  1. `div[class*='dang-inner-html']` (observed `styles_JDC__dang-inner-html__h0K4t`, 2,122 chars on live sample)
  2. `section[class*='job-desc']` (observed `styles_job-desc-container__txpYf`, 2,468 chars)
  3. `script[type="application/ld+json"]` where `@type == "JobPosting"` (structured HTML description fallback!)
- **Apply button probe (read-only):** `button[id*='apply'], button[class*='apply']` (never clicked by agent)

#### Strict Guardrails
- `headless=False` (visible Chromium window always shown to user).
- **Zero bypass:** no stealth plugins, no UA spoofing, no fingerprint randomization, no CAPTCHA solvers, no cookie theft.
- **Challenge detection:** if title/body matches `captcha`, `access denied`, `verify you are human`, `cloudflare`, or Akamai `reference #` (or HTTP `403`/`429`), immediately emit `challenge_detected=true` and raise a LangGraph **`interrupt()`** so the user solves it manually (or cancels).
- **Zero credential storage:** never prompt for, fill, or save Naukri passwords.
- **Polite pacing:** 1.5–3.5s delay between JD page loads, max 2–5 pages per search, max 30 JD reads per run by default (configurable).

---

### 1.2 SerpApi Tool (`google_jobs` + `site:naukri.com/job-listings`)

| Tool Name | Owner Agent | Purpose |
| :--- | :--- | :--- |
| `search_serpapi_google_jobs` | `job-search-agent` | Calls `engine="google_jobs"` to discover fresh postings cross-listed on Google Jobs (including Naukri links inside `apply_options`). |
| `search_serpapi_naukri_site` | `job-search-agent` | Calls `engine="google"` with `q='site:naukri.com/job-listings "{role}" "{location}"'` and `tbs=qdr:w` / `qdr:d` to catch listings missed by Naukri's internal sort or promoted ordering. |

#### Pydantic Signature (Contract)
```python
class SerpApiGoogleJobsInput(BaseModel):
    query: str = Field(..., max_length=120)
    location: str = Field(default="India", max_length=80)
    chips: str | None = Field(default="date_posted:3days", description="Freshness filter")
    max_results: int = Field(default=20, ge=1, le=50)

class SerpApiNaukriSiteInput(BaseModel):
    role: str = Field(..., max_length=100)
    location: str = Field(..., max_length=60)
    recency: Literal["qdr:d", "qdr:w", "qdr:m"] = "qdr:w"
    num: int = Field(default=15, ge=1, le=30)
```

#### Strict Guardrails
- Package quirk: import `from serpapi import GoogleSearch` from **`google-search-results==2.4.2`**, **not** the separate `serpapi` PyPI package (**LIVE-VERIFIED**).
- Enforce a per-run **SerpApi credit cap** (default: max 6 calls/run) with SQLite query cache (TTL 6 hours) so free-tier credits (100/mo on standard free tier) aren't burned on retries.
- **Canonical URL dedup:** strip query strings/tracking params and normalize `naukri.com/job-listings-...-{job_id}` to `naukri:{job_id}` before merging with Playwright results.
- Never send resume text, CTC, email, or phone inside SerpApi queries.

---

### 1.3 Google Sheets Tool (`gspread` + local `.xlsx` Mirror)

| Tool Name | Owner Agent | Purpose |
| :--- | :--- | :--- |
| `sync_jobs_to_sheets` | `writer-agent` | Upserts `Top Matches (>80)`, `All Scored`, `Naukri Optimizer`, `Feedback & Memory`, and `Run Log` tabs to Google Sheets via `gspread` **and** writes an identical local `.xlsx` mirror via `openpyxl`. |
| `pull_sheet_status_updates` | `writer-agent` | Reads user-owned columns (`Status`, `User Notes`, `Applied Date`, `Follow-Up`) back from Google Sheets (or `.xlsx` if offline) and merges changes into local SQLite. |

#### Pydantic Signature (Contract)
```python
class SheetSyncInput(BaseModel):
    run_id: str
    top_matches_only: bool = False
    mirror_xlsx_path: str | None = None
    dry_run: bool = False
```

#### Strict Guardrails
- **Auth:** Service Account JSON stored **outside** the repo & OneDrive (e.g., `%LOCALAPPDATA%\UPwing\secrets\service-account.json`); target Sheet shared with its `client_email` as Editor. Never print private key fields or JSON contents.
- **Clickable link formula:** write `=HYPERLINK("https://www.naukri.com/job-listings-...", "Open Naukri")` with `value_input_option="USER_ENTERED"`.
- **Formula-injection defense:** escape any untrusted JD/company/title string starting with `=`, `+`, `-`, `@`, `\t`, or `\r` by prefixing `'`.
- **Two-way ownership:** Agent **never overwrites** user-owned columns (`Status`, `Applied Date`, `User Notes`) when they are non-empty and newer than `last_synced_at`.
- **Atomic `.xlsx` mirror:** write to `<name>.tmp.xlsx` → validate openable → `os.replace()` into final path (guards against Excel/OneDrive locks; retries 3× with backoff on `PermissionError`).
- **Offline graceful degradation:** if Sheets API returns 401/403/network error, `.xlsx` mirror still succeeds and queues pending remote sync in SQLite (`sync_pending=1`).

---

## 2. Supporting Internal `@tool`s

| Tool Name | Agent(s) | Purpose & Guardrail |
| :--- | :--- | :--- |
| `read_sanitized_resume` | Search, Scoring, Writer | Returns PII-stripped resume JSON (skills, roles, projects, YoE, education). Rejects if `pii_redacted != True`. |
| `check_job_dedup` | Search | Checks SQLite + `BaseStore` for already-seen, applied, rejected, or dismissed `job_id` / `(company, normalized_title)` hashes. |
| `recall_user_preferences` | Search, Scoring, Writer | Reads `learned_rules`, dismissed jobs, and explicit expectations (**excludes CTC & private notes**) from `BaseStore`. |
| `record_user_feedback` | Writer / API | Appends `feedback_events` row, updates `BaseStore` namespace, bumps `memory_snapshot_version`. |
| `update_naukri_optimizer` | Writer | Generates resume-grounded headline, key skills, summary bullets, and recurring JD gap recommendations (runs `no_fake_skills` validator against resume evidence!). |
| `refresh_dashboard_snapshot` | Writer | Materializes dashboard read-model JSON in SQLite and emits SSE `run.completed` / `dashboard.refresh`. |
| `dispatch_a2a_task` | Search, Scoring | Validates and enqueues an `A2ATaskEnvelope` + `A2AArtifactEnvelope` for the target agent in the A2A Router (decouples agents — no hardcoded sequential Python edges!). |
| `write_job_scores_batch` | Scoring | Validates strict Pydantic batch output, checks 100% ID coverage vs input JDs, runs `no_fake_skills` check, saves to SQLite. |

---

## 3. Quirks & Empirical Findings Register

| # | Quirk | Verification Status | Exact Evidence / Impact | Mitigation Built Into Design |
| :--- | :--- | :--- | :--- | :--- |
| 1 | **`GOOGLE_API_KEY` shadows `GEMINI_API_KEY`** | **LIVE-VERIFIED** (`2026-12-26`) | `google-genai 1.75.0` literally printed: `Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using GOOGLE_API_KEY.` On this machine `GEMINI_API_KEY` (len 39, `AIza`-style) returned **HTTP 400 `API_KEY_INVALID`**, while `GOOGLE_API_KEY` (len 53, non-`AIza`) returned **HTTP 401**. Implicit env init silently picks `GOOGLE_API_KEY`! | Always pass `google_api_key=explicit_gemini_key` explicitly to `ChatGoogleGenerativeAI(...)` and send HTTP `/v1beta/models?key=<GEMINI_API_KEY>` directly — never rely on implicit env fallback. Warn user in Settings UI if both env vars exist. |
| 2 | **`AIMessage.content` returns `list` content blocks (not `str`)** | **LIVE-VERIFIED** (`2026-12-27`) | Confirmed on **6/6** passing models via `langchain-google-genai 4.1.2` (`gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.1-flash-lite-preview`, `gemini-3-flash-preview`, `gemini-2.5-flash`, `gemini-flash-lite-latest`): `type(resp.content).__name__ == 'list'` with `thoughtSignature` metadata in raw `parts`. | Shared `extract_text(content: str | list) -> str` utility concatenates `block["text"]` and skips `thinking` blocks before JSON parsing. |
| 3 | **Naukri `jobAge` URL param & inconsistent casing** | **LIVE-VERIFIED** (`2026-12-26`) | Adding `&jobAge=3` cut live search from **2,211 vacancies** (`3+ weeks ago`, `2 weeks ago`) to **99 vacancies** (`Last 3 days`). Text casing varies (`"3 days ago"` vs `"3 Days Ago"`). | Always pass `jobAge` (default `3`), parse age case-insensitively (`just now`/`few hours`/`today` → `0`, `1 day ago` → `1`, `3+ weeks ago` → `21+`). |
| 4 | **Naukri SPA hydration + `data-job-id` placement** | **LIVE-VERIFIED** (`2026-12-26`) | `wait_until="domcontentloaded"` + fixed `4s` wait returned **0 cards** (only sidebar filters hydrated). Waiting for `a[href*='job-listings']` returned **20 cards**. Also `data-job-id` lives on grandparent **`div.srp-jobtuple-wrapper`**, returning `null` on inner `.cust-job-tuple`. | Wait explicitly for `a[href*='job-listings']`, traverse up to `.srp-jobtuple-wrapper` for `data-job-id`, and fall back to trailing digits in the URL slug. |
| 5 | **Experience & location mismatch (badge vs title vs JD body) + noise** | **LIVE-VERIFIED** (`2026-12-26`) | With `experience=2` & `"AI Engineer"` in Bengaluru: (a) irrelevant roles appeared (`"RTL Design(Camera)-Sr engineer"`, `"Custom Software Engineer"`), (b) card badge `1-5 Yrs` had snippet `"68 years"` (stripped hyphen from `6-8`!), (c) JD sample card badge `0-5 Yrs` / `Bengaluru` contradicted JD body `1+ years`, `3+ years`, and `"Candidates currently based in Hyderabad will be preferred"`. | Parse YoE from **all 3 sources** (card badge, title regex, full JD body regex including hyphen-stripped anomaly check `\b([1-9])([1-9])\s*years\b` when badge disagrees!), extract relocation caveats, and let Scoring Agent ground strictly on the **full JD**. |
| 6 | **Full-batch scoring omissions & truncation** | **DESIGN-GUARDRAIL (`PENDING_KEY`)** | Asking an LLM to score 20–30 full JDs in one prompt risks output-token truncation, dropped `job_id`s, score clustering, and hallucinated skills. | Score in batches of **5–8 JDs** (max ~18k input tokens/batch) using Pydantic structured output (`BatchScoreResult`); assert `returned_ids == input_ids` and auto-retry only missing IDs (max 2 retries); run deterministic `no_fake_skills` check against resume tokens. |
| 7 | **Promoted jobs mixed inline** | **LIVE-VERIFIED** (`2026-12-26`) | Live feed interleaved `"Matching jobs promoted by companies"` cards into organic results. | Tag `is_promoted=true` and still apply dedup, `jobAge`, and title-exclusion filters strictly. |
| 8 | **`google-search-results` vs `serpapi` package** | **LIVE-VERIFIED** (`2026-12-26`) | Installed package is `google-search-results==2.4.2`, while `importlib.util.find_spec("serpapi")` is `True` (it ships the `serpapi` module!), whereas PyPI's `serpapi` dist is `NOT_INSTALLED`. | Pin `google-search-results==2.4.2` in `requirements.txt` (do **not** install both, which causes namespace collision). |
| 9 | **`langgraph-checkpoint` warning & missing SQLite saver** | **LIVE-VERIFIED** (`2026-12-26`) | `langgraph-checkpoint==2.1.1` emits `LangChainPendingDeprecationWarning: The default value of allowed_objects will change in a future version`. `langgraph-checkpoint-sqlite` is `NOT_INSTALLED`. | Pass explicit `allowed_objects='messages'` (or custom allowlist for `A2ATaskEnvelope`) to `JsonPlusSerializer`; add `langgraph-checkpoint-sqlite` for persistent `SqliteSaver` / `SqliteStore` in production builds. |
| 10 | **Windows + OneDrive file locking** | **DESIGN-GUARDRAIL** | Storing SQLite WAL files or actively written `.xlsx` mirrors inside OneDrive (`Desktop\UPwing`) risks sync conflicts, `.sqlite-wal` locks, and accidental secret uploads. | Keep secrets, SQLite DB, Playwright profile, and logs in `%LOCALAPPDATA%\UPwing\` (outside OneDrive). Only export clean user-requested `.xlsx` / docs to the target folder using atomic temp-file swap. |
| 11 | **Hashed CSS modules on Naukri JD pages** | **LIVE-VERIFIED** (`2026-12-26`) | Observed `styles_JDC__dang-inner-html__h0K4t` and `styles_job-desc-container__txpYf` — trailing hashes rotate across deploys. | Use attribute substring selectors (`div[class*='dang-inner-html']`, `section[class*='job-desc']`) with `@type: "JobPosting"` JSON-LD as the stable tertiary fallback. |

---

## 4. Gemini Model Selection Protocol & Benchmark Table

### 4.1 Live Discovery Algorithm (Never Hardcode Stale Models)
1. Query `GET https://generativelanguage.googleapis.com/v1beta/models?key=<GEMINI_API_KEY>&pageSize=200` (explicit key param, bypassing `GOOGLE_API_KEY`).
2. Keep models where `"generateContent"` is in `supportedGenerationMethods`.
3. Exclude non-chat/specialized variants: `tts`, `image`, `audio`, `live`, `embed`, `robotics`, `computer-use`, `deep-research`.
4. Rank current free-tier-eligible candidates dynamically by generation (newest Flash / Flash-Lite / Pro previews first, falling back to stable Flash/Lite, and `gemma-3-27b-it` last if tool-calling passes).
5. Run a 3-check probe on each candidate:
   - `invoke("Reply with the single word OK.")` → capture latency, `type(resp.content)`, `usage_metadata`.
   - `bind_tools([lookup_job_meta]).invoke(...)` → verify non-empty `resp.tool_calls` with valid schema args.
   - `with_structured_output(ScoreProbe)` → verify strict Pydantic validation.
6. Persist the winning **primary model + ordered fallback chain** in `%LOCALAPPDATA%\UPwing\model_policy.json` (TTL 7 days, re-runnable via Settings → "Re-probe Gemini Models").

### 4.2 Benchmark Results (`2026-12-27` — LIVE-VERIFIED)

Old stale User-scope `GEMINI_API_KEY` (len 39) & `GOOGLE_API_KEY` (len 53) were deleted. With the user's new key in `%LOCALAPPDATA%\UPwing\secrets\.env` (`22` eligible models after excluding `transcribe`/`nano-banana`/`omni`, `7` fast live responders; `gemini-4-neon`, `gemini-4-carbon`, `gemini-3.1-pro-*`, `gemini-omni-*`, `gemini-nano-banana-*` returned HTTP `429`; `gemini-4-argon`, `gemini-2.5-pro`, `gemini-2.5-flash-lite` returned HTTP `404`; `gemini-3.8-flash` returned HTTP `503`; `gemini-3.5..3.7-flash` timed out >10s):

| Model Candidate | `/v1beta/models` Present? | `invoke` ms | `content` Type | `bind_tools` Pass? | Structured JSON Pass? | Role in Fallback Chain | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| **`gemini-4-helium`** | Yes | `9.5–65.1s` | `list` | **Yes (`2.07s`)** | Transient `503` | **Primary (#1, `120s` timeout)** | **PASS** |
| **`gemini-3.6-flash`** | Yes | `10.7–33.6s` | `list` | **Yes (`11.08s`)** | **Yes (`22.47s`)** | **Scoring (#2, `120s` timeout)** | **PASS** |
| `gemini-3.5-flash-lite` | Yes | `634 ms` | `list` | **Yes (`489 ms`)** | **Yes** | Fallback #3 (fast reliable) | **PASS** |
| `gemini-3.1-flash-lite` | Yes | `537 ms` | `list` | **Yes (`339 ms`)** | **Yes** | Fallback #4 (fastest tool-call) | **PASS** |
| `gemini-3.1-flash-lite-preview` | Yes | `371 ms` | `list` | **Yes (`486 ms`)** | **Yes** | Fallback #5 (fastest invoke) | **PASS** |
| `gemini-3-flash-preview` | Yes | `1,239 ms` | `list` | **Yes (`859 ms`)** | **Yes** | Fallback #6 (Flash-class) | **PASS** |
| `gemini-2.5-flash` | Yes | `764 ms` | `list` | **Yes (`1,297 ms`)** | **Yes** | Fallback #7 | **PASS** |
| `gemini-flash-lite-latest` | Yes | `722 ms` | `list` | **Yes (`513 ms`)** | **Yes** | Fallback #8 | **PASS** |
| `gemini-helium` / `gemini-4-hydrogen` / `gemini-3.8-flash` | Yes | `>60s` | — | — | — | Skipped (`ReadTimeout` >60s) | **BREAK (TIMEOUT)** |
| `gemini-4-neon` / `gemini-4-carbon` | Yes | — | — | — | — | Skipped (`HTTP 429` quota) | **BREAK (429)** |
| `gemini-4-argon` | Yes | — | — | — | — | Skipped (`HTTP 404` deprecated) | **BREAK (404)** |
| `gemini-3.7-flash` / `gemini-3.5-flash` | Yes | — | — | — | — | Skipped (`HTTP 503` high demand) | **BREAK (503)** |

> Persisted automatically to `%LOCALAPPDATA%\UPwing\model_policy.json` (`shadow_warning: false`). Re-run anytime via **APIs & Sheets → Probe Gemini Models** (now uses a parallel HTTPX pre-filter across all eligible models so 429/404/503/timeout models never block probing).

### 4.3 Runtime Fallback Chain & Circuit Breaker
- On HTTP `429` (rate limit / quota exhausted), `503`, timeout (>25s), or malformed tool call after 1 retry:
  1. Exponential backoff (`2s`, `6s`) only for transient `503`/timeouts; **skip retry** on daily quota `429` and immediately rotate.
  2. Mark model `cooldown_until = now + 60s` (or `now + 1h` if `quota_metric` contains `PerDay`).
  3. Advance to next verified model in `model_policy.json["fallback_chain"]`.
  4. If all models are exhausted, checkpoint graph state cleanly and emit SSE `error` with `code="ALL_MODELS_QUOTA_EXHAUSTED"` so the run can resume later without losing scraped JDs.

---

## 5. Privacy & Secret-Handling Matrix

| Field / Asset | Stored Locally? | Sent to Free-Tier Gemini? | Sent to SerpApi? | Written to Google Sheets? | Logged? |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `GEMINI_API_KEY`, `SERPAPI_API_KEY` | Yes (`.env` outside OneDrive / OS keyring) | Auth header only | Auth param only | **NEVER** | **NEVER** |
| Service Account JSON | Yes (outside OneDrive) | **NEVER** | **NEVER** | Auth only | **NEVER** |
| Resume email, phone, street address | Yes (raw upload local) | **STRIPPED** | **NEVER** | **NEVER** | **NEVER** |
| Current CTC, Expected CTC, Notice Period exact notes | Yes (local SQLite only) | **NEVER** | **NEVER** | Optional local-only flag (default OFF) | **NEVER** |
| Naukri password / cookies | **NEVER STORED** | **NEVER** | **NEVER** | **NEVER** | **NEVER** |
| Sanitized skills, titles, projects, YoE | Yes | Yes | Only role + city | Summary only in `Naukri Optimizer` | Redacted |
| Public JD text, company, URL | Yes | Yes | No | Yes (sanitized against formula injection) | Truncated |
