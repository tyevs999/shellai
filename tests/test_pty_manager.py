"""Tests for PtyManager."""

from __future__ import annotations

import time

import pytest

from pty_manager import PtyManager


@pytest.fixture()
def mgr():
    m = PtyManager()
    yield m
    # Clean up all sessions after each test
    for sid in list(m.list_sessions()):
        m.kill(sid)


def test_get_or_create_returns_process(mgr):
    proc = mgr.get_or_create("s1")
    assert proc is not None
    assert proc.isalive()


def test_get_or_create_idempotent(mgr):
    p1 = mgr.get_or_create("s2")
    p2 = mgr.get_or_create("s2")
    assert p1 is p2


def test_list_sessions(mgr):
    mgr.get_or_create("a")
    mgr.get_or_create("b")
    sessions = mgr.list_sessions()
    assert "a" in sessions
    assert "b" in sessions


def test_kill_removes_session(mgr):
    mgr.get_or_create("kill1")
    mgr.kill("kill1")
    assert "kill1" not in mgr.list_sessions()


def test_write_and_read(mgr):
    mgr.get_or_create("rw1")
    time.sleep(0.5)  # let shell initialise

    # Drain initial prompt
    for _ in range(20):
        mgr.read("rw1")
        time.sleep(0.05)

    mgr.write("rw1", "echo shellai_test\n")
    time.sleep(0.5)

    output = ""
    for _ in range(30):
        output += mgr.read("rw1")
        if "shellai_test" in output:
            break
        time.sleep(0.1)

    assert "shellai_test" in output


def test_get_context_captures_output(mgr):
    mgr.get_or_create("ctx1")
    time.sleep(0.5)

    # Drain initial output
    for _ in range(20):
        mgr.read("ctx1")
        time.sleep(0.05)

    mgr.write("ctx1", "echo context_marker\n")
    time.sleep(0.5)

    # Read to populate ring buffer
    for _ in range(30):
        mgr.read("ctx1")
        time.sleep(0.1)
        ctx = mgr.get_context("ctx1", n_lines=50)
        if "context_marker" in ctx:
            break

    ctx = mgr.get_context("ctx1", n_lines=50)
    assert "context_marker" in ctx


def test_resize_does_not_raise(mgr):
    mgr.get_or_create("resize1")
    mgr.resize("resize1", cols=120, rows=40)  # should not raise


def test_read_nonexistent_session_returns_empty(mgr):
    result = mgr.read("ghost")
    assert result == ""


def test_get_context_nonexistent_returns_empty(mgr):
    result = mgr.get_context("ghost")
    assert result == ""
