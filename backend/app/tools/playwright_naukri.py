"""Visible Chromium Playwright tool for live Naukri search & full JD reading.

Zero stealth, zero CAPTCHA bypass, zero password/cookie storage.
Uses every live-verified Naukri selector from 02_TOOLS_LIST.md:
- Wait for a[href*='job-listings'] hydration
- Extract data-job-id from grandparent div.srp-jobtuple-wrapper
- Full JD via div[class*='dang-inner-html'] -> section[class*='job-desc'] -> JSON-LD JobPosting
"""

from __future__ import annotations

import json
import os
import random
import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

from langchain_core.tools import tool
from playwright.sync_api import sync_playwright
from pydantic import BaseModel, Field

from ..config import is_showcase_mode


def should_run_headless() -> bool:
    """Use visible Chromium on local desktops; headless shell in Docker / no-display Linux."""
    if is_showcase_mode():
        return True
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        return True
    return False


def _launch_args(headless: bool) -> List[str]:
    if headless:
        return ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
    return []

from .parsers import (
    canonical_job_id,
    canonical_url,
    extract_location_caveat,
    normalize_company,
    parse_exp_range,
    parse_job_age_days,
)

CHALLENGE_TOKENS = (
    "captcha",
    "access denied",
    "verify you are human",
    "cloudflare",
    "reference #",
    "unusual traffic",
)


def _slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").strip().lower()).strip("-")


def build_naukri_search_url(
    keyword: str,
    location: str,
    experience_years: int,
    job_age_days: int = 3,
    page_num: int = 1,
    work_modes: Optional[List[str]] = None,
) -> str:
    k_slug = _slugify(keyword) or "software-engineer"
    l_slug = _slugify(location) if location and location.lower() != "remote" else ""
    base = f"https://www.naukri.com/{k_slug}-jobs-in-{l_slug}" if l_slug else f"https://www.naukri.com/{k_slug}-jobs"
    if page_num > 1:
        base = f"{base}-{page_num}"
    params = [
        f"k={quote_plus(keyword)}",
        f"experience={max(0, min(30, int(experience_years)))}",
        f"jobAge={int(job_age_days)}",
    ]
    modes_low = {m.strip().lower() for m in (work_modes or [])}
    if location and location.lower() != "remote":
        params.append(f"l={quote_plus(location)}")
        # Apply Naukri wfhType filter when user restricts work modes
        if modes_low and modes_low == {"remote"}:
            params.append("wfhType=2")
        elif modes_low and modes_low == {"hybrid"}:
            params.append("wfhType=3")
    else:
        params.append("wfhType=2")
    return f"{base}?{'&'.join(params)}"


def _detect_challenge(title: str, body_snippet: str, http_status: Optional[int]) -> bool:
    if http_status in (403, 429):
        return True
    low = f"{title} {body_snippet[:1800]}".lower()
    return any(tok in low for tok in CHALLENGE_TOKENS)


