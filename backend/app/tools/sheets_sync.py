"""Google Sheets (gspread) + atomic local .xlsx mirror (openpyxl) two-way sync.

Implements exact PRD §8 schema:
- 5 Tabs: Top Matches (>80), All Scored, Naukri Optimizer, Feedback & Memory, Run Log
- Columns A-R with =HYPERLINK() Apply Link, formula-injection escaping
- User-owned columns (Status, Applied Date, User Notes) never overwritten when newer
- Offline graceful fallback: local .xlsx mirror still succeeds and flags sync_pending=1
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import gspread
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials as UserCredentials
from google.oauth2.service_account import Credentials as ServiceCredentials
from langchain_core.tools import tool
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, Field

from ..config import get_oauth_token_path, get_secret, get_service_account_path, get_xlsx_mirror_path
from ..db import get_conn, json_loads, utc_now_iso
from .parsers import escape_formula, make_hyperlink_formula

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

TAB_TOP = "Top Matches (>80)"
TAB_ALL = "All Scored"
TAB_OPT = "Naukri Optimizer"
TAB_MEM = "Feedback & Memory"
TAB_RUN = "Run Log"

JOB_HEADERS = [
    "Job ID", "Score", "Base / Pref Δ", "Title", "Company", "Apply Link",
    "Location (Badge)", "JD Location Caveat", "Exp (Badge / JD)", "Salary",
    "Posted Age", "Matched Skills", "Missing Skills", "JD Summary & Risks",
    "Status", "Applied Date", "User Notes", "Last Updated",
]

STATUS_OPTIONS = ["New", "Apply Opened", "Applied", "Interview", "Offer", "Rejected", "Irrelevant"]
STATUS_DB_TO_SHEET = {
    "discovered": "New",
    "jd_fetched": "New",
    "scored": "New",
    "shortlisted": "New",
    "archived": "New",
    "apply_opened": "Apply Opened",
    "applied": "Applied",
    "interview": "Interview",
    "offer": "Offer",
    "rejected": "Rejected",
    "irrelevant": "Irrelevant",
}
STATUS_SHEET_TO_DB = {v.lower(): k for k, v in STATUS_DB_TO_SHEET.items() if v != "New"}
STATUS_SHEET_TO_DB["new"] = "shortlisted"


def _open_sheet_client():
    sheet_id = get_secret("GOOGLE_SHEET_ID")
    if not sheet_id:
        return None, "GOOGLE_SHEET_ID not configured."

    # 1. Prefer user-authorized OAuth 2.0 token (auto-refresh & persist!)
    oauth_tok_p = get_oauth_token_path()
    if oauth_tok_p.exists():
        creds = UserCredentials.from_authorized_user_file(str(oauth_tok_p), scopes=SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            oauth_tok_p.write_text(creds.to_json(), encoding="utf-8")
        if creds.valid:
            client = gspread.authorize(creds)
            return client.open_by_key(sheet_id), None

    # 2. Fallback to Service Account JSON if configured
    sa_path = get_service_account_path()
    if sa_path:
        creds = ServiceCredentials.from_service_account_file(str(sa_path), scopes=SCOPES)
        client = gspread.authorize(creds)
        return client.open_by_key(sheet_id), None

    return None, "Connect Google OAuth or upload a Service Account JSON in APIs & Sheets."


def _ensure_worksheet(spreadsheet, title: str, rows: int = 200, cols: int = 20):
    try:
        return spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        return spreadsheet.add_worksheet(title=title, rows=rows, cols=cols)


def _fetch_board_rows(top_only: bool = False) -> List[List[Any]]:
    with get_conn() as conn:
        sql = """
            SELECT j.*, s.score_base, s.preference_delta, s.score_total,
                   s.matched_skills_json, s.missing_skills_json, s.risk_flags_json
            FROM jobs j
            LEFT JOIN job_scores s ON s.score_id = (
                SELECT score_id FROM job_scores js2
                WHERE js2.job_id = j.job_id
                ORDER BY js2.scored_at DESC, js2.score_id DESC
                LIMIT 1
            )
            WHERE s.score_total IS NOT NULL
            ORDER BY s.score_total DESC, COALESCE(j.posted_age_days, 999) ASC, j.updated_at DESC
        """
        rows = conn.execute(sql).fetchall()

    out: List[List[Any]] = []
    for r in rows:
        score = int(r["score_total"] or 0)
        if top_only and (score <= 80 or r["status"] == "irrelevant"):
            continue
        matched = ", ".join(json_loads(r["matched_skills_json"], []))
        missing = ", ".join(json_loads(r["missing_skills_json"], []))
        risks = "; ".join(json_loads(r["risk_flags_json"], []))
        jd_preview = (r["jd_text"] or "").replace("\n", " ").strip()[:240]
        summary_risks = f"{jd_preview}" + (f" | Risks: {risks}" if risks else "")
        exp_jd = ""
        if r["exp_body_min"] is not None or r["exp_body_max"] is not None:
            exp_jd = f"JD: {r['exp_body_min'] or '?'}-{r['exp_body_max'] or '+'} yrs"
        exp_col = " / ".join(p for p in (r["exp_badge"] or "", exp_jd) if p)
        age_col = f"{r['posted_age_days']}d" if r["posted_age_days"] is not None else (r["posted_age_raw"] or "")
        pref = int(r["preference_delta"] or 0)
        pref_str = f"+{pref}" if pref > 0 else str(pref)
        sheet_status = STATUS_DB_TO_SHEET.get(r["status"], "New")
        out.append([
            escape_formula(r["job_id"]),
            score,
            f"{r['score_base']} / {pref_str}",
            escape_formula(r["title"]),
            escape_formula(r["company"]),
            make_hyperlink_formula(r["apply_url"], "Open Naukri"),
            escape_formula(r["location_badge"] or ""),
            escape_formula(r["location_jd_caveat"] or ""),
            escape_formula(exp_col),
            escape_formula(r["salary_text"] or ""),
            escape_formula(age_col),
            escape_formula(matched),
            escape_formula(missing),
            escape_formula(summary_risks),
            sheet_status,
            escape_formula(r["applied_date"] or ""),
            escape_formula(r["user_notes"] or ""),
            r["updated_at"],
        ])
    return out


def _fetch_optimizer_rows() -> List[List[Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM naukri_optimizer_snapshots ORDER BY snapshot_id DESC LIMIT 1").fetchone()
    if not row:
        return [["No optimizer snapshot generated yet."]]
    out: List[List[Any]] = []
    for h in json_loads(row["headline_options_json"], []):
        out.append(["Headline Option", escape_formula(h)])
    for s in json_loads(row["verified_key_skills_json"], []):
        out.append(["Verified Resume Skill", escape_formula(s)])
    for sug in json_loads(row["summary_suggestions_json"], []):
        out.append(["Summary Suggestion", escape_formula(sug)])
    for gap in json_loads(row["recurring_jd_gaps_json"], []):
        if isinstance(gap, dict):
            out.append(["JD Skill Gap (add ONLY if genuine)", escape_formula(f"{gap.get('skill')} ({gap.get('count')} JDs)")])
        else:
            out.append(["JD Skill Gap (add ONLY if genuine)", escape_formula(str(gap))])
    return out


def _fetch_memory_rows() -> List[List[Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM learned_rules ORDER BY enabled DESC, triggered_count DESC, updated_at DESC").fetchall()
    return [
        [
            escape_formula(r["rule_id"]),
            escape_formula(r["rule_type"]),
            escape_formula(r["pattern"]),
            int(r["delta"]),
            round(float(r["confidence"]), 2),
            "YES" if r["enabled"] else "NO",
            int(r["triggered_count"]),
            escape_formula(", ".join(json_loads(r["source_job_ids_json"], [])[:5])),
            r["updated_at"],
        ]
        for r in rows
    ]


def _fetch_run_rows() -> List[List[Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT 50").fetchall()
    return [
        [
            r["run_id"], r["status"], r["memory_snapshot_version"], r["primary_model"] or "",
            r["jobs_discovered"], r["jobs_scored"], r["top_matches_count"], r["serpapi_calls_used"],
            escape_formula(r["error_summary"] or ""), r["started_at"], r["finished_at"] or "",
        ]
        for r in rows
    ]


def write_xlsx_mirror(mirror_path: Path | None = None) -> Path:
    """Atomically write the local .xlsx mirror (temp file -> verify -> os.replace)."""
    target = mirror_path or get_xlsx_mirror_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=10)

    def populate_job_sheet(ws, title: str, data_rows: List[List[Any]]) -> None:
        ws.title = title
        ws.append(JOB_HEADERS)
        for col_idx in range(1, len(JOB_HEADERS) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for row in data_rows:
            ws.append(row)
        ws.freeze_panes = "A2"
        dv = DataValidation(type="list", formula1='"' + ",".join(STATUS_OPTIONS) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        if data_rows:
            dv.add(f"O2:O{len(data_rows) + 1}")
        widths = [20, 7, 13, 30, 20, 14, 18, 22, 18, 14, 10, 28, 24, 40, 14, 13, 24, 20]
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w

    top_rows = _fetch_board_rows(top_only=True)
    all_rows = _fetch_board_rows(top_only=False)
    populate_job_sheet(wb.active, TAB_TOP, top_rows)
    populate_job_sheet(wb.create_sheet(), TAB_ALL, all_rows)

    ws_opt = wb.create_sheet(TAB_OPT)
    ws_opt.append(["Category", "Recommendation (strictly resume-grounded)"])
    for r in _fetch_optimizer_rows():
        ws_opt.append(r)

    ws_mem = wb.create_sheet(TAB_MEM)
    ws_mem.append(["Rule ID", "Type", "Pattern", "Delta", "Confidence", "Enabled", "Triggered", "Source Jobs", "Updated At"])
    for r in _fetch_memory_rows():
        ws_mem.append(r)

    ws_run = wb.create_sheet(TAB_RUN)
    ws_run.append(["Run ID", "Status", "Memory Ver", "Model", "Discovered", "Scored", "Top (>80)", "SerpApi Calls", "Error", "Started", "Finished"])
    for r in _fetch_run_rows():
        ws_run.append(r)

    fd, tmp_name = tempfile.mkstemp(prefix="upwing_mirror_", suffix=".tmp.xlsx", dir=str(target.parent))
    os.close(fd)
    try:
        wb.save(tmp_name)
        # Quick integrity verify before atomic replace
        load_workbook(tmp_name, read_only=True).close()
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                os.replace(tmp_name, target)
                last_err = None
                break
            except PermissionError as e:
                last_err = e
                time.sleep(0.5 * (attempt + 1))
        if last_err:
            raise last_err
    finally:
        if os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass
    return target


def pull_status_updates_core() -> Dict[str, Any]:
    """Pull user-owned columns (Status, Applied Date, User Notes) from Google Sheets into SQLite."""
    spreadsheet, err = _open_sheet_client()
    if spreadsheet is None:
        return {"ok": False, "pulled_updates": 0, "error": err, "remote_ok": False}

    updated = 0
    now = utc_now_iso()
    for tab_name in (TAB_TOP, TAB_ALL):
        try:
            ws = spreadsheet.worksheet(tab_name)
        except gspread.WorksheetNotFound:
            continue
        records = ws.get_all_values()
        if len(records) < 2:
            continue
        with get_conn() as conn:
            for row in records[1:]:
                if len(row) < 18:
                    row = row + [""] * (18 - len(row))
                job_id = row[0].lstrip("'").strip()
                if not job_id:
                    continue
                sheet_status_raw = row[14].strip().lower()
                applied_date = row[15].lstrip("'").strip()
                user_notes = row[16].lstrip("'").strip()
                sheet_ts = row[17].strip()

                existing = conn.execute("SELECT status, applied_date, user_notes, updated_at FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                if not existing:
                    continue
                mapped_status = STATUS_SHEET_TO_DB.get(sheet_status_raw)
                # Respect user edits when sheet value differs and local DB isn't strictly newer
                changed = False
                new_status = existing["status"]
                new_date = existing["applied_date"] or ""
                new_notes = existing["user_notes"] or ""
                if mapped_status and mapped_status != existing["status"] and mapped_status != "shortlisted":
                    if not sheet_ts or sheet_ts >= (existing["updated_at"] or ""):
                        new_status = mapped_status
                        changed = True
                if applied_date and applied_date != new_date:
                    new_date = applied_date
                    changed = True
                if user_notes and user_notes != new_notes:
                    new_notes = user_notes
                    changed = True
                if changed:
                    conn.execute(
                        "UPDATE jobs SET status=?, applied_date=?, user_notes=?, updated_at=?, sync_pending=0 WHERE job_id=?",
                        (new_status, new_date or None, new_notes, now, job_id),
                    )
                    if new_status != existing["status"] and new_status in ("applied", "interview", "offer", "rejected", "irrelevant"):
                        conn.execute(
                            "INSERT INTO feedback_events(job_id, action, reason_code, user_note, block_company, source, created_at) "
                            "VALUES (?, ?, NULL, ?, 0, 'sheet_sync', ?)",
                            (job_id, new_status, user_notes or None, now),
                        )
                    updated += 1
    return {"ok": True, "pulled_updates": updated, "remote_ok": True, "error": None}


def _merge_remote_user_cols(ws, rows: List[List[Any]]) -> List[List[Any]]:
    """Preserve non-empty user-owned columns (O=Status, P=Applied Date, Q=User Notes) already in remote Sheet."""
    try:
        existing_vals = ws.get_all_values()
    except Exception:
        return rows
    if len(existing_vals) < 2:
        return rows
    by_id: Dict[str, List[str]] = {}
    for r in existing_vals[1:]:
        if r and r[0]:
            by_id[r[0].lstrip("'").strip()] = r + [""] * max(0, 18 - len(r))
    merged = []
    for r in rows:
        jid = str(r[0]).lstrip("'").strip()
        prev = by_id.get(jid)
        if prev:
            # Keep remote non-empty Status (if not New), Applied Date, User Notes if local blank
            out = list(r)
            if prev[14].strip() and prev[14].strip().lower() != "new" and str(out[14]).strip().lower() == "new":
                out[14] = prev[14].strip()
            if prev[15].strip() and not str(out[15]).strip():
                out[15] = prev[15].strip()
            if prev[16].strip() and not str(out[16]).strip():
                out[16] = prev[16].strip()
            merged.append(out)
        else:
            merged.append(r)
    return merged


def sync_sheets_core(mirror_xlsx_path: Path | None = None, dry_run: bool = False) -> Dict[str, Any]:
    """Full sync: pull user status edits -> write atomic .xlsx mirror -> push to Google Sheets."""
    top_rows = _fetch_board_rows(top_only=True)
    all_rows = _fetch_board_rows(top_only=False)
    opt_rows = _fetch_optimizer_rows()
    mem_rows = _fetch_memory_rows()
    run_rows = _fetch_run_rows()

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "top_rows": len(top_rows),
            "all_rows": len(all_rows),
            "remote_ok": False,
        }

    pulled = 0
    remote_ok = False
    remote_err: Optional[str] = None

    spreadsheet, conn_err = _open_sheet_client()
    if spreadsheet is not None:
        try:
            pull_res = pull_status_updates_core()
            pulled = pull_res.get("pulled_updates", 0)
            # Re-fetch after pull so merged statuses are written back cleanly
            top_rows = _fetch_board_rows(top_only=True)
            all_rows = _fetch_board_rows(top_only=False)

            ws_top = _ensure_worksheet(spreadsheet, TAB_TOP, rows=max(50, len(top_rows) + 20), cols=18)
            merged_top = _merge_remote_user_cols(ws_top, top_rows)
            ws_top.clear()
            ws_top.update(values=[JOB_HEADERS] + merged_top, range_name="A1", value_input_option="USER_ENTERED")

            ws_all = _ensure_worksheet(spreadsheet, TAB_ALL, rows=max(100, len(all_rows) + 30), cols=18)
            merged_all = _merge_remote_user_cols(ws_all, all_rows)
            ws_all.clear()
            ws_all.update(values=[JOB_HEADERS] + merged_all, range_name="A1", value_input_option="USER_ENTERED")

            ws_opt = _ensure_worksheet(spreadsheet, TAB_OPT, rows=max(40, len(opt_rows) + 10), cols=4)
            ws_opt.clear()
            ws_opt.update(values=[["Category", "Recommendation (strictly resume-grounded)"]] + opt_rows, range_name="A1", value_input_option="USER_ENTERED")

            ws_mem = _ensure_worksheet(spreadsheet, TAB_MEM, rows=max(50, len(mem_rows) + 10), cols=10)
            ws_mem.clear()
            ws_mem.update(values=[["Rule ID", "Type", "Pattern", "Delta", "Confidence", "Enabled", "Triggered", "Source Jobs", "Updated At"]] + mem_rows, range_name="A1", value_input_option="USER_ENTERED")

            ws_run = _ensure_worksheet(spreadsheet, TAB_RUN, rows=60, cols=12)
            ws_run.clear()
            ws_run.update(values=[["Run ID", "Status", "Memory Ver", "Model", "Discovered", "Scored", "Top (>80)", "SerpApi Calls", "Error", "Started", "Finished"]] + run_rows, range_name="A1", value_input_option="USER_ENTERED")

            remote_ok = True
            with get_conn() as conn:
                conn.execute("UPDATE jobs SET sync_pending=0 WHERE sync_pending=1")
        except Exception as e:
            remote_err = f"{type(e).__name__}: {str(e)[:250]}"
            with get_conn() as conn:
                conn.execute("UPDATE jobs SET sync_pending=1")
    else:
        remote_err = conn_err

    xlsx_path = write_xlsx_mirror(mirror_xlsx_path)

    return {
        "ok": True,
        "remote_ok": remote_ok,
        "remote_error": remote_err,
        "pulled_updates": pulled,
        "top_rows": len(top_rows),
        "all_rows": len(all_rows),
        "xlsx_path": str(xlsx_path),
    }


class SheetSyncInput(BaseModel):
    dry_run: bool = Field(default=False)


@tool("sync_jobs_to_sheets", args_schema=SheetSyncInput)
def sync_jobs_to_sheets(dry_run: bool = False) -> str:
    """Sync Top Matches (>80), All Scored, Naukri Optimizer, Feedback & Memory, and Run Log to Google Sheets + atomic local .xlsx mirror."""
    try:
        res = sync_sheets_core(dry_run=dry_run)
        return json.dumps({
            "ok": True,
            "tool": "sync_jobs_to_sheets",
            "data": res,
            "warnings": [res["remote_error"]] if res.get("remote_error") else [],
            "error": None,
            "meta": {"source": "gspread+openpyxl"},
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({
            "ok": False,
            "tool": "sync_jobs_to_sheets",
            "data": {},
            "warnings": [],
            "error": f"{type(e).__name__}: {str(e)[:250]}",
            "meta": {"source": "gspread+openpyxl"},
        })


@tool("pull_sheet_status_updates")
def pull_sheet_status_updates() -> str:
    """Pull user-owned column edits (Status, Applied Date, User Notes) from Google Sheets into local SQLite."""
    res = pull_status_updates_core()
    return json.dumps({
        "ok": res["ok"],
        "tool": "pull_sheet_status_updates",
        "data": res,
        "warnings": [],
        "error": res.get("error"),
        "meta": {"source": "gspread"},
    }, ensure_ascii=False)
