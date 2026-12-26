"""Feedback loop & bounded rule synthesis engine.

User clicks (Irrelevant / Apply / Sheet status edits) -> feedback_events ->
learned_rules + BaseStore namespaces + /memories/user_preferences.md ->
atomic bump of memory_snapshot_version.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional

from ..db import bump_memory_version, get_conn, json_dumps, json_loads, utc_now_iso
from .store import memory_store, sync_preferences_markdown

STOPWORDS = {
    "the", "and", "for", "with", "from", "into", "your", "our", "india", "bengaluru",
    "bangalore", "hyderabad", "pune", "mumbai", "delhi", "noida", "gurgaon", "remote",
    "hybrid", "engineer", "developer", "senior", "junior", "lead", "staff", "associate",
    "software", "job", "role", "hiring", "pvt", "ltd", "inc", "full", "time",
}


def _extract_title_tokens(title: str) -> List[str]:
    toks = [t for t in re.split(r"[^a-z0-9]+", (title or "").lower()) if len(t) >= 3 and t not in STOPWORDS]
    return toks[:5]


def _make_rule_id(prefix: str, pattern: str) -> str:
    h = hashlib.sha1(pattern.lower().encode("utf-8")).hexdigest()[:8]
    safe = re.sub(r"[^a-z0-9]+", "_", pattern.lower()).strip("_")[:20]
    return f"{prefix}_{safe}_{h}"


def _upsert_rule(
    conn,
    *,
    rule_id: str,
    rule_type: str,
    pattern: str,
    delta: int,
    confidence: float,
    job_id: str,
    user_id: str = "default",
    pending_puts: Optional[List[tuple[tuple[str, ...], str, Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    now = utc_now_iso()
    clamped_delta = max(-20, min(20, int(delta)))
    existing = conn.execute("SELECT * FROM learned_rules WHERE rule_id=?", (rule_id,)).fetchone()
    if existing:
        src = json_loads(existing["source_job_ids_json"], [])
        if job_id not in src:
            src.append(job_id)
        # Promote confidence & penalty gently on repeated signals (unless user edited!)
        if existing["user_edited"]:
            new_delta = existing["delta"]
            new_conf = existing["confidence"]
        else:
            hits = len(src)
            if rule_type == "title_exclude_soft":
                new_delta = max(-15, -5 if hits == 1 else (-10 if hits == 2 else -15))
                new_conf = min(0.95, 0.45 + 0.25 * (hits - 1))
            elif rule_type == "positive_boost":
                new_delta = min(5, 2 + (hits - 1))
                new_conf = min(0.9, 0.5 + 0.15 * (hits - 1))
            else:
                new_delta = clamped_delta
                new_conf = max(existing["confidence"], confidence)
        conn.execute(
            "UPDATE learned_rules SET delta=?, confidence=?, source_job_ids_json=?, updated_at=? WHERE rule_id=?",
            (new_delta, new_conf, json_dumps(src), now, rule_id),
        )
        res = {"rule_id": rule_id, "rule_type": rule_type, "pattern": existing["pattern"], "delta": new_delta, "confidence": new_conf, "source_job_ids": src}
    else:
        src = [job_id]
        conn.execute(
            "INSERT INTO learned_rules(rule_id, rule_type, pattern, delta, confidence, enabled, source_job_ids_json, triggered_count, user_edited, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?, 0, 0, ?, ?)",
            (rule_id, rule_type, pattern, clamped_delta, confidence, json_dumps(src), now, now),
        )
        res = {"rule_id": rule_id, "rule_type": rule_type, "pattern": pattern, "delta": clamped_delta, "confidence": confidence, "source_job_ids": src}

    ns_leaf = "positive_signals" if rule_type == "positive_boost" else ("company_signals" if rule_type == "company_block" else "negative_rules")
    if pending_puts is not None:
        pending_puts.append((("preferences", user_id, ns_leaf), rule_id, res))
    else:
        memory_store.put(("preferences", user_id, ns_leaf), rule_id, res)
    return res


def record_feedback_action(
    *,
    job_id: str,
    action: str,
    reason_code: Optional[str] = None,
    user_note: Optional[str] = None,
    block_company: bool = False,
    source: str = "dashboard",
    user_id: str = "default",
) -> Dict[str, Any]:
    """Persist user action, synthesize bounded preference rule, update BaseStore & bump version."""
    now = utc_now_iso()
    rule_created: Optional[Dict[str, Any]] = None
    pending_puts: List[tuple[tuple[str, ...], str, Dict[str, Any]]] = []
    with get_conn() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not job:
            raise ValueError(f"Job '{job_id}' not found.")

        conn.execute(
            "INSERT INTO feedback_events(job_id, action, reason_code, user_note, block_company, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (job_id, action, reason_code, user_note, 1 if block_company else 0, source, now),
        )

        new_status = action
        applied_date = job["applied_date"]
        if action in ("applied", "apply_opened") and not applied_date and action == "applied":
            applied_date = now[:10]
        conn.execute(
            "UPDATE jobs SET status=?, applied_date=?, user_notes=COALESCE(NULLIF(?, ''), user_notes), updated_at=?, sync_pending=1 WHERE job_id=?",
            (new_status, applied_date, user_note or "", now, job_id),
        )

        if action == "irrelevant":
            # Immediate exact job suppression (flushed to BaseStore after conn commit!)
            pending_puts.append((
                ("preferences", user_id, "dismissed_jobs"),
                job_id,
                {"job_id": job_id, "title": job["title"], "company_norm": job["company_norm"], "reason_code": reason_code or "other", "ts": now},
            ))
            if block_company or reason_code == "excluded_company":
                rid = _make_rule_id("blk_co", job["company_norm"])
                rule_created = _upsert_rule(
                    conn,
                    rule_id=rid,
                    rule_type="company_block",
                    pattern=job["company_norm"],
                    delta=-20,
                    confidence=0.98,
                    job_id=job_id,
                    user_id=user_id,
                    pending_puts=pending_puts,
                )
            elif reason_code == "wrong_role":
                toks = _extract_title_tokens(job["title"])
                pat = "|".join(toks[:2]) if toks else job["title"].lower()[:30]
                rid = _make_rule_id("neg_title", pat)
                rule_created = _upsert_rule(
                    conn,
                    rule_id=rid,
                    rule_type="title_exclude_soft",
                    pattern=pat,
                    delta=-5,
                    confidence=0.45,
                    job_id=job_id,
                    user_id=user_id,
                    pending_puts=pending_puts,
                )
            elif reason_code == "too_senior":
                yoe_ref = job["exp_body_min"] or job["exp_title_min"]
                pat = f"yoe_min>={int(yoe_ref)}" if yoe_ref else "senior_mismatch"
                rid = _make_rule_id("neg_yoe", pat)
                rule_created = _upsert_rule(
                    conn,
                    rule_id=rid,
                    rule_type="yoe_cap",
                    pattern=pat,
                    delta=-10,
                    confidence=0.7,
                    job_id=job_id,
                    user_id=user_id,
                    pending_puts=pending_puts,
                )
            elif reason_code == "wrong_location":
                loc = (job["location_jd_caveat"] or job["location_badge"] or "unknown").lower()[:40]
                rid = _make_rule_id("neg_loc", loc)
                rule_created = _upsert_rule(
                    conn,
                    rule_id=rid,
                    rule_type="location_penalty",
                    pattern=loc,
                    delta=-8,
                    confidence=0.65,
                    job_id=job_id,
                    user_id=user_id,
                    pending_puts=pending_puts,
                )
            elif reason_code == "agency_spam":
                rid = _make_rule_id("neg_agency", job["company_norm"])
                rule_created = _upsert_rule(
                    conn,
                    rule_id=rid,
                    rule_type="company_block",
                    pattern=job["company_norm"],
                    delta=-15,
                    confidence=0.8,
                    job_id=job_id,
                    user_id=user_id,
                    pending_puts=pending_puts,
                )
        elif action in ("apply_opened", "applied", "interview", "offer"):
            pending_puts.append((
                ("state", user_id, "applied_jobs"),
                job_id,
                {"job_id": job_id, "title": job["title"], "company_norm": job["company_norm"], "status": action, "ts": now},
            ))
            toks = _extract_title_tokens(job["title"])
            if toks:
                pat = toks[0]
                rid = _make_rule_id("pos_role", pat)
                rule_created = _upsert_rule(
                    conn,
                    rule_id=rid,
                    rule_type="positive_boost",
                    pattern=pat,
                    delta=2 if action == "apply_opened" else 4,
                    confidence=0.55 if action == "apply_opened" else 0.75,
                    job_id=job_id,
                    user_id=user_id,
                    pending_puts=pending_puts,
                )

        new_version = bump_memory_version(conn)

    # Flush BaseStore puts after SQLite write transaction commits cleanly
    for ns, key, val in pending_puts:
        memory_store.put(ns, key, val)
    sync_preferences_markdown(user_id)
    return {
        "ok": True,
        "job_id": job_id,
        "job_status": action,
        "open_url": job["apply_url"] if action == "apply_opened" else None,
        "rule_created": rule_created,
        "memory_snapshot_version": new_version,
    }


def evaluate_preference_rules(job: Dict[str, Any], user_id: str = "default") -> tuple[int, List[str], bool]:
    """Compute bounded preference delta [-20, +20], matched rule IDs, and hard_block flag."""
    title_low = (job.get("title") or "").lower()
    comp_norm = (job.get("company_norm") or "").lower()
    loc_low = f"{job.get('location_badge', '')} {job.get('location_jd_caveat', '')}".lower()
    yoe_min = job.get("exp_body_min") or job.get("exp_title_min")

    total_delta = 0
    matched: List[str] = []
    hard_block = False

    with get_conn() as conn:
        rules = conn.execute("SELECT * FROM learned_rules WHERE enabled=1").fetchall()
        for r in rules:
            rtype = r["rule_type"]
            pat = (r["pattern"] or "").lower()
            hit = False
            if rtype == "company_block" and pat and pat == comp_norm:
                hit = True
                if int(r["delta"]) <= -20:
                    hard_block = True
            elif rtype in ("title_exclude_soft", "title_exclude_hard", "positive_boost") and pat:
                parts = [p.strip() for p in pat.split("|") if p.strip()]
                if any(p in title_low for p in parts):
                    hit = True
                    if rtype == "title_exclude_hard":
                        hard_block = True
            elif rtype == "location_penalty" and pat and pat in loc_low:
                hit = True
            elif rtype == "yoe_cap" and yoe_min is not None:
                m = re.search(r"(\d+)", pat)
                if m and float(yoe_min) >= float(m.group(1)):
                    hit = True

            if hit:
                total_delta += int(r["delta"])
                matched.append(r["rule_id"])
                conn.execute("UPDATE learned_rules SET triggered_count = triggered_count + 1 WHERE rule_id=?", (r["rule_id"],))

    return max(-20, min(20, total_delta)), matched, hard_block
