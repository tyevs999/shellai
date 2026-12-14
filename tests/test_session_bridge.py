"""Tests for SessionBridge."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from session_bridge import SessionBridge
from cloudai.session import create_session, save_session


@pytest.fixture()
def bridge(tmp_path):
    return SessionBridge(base=tmp_path)


# ---------------------------------------------------------------------------
# get_or_create
# ---------------------------------------------------------------------------


def test_get_or_create_returns_session(bridge):
    s = bridge.get_or_create("sid1", provider="groq", model="llama3-8b-8192")
    assert s["name"] == "sid1"
    assert s["provider"] == "groq"
    assert s["model"] == "llama3-8b-8192"
    assert s["messages"] == []


def test_get_or_create_idempotent(bridge):
    s1 = bridge.get_or_create("sid2", provider="groq", model="x")
    s2 = bridge.get_or_create("sid2", provider="groq", model="x")
    assert s1 is s2


def test_get_or_create_loads_existing(tmp_path):
    """If a cloudai session with the same name exists on disk, load it."""
    create_session("existing", provider="gemini", model="gemini-1.5-flash", base=tmp_path)
    bridge = SessionBridge(base=tmp_path)
    s = bridge.get_or_create("existing", provider="groq", model="x")
    assert s["provider"] == "gemini"
    assert s["model"] == "gemini-1.5-flash"


# ---------------------------------------------------------------------------
# save
# ---------------------------------------------------------------------------


def test_save_persists_to_disk(tmp_path):
    bridge = SessionBridge(base=tmp_path)
    s = bridge.get_or_create("saveme", provider="groq", model="x")
    s["messages"].append({"role": "user", "content": "hello"})
    bridge.save("saveme", s)

    # Load fresh bridge and verify
    bridge2 = SessionBridge(base=tmp_path)
    s2 = bridge2.load("saveme")
    assert len(s2["messages"]) == 1
    assert s2["messages"][0]["content"] == "hello"


# ---------------------------------------------------------------------------
# load
# ---------------------------------------------------------------------------


def test_load_existing(tmp_path):
    create_session("toload", provider="groq", model="llama3-8b-8192", base=tmp_path)
    bridge = SessionBridge(base=tmp_path)
    s = bridge.load("toload")
    assert s["name"] == "toload"


def test_load_missing_raises(bridge):
    with pytest.raises(FileNotFoundError):
        bridge.load("ghost")


# ---------------------------------------------------------------------------
# list_sessions
# ---------------------------------------------------------------------------


def test_list_sessions_empty(bridge):
    assert bridge.list_sessions() == []


def test_list_sessions(tmp_path):
    create_session("aaa", provider="groq", model="x", base=tmp_path)
    create_session("bbb", provider="groq", model="x", base=tmp_path)
    bridge = SessionBridge(base=tmp_path)
    names = bridge.list_sessions()
    assert "aaa" in names
    assert "bbb" in names


# ---------------------------------------------------------------------------
# delete
# ---------------------------------------------------------------------------


def test_delete(tmp_path):
    create_session("todel", provider="groq", model="x", base=tmp_path)
    bridge = SessionBridge(base=tmp_path)
    bridge.delete("todel")
    assert "todel" not in bridge.list_sessions()


def test_delete_evicts_cache(tmp_path):
    create_session("evict", provider="groq", model="x", base=tmp_path)
    bridge = SessionBridge(base=tmp_path)
    bridge.get_or_create("evict", provider="groq", model="x")  # cache it
    bridge.delete("evict")
    assert "evict" not in bridge._active


# ---------------------------------------------------------------------------
# switch
# ---------------------------------------------------------------------------


def test_switch_replaces_active(tmp_path):
    create_session("named", provider="gemini", model="gemini-1.5-flash", base=tmp_path)
    bridge = SessionBridge(base=tmp_path)
    bridge.get_or_create("sid", provider="groq", model="x")
    switched = bridge.switch("sid", "named")
    assert switched["provider"] == "gemini"
    assert bridge._active["sid"]["provider"] == "gemini"