def _strip_html(html: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", html or "", flags=re.I)
    text = re.sub(r"</(?:p|div|li|h[1-6])>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def run_naukri_search_sync(
    keyword: str,
    location: str,
    experience_years: int,
    job_age_days: int = 3,
    max_pages: int = 2,
    exclude_job_ids: Optional[List[str]] = None,
    headless: bool = False,
    work_modes: Optional[List[str]] = None,
    max_new_cards: int = 40,
) -> Dict[str, Any]:
    """Execute live Naukri search in visible Chromium (zero bypass).

    Stops paginating early as soon as `max_new_cards` unseen cards are collected.
    """
    t0 = time.perf_counter()
    excluded = set(exclude_job_ids or [])
    collected: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    warnings: List[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=_launch_args(headless))
        context = browser.new_context(viewport={"width": 1280, "height": 860})
        page = context.new_page()
        page.set_default_timeout(20000)
        try:
            for pg in range(1, max(1, min(5, max_pages)) + 1):
                url = build_naukri_search_url(keyword, location, experience_years, job_age_days, pg, work_modes=work_modes)
                resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
                status = resp.status if resp else None
                try:
                    page.wait_for_selector("a[href*='job-listings']", timeout=15000)
                except Exception:
                    warnings.append(f"page_{pg}_hydration_timeout")
                    break
                page.wait_for_timeout(1800)

                title = page.title() or ""
                body_text = (page.locator("body").inner_text() or "")[:2500]
                if _detect_challenge(title, body_text, status):
                    return {
                        "ok": False,
                        "challenge_detected": True,
                        "challenge_url": page.url,
                        "http_status": status,
                        "cards": collected,
                        "warnings": warnings,
                        "duration_ms": round((time.perf_counter() - t0) * 1000),
                    }

                raw_cards = page.evaluate("""() => {
                    const out = [];
                    const wrappers = Array.from(document.querySelectorAll('.srp-jobtuple-wrapper'));
                    const seen = new Set();
                    for (const w of wrappers) {
                        const a = w.querySelector('a.title, a[href*="job-listings"]');
                        if (!a || !a.href || seen.has(a.href)) continue;
                        seen.add(a.href);
                        const prevText = (w.previousElementSibling?.innerText || '') + ' ' + (w.parentElement?.previousElementSibling?.innerText || '');
                        out.push({
                            data_job_id: w.getAttribute('data-job-id'),
                            title: (a.innerText || '').trim(),
                            href: a.href,
                            company: (w.querySelector('a.comp-name, .comp-dtls-wrap a')?.innerText || '').trim(),
                            exp_badge: (w.querySelector('.expwdth, .exp-wrap span')?.innerText || '').trim(),
                            location_badge: (w.querySelector('.locWdth, .loc-wrap span')?.innerText || '').trim(),
                            salary_text: (w.querySelector('.sal-wrap span')?.innerText || '').trim(),
                            posted_age_raw: (w.querySelector('.job-post-day')?.innerText || '').trim(),
                            snippet: (w.querySelector('.job-desc')?.innerText || '').trim(),
                            is_promoted: /promoted by companies/i.test(prevText),
                        });
                    }
                    // Fallback if wrapper class shifts
                    if (out.length === 0) {
                        for (const a of Array.from(document.querySelectorAll('a[href*="job-listings"]'))) {
                            if (!a.href || seen.has(a.href)) continue;
                            seen.add(a.href);
                            const card = a.closest('[data-job-id], .cust-job-tuple, article') || a.parentElement?.parentElement;
                            out.push({
                                data_job_id: card?.getAttribute('data-job-id') || null,
                                title: (a.innerText || '').trim(),
                                href: a.href,
                                company: '',
                                exp_badge: '',
                                location_badge: '',
                                salary_text: '',
                                posted_age_raw: '',
                                snippet: (card?.innerText || '').slice(0, 300),
                                is_promoted: false,
                            });
                        }
                    }
                    return out;
                }""")

                for c in raw_cards:
                    jid = canonical_job_id(c["href"], c.get("data_job_id"), c.get("title", ""), c.get("company", ""))
                    if jid in seen_ids or jid in excluded:
                        continue
                    seen_ids.add(jid)
                    t_min, t_max, t_anom = parse_exp_range(c.get("title"))
                    b_min, b_max, _ = parse_exp_range(c.get("exp_badge"))
                    collected.append({
                        "job_id": jid,
                        "source": "playwright",
                        "title": c.get("title", ""),
                        "company": c.get("company", "") or "Unknown",
                        "company_norm": normalize_company(c.get("company", "") or "unknown"),
                        "location_badge": c.get("location_badge", ""),
                        "exp_badge": c.get("exp_badge", ""),
                        "exp_title_min": t_min,
                        "exp_title_max": t_max,
                        "exp_badge_min": b_min,
                        "exp_badge_max": b_max,
                        "exp_anomalies": t_anom,
                        "salary_text": c.get("salary_text", ""),
                        "posted_age_raw": c.get("posted_age_raw", ""),
                        "posted_age_days": parse_job_age_days(c.get("posted_age_raw")),
                        "is_promoted": bool(c.get("is_promoted")),
                        "apply_url": canonical_url(c["href"]),
                        "snippet": c.get("snippet", ""),
                    })
                    if len(collected) >= max_new_cards:
                        break

                if len(collected) >= max_new_cards or not raw_cards:
                    break
                if pg < max_pages:
                    time.sleep(random.uniform(1.2, 2.2))
        finally:
            browser.close()

    return {
        "ok": True,
        "challenge_detected": False,
        "cards": collected,
        "warnings": warnings,
        "duration_ms": round((time.perf_counter() - t0) * 1000),
    }


def fetch_naukri_jd_sync(job_url: str, location_badge: str = "", headless: bool = False) -> Dict[str, Any]:
    """Read full JD from a single Naukri job page in visible Chromium (zero bypass)."""
    t0 = time.perf_counter()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, args=_launch_args(headless))
        context = browser.new_context(viewport={"width": 1280, "height": 860})
        page = context.new_page()
        page.set_default_timeout(20000)
        try:
            resp = page.goto(job_url, wait_until="domcontentloaded", timeout=30000)
            status = resp.status if resp else None
            page.wait_for_timeout(2800)
            title = page.title() or ""
            body_text = (page.locator("body").inner_text() or "")[:2500]
            if _detect_challenge(title, body_text, status):
                return {
                    "ok": False,
                    "challenge_detected": True,
                    "challenge_url": page.url,
                    "http_status": status,
                    "duration_ms": round((time.perf_counter() - t0) * 1000),
                }

            extracted = page.evaluate("""() => {
                const pick = (sel) => {
                    const el = document.querySelector(sel);
                    return el ? (el.innerText || '').trim() : '';
                };
                const dang = pick("div[class*='dang-inner-html']");
                const sec = pick("section[class*='job-desc']");
                const ldScripts = Array.from(document.querySelectorAll('script[type="application/ld+json"]')).map(s => s.textContent || '');
                const hasApplyBtn = Boolean(document.querySelector("button[id*='apply'], button[class*='apply']"));
                const pageTitle = document.querySelector('h1')?.innerText?.trim() || '';
                const company = document.querySelector("div[class*='jd-header-comp-name'] a, a[class*='comp-name']")?.innerText?.trim() || '';
                const loc = document.querySelector("span[class*='location'] a, div[class*='loc'] a")?.innerText?.trim() || '';
                const exp = document.querySelector("div[class*='exp'] span")?.innerText?.trim() || '';
                return {dang, sec, ldScripts, hasApplyBtn, pageTitle, company, loc, exp};
            }""")

            jd_text = extracted["dang"] or extracted["sec"]
            source_layer = "dom_dang" if extracted["dang"] else ("dom_section" if extracted["sec"] else "")

            # JSON-LD @type: JobPosting tertiary fallback
            if not jd_text:
                for raw_ld in extracted["ldScripts"]:
                    try:
                        obj = json.loads(raw_ld)
                        items = obj if isinstance(obj, list) else [obj]
                        for it in items:
                            if isinstance(it, dict) and it.get("@type") == "JobPosting" and it.get("description"):
                                jd_text = _strip_html(str(it["description"]))
                                source_layer = "json_ld"
                                break
                    except Exception:
                        continue
                    if jd_text:
                        break

            body_min, body_max, anomalies = parse_exp_range(jd_text)
            caveat = extract_location_caveat(jd_text, location_badge or extracted.get("loc", ""))

            return {
                "ok": bool(jd_text),
                "challenge_detected": False,
                "url": canonical_url(job_url),
                "jd_text": jd_text[:12000],
                "jd_len": len(jd_text),
                "source_layer": source_layer,
                "exp_body_min": body_min,
                "exp_body_max": body_max,
                "exp_anomalies": anomalies,
                "location_jd_caveat": caveat,
                "has_apply_btn": extracted["hasApplyBtn"],
                "header_title": extracted["pageTitle"],
                "header_company": extracted["company"],
                "header_loc": extracted["loc"],
                "header_exp": extracted["exp"],
                "duration_ms": round((time.perf_counter() - t0) * 1000),
            }
        finally:
            browser.close()


