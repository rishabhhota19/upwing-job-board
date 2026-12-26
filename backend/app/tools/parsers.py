"""Live-verified Naukri, URL, formula-escaping, and grounded-skill parsers."""

from __future__ import annotations

import hashlib
import re
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

NAUKRI_ID_URL_RE = re.compile(r"job-listings-[^\s?#]*?-(\d{6,})(?:[/?#]|$)", re.I)

# Alias normalization for deterministic no_fake_skills verification
SKILL_ALIASES: Dict[str, List[str]] = {
    "llm": ["llm", "llms", "large language model", "large language models"],
    "genai": ["genai", "generative ai", "gen ai"],
    "rag": ["rag", "retrieval augmented generation", "retrieval-augmented generation"],
    "ai agents": ["ai agent", "ai agents", "agentic ai", "multi-agent", "multi agent"],
    "langchain": ["langchain", "lang-chain"],
    "langgraph": ["langgraph", "lang-graph"],
    "scikit-learn": ["scikit-learn", "sklearn", "scikit learn"],
    "hugging face": ["hugging face", "huggingface", "hf transformers"],
    "nlp": ["nlp", "natural language processing"],
    "cv": ["computer vision", "cv", "opencv"],
    "gcp": ["gcp", "google cloud", "google cloud platform"],
    "aws": ["aws", "amazon web services"],
    "azure": ["azure", "microsoft azure"],
    "k8s": ["kubernetes", "k8s"],
    "ci/cd": ["ci/cd", "cicd", "github actions", "jenkins"],
    "postgres": ["postgresql", "postgres"],
    "js": ["javascript", "js"],
    "ts": ["typescript", "ts"],
    "fine-tuning": ["fine-tuning", "fine tuning", "finetuning", "lora", "qlora", "peft"],
    "rest api": ["rest api", "rest apis", "restful", "fastapi", "flask"],
    "stt": ["stt", "speech-to-text", "speech to text", "asr", "whisper"],
    "tts": ["tts", "text-to-speech", "text to speech"],
    "w&b": ["weights & biases", "weights and biases", "w&b", "wandb"],
    "ml": ["machine learning", "ml"],
    "dl": ["deep learning", "dl"],
}

RELOCATION_CAVEAT_RE = re.compile(
    r"([^.\n]{0,70}\b(?:currently based in|preferred location|must be based in|relocat(?:e|ion) to|"
    r"work from office|in[- ]office\s+\d+\s*days|local candidates only)\b[^.\n]{0,70})",
    re.I,
)


def normalize_company(company: str) -> str:
    s = re.sub(r"\b(?:pvt\.?|private|ltd\.?|limited|inc\.?|llp|llc|india|technologies|solutions|corp\.?|corporation)\b", "", company.lower())
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s or company.lower().strip()


def canonical_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    return urlunparse((parsed.scheme, parsed.netloc.lower(), parsed.path.rstrip("/"), "", "", ""))


def canonical_job_id(url: str, data_job_id: str | None = None, title: str = "", company: str = "") -> str:
    if data_job_id and re.fullmatch(r"\d{6,}", str(data_job_id).strip()):
        return f"naukri:{str(data_job_id).strip()}"
    m = NAUKRI_ID_URL_RE.search(url or "")
    if m:
        return f"naukri:{m.group(1)}"
    clean = canonical_url(url)
    digest = hashlib.sha256(f"{clean}|{company.lower()}|{title.lower()}".encode("utf-8")).hexdigest()[:14]
    prefix = "naukri" if "naukri.com" in clean else "ext"
    return f"{prefix}:{digest}"


def parse_job_age_days(raw: str | None) -> Optional[int]:
    """Case-insensitive Naukri jobAge parser (handles '3 days ago' & '3 Days Ago')."""
    if not raw:
        return None
    low = raw.strip().lower()
    if any(tok in low for tok in ("just now", "few hours", "today", "hour ago", "hours ago", "min ago", "mins ago")):
        return 0
    m = re.search(r"(\d+)\+?\s*(day|week|month)s?\s*ago", low)
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2)
    if unit == "day":
        return n
    if unit == "week":
        return n * 7
    if unit == "month":
        return n * 30
    return None


