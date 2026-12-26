"""Privacy & PII Redaction Firewall.

Deterministically strips email, phone, postal address, CTC/compensation markers,
and secret-key patterns before ANY payload touches a free-tier LLM or SerpApi.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

# Matches Indian +91 / 10-digit mobile numbers and international formats with separators
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{2,5}\)?[\s.\-]?)?\d{3,5}[\s.\-]?\d{4,6}(?!\d)"
)
# Narrow guard so year ranges like 2022 - 2025 or canonical job IDs (naukri:251226009099) are NOT flagged as phones
_YEAR_RANGE_RE = re.compile(r"^(?:19|20)\d{2}[\s.\-–]+(?:19|20)\d{2}$")
_ALL_YEARS_RE = re.compile(r"^(?:(?:19|20)\d{2}[\s.\-–,/]+)+(?:19|20)\d{2}$")
_URL_JOB_SLUG_RE = re.compile(r"job-listings-[^\s\"?#]*$", re.I)


def _is_ignored_phone_match(text: str, match: re.Match) -> bool:
    raw = match.group(0).strip()
    start = match.start()
    prefix = text[max(0, start - 10) : start].lower()
    if prefix.endswith("naukri:") or prefix.endswith("ext:"):
        return True
    # Ignore numeric job IDs at the tail of Naukri URLs
    wider_prefix = text[max(0, start - 120) : start]
    if _URL_JOB_SLUG_RE.search(wider_prefix):
        return True
    if _YEAR_RANGE_RE.match(raw) or _ALL_YEARS_RE.match(raw):
        return True
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 10 or len(digits) > 15:
        return True
    # Reject strings made purely of 4-digit years joined by separators
    if len(digits) % 4 == 0 and all(digits[i : i + 2] in ("19", "20") for i in range(0, len(digits), 4)):
        return True
    return False

CTC_LINE_RE = re.compile(
    r"(?i)\b(?:current\s*ctc|expected\s*ctc|ectc|cctc|current\s*salary|expected\s*salary|"
    r"notice\s*period\s*buyout|variable\s*pay|base\s*pay|total\s*comp(?:ensation)?|in[\s\-]?hand)\b"
    r"[^\n]{0,80}"
)
LPA_AMOUNT_RE = re.compile(
    r"(?i)(?:₹|rs\.?|inr|\$)\s?\d[\d,]*(?:\.\d+)?\s*(?:lpa|lacs?|lakhs?|cr|crores?|k|m|per\s*annum|p\.?a\.?)?"
    r"|\b\d+(?:\.\d+)?\s*(?:lpa|lacs?\s*p\.?a\.?|lakhs?\s*p\.?a\.?)\b"
)

ADDRESS_LINE_RE = re.compile(
    r"(?im)^[^\n]*(?:\b(?:flat\s*(?:no\.?)?|apt\.?|apartment|house\s*no|street|road|rd\.|sector|"
    r"phase\s*\d|layout|nagar|colony|post\s*office|pin\s*code|pincode|postal\s*code|zip\s*code)\b"
    r"|\b[1-9]\d{5}\b)[^\n]*$"
)

API_KEY_RE = re.compile(
    r"(?:AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z\-_]{16,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)"
)


def _strip_phones(text: str) -> Tuple[str, int]:
    count = 0

    def repl(match: re.Match) -> str:
        nonlocal count
        if _is_ignored_phone_match(text, match):
            return match.group(0)
        count += 1
        return "[REDACTED_PHONE]"

    return PHONE_RE.sub(repl, text), count


def redact_text(text: str, *, strip_ctc: bool = True, strip_address: bool = True) -> Tuple[str, Dict[str, int]]:
    """Strip PII and private compensation fields; return (redacted_text, counts)."""
    counts = {
        "emails_removed": 0,
        "phones_removed": 0,
        "addresses_removed": 0,
        "ctc_mentions_removed": 0,
        "secrets_removed": 0,
    }
    if not text:
        return "", counts

    out, n = API_KEY_RE.subn("[REDACTED_SECRET]", text)
    counts["secrets_removed"] += n

    out, n = EMAIL_RE.subn("[REDACTED_EMAIL]", out)
    counts["emails_removed"] += n

    out, n = _strip_phones(out)
    counts["phones_removed"] += n

    if strip_address:
        out, n = ADDRESS_LINE_RE.subn("[REDACTED_ADDRESS]", out)
        counts["addresses_removed"] += n

    if strip_ctc:
        out, n = CTC_LINE_RE.subn("[REDACTED_PRIVATE_COMP]", out)
        counts["ctc_mentions_removed"] += n
        out, n2 = LPA_AMOUNT_RE.subn("[REDACTED_AMOUNT]", out)
        counts["ctc_mentions_removed"] += n2

    return out, counts


def redact_obj(obj: Any, *, strip_ctc: bool = True) -> Tuple[Any, Dict[str, int]]:
    total = {
        "emails_removed": 0,
        "phones_removed": 0,
        "addresses_removed": 0,
        "ctc_mentions_removed": 0,
        "secrets_removed": 0,
    }

    def merge(c: Dict[str, int]) -> None:
        for k, v in c.items():
            total[k] = total.get(k, 0) + v

    def walk(val: Any) -> Any:
        if isinstance(val, str):
            r, c = redact_text(val, strip_ctc=strip_ctc, strip_address=True)
            merge(c)
            return r
        if isinstance(val, list):
            return [walk(x) for x in val]
        if isinstance(val, dict):
            blocked_keys = {"current_ctc_lpa", "expected_ctc_lpa", "current_ctc", "expected_ctc", "api_key", "private_key", "password"}
            return {k: walk(v) for k, v in val.items() if k.lower() not in blocked_keys}
        return val

    return walk(obj), total


def scan_for_pii(text: str) -> List[str]:
    """Return list of PII leak findings; empty list means safe for free-tier LLM."""
    findings: List[str] = []
    if not text:
        return findings
    if EMAIL_RE.search(text):
        findings.append("email_detected")
    if API_KEY_RE.search(text):
        findings.append("secret_key_detected")
    for m in PHONE_RE.finditer(text):
        if not _is_ignored_phone_match(text, m):
            findings.append("phone_detected")
            break
    if CTC_LINE_RE.search(text):
        findings.append("private_ctc_marker_detected")
    return findings


def assert_no_pii(text: str, label: str = "LLM payload") -> None:
    leaks = scan_for_pii(text)
    if leaks:
        raise ValueError(f"PII firewall blocked {label}: {leaks}")
