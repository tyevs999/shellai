"""Session bridge — maps shellai session IDs to cloudai named sessions."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from cloudai.session import (
    Session,
    create_session,
    delete_session,
    list_sessions,
    load_session,
    save_session,
)


class SessionBridge:
    """Thin wrapper connecting shellai session IDs to cloudai sessions.

    cloudai sessions are stored at ~/.local/share/cloudai/sessions/ by default.
    Pass ``base`` to override (useful in tests).
    """

    def __init__(self, base: Optional[Path] = None) -> None:
        self._base = base
        # In-memory map: shellai session_id → cloudai Session dict
        self._active: dict[str, Session] = {}

    # ------------------------------------------------------------------
    # Core operations
    # ------------------------------------------------------------------

    def get_or_create(
        self,
        session_id: str,
        provider: str,
        model: str,
        system_prompt: str = "",
    ) -> Session:
        """Return the active cloudai session for session_id.

        Creates a new anonymous (non-persisted) session if none exists.
        Uses an in-memory session for unnamed shellai sessions — call
        ``save(session_id, session)`` explicitly to persist.
        """
        if session_id not in self._active:
            # Try to load a cloudai session with the same name
            try:
                session = load_session(session_id, base=self._base)
            except (FileNotFoundError, ValueError):
                # Anonymous in-memory session
                session = Session(
                    name=session_id,
                    provider=provider,
                    model=model,
                    system_prompt=system_prompt,
                    messages=[],
                )
            self._active[session_id] = session
        return self._active[session_id]

    def save(self, session_id: str, session: Session) -> None:
        """Persist the session to disk."""
        self._active[session_id] = session
        save_session(session, base=self._base)

    def load(self, name: str) -> Session:
        """Load a named cloudai session from disk."""
        return load_session(name, base=self._base)

    def list_sessions(self) -> list[str]:
        """Return sorted list of persisted cloudai session names."""
        return list_sessions(base=self._base)

    def delete(self, name: str) -> None:
        """Delete a named cloudai session from disk."""
        delete_session(name, base=self._base)
        # Also evict from in-memory cache if present
        self._active.pop(name, None)

    def switch(self, session_id: str, name: str) -> Session:
        """Switch the active session for session_id to a named cloudai session."""
        session = load_session(name, base=self._base)
        self._active[session_id] = session
        return session
