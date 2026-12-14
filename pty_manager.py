"""PTY manager — spawn and manage pseudoterminal processes per session."""

from __future__ import annotations

import os
import select
import threading
from collections import deque
from typing import Optional

import ptyprocess


_SHELL = os.environ.get("SHELL", "/bin/bash")
_READ_TIMEOUT = 0.05       # seconds
_READ_MAX_BYTES = 4096
_RING_BUFFER_LINES = 200


class _Session:
    """Holds a pty process and its ring buffer of output lines."""

    def __init__(self, proc: ptyprocess.PtyProcess) -> None:
        self.proc = proc
        self._lock = threading.Lock()
        # Ring buffer stores decoded text lines (may include partial lines)
        self._ring: deque[str] = deque(maxlen=_RING_BUFFER_LINES)
        self._partial: str = ""  # incomplete line carried over between reads

    def record(self, text: str) -> None:
        """Split text into lines and store in ring buffer."""
        with self._lock:
            combined = self._partial + text
            lines = combined.split("\n")
            # Last element is a partial line (or "" if text ended with \n)
            self._partial = lines[-1]
            for line in lines[:-1]:
                self._ring.append(line)

    def get_context(self, n_lines: int) -> str:
        """Return the last n_lines of terminal output as a single string."""
        with self._lock:
            tail = list(self._ring)[-n_lines:]
            if self._partial:
                tail.append(self._partial)
            return "\n".join(tail)


class PtyManager:
    """Manage one pty process per session ID."""

    def __init__(self) -> None:
        self._sessions: dict[str, _Session] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def get_or_create(self, session_id: str) -> ptyprocess.PtyProcess:
        """Return existing live pty for session_id, or spawn a new one.

        If the existing pty has exited (shell quit), it is replaced.
        """
        with self._lock:
            existing = self._sessions.get(session_id)
            if existing is not None and existing.proc.isalive():
                return existing.proc
            # Dead or missing — spawn fresh
            proc = ptyprocess.PtyProcess.spawn(
                [_SHELL],
                dimensions=(24, 80),
                env={**os.environ, "TERM": "xterm-256color"},
            )
            self._sessions[session_id] = _Session(proc)
            return proc

    def kill(self, session_id: str) -> None:
        """Terminate the pty for session_id."""
        with self._lock:
            if session_id in self._sessions:
                try:
                    self._sessions[session_id].proc.terminate(force=True)
                except Exception:
                    pass
                del self._sessions[session_id]

    def list_sessions(self) -> list[str]:
        with self._lock:
            return list(self._sessions.keys())

    # ------------------------------------------------------------------
    # I/O
    # ------------------------------------------------------------------

    def write(self, session_id: str, data: str) -> None:
        """Write data to the pty stdin."""
        session = self._get(session_id)
        if session and session.proc.isalive():
            if isinstance(data, str):
                data = data.encode("utf-8")
            session.proc.write(data)

    def read(self, session_id: str) -> str:
        """Read available output from the pty (non-blocking with select).

        Returns empty string if nothing available or pty is dead.
        """
        session = self._get(session_id)
        if not session or not session.proc.isalive():
            return ""
        try:
            fd = session.proc.fd
            ready, _, _ = select.select([fd], [], [], _READ_TIMEOUT)
            if not ready:
                return ""
            data = os.read(fd, _READ_MAX_BYTES)
            if not data:
                return ""
            text = data.decode("utf-8", errors="replace")
            session.record(text)
            return text
        except (EOFError, OSError):
            return ""
        except Exception:
            return ""

    def resize(self, session_id: str, cols: int, rows: int) -> None:
        """Resize the pty window."""
        session = self._get(session_id)
        if session and session.proc.isalive():
            session.proc.setwinsize(rows, cols)

    def get_context(self, session_id: str, n_lines: int = 50) -> str:
        """Return the last n_lines of terminal output for AI context."""
        session = self._get(session_id)
        if not session:
            return ""
        return session.get_context(n_lines)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _get(self, session_id: str) -> Optional[_Session]:
        with self._lock:
            return self._sessions.get(session_id)
