"""Tests for AiHandler — context injection and <run> tag parsing."""

from __future__ import annotations

import sys
import os
from pathlib import Path
from typing import Iterator
from unittest.mock import MagicMock, patch

import pytest

# Make sure project root is on path
sys.path.insert(0, str(Path(__file__).parent.parent))

from ai_handler import AiHandler, _safe_flush_index, _parse_remaining


# ---------------------------------------------------------------------------
# Minimal stubs
# ---------------------------------------------------------------------------


class _MockProvider:
    def __init__(self, response: str):
        self._response = response

    @property
    def name(self):
        return "mock"

    @property
    def model(self):
        return "mock-model"

    def chat(self, messages, stream=True):
        if stream:
            yield self._response
        else:
            return self._response


class _MockBridge:
    """Minimal SessionBridge stub."""

    def __init__(self, tmp_path):
        self._tmp = tmp_path
        self._sessions: dict[str, dict] = {}

    def get_or_create(self, session_id, provider, model):
        if session_id not in self._sessions:
            self._sessions[session_id] = {
                "name": session_id,
                "provider": provider,
                "model": model,
                "system_prompt": "",
                "messages": [],
            }
        return self._sessions[session_id]

    def save(self, session_id, session):
        self._sessions[session_id] = session


# ---------------------------------------------------------------------------
# _safe_flush_index
# ---------------------------------------------------------------------------


def test_safe_flush_no_tag():
    assert _safe_flush_index("hello world") == 11


def test_safe_flush_complete_tag():
    text = "before <run>ls</run> after"
    # Complete tag present — safe to flush all
    assert _safe_flush_index(text) == len(text)


def test_safe_flush_partial_tag():
    text = "before <ru"
    idx = _safe_flush_index(text)
    # Should hold back the '<'
    assert idx <= text.index("<")


def test_safe_flush_no_angle():
    assert _safe_flush_index("no angle brackets") == len("no angle brackets")


# ---------------------------------------------------------------------------
# _parse_remaining
# ---------------------------------------------------------------------------


def test_parse_remaining_plain_text():
    events = list(_parse_remaining("hello world"))
    assert events == [{"type": "text", "chunk": "hello world"}]


def test_parse_remaining_single_run():
    events = list(_parse_remaining("<run>ls -la</run>"))
    assert events == [{"type": "run_command", "command": "ls -la"}]


def test_parse_remaining_text_then_run():
    events = list(_parse_remaining("Sure! <run>echo hi</run> done"))
    assert events[0] == {"type": "text", "chunk": "Sure! "}
    assert events[1] == {"type": "run_command", "command": "echo hi"}
    assert events[2] == {"type": "text", "chunk": " done"}


def test_parse_remaining_multiple_runs():
    events = list(_parse_remaining("<run>cmd1</run> middle <run>cmd2</run>"))
    cmds = [e["command"] for e in events if e["type"] == "run_command"]
    assert cmds == ["cmd1", "cmd2"]


# ---------------------------------------------------------------------------
# AiHandler.send
# ---------------------------------------------------------------------------


def _make_handler(tmp_path, response: str) -> tuple[AiHandler, _MockBridge]:
    bridge = _MockBridge(tmp_path)
    handler = AiHandler.__new__(AiHandler)
    handler._provider_name = "mock"
    handler._model = "mock-model"
    handler._session_id = "test-session"
    handler._bridge = bridge
    handler._provider = _MockProvider(response)
    return handler, bridge


def test_send_plain_text(tmp_path):
    handler, _ = _make_handler(tmp_path, "Hello, how can I help?")
    events = list(handler.send("hi", terminal_context=""))
    text_events = [e for e in events if e["type"] == "text"]
    combined = "".join(e["chunk"] for e in text_events)
    assert "Hello" in combined


def test_send_with_run_command(tmp_path):
    handler, _ = _make_handler(tmp_path, "Sure! <run>ls -la</run> Done.")
    events = list(handler.send("list files", terminal_context=""))
    run_events = [e for e in events if e["type"] == "run_command"]
    assert len(run_events) == 1
    assert run_events[0]["command"] == "ls -la"


def test_send_multiple_run_commands(tmp_path):
    handler, _ = _make_handler(
        tmp_path, "<run>echo hello</run> and <run>pwd</run>"
    )
    events = list(handler.send("do stuff", terminal_context=""))
    cmds = [e["command"] for e in events if e["type"] == "run_command"]
    assert "echo hello" in cmds
    assert "pwd" in cmds


def test_send_injects_terminal_context(tmp_path):
    """The messages sent to the provider should include terminal context."""
    captured = {}

    class _CapturingProvider:
        def chat(self, messages, stream=True):
            captured["messages"] = messages
            yield "ok"

    handler, _ = _make_handler(tmp_path, "")
    handler._provider = _CapturingProvider()

    list(handler.send("what did I just run?", terminal_context="$ ls\nfile1 file2"))

    # Find user message
    user_msgs = [m for m in captured["messages"] if m["role"] == "user"]
    assert any("file1" in m["content"] for m in user_msgs)


def test_send_persists_messages(tmp_path):
    handler, bridge = _make_handler(tmp_path, "Response text")
    list(handler.send("hello", terminal_context=""))

    session = bridge.get_or_create("test-session", "mock", "mock-model")
    roles = [m["role"] for m in session["messages"]]
    assert "user" in roles
    assert "assistant" in roles


def test_send_no_context_no_template(tmp_path):
    """With no terminal context, the raw message should be sent."""
    captured = {}

    class _CapturingProvider:
        def chat(self, messages, stream=True):
            captured["messages"] = messages
            yield "ok"

    handler, _ = _make_handler(tmp_path, "")
    handler._provider = _CapturingProvider()
    list(handler.send("plain message", terminal_context=""))

    user_msgs = [m for m in captured["messages"] if m["role"] == "user"]
    assert any(m["content"] == "plain message" for m in user_msgs)
