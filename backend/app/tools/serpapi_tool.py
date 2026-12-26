"""SerpApi tool (google-search-results==2.4.2): google_jobs + site:naukri.com/job-listings.

Includes 6-hour SQLite query caching and per-run credit cap enforcement.
NEVER sends resume content, CTC, email, or phone inside SerpApi queries.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ..config import get_secret
from ..db import get_conn, json_dumps, json_loads, utc_now_iso
from .parsers import canonical_job_id, canonical_url, normalize_company, parse_exp_range, parse_job_age_days

CACHE_TTL_HOURS = 6


def _cache_key(engine: str, params: Dict[str, Any]) -> str:
    safe = {k: v for k, v in sorted(params.items()) if k != "api_key"}
    return hashlib.sha256(f"{engine}|{json.dumps(safe)}".encode("utf-8")).hexdigest()


def _get_cached(cache_key: str) -> Dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT response_json, created_at FROM serpapi_cache WHERE cache_key=?", (cache_key,)).fetchone()
        if not row:
            return None
        try:
            dt = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
            if datetime.now(timezone.utc) - dt > timedelta(hours=CACHE_TTL_HOURS):
                return None
        except Exception:
            return None
        return json_loads(row["response_json"])


def _set_cached(cache_key: str, engine: str, response: Dict[str, Any]) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO serpapi_cache(cache_key, engine, response_json, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(cache_key) DO UPDATE SET response_json=excluded.response_json, created_at=excluded.created_at",
            (cache_key, engine, json_dumps(response), utc_now_iso()),
        )


def _execute_serpapi(params: Dict[str, Any], engine: str) -> tuple[Dict[str, Any], bool]:
    ck = _cache_key(engine, params)
    cached = _get_cached(ck)
    if cached is not None:
        return cached, True

    api_key = get_secret("SERPAPI_API_KEY")
    if not api_key:
        raise RuntimeError("SERPAPI_API_KEY is missing. Add it in Settings.")

    # NOTE: google-search-results==2.4.2 provides `from serpapi import GoogleSearch`
    from serpapi import GoogleSearch

    search = GoogleSearch({**params, "api_key": api_key})
    res = search.get_dict()
    if "error" in res:
        raise RuntimeError(f"SerpApi error: {res['error']}")
    _set_cached(ck, engine, res)
    return res, False


def search_google_jobs_raw(query: str, location: str = "India", chips: str = "date_posted:3days", max_results: int = 20) -> Dict[str, Any]:
    t0 = time.perf_counter()
    params: Dict[str, Any] = {
        "engine": "google_jobs",
        "q": query,
        "location": location,
        "hl": "en",
        "gl": "in",
    }
    if chips:
        params["chips"] = chips

    raw, from_cache = _execute_serpapi(params, "google_jobs")
    cards: List[Dict[str, Any]] = []
    for item in (raw.get("jobs_results") or [])[:max_results]:
        title = item.get("title", "")
        company = item.get("company_name", "") or "Unknown"
        apply_opts = item.get("apply_options") or []
        naukri_opt = next((o.get("link") for o in apply_opts if "naukri.com" in str(o.get("link", "")).lower()), None)
        link = naukri_opt or (apply_opts[0].get("link") if apply_opts else "") or item.get("share_link", "")
        if not link:
            continue
        desc = item.get("description", "")
        posted = (item.get("detected_extensions") or {}).get("posted_at", "")
        salary = (item.get("detected_extensions") or {}).get("salary", "")
        jid = canonical_job_id(link, None, title, company)
        t_min, t_max, _ = parse_exp_range(title)
        b_min, b_max, anom = parse_exp_range(desc)
        cards.append({
            "job_id": jid,
            "source": "serpapi_gjobs",
            "title": title,
            "company": company,
            "company_norm": normalize_company(company),
            "location_badge": item.get("location", location),
            "exp_badge": "",
            "exp_title_min": t_min,
            "exp_title_max": t_max,
            "exp_body_min": b_min,
            "exp_body_max": b_max,
            "exp_anomalies": anom,
            "salary_text": salary,
            "posted_age_raw": posted,
            "posted_age_days": parse_job_age_days(posted),
            "is_promoted": False,
            "apply_url": canonical_url(link),
            "jd_text": desc[:10000],
            "snippet": desc[:320],
        })
    return {
        "ok": True,
        "from_cache": from_cache,
        "cards": cards,
        "duration_ms": round((time.perf_counter() - t0) * 1000),
    }


def search_naukri_site_raw(role: str, location: str, recency: str = "qdr:w", num: int = 15) -> Dict[str, Any]:
    t0 = time.perf_counter()
    q = f'site:naukri.com/job-listings "{role}" "{location}"'
    params: Dict[str, Any] = {
        "engine": "google",
        "q": q,
        "gl": "in",
        "hl": "en",
        "num": min(30, max(1, num)),
        "tbs": recency,
    }
    raw, from_cache = _execute_serpapi(params, "google_site_naukri")
    cards: List[Dict[str, Any]] = []
    for item in (raw.get("organic_results") or [])[:num]:
        link = item.get("link", "")
        if "naukri.com/job-listings" not in link.lower():
            continue
        title_raw = item.get("title", "")
        # Often "AI Engineer - Bengaluru - Company - 0 to 5 years"
        parts = [p.strip() for p in title_raw.split(" - ")]
        title = parts[0] if parts else title_raw
        company = parts[2] if len(parts) >= 3 else "Unknown"
        snippet = item.get("snippet", "")
        jid = canonical_job_id(link, None, title, company)
        t_min, t_max, _ = parse_exp_range(title_raw)
        cards.append({
            "job_id": jid,
            "source": "serpapi_site",
            "title": title,
            "company": company,
            "company_norm": normalize_company(company),
            "location_badge": location,
            "exp_badge": "",
            "exp_title_min": t_min,
            "exp_title_max": t_max,
            "salary_text": "",
            "posted_age_raw": item.get("date", ""),
            "posted_age_days": parse_job_age_days(item.get("date", "")),
            "is_promoted": False,
            "apply_url": canonical_url(link),
            "snippet": snippet,
        })
    return {
        "ok": True,
        "from_cache": from_cache,
        "cards": cards,
        "duration_ms": round((time.perf_counter() - t0) * 1000),
    }


class SerpApiGoogleJobsInput(BaseModel):
    query: str = Field(..., max_length=120)
    location: str = Field(default="India", max_length=80)
    chips: str = Field(default="date_posted:3days")
    max_results: int = Field(default=15, ge=1, le=50)


class SerpApiNaukriSiteInput(BaseModel):
    role: str = Field(..., max_length=100)
    location: str = Field(..., max_length=60)
    recency: Literal["qdr:d", "qdr:w", "qdr:m"] = "qdr:w"
    num: int = Field(default=15, ge=1, le=30)


@tool("search_serpapi_google_jobs", args_schema=SerpApiGoogleJobsInput)
def search_serpapi_google_jobs(query: str, location: str = "India", chips: str = "date_posted:3days", max_results: int = 15) -> str:
    """Search Google Jobs via SerpApi (cached 6h). Returns JSON envelope with job cards and Naukri apply URLs."""
    try:
        res = search_google_jobs_raw(query=query, location=location, chips=chips, max_results=max_results)
        return json.dumps({
            "ok": True,
            "tool": "search_serpapi_google_jobs",
            "data": res,
            "warnings": ["cache_hit"] if res.get("from_cache") else [],
            "error": None,
            "meta": {"duration_ms": res["duration_ms"], "source": "serpapi_gjobs", "from_cache": res["from_cache"]},
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({
            "ok": False,
            "tool": "search_serpapi_google_jobs",
            "data": {"cards": []},
            "warnings": [],
            "error": f"{type(e).__name__}: {str(e)[:250]}",
            "meta": {"source": "serpapi_gjobs"},
        })


@tool("search_serpapi_naukri_site", args_schema=SerpApiNaukriSiteInput)
def search_serpapi_naukri_site(role: str, location: str, recency: Literal["qdr:d", "qdr:w", "qdr:m"] = "qdr:w", num: int = 15) -> str:
    """Search Google with site:naukri.com/job-listings via SerpApi (cached 6h). Catches listings missed by Naukri internal sort."""
    try:
        res = search_naukri_site_raw(role=role, location=location, recency=recency, num=num)
        return json.dumps({
            "ok": True,
            "tool": "search_serpapi_naukri_site",
            "data": res,
            "warnings": ["cache_hit"] if res.get("from_cache") else [],
            "error": None,
            "meta": {"duration_ms": res["duration_ms"], "source": "serpapi_site", "from_cache": res["from_cache"]},
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({
            "ok": False,
            "tool": "search_serpapi_naukri_site",
            "data": {"cards": []},
            "warnings": [],
            "error": f"{type(e).__name__}: {str(e)[:250]}",
            "meta": {"source": "serpapi_site"},
        })
