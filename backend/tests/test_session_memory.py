"""Conversation memory stays bounded however long a conversation runs."""

import asyncio
import json

from app.agents import session_memory
from app.agents.session_memory import SUMMARY_MARK, BoundedSession


def _turn(index: int, reply_chars: int = 50) -> list[dict]:
    return [
        {"role": "user", "content": f"Request number {index}"},
        {"type": "reasoning", "id": f"rs_{index}", "summary": []},
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "x" * reply_chars}],
        },
    ]


def _run(coro):
    return asyncio.run(coro)


def test_only_recent_turns_are_replayed_with_a_summary_of_the_rest(tmp_path) -> None:
    session = BoundedSession("chat-1", tmp_path / "sessions.db")
    for index in range(20):
        _run(session.add_items(_turn(index)))
    items = _run(session.get_items())
    assert items[0]["content"].startswith(SUMMARY_MARK)
    assert "Request number 0" in items[0]["content"]
    assert "Request number 7" in items[0]["content"]
    assert "Request number 8" not in items[0]["content"]
    users = [item["content"] for item in items[1:] if item.get("role") == "user"]
    assert users == [f"Request number {index}" for index in range(8, 20)]
    assert items[1]["role"] == "user"  # the window never starts mid-reply


def test_a_short_conversation_is_replayed_unchanged(tmp_path) -> None:
    session = BoundedSession("chat-2", tmp_path / "sessions.db")
    for index in range(3):
        _run(session.add_items(_turn(index)))
    items = _run(session.get_items())
    assert len(items) == 9
    assert items[0] == {"role": "user", "content": "Request number 0"}


def test_large_replies_shrink_the_window_but_keep_the_latest_turn(tmp_path) -> None:
    session = BoundedSession("chat-3", tmp_path / "sessions.db")
    for index in range(4):
        _run(session.add_items(_turn(index, reply_chars=session_memory.HISTORY_CHARS)))
    items = _run(session.get_items())
    users = [item["content"] for item in items[1:] if item.get("role") == "user"]
    assert users == ["Request number 3"]
    assert "Request number 2" in items[0]["content"]


def test_storage_folds_old_turns_into_a_kept_summary(tmp_path) -> None:
    path = tmp_path / "sessions.db"
    session = BoundedSession("chat-4", path)
    for index in range(100):  # 300 items, past STORE_LIMIT
        _run(session.add_items(_turn(index)))
    stored = _run(super(BoundedSession, session).get_items())
    assert len(stored) <= session_memory.STORE_LIMIT
    assert stored[0]["role"] == "user"
    items = _run(session.get_items())
    summary = items[0]["content"]
    assert summary.startswith(SUMMARY_MARK)
    # Folded requests survive in the summary, newest kept when it must be cut.
    assert "Request number 80" in summary
    assert len(summary) <= session_memory.SUMMARY_CHARS + len(SUMMARY_MARK) + 1
    assert json.dumps(items).count("Request number 99") == 1


def test_other_sessions_are_untouched(tmp_path) -> None:
    path = tmp_path / "sessions.db"
    busy = BoundedSession("busy", path)
    quiet = BoundedSession("quiet", path)
    _run(quiet.add_items(_turn(0)))
    for index in range(100):
        _run(busy.add_items(_turn(index)))
    assert len(_run(quiet.get_items())) == 3
