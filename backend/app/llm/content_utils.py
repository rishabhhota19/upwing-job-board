"""Utilities for handling Gemini response content quirks (list content blocks)."""

from __future__ import annotations

import json
import re
from typing import Any


def extract_text(content: Any) -> str:
    """Safely extract plain text from AIMessage.content (str OR list[dict|str]).

    Gemini 2.5+/3.x responses via langchain-google-genai can return content as
    a list of typed blocks (e.g., [{'type': 'thinking', ...}, {'type': 'text', 'text': '...'}]).
    Thinking/reasoning blocks are skipped when assembling final text output.
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for item in content:
            if isinstance(item, str):
                chunks.append(item)
            elif isinstance(item, dict):
                btype = str(item.get("type", "")).lower()
                if btype in ("thinking", "thought", "reasoning"):
                    continue
                txt = item.get("text")
                if isinstance(txt, str):
                    chunks.append(txt)
        return "\n".join(chunks).strip()
    return str(content)


def strip_json_fences(raw: str) -> str:
    s = raw.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", s, re.I)
    if m:
        return m.group(1).strip()
    return s


def safe_json_loads(content: Any, default: Any = None) -> Any:
    text = strip_json_fences(extract_text(content))
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        # Try extracting first JSON object/array substring
        for start_ch, end_ch in (("{", "}"), ("[", "]")):
            i = text.find(start_ch)
            j = text.rfind(end_ch)
            if i != -1 and j > i:
                try:
                    return json.loads(text[i : j + 1])
                except Exception:
                    continue
        return default
