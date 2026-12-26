"""Registers all 3 autonomous agent handlers with the A2A router."""

from __future__ import annotations

from ..a2a.router import a2a_router
from .scoring_agent import handle_scoring_task
from .search_agent import handle_search_task
from .writer_agent import handle_writer_task

_REGISTERED = False


def register_all_agents() -> None:
    global _REGISTERED
    if _REGISTERED:
        return
    a2a_router.register("job-search-agent", handle_search_task)
    a2a_router.register("job-scoring-agent", handle_scoring_task)
    a2a_router.register("writer-agent", handle_writer_task)
    _REGISTERED = True
