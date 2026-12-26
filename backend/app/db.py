"""SQLite database helper (WAL mode) implementing the exact PRD schema."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import get_app_db_path

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS profile (
    user_id TEXT PRIMARY KEY DEFAULT 'default',
    resume_filename TEXT,
    resume_raw_text TEXT,
    resume_sanitized_json TEXT,
    pii_redaction_report_json TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expectations (
    user_id TEXT PRIMARY KEY DEFAULT 'default',
    target_roles_json TEXT NOT NULL,
    locations_json TEXT NOT NULL,
    work_modes_json TEXT NOT NULL,
    years_experience REAL NOT NULL,
    yoe_upper_buffer REAL DEFAULT 1.5,
    current_ctc_lpa REAL,
    expected_ctc_lpa REAL,
    notice_period_days INTEGER,
    included_titles_json TEXT NOT NULL,
    excluded_titles_json TEXT NOT NULL,
    max_job_age_days INTEGER DEFAULT 3,
    max_jd_reads_per_run INTEGER DEFAULT 30,
    max_serpapi_calls_per_run INTEGER DEFAULT 6,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    memory_snapshot_version INTEGER NOT NULL,
    primary_model TEXT,
    jobs_discovered INTEGER DEFAULT 0,
    jobs_scored INTEGER DEFAULT 0,
    top_matches_count INTEGER DEFAULT 0,
    serpapi_calls_used INTEGER DEFAULT 0,
    error_summary TEXT,
    interrupt_json TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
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

CREATE TABLE IF NOT EXISTS job_scores (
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

CREATE TABLE IF NOT EXISTS feedback_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(job_id),
    action TEXT NOT NULL,
    reason_code TEXT,
    user_note TEXT,
    block_company INTEGER DEFAULT 0,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS learned_rules (
    rule_id TEXT PRIMARY KEY,
    rule_type TEXT NOT NULL,
    pattern TEXT NOT NULL,
    delta INTEGER NOT NULL,
    confidence REAL NOT NULL,
    enabled INTEGER DEFAULT 1,
    source_job_ids_json TEXT NOT NULL,
    triggered_count INTEGER DEFAULT 0,
    user_edited INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS a2a_tasks (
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

CREATE TABLE IF NOT EXISTS a2a_artifacts (
    artifact_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES a2a_tasks(task_id),
    context_id TEXT NOT NULL,
    producer_agent TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    envelope_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS naukri_optimizer_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    headline_options_json TEXT NOT NULL,
    verified_key_skills_json TEXT NOT NULL,
    summary_suggestions_json TEXT NOT NULL,
    recurring_jd_gaps_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS serpapi_cache (
    cache_key TEXT PRIMARY KEY,
    engine TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kv_store (
    namespace TEXT NOT NULL,
    key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (namespace, key)
);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS access_requests (
    request_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    company TEXT NOT NULL,
    role_type TEXT NOT NULL,
    is_hr INTEGER DEFAULT 0,
    reason TEXT NOT NULL,
    note TEXT DEFAULT '',
    email_sent INTEGER DEFAULT 0,
    delivery_channel TEXT DEFAULT 'pending',
    client_ip TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_company_norm ON jobs(company_norm);
CREATE INDEX IF NOT EXISTS idx_scores_job_run ON job_scores(job_id, run_id);
CREATE INDEX IF NOT EXISTS idx_scores_total ON job_scores(score_total);
CREATE INDEX IF NOT EXISTS idx_a2a_context ON a2a_tasks(context_id, status);
CREATE INDEX IF NOT EXISTS idx_feedback_job ON feedback_events(job_id);
"""

_LOCK = threading.RLock()
_INITIALIZED_PATHS: set[str] = set()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def init_db(db_path: Path | None = None) -> Path:
    path = db_path or get_app_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
        try:
            conn.executescript(SCHEMA_SQL)
            now = utc_now_iso()
            conn.execute(
                "INSERT OR IGNORE INTO app_meta(key, value, updated_at) VALUES (?, ?, ?)",
                ("memory_snapshot_version", "1", now),
            )
            conn.commit()
            _INITIALIZED_PATHS.add(str(path))
        finally:
            conn.close()
    return path


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or get_app_db_path()
    if str(path) not in _INITIALIZED_PATHS or not path.exists():
        init_db(path)
    with _LOCK:
        conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def get_memory_version(conn: sqlite3.Connection | None = None) -> int:
    if conn is not None:
        row = conn.execute("SELECT value FROM app_meta WHERE key='memory_snapshot_version'").fetchone()
        return int(row["value"]) if row else 1
    with get_conn() as c:
        row = c.execute("SELECT value FROM app_meta WHERE key='memory_snapshot_version'").fetchone()
        return int(row["value"]) if row else 1


def bump_memory_version(conn: sqlite3.Connection | None = None) -> int:
    now = utc_now_iso()
    if conn is not None:
        row = conn.execute("SELECT value FROM app_meta WHERE key='memory_snapshot_version'").fetchone()
        new_v = (int(row["value"]) if row else 0) + 1
        conn.execute(
            "INSERT INTO app_meta(key, value, updated_at) VALUES('memory_snapshot_version', ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (str(new_v), now),
        )
        return new_v
    with get_conn() as c:
        return bump_memory_version(c)


def json_dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def json_loads(raw: str | None, default: Any = None) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default
