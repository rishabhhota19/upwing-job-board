"""Agent Card registry loading agents/cards/*.card.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

CARDS_DIR = Path(__file__).resolve().parent.parent / "agents" / "cards"


def list_agent_cards() -> List[Dict[str, Any]]:
    cards: List[Dict[str, Any]] = []
    if not CARDS_DIR.exists():
        return cards
    for p in sorted(CARDS_DIR.glob("*.card.json")):
        cards.append(json.loads(p.read_text(encoding="utf-8")))
    return cards


def get_agent_card(agent_id: str) -> Dict[str, Any] | None:
    for c in list_agent_cards():
        if c.get("agent_id") == agent_id:
            return c
    return None
