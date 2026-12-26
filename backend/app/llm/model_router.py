"""Dynamic Gemini model router with explicit GEMINI_API_KEY auth & 429 circuit breaker."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, TypeVar

from langchain_google_genai import ChatGoogleGenerativeAI

from ..config import get_secret
from .model_probe import load_model_policy, suppress_shadow_env_keys

T = TypeVar("T")


class AllModelsExhaustedError(RuntimeError):
    code = "ALL_MODELS_QUOTA_EXHAUSTED"


class ModelRouter:
    """Rotates across verified free-tier models from model_policy.json with cooldown tracking."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cooldown_until: Dict[str, float] = {}

    def get_candidate_chain(self, prefer_scoring: bool = False) -> List[str]:
        policy = load_model_policy() or {}
        chain: List[str] = []
        if prefer_scoring and policy.get("scoring_model"):
            chain.append(policy["scoring_model"])
        if policy.get("primary_model") and policy["primary_model"] not in chain:
            chain.append(policy["primary_model"])
        for m in policy.get("fallback_chain", []):
            if m not in chain:
                chain.append(m)
        if not chain:
            raise AllModelsExhaustedError(
                "No verified Gemini model policy found. Configure GEMINI_API_KEY and click 'Probe Gemini Models' in Settings."
            )
        return chain

    def pick_model(self, prefer_scoring: bool = False) -> str:
        chain = self.get_candidate_chain(prefer_scoring=prefer_scoring)
        now = time.time()
        with self._lock:
            for m in chain:
                if self._cooldown_until.get(m, 0) <= now:
                    return m
        raise AllModelsExhaustedError(f"All verified models are in cooldown: {chain}")

    def mark_cooldown(self, model_name: str, error_text: str) -> None:
        low = error_text.lower()
        ttl = 3600.0 if ("perday" in low or "per day" in low or "daily" in low) else 60.0
        with self._lock:
            self._cooldown_until[model_name] = time.time() + ttl

    def build_llm(self, model_name: str | None = None, *, temperature: float = 0.0, prefer_scoring: bool = False, timeout: int | None = None) -> ChatGoogleGenerativeAI:
        api_key = get_secret("GEMINI_API_KEY")
        if not api_key:
            raise AllModelsExhaustedError("GEMINI_API_KEY is missing. Add it in Settings.")
        chosen = model_name or self.pick_model(prefer_scoring=prefer_scoring)
        # Cater to higher latency reasoning models (e.g. gemini-4-helium, gemini-3.6-flash)
        if timeout is None:
            low = chosen.lower()
            timeout = 120 if any(t in low for t in ("helium", "hydrogen", "3.6", "3.7", "3.8", "pro")) else 60
        # Always pass google_api_key explicitly AND hide OS shadow keys during client init!
        with suppress_shadow_env_keys():
            return ChatGoogleGenerativeAI(
                model=chosen,
                google_api_key=api_key,
                temperature=temperature,
                max_retries=1,
                timeout=timeout,
            )

    def call_with_fallback(self, fn: Callable[[ChatGoogleGenerativeAI, str], T], *, prefer_scoring: bool = False) -> tuple[T, str]:
        chain = self.get_candidate_chain(prefer_scoring=prefer_scoring)
        now = time.time()
        last_err: Exception | None = None
        for model_name in chain:
            with self._lock:
                if self._cooldown_until.get(model_name, 0) > now:
                    continue
            try:
                llm = self.build_llm(model_name=model_name, prefer_scoring=prefer_scoring)
                return fn(llm, model_name), model_name
            except Exception as e:
                last_err = e
                msg = str(e)
                low = msg.lower()
                if any(tok in low for tok in ("429", "quota", "resourceexhausted", "resource_exhausted", "503", "unavailable", "timeout", "deadline")):
                    self.mark_cooldown(model_name, msg)
                    continue
                raise
        raise AllModelsExhaustedError(f"All Gemini models exhausted or failed: {last_err}")

    def status(self) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            return {
                m: round(max(0.0, ts - now))
                for m, ts in self._cooldown_until.items()
                if ts > now
            }


model_router = ModelRouter()