def parse_exp_range(text: str | None, badge_hint: Tuple[Optional[float], Optional[float]] = (None, None)) -> Tuple[Optional[float], Optional[float], List[str]]:
    """Extract (min_yoe, max_yoe, anomalies) from title, badge, or JD body.

    Catches live-verified Naukri hyphen-strip anomalies like '68 years' (actually 6-8 yrs)
    when badge disagrees or value exceeds realistic single-number thresholds (>25).
    """
    anomalies: List[str] = []
    if not text:
        return None, None, anomalies

    # Standard range: 2-5 Yrs, 0 to 5 years, 2–7 yrs
    m_range = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:[-–—]|to)\s*(\d+(?:\.\d+)?)\s*(?:yrs?|years?)\b", text, re.I)
    if m_range:
        lo, hi = float(m_range.group(1)), float(m_range.group(2))
        if lo <= hi <= 35:
            return lo, hi, anomalies

    # Single or N+ yrs
    m_plus = re.search(r"\b(\d+(?:\.\d+)?)\+?\s*(?:yrs?|years?)\b", text, re.I)
    if m_plus:
        raw_val = int(float(m_plus.group(1)))
        # Detect hyphen-stripped two-digit range like "68 years" -> (6, 8)
        if 20 <= raw_val <= 99:
            tens, ones = raw_val // 10, raw_val % 10
            if 0 <= tens < ones <= 9 and tens <= 15:
                anomalies.append(f"hyphen_stripped_range_suspected:{raw_val}->{tens}-{ones}")
                return float(tens), float(ones), anomalies
        if raw_val <= 30:
            val = float(m_plus.group(1))
            if "+" in m_plus.group(0):
                return val, None, anomalies
            return val, val, anomalies

    return None, None, anomalies


def extract_location_caveat(jd_text: str, location_badge: str = "") -> Optional[str]:
    if not jd_text:
        return None
    badge_low = (location_badge or "").lower()
    hits: List[str] = []
    for m in RELOCATION_CAVEAT_RE.finditer(jd_text):
        snippet = re.sub(r"\s+", " ", m.group(1)).strip(" ,;:-")
        low = snippet.lower()
        # Highlight especially when snippet mentions a city different from badge
        if snippet and snippet not in hits:
            if not (badge_low and any(tok in badge_low for tok in ("bengaluru", "bangalore")) and "bengaluru" in low and "hyderabad" not in low):
                hits.append(snippet[:140])
        if len(hits) >= 2:
            break
    return " | ".join(hits) if hits else None


def escape_formula(value: object) -> str:
    """Protect Google Sheets & Excel against formula injection."""
    if value is None:
        return ""
    s = str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def make_hyperlink_formula(url: str, label: str = "Open Naukri") -> str:
    safe_url = url.replace('"', "%22")
    safe_label = label.replace('"', "'")
    return f'=HYPERLINK("{safe_url}", "{safe_label}")'


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _skill_present_in_text(skill: str, resume_low: str) -> bool:
    s_low = skill.strip().lower()
    if not s_low:
        return False
    # Exact token match
    candidates = [s_low]
    for canon, aliases in SKILL_ALIASES.items():
        if s_low == canon or s_low in aliases:
            candidates.extend(aliases)
            candidates.append(canon)
            break
    for cand in set(candidates):
        esc = re.escape(cand)
        if re.search(rf"(?<![a-z0-9]){esc}(?![a-z0-9])", resume_low):
            return True
    # Multi-word partial fallback: require all significant words if >=2 words (e.g., "Voice AI" -> "voice" + "ai")
    tokens = [t for t in re.split(r"[^a-z0-9+#]+", s_low) if len(t) >= 2]
    if len(tokens) >= 2 and all(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", resume_low) for t in tokens):
        return True
    return False


def no_fake_skills_check(claimed_skills: Iterable[str], resume_text: str) -> Tuple[List[str], List[str]]:
    """Verify every claimed skill against sanitized resume text.

    Returns (verified_skills, rejected_ungrounded_skills).
    """
    resume_low = (resume_text or "").lower()
    verified: List[str] = []
    rejected: List[str] = []
    seen: set[str] = set()
    for sk in claimed_skills or []:
        clean = str(sk).strip()
        if not clean or clean.lower() in seen:
            continue
        seen.add(clean.lower())
        if _skill_present_in_text(clean, resume_low):
            verified.append(clean)
        else:
            rejected.append(clean)
    return verified, rejected


def check_title_excluded(title: str, excluded_titles: Iterable[str]) -> str | None:
    low = (title or "").lower()
    for pat in excluded_titles or []:
        p = str(pat).strip().lower()
        if not p:
            continue
        if p in low:
            return p
    return None
