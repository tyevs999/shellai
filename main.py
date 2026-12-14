"""shellai — local AI-powered web terminal.

Run with:
    uvicorn main:app --host 127.0.0.1 --port 7777
Or:
    python main.py
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ai_handler import AiHandler
from pty_manager import PtyManager
from session_bridge import SessionBridge

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("shellai")

app = FastAPI(title="shellai", docs_url=None, redoc_url=None)

# ---------------------------------------------------------------------------
# Singletons
# ---------------------------------------------------------------------------

pty_manager = PtyManager()
session_bridge = SessionBridge()

STATIC_DIR = Path(__file__).parent / "static"

# ---------------------------------------------------------------------------
# Auth — single startup-generated token stored in memory.
# Clients receive it on GET / and must present it as a cookie or
# ?token= query param on every WebSocket upgrade.
# ---------------------------------------------------------------------------

_AUTH_TOKEN: str = secrets.token_urlsafe(32)
_TOKEN_COOKIE = "shellai_token"

# Max bytes accepted from a single WebSocket message (1 MB)
_MAX_WS_MESSAGE = 1 * 1024 * 1024


def _check_token(token: str | None) -> bool:
    if not token:
        return False
    return secrets.compare_digest(token, _AUTH_TOKEN)


def _token_from_ws(websocket: WebSocket) -> str | None:
    """Extract token from cookie or query param."""
    token = websocket.cookies.get(_TOKEN_COOKIE)
    if token:
        return token
    return websocket.query_params.get("token")


# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index(request: Request):
    response = FileResponse(str(STATIC_DIR / "index.html"))
    # Set the auth cookie on the index page response so JS can send it.
    response.set_cookie(
        _TOKEN_COOKIE,
        _AUTH_TOKEN,
        httponly=False,   # JS needs to read it for WS query param fallback
        samesite="strict",
        path="/",
    )
    return response


@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Session HTTP endpoints
# ---------------------------------------------------------------------------


@app.get("/sessions")
async def list_sessions(request: Request):
    token = request.cookies.get(_TOKEN_COOKIE) or request.query_params.get("token")
    if not _check_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return {"sessions": session_bridge.list_sessions()}


@app.post("/sessions/{name}/load")
async def load_session(name: str, request: Request):
    """Switch the AI session for a given shellai session_id to a named cloudai session."""
    token = request.cookies.get(_TOKEN_COOKIE) or request.query_params.get("token")
    if not _check_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")

    try:
        body = await request.json()
    except Exception:
        body = {}

    session_id = body.get("session_id", "default")

    try:
        session = session_bridge.switch(session_id, name)
        logger.info("Switched session '%s' for %s", name, session_id)
        return {"loaded": name, "messages": len(session["messages"])}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Session '{name}' not found.")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------------------
# WebSocket: terminal
# ---------------------------------------------------------------------------


@app.websocket("/ws/terminal/{session_id}")
async def ws_terminal(websocket: WebSocket, session_id: str):
    if not _check_token(_token_from_ws(websocket)):
        await websocket.close(code=4401)
        return

    await websocket.accept()
    logger.info("Terminal WS connected: %s", session_id)

    # Spawn pty if not already running (respawns dead shells too)
    pty_manager.get_or_create(session_id)

    # Task: read pty output and forward to browser
    async def pty_to_ws():
        while True:
            try:
                data = await asyncio.to_thread(pty_manager.read, session_id)
                if data:
                    await websocket.send_text(data)
                else:
                    await asyncio.sleep(0.01)
            except Exception:
                break

    reader_task = asyncio.create_task(pty_to_ws())

    try:
        while True:
            raw = await websocket.receive_text()

            if len(raw) > _MAX_WS_MESSAGE:
                logger.warning("Oversized terminal message from %s, dropping", session_id)
                continue

            try:
                msg = json.loads(raw)
                if msg.get("type") == "resize":
                    pty_manager.resize(
                        session_id,
                        cols=int(msg.get("cols", 80)),
                        rows=int(msg.get("rows", 24)),
                    )
                else:
                    pty_manager.write(session_id, raw)
            except (json.JSONDecodeError, KeyError):
                # Plain keystroke data (not JSON)
                pty_manager.write(session_id, raw)
    except WebSocketDisconnect:
        logger.info("Terminal WS disconnected: %s", session_id)
    finally:
        reader_task.cancel()


# ---------------------------------------------------------------------------
# WebSocket: chat
# ---------------------------------------------------------------------------


@app.websocket("/ws/chat/{session_id}")
async def ws_chat(websocket: WebSocket, session_id: str):
    if not _check_token(_token_from_ws(websocket)):
        await websocket.close(code=4401)
        return

    await websocket.accept()
    logger.info("Chat WS connected: %s", session_id)

    provider_name = os.environ.get("SHELLAI_PROVIDER", "groq")
    model = os.environ.get("SHELLAI_MODEL", "llama3-8b-8192")

    handler = AiHandler(
        provider_name=provider_name,
        model=model,
        session_id=session_id,
        session_bridge=session_bridge,
    )

    try:
        while True:
            raw = await websocket.receive_text()

            if len(raw) > _MAX_WS_MESSAGE:
                await websocket.send_text(
                    json.dumps({"type": "error", "message": "Message too large."})
                )
                continue

            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_text(
                    json.dumps({"type": "error", "message": "Invalid JSON"})
                )
                continue

            user_message = msg.get("message", "").strip()
            if not user_message:
                continue

            # Get recent terminal output for context
            terminal_context = pty_manager.get_context(session_id, n_lines=50)

            try:
                # Run the synchronous generator in a thread pool so the event
                # loop stays free for terminal I/O while the AI streams.
                # We pass events back via an asyncio.Queue.
                queue: asyncio.Queue = asyncio.Queue()
                loop = asyncio.get_event_loop()

                def _produce():
                    try:
                        for event in handler.send(user_message, terminal_context):
                            loop.call_soon_threadsafe(queue.put_nowait, event)
                    finally:
                        loop.call_soon_threadsafe(queue.put_nowait, None)  # sentinel

                producer = asyncio.to_thread(_produce)
                producer_task = asyncio.create_task(producer)

                while True:
                    event = await queue.get()
                    if event is None:
                        break
                    await websocket.send_text(json.dumps(event))
                    if event.get("type") == "run_command":
                        cmd = event["command"]
                        logger.info("AI running command: %s", cmd)
                        # Write only server-side — browser must NOT also send
                        # via terminal WS (fix for double-execution bug #2).
                        pty_manager.write(session_id, cmd + "\n")

                await producer_task
                await websocket.send_text(json.dumps({"type": "done"}))

            except EnvironmentError as e:
                await websocket.send_text(
                    json.dumps({"type": "error", "message": str(e)})
                )
                continue

    except WebSocketDisconnect:
        logger.info("Chat WS disconnected: %s", session_id)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    dev = os.environ.get("SHELLAI_DEV", "").lower() in ("1", "true", "yes")
    uvicorn.run(
        "main:app",
        host="127.0.0.1",
        port=7777,
        reload=dev,
        log_level="info",
    )
