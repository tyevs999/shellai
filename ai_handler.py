"""AI handler — wrap cloudai providers with terminal context injection
and <run>command</run> parsing.
"""

from __future__ import annotations

import re
from typing import Iterator, TYPE_CHECKING

if TYPE_CHECKING:
    from session_bridge import SessionBridge

# Matches <run>any command here</run> (non-greedy, single line)
_RUN_RE = re.compile(r"<run>(.*?)</run>", re.DOTALL)

_SYSTEM_PROMPT = """\
You are a helpful AI assistant with access to the user's terminal.
Recent terminal output will be provided as context before each message.

When you want to run a shell command, wrap it exactly like this:
  <run>command here</run>

The command will be executed automatically in the user's terminal.
You can run multiple commands by using multiple <run> tags.
Only use <run> for commands you are confident are safe and correct.
Never use <run> for destructive commands (rm -rf, format, etc.) \
without explicit user confirmation.
"""

_CONTEXT_TEMPLATE = """\
--- Recent terminal output ---
{context}
--- End terminal output ---

User: {message}"""


class AiHandler:
    """Wraps a cloudai Provider to serve the shellai chat WebSocket."""

    def __init__(
        self,
        provider_name: str,
        model: str,
        session_id: str,
        session_bridge: "SessionBridge",
    ) -> None:
        self._provider_name = provider_name
        self._model = model
        self._session_id = session_id
        self._bridge = session_bridge
        self._provider = self._build_provider()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def send(
        self, user_message: str, terminal_context: str = ""
    ) -> Iterator[dict]:
        """Send a message, yield event dicts.

        Event types:
          {"type": "text",        "chunk": str}
          {"type": "run_command", "command": str}
        """
        session = self._bridge.get_or_create(
            self._session_id, self._provider_name, self._model
        )

        # Build the user content: inject terminal context if available
        if terminal_context.strip():
            content = _CONTEXT_TEMPLATE.format(
                context=terminal_context.strip(),
                message=user_message,
            )
        else:
            content = user_message

        # Build message history
        messages: list[dict[str, str]] = []
        if session["system_prompt"]:
            messages.append({"role": "system", "content": session["system_prompt"]})
        else:
            messages.append({"role": "system", "content": _SYSTEM_PROMPT})
        messages.extend(session["messages"])
        messages.append({"role": "user", "content": content})

        # Persist user turn (store original message, not context-expanded)
        from cloudai.session import append_message, save_session
        append_message(session, "user", user_message)

        # Stream and parse
        buffer = ""
        full_response = ""

        for chunk in self._provider.chat(messages, stream=True):
            buffer += chunk
            full_response += chunk

            # Flush text before any <run> tag
            while True:
                run_match = _RUN_RE.search(buffer)
                if not run_match:
                    break
                # Yield text before the tag
                pre = buffer[: run_match.start()]
                if pre:
                    yield {"type": "text", "chunk": pre}
                # Yield the run command
                yield {"type": "run_command", "command": run_match.group(1).strip()}
                buffer = buffer[run_match.end():]

            # Yield safe text (everything except a possible incomplete opening tag)
            safe_end = _safe_flush_index(buffer)
            if safe_end > 0:
                yield {"type": "text", "chunk": buffer[:safe_end]}
                buffer = buffer[safe_end:]

        # Flush remaining buffer
        if buffer:
            # Handle any remaining complete <run> tags
            for event in _parse_remaining(buffer):
                yield event

        # Persist assistant response
        append_message(session, "assistant", full_response)
        save_session(session)

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _build_provider(self):
        from cloudai.providers import get_provider
        return get_provider(
            self._provider_name,
            model=self._model,
            system_prompt=_SYSTEM_PROMPT,
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _safe_flush_index(text: str) -> int:
    """Return the index up to which it is safe to flush (no partial <run> tag).

    If a complete <run>...</run> exists in the text we can flush everything.
    Otherwise hold back from the last '<' that could start an opening tag.
    """
    # If there are complete tags, everything is safe to flush
    if _RUN_RE.search(text):
        return len(text)
    # Find the last '<' that might be the start of an incomplete opening tag
    idx = text.rfind("<run")
    if idx == -1:
        # No opening tag fragment at all — check for a bare '<' near the end
        # that could be the start of '<run'
        bare = text.rfind("<")
        if bare == -1 or bare < len(text) - 4:
            return len(text)
        return bare
    return idx


def _parse_remaining(text: str) -> Iterator[dict]:
    """Parse and yield events from the final buffer contents."""
    pos = 0
    for m in _RUN_RE.finditer(text):
        pre = text[pos: m.start()]
        if pre:
            yield {"type": "text", "chunk": pre}
        yield {"type": "run_command", "command": m.group(1).strip()}
        pos = m.end()
    tail = text[pos:]
    if tail:
        yield {"type": "text", "chunk": tail}
