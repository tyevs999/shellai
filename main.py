"""shellai — local AI-powered web terminal.

Run with:
    uvicorn main:app --host 127.0.0.1 --port 7777 --reload
Or:
    python main.py
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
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
# Static files
# ---------------------------------------------------------------------------

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Session HTTP endpoints
# ---------------------------------------------------------------------------


@app.get("/sessions")
async def list_sessions():
    return {"sessions": session_bridge.list_sessions()}


@app.post("/sessions/{name}/load")
async def load_session(name: str, body: dict = None):
    """Switch the AI session for a given shellai session_id to a named cloudai session."""
    if body is None:
        body = {}
    session_id = body.get("session_id", "default")
    provider = body.get("provider", os.environ.get("SHELLAI_PROVIDER", "groq"))
    model = body.get("model", os.environ.get("SHELLAI_MODEL", "llama3-8b-8192"))
    try:
        session = session_bridge.load(name)
        logger.info("Loaded session '%s' for %s", name, session_id)
        return {"loaded": name, "messages": len(session["messages"])}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Session '{name}' not found.")


# ---------------------------------------------------------------------------
# WebSocket: terminal
# ---------------------------------------------------------------------------


@app.websocket("/ws/terminal/{session_id}")
async def ws_terminal(websocket: WebSocket, session_id: str):
    await websocket.accept()
    logger.info("Terminal WS connected: %s", session_id)

    # Spawn pty if not already running
    proc = pty_manager.get_or_create(session_id)

    # Task: read pty output and forward to browser
    async def pty_to_ws():
        loop = asyncio.get_event_loop()
        while True:
            try:
                data = await loop.run_in_executor(None, pty_manager.read, session_id)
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

            # Stream AI response
            loop = asyncio.get_event_loop()
            try:
                for event in handler.send(user_message, terminal_context):
                    await websocket.send_text(json.dumps(event))
                    if event.get("type") == "run_command":
                        cmd = event["command"]
                        logger.info("AI running command: %s", cmd)
                        pty_manager.write(session_id, cmd + "\n")

                await websocket.send_text(json.dumps({"type": "done"}))
            except EnvironmentError as e:
                await websocket.send_text(
                    json.dumps({"type": "error", "message": str(e)})
                )

    except WebSocketDisconnect:
        logger.info("Chat WS disconnected: %s", session_id)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="127.0.0.1",
        port=7777,
        reload=True,
        log_level="info",
    )
