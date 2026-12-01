"""Bounded conversation memory for OpenAI Agents SDK sessions.

A plain ``SQLiteSession`` replays every stored item on every call, so a long
conversation costs more each turn and can eventually overflow the model's context.
``BoundedSession`` keeps that cost flat:

* Replay: only the latest ``KEEP_TURNS`` user turns are sent in full, and fewer when
  they exceed ``HISTORY_CHARS``. The window always starts at a user message, so an
  assistant reply or reasoning item is never sent without the request it answered.
* Summary: earlier user requests are sent as one short message, newest kept first
  when it must be cut, within ``SUMMARY_CHARS``.
* Storage: once a session holds more than ``STORE_LIMIT`` items, the oldest turns are
  folded into a stored summary and deleted, in one transaction, leaving
  ``KEEP_STORED`` items.

The summary is built from the requests themselves, not by a model, so it costs
nothing and cannot invent anything.
"""

import asyncio
import json
import logging
import sqlite3
from typing import Any

from agents import SQLiteSession

logger = logging.getLogger(__name__)

KEEP_TURNS = 12
HISTORY_CHARS = 60_000
SUMMARY_CHARS = 4_000
REQUEST_CHARS = 240
STORE_LIMIT = 200
KEEP_STORED = 120
SUMMARY_MARK = "Earlier in this conversation (older requests, shortened; newest last):"
_SUMMARY_TABLE = "agent_session_summaries"


def _is_user_turn(item: dict[str, Any]) -> bool:
    return item.get("role") == "user" and item.get("type", "message") == "message"


def _text(item: dict[str, Any]) -> str:
    content = item.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return ""


def request_lines(items: list[dict[str, Any]]) -> list[str]:
    """One shortened line per user request, oldest first."""
    lines = []
    for item in items:
        if not _is_user_turn(item):
            continue
        text = " ".join(_text(item).split())
        if text.startswith(SUMMARY_MARK) or not text:
            continue
        if len(text) > REQUEST_CHARS:
            text = text[: REQUEST_CHARS - 1].rstrip() + "…"
        lines.append(f"- {text}")
    return lines


def clip_summary(lines: list[str], limit: int = SUMMARY_CHARS) -> list[str]:
    """Keep the newest lines that fit in ``limit`` characters."""
    kept: list[str] = []
    used = 0
    for line in reversed(lines):
        if used + len(line) + 1 > limit:
            break
        kept.append(line)
        used += len(line) + 1
    return list(reversed(kept))


def window_start(items: list[dict[str, Any]]) -> int:
    """Index where the replayed window begins: a user turn, within the turn and size budget."""
    starts = [index for index, item in enumerate(items) if _is_user_turn(item)]
    if not starts:
        return 0
    candidates = starts[-KEEP_TURNS:]
    sizes = [len(json.dumps(item, default=str)) for item in items]
    for start in candidates:
        if sum(sizes[start:]) <= HISTORY_CHARS:
            return start
    return candidates[-1]  # Reason: the latest turn is always kept, however long.


class BoundedSession(SQLiteSession):
    """A ``SQLiteSession`` whose replayed history and stored size are both bounded."""

    def _summary_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {_SUMMARY_TABLE} "
            "(session_id TEXT PRIMARY KEY, lines TEXT NOT NULL)"
        )
        return conn

    def _stored_lines(self) -> list[str]:
        if self._is_memory_db:
            return []
        conn = self._summary_conn()
        try:
            row = conn.execute(
                f"SELECT lines FROM {_SUMMARY_TABLE} WHERE session_id = ?", (self.session_id,)
            ).fetchone()
        finally:
            conn.close()
        return json.loads(row[0]) if row else []

    async def get_items(self, limit: int | None = None) -> list[Any]:
        """The latest turns in full, preceded by a short summary of earlier requests."""
        items = await super().get_items(limit)
        start = window_start(items)
        stored = await asyncio.to_thread(self._stored_lines)
        lines = clip_summary(stored + request_lines(items[:start]))
        recent = items[start:]
        if not lines:
            return recent
        summary = {"role": "user", "content": SUMMARY_MARK + "\n" + "\n".join(lines)}
        return [summary, *recent]

    async def add_items(self, items: list[Any]) -> None:
        """Store new items, then fold the oldest turns away when the session is too long."""
        await super().add_items(items)
        if self._is_memory_db:
            return
        try:
            await asyncio.to_thread(self._fold)
        except Exception:  # noqa: BLE001 - trimming must never fail a model call
            logger.exception("Could not trim conversation memory %s", self.session_id)

    def _fold(self) -> None:
        conn = self._summary_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                f"SELECT id, message_data FROM {self.messages_table} "
                "WHERE session_id = ? ORDER BY id",
                (self.session_id,),
            ).fetchall()
            if len(rows) <= STORE_LIMIT:
                conn.rollback()
                return
            items = []
            for _, data in rows:
                try:
                    items.append(json.loads(data))
                except (json.JSONDecodeError, TypeError):
                    items.append({})
            # Reason: cut at a user turn so the kept part never starts mid-reply.
            cut = len(rows) - KEEP_STORED
            while cut < len(items) and not _is_user_turn(items[cut]):
                cut += 1
            if cut >= len(items):
                conn.rollback()
                return
            row = conn.execute(
                f"SELECT lines FROM {_SUMMARY_TABLE} WHERE session_id = ?", (self.session_id,)
            ).fetchone()
            lines = clip_summary((json.loads(row[0]) if row else []) + request_lines(items[:cut]))
            conn.execute(
                f"INSERT INTO {_SUMMARY_TABLE} (session_id, lines) VALUES (?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET lines = excluded.lines",
                (self.session_id, json.dumps(lines)),
            )
            conn.execute(
                f"DELETE FROM {self.messages_table} WHERE session_id = ? AND id < ?",
                (self.session_id, rows[cut][0]),
            )
            conn.commit()
        finally:
            conn.close()
