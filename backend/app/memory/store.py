"""SQLite-backed LangGraph BaseStore so long-term memory & DeepAgent /memories/
persist across restarts with zero external database dependency.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

from langgraph.store.base import (
    BaseStore,
    GetOp,
    Item,
    ListNamespacesOp,
    MatchCondition,
    Op,
    PutOp,
    Result,
    SearchItem,
    SearchOp,
)

from ..db import get_conn, json_dumps, json_loads, utc_now_iso


def _ns_to_str(ns: tuple[str, ...]) -> str:
    return "/".join(ns)


def _str_to_ns(s: str) -> tuple[str, ...]:
    return tuple(p for p in s.split("/") if p)


def _parse_iso(ts: str) -> datetime:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return datetime.now(timezone.utc)


class SqliteBackedStore(BaseStore):
    """Thread-safe persistent LangGraph BaseStore backed by SQLite kv_store table."""

    def batch(self, ops: Iterable[Op]) -> list[Result]:
        results: list[Result] = []
        with get_conn() as conn:
            for op in ops:
                if isinstance(op, GetOp):
                    row = conn.execute(
                        "SELECT value_json, created_at, updated_at FROM kv_store WHERE namespace=? AND key=?",
                        (_ns_to_str(op.namespace), op.key),
                    ).fetchone()
                    if row is None:
                        results.append(None)
                    else:
                        results.append(
                            Item(
                                value=json_loads(row["value_json"], {}),
                                key=op.key,
                                namespace=op.namespace,
                                created_at=_parse_iso(row["created_at"]),
                                updated_at=_parse_iso(row["updated_at"]),
                            )
                        )
                elif isinstance(op, PutOp):
                    ns_s = _ns_to_str(op.namespace)
                    if op.value is None:
                        conn.execute("DELETE FROM kv_store WHERE namespace=? AND key=?", (ns_s, op.key))
                    else:
                        now = utc_now_iso()
                        conn.execute(
                            "INSERT INTO kv_store(namespace, key, value_json, created_at, updated_at) "
                            "VALUES (?, ?, ?, ?, ?) "
                            "ON CONFLICT(namespace, key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                            (ns_s, op.key, json_dumps(op.value), now, now),
                        )
                    results.append(None)
                elif isinstance(op, SearchOp):
                    prefix = _ns_to_str(op.namespace_prefix)
                    if prefix:
                        rows = conn.execute(
                            "SELECT namespace, key, value_json, created_at, updated_at FROM kv_store "
                            "WHERE namespace=? OR namespace LIKE ? ORDER BY updated_at DESC",
                            (prefix, prefix + "/%"),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT namespace, key, value_json, created_at, updated_at FROM kv_store ORDER BY updated_at DESC"
                        ).fetchall()
                    items: list[SearchItem] = []
                    for r in rows:
                        val = json_loads(r["value_json"], {})
                        if op.filter:
                            ok = True
                            for fk, fv in op.filter.items():
                                if val.get(fk) != fv:
                                    ok = False
                                    break
                            if not ok:
                                continue
                        if op.query:
                            if op.query.lower() not in r["value_json"].lower() and op.query.lower() not in r["key"].lower():
                                continue
                        items.append(
                            SearchItem(
                                namespace=_str_to_ns(r["namespace"]),
                                key=r["key"],
                                value=val,
                                created_at=_parse_iso(r["created_at"]),
                                updated_at=_parse_iso(r["updated_at"]),
                                score=1.0,
                            )
                        )
                    offset = op.offset or 0
                    limit = op.limit or 50
                    results.append(items[offset : offset + limit])
                elif isinstance(op, ListNamespacesOp):
                    rows = conn.execute("SELECT DISTINCT namespace FROM kv_store ORDER BY namespace").fetchall()
                    nss = [_str_to_ns(r["namespace"]) for r in rows]
                    filtered = []
                    for ns in nss:
                        if op.match_conditions:
                            ok = True
                            for mc in op.match_conditions:
                                if mc.match_type == "prefix" and ns[: len(mc.path)] != mc.path:
                                    ok = False
                                elif mc.match_type == "suffix" and ns[-len(mc.path) :] != mc.path:
                                    ok = False
                            if not ok:
                                continue
                        if op.max_depth:
                            ns = ns[: op.max_depth]
                        if ns not in filtered:
                            filtered.append(ns)
                    offset = op.offset or 0
                    limit = op.limit or 100
                    results.append(filtered[offset : offset + limit])
                else:
                    results.append(None)
        return results

    async def abatch(self, ops: Iterable[Op]) -> list[Result]:
        return self.batch(ops)


memory_store = SqliteBackedStore()


def sync_preferences_markdown(user_id: str = "default") -> str:
    """Keep /memories/user_preferences.md inside BaseStore synced for DeepAgent StoreBackend."""
    with get_conn() as conn:
        rules = conn.execute("SELECT * FROM learned_rules WHERE enabled=1 ORDER BY triggered_count DESC, updated_at DESC").fetchall()
        dismissed = conn.execute("SELECT job_id, title, company FROM jobs WHERE status='irrelevant' ORDER BY updated_at DESC LIMIT 40").fetchall()
        applied = conn.execute("SELECT job_id, title, company FROM jobs WHERE status IN ('apply_opened','applied','interview','offer') ORDER BY updated_at DESC LIMIT 20").fetchall()

    lines = [
        "# User Learned Job Preferences (Synced from Feedback Loop)",
        "",
        "## Active Learned Rules",
    ]
    if not rules:
        lines.append("- (No learned rules yet.)")
    for r in rules:
        lines.append(f"- `{r['rule_id']}` [{r['rule_type']}] pattern=`{r['pattern']}` delta=`{r['delta']}` conf=`{r['confidence']:.2f}` hits=`{r['triggered_count']}`")

    lines.append("\n## Recently Dismissed / Irrelevant Jobs (SKIP)")
    if not dismissed:
        lines.append("- (None)")
    for d in dismissed:
        lines.append(f"- `{d['job_id']}` — {d['title']} @ {d['company']}")

    lines.append("\n## Positive Signals (Applied / Interview)")
    if not applied:
        lines.append("- (None)")
    for a in applied:
        lines.append(f"- `{a['job_id']}` — {a['title']} @ {a['company']}")

    md = "\n".join(lines) + "\n"
    # StoreBackend namespace default is ("filesystem",)
    now = utc_now_iso()
    memory_store.put(
        ("filesystem",),
        "/memories/user_preferences.md",
        {"content": md.splitlines(), "created_at": now, "modified_at": now},
    )
    return md
