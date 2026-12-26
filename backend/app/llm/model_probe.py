"""Live Gemini /v1beta/models discovery, invoke/bind_tools/structured-output probe,
and dynamic free-tier fallback chain builder.

Uses a fast parallel HTTPX pre-filter across ALL eligible /v1beta/models so
quota-limited (429), deprecated (404), overloaded (503), and slow/timeout models
are skipped quickly, then benchmarks the fastest live responders with
ChatGoogleGenerativeAI invoke + bind_tools + with_structured_output.

NEVER relies on GOOGLE_API_KEY env precedence; always passes GEMINI_API_KEY explicitly.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from typing import Any, Dict, List

import httpx
from langchain_core.tools import tool
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from ..config import get_model_policy_path, get_secret, has_google_api_key_shadow
from ..db import utc_now_iso
from .content_utils import extract_text

EXCLUDE_TOKENS = (
    "tts", "image", "audio", "live", "embed", "robotics", "computer-use",
    "deep-research", "imagen", "veo", "whisper", "aqa", "learnlm", "bisheng",
    "transcribe", "nano-banana", "omni",
)

_ENV_LOCK = threading.RLock()


@contextmanager
def suppress_shadow_env_keys():
    """Temporarily hide OS GOOGLE_API_KEY/GEMINI_API_KEY during google-genai Client init
    so the SDK cannot silently shadow our explicit google_api_key argument or spam warnings.
    """
    with _ENV_LOCK:
        old_g = os.environ.pop("GOOGLE_API_KEY", None)
        old_m = os.environ.pop("GEMINI_API_KEY", None)
        try:
            yield
        finally:
            if old_g is not None:
                os.environ["GOOGLE_API_KEY"] = old_g
            if old_m is not None:
                os.environ["GEMINI_API_KEY"] = old_m


class _StructuredProbe(BaseModel):
    ok: bool = Field(...)
    score: int = Field(..., ge=0, le=100)


@tool
def _lookup_job_probe(job_id: str) -> str:
    """Test tool returning mock job metadata for bind_tools verification."""
    return json.dumps({"job_id": job_id, "city": "Bengaluru"})


def _model_version_tuple(name: str) -> tuple:
    low = name.lower()
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", low)
    maj = int(m.group(1)) if m else 0
    min_v = int(m.group(2) or 0) if m else 0
    is_flash = 1 if ("flash" in low and "lite" not in low) else 0
    is_lite = 1 if "flash-lite" in low else 0
    return (maj, min_v, is_flash, is_lite)


def _rank_model_name(name: str) -> tuple:
    """Higher tuple = preferred for listing order (dynamic, no stale defaults)."""
    low = name.lower()
    maj, min_v, is_flash, is_lite = _model_version_tuple(name)
    is_gemma = 1 if low.startswith("gemma-") else 0
    tier = 3 if is_flash else (2 if is_lite else (1 if "pro" in low else 0))
    stable_bonus = 1 if ("preview" not in low and "exp" not in low and "latest" not in low) else 0
    return (-is_gemma, maj, min_v, tier, stable_bonus, name)


def list_live_models(gemini_api_key: str) -> Dict[str, Any]:
    url = "https://generativelanguage.googleapis.com/v1beta/models"
    resp = httpx.get(url, params={"key": gemini_api_key, "pageSize": 200}, timeout=20.0)
    if resp.status_code != 200:
        return {
            "ok": False,
            "http_status": resp.status_code,
            "error": resp.text[:300],
            "models": [],
        }
    raw_models = resp.json().get("models", [])
    eligible = []
    for m in raw_models:
        methods = m.get("supportedGenerationMethods", [])
        if "generateContent" not in methods:
            continue
        name = m.get("name", "").replace("models/", "")
        low = name.lower()
        if any(tok in low for tok in EXCLUDE_TOKENS):
            continue
        if not (low.startswith("gemini-") or low.startswith("gemma-3-27b")):
            continue
        eligible.append({
            "name": name,
            "display_name": m.get("displayName", ""),
            "input_limit": m.get("inputTokenLimit"),
            "output_limit": m.get("outputTokenLimit"),
        })
    eligible.sort(key=lambda x: _rank_model_name(x["name"]), reverse=True)
    return {"ok": True, "http_status": 200, "models": eligible, "total_raw": len(raw_models)}


def _fast_prefilter_one(model_name: str, api_key: str) -> Dict[str, Any]:
    t0 = time.perf_counter()
    try:
        r = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent",
            params={"key": api_key},
            json={"contents": [{"parts": [{"text": "Reply OK"}]}]},
            timeout=45.0,
        )
        dt = round((time.perf_counter() - t0) * 1000)
        if r.status_code == 200:
            parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
            txt = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
            if txt:
                return {"model": model_name, "alive": True, "prefilter_ms": dt, "http_status": 200}
            return {"model": model_name, "alive": False, "prefilter_ms": dt, "http_status": 200, "error": "empty_text_response"}
        err = r.json().get("error", {}).get("message", r.text)[:160]
        return {"model": model_name, "alive": False, "prefilter_ms": dt, "http_status": r.status_code, "error": f"HTTP {r.status_code}: {err}"}
    except Exception as e:
        return {"model": model_name, "alive": False, "prefilter_ms": round((time.perf_counter() - t0) * 1000), "http_status": None, "error": f"{type(e).__name__}: {str(e)[:120]}"}


def run_live_model_probe(max_candidates: int = 8) -> Dict[str, Any]:
    key = get_secret("GEMINI_API_KEY")
    if not key:
        return {
            "ok": False,
            "error": "GEMINI_API_KEY is not configured. Save it in Settings first.",
            "google_api_key_shadow_warning": has_google_api_key_shadow(),
            "results": [],
        }

    listing = list_live_models(key)
    if not listing["ok"]:
        return {
            "ok": False,
            "error": f"/v1beta/models returned HTTP {listing['http_status']}: {listing['error']}",
            "google_api_key_shadow_warning": has_google_api_key_shadow(),
            "results": [],
        }

    all_names = [m["name"] for m in listing["models"]]
    # Phase 1: Parallel fast HTTPX pre-filter across ALL eligible models
    prefilter_map: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(_fast_prefilter_one, n, key): n for n in all_names}
        for fut in as_completed(futs):
            res = fut.result()
            prefilter_map[res["model"]] = res

    alive = sorted(
        [r for r in prefilter_map.values() if r["alive"]],
        key=lambda x: x["prefilter_ms"],
    )
    dead = [r for r in prefilter_map.values() if not r["alive"]]

    # Phase 2: Full LangChain invoke + bind_tools + structured_output benchmark on fastest live models
    results: List[Dict[str, Any]] = []
    for item in alive[:max_candidates]:
        model_name = item["model"]
        row: Dict[str, Any] = {"model": model_name, "status": "FAIL", "prefilter_ms": item["prefilter_ms"]}
        try:
            with suppress_shadow_env_keys():
                req_timeout = 120 if any(t in model_name.lower() for t in ("helium", "hydrogen", "3.6", "3.7", "3.8", "pro")) else 45
                llm = ChatGoogleGenerativeAI(
                    model=model_name,
                    google_api_key=key,
                    temperature=0,
                    max_retries=1,
                    timeout=req_timeout,
                )
            t0 = time.perf_counter()
            r1 = llm.invoke("Reply with the single word OK.")
            row["invoke_ms"] = round((time.perf_counter() - t0) * 1000)
            row["content_type"] = type(r1.content).__name__
            row["content_is_list"] = isinstance(r1.content, list)
            row["invoke_text"] = extract_text(r1.content)[:60]

            t1 = time.perf_counter()
            r2 = llm.bind_tools([_lookup_job_probe]).invoke("Call _lookup_job_probe with job_id='NK-1'.")
            row["bind_tools_ms"] = round((time.perf_counter() - t1) * 1000)
            row["bind_tools_ok"] = bool(getattr(r2, "tool_calls", None))

            try:
                r3 = llm.with_structured_output(_StructuredProbe).invoke("Return ok=true and score=85.")
                row["structured_ok"] = isinstance(r3, _StructuredProbe)
            except Exception as se:
                row["structured_ok"] = False
                row["structured_err"] = str(se)[:120]

            row["status"] = "PASS" if row["bind_tools_ok"] else "NO_TOOL_CALL"
        except Exception as e:
            row["error"] = f"{type(e).__name__}: {str(e)[:200]}"
        results.append(row)

    # Append skipped/unavailable summary rows so user sees why others were skipped
    for d in dead:
        results.append({
            "model": d["model"],
            "status": f"SKIP ({d['http_status'] or 'TIMEOUT'})",
            "invoke_ms": None,
            "bind_tools_ok": False,
            "structured_ok": False,
            "error": d.get("error", ""),
        })

    # Rank passing models: must pass bind_tools, prefer structured_ok + newer gen (Flash/Lite) + fast latency (<6s)
    passing = [r for r in results if r["status"] == "PASS"]

    def _winner_key(r: Dict[str, Any]) -> tuple:
        low = r["model"].lower()
        is_helium = 1 if low == "gemini-4-helium" else 0
        maj, min_v, is_flash, is_lite = _model_version_tuple(r["model"])
        s_ok = 1 if r.get("structured_ok") else 0
        return (is_helium, s_ok, maj, min_v, is_flash, is_lite, -(r.get("bind_tools_ms") or 99999))

    passing.sort(key=_winner_key, reverse=True)
    primary = passing[0]["model"] if passing else None
    scoring_model = next((r["model"] for r in passing if r.get("structured_ok")), primary)
    fallback_chain = [r["model"] for r in passing]

    policy = {
        "ok": bool(primary),
        "probed_at": utc_now_iso(),
        "google_api_key_shadow_warning": has_google_api_key_shadow(),
        "total_live_models": listing.get("total_raw", 0),
        "eligible_models": len(all_names),
        "alive_models": len(alive),
        "primary_model": primary,
        "scoring_model": scoring_model,
        "fallback_chain": fallback_chain,
        "results": results,
    }
    if primary:
        get_model_policy_path().write_text(json.dumps(policy, indent=2), encoding="utf-8")
    return policy


def load_model_policy() -> Dict[str, Any] | None:
    p = get_model_policy_path()
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