class NaukriSearchInput(BaseModel):
    keyword: str = Field(..., max_length=100, description="Non-PII target role, e.g. 'AI Engineer'")
    location: str = Field(..., max_length=60, description="City or 'remote'")
    experience_years: int = Field(..., ge=0, le=30)
    job_age_days: int = Field(default=3, ge=1, le=30)
    max_pages: int = Field(default=1, ge=1, le=5)
    exclude_job_ids: List[str] = Field(default_factory=list)


class NaukriJDInput(BaseModel):
    job_url: str = Field(..., description="Exact Naukri job-listings URL")
    location_badge: str = Field(default="")


@tool("search_naukri_playwright", args_schema=NaukriSearchInput)
def search_naukri_playwright(
    keyword: str,
    location: str,
    experience_years: int,
    job_age_days: int = 3,
    max_pages: int = 1,
    exclude_job_ids: List[str] | None = None,
) -> str:
    """Search Naukri in visible Chromium (zero stealth/bypass). Returns JSON envelope with job cards or challenge_detected=true."""
    try:
        res = run_naukri_search_sync(
            keyword=keyword,
            location=location,
            experience_years=experience_years,
            job_age_days=job_age_days,
            max_pages=max_pages,
            exclude_job_ids=exclude_job_ids,
            headless=should_run_headless(),
        )
        return json.dumps({
            "ok": res["ok"],
            "tool": "search_naukri_playwright",
            "data": res,
            "warnings": res.get("warnings", []),
            "error": "CAPTCHA_OR_LOGIN_REQUIRED" if res.get("challenge_detected") else None,
            "meta": {"duration_ms": res.get("duration_ms", 0), "source": "playwright"},
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({
            "ok": False,
            "tool": "search_naukri_playwright",
            "data": {"cards": []},
            "warnings": [],
            "error": f"{type(e).__name__}: {str(e)[:250]}",
            "meta": {"source": "playwright"},
        })


@tool("fetch_naukri_jd_playwright", args_schema=NaukriJDInput)
def fetch_naukri_jd_playwright(job_url: str, location_badge: str = "") -> str:
    """Open a Naukri job page in visible Chromium and return full JD text + parsed YoE/location caveats."""
    try:
        res = fetch_naukri_jd_sync(job_url=job_url, location_badge=location_badge, headless=should_run_headless())
        return json.dumps({
            "ok": res["ok"],
            "tool": "fetch_naukri_jd_playwright",
            "data": res,
            "warnings": res.get("exp_anomalies", []),
            "error": "CAPTCHA_OR_LOGIN_REQUIRED" if res.get("challenge_detected") else None,
            "meta": {"duration_ms": res.get("duration_ms", 0), "source": "playwright"},
        }, ensure_ascii=False)
    except Exception as e:
        return json.dumps({
            "ok": False,
            "tool": "fetch_naukri_jd_playwright",
            "data": {},
            "warnings": [],
            "error": f"{type(e).__name__}: {str(e)[:250]}",
            "meta": {"source": "playwright"},
        })
