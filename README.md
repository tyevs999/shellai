# shellai

A locally-hosted web terminal with an AI assistant built in. Left pane is a full interactive terminal (xterm.js backed by a real pty). Right pane is an AI chat that sees your terminal output and can run commands directly.

---

## Features

- **Full interactive terminal** — colours, vim, htop, tab completion all work (xterm.js + ptyprocess)
- **AI chat panel** — powered by Groq or Gemini via the `cloudai` library
- **Terminal context** — the AI sees the last 50 lines of terminal output automatically
- **Auto-run commands** — the AI can emit `<run>cmd</run>` tokens; they execute in the terminal instantly
- **Persistent sessions** — chat history saved via `cloudai` named sessions, loadable from the UI
- **Local only** — binds to `127.0.0.1:7777`, never exposed to the network
- **No build step** — xterm.js loaded from CDN, plain HTML/JS

---

## Install

```bash
cd ~/Projects/shellai

# Create venv and install
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

**Requirements:** Python 3.10+, the `cloudai` project at `../cloudai`

---

## API Keys

shellai reuses the same keys as cloudai:

```bash
export GROQ_API_KEY=gsk_...        # https://console.groq.com/ (free)
export GEMINI_API_KEY=AIza...      # https://aistudio.google.com/app/apikey (free)
```

To set the default provider and model:

```bash
export SHELLAI_PROVIDER=groq              # or: gemini
export SHELLAI_MODEL=llama3-8b-8192       # or: gemini-1.5-flash
```

---

## Run

```bash
# Quick start
bash run.sh

# Or manually
source .venv/bin/activate
uvicorn main:app --host 127.0.0.1 --port 7777 --reload
```

Then open **http://127.0.0.1:7777** in your browser.

---

## Usage

### Terminal pane (left)
A full interactive shell. Everything a normal terminal supports — vim, htop, SSH, tab completion, colours.

### Chat pane (right)
Type a message and press **Ctrl+Enter** (or click Send). The AI:
- Sees the last 50 lines of your terminal output automatically
- Can respond with commands wrapped in `<run>cmd</run>` — these execute in your terminal immediately
- Maintains conversation history across the session

**Example prompts:**
```
What just failed in my terminal?
Run ls -la in the current directory
How do I find all Python files modified in the last 7 days?
Explain the error above and fix it
```

### Sessions
Use the **session** dropdown to save or load named conversations. Sessions persist to `~/.local/share/cloudai/sessions/`.

---

## Security

- **Local only** — the server binds to `127.0.0.1`. It is never accessible from other machines.
- **Auto-run is powerful** — the AI can run any shell command. Only run shellai when you trust the AI provider.
- **Destructive commands** — the system prompt instructs the AI not to run `rm -rf`, format, or similar commands without explicit confirmation. Review AI-proposed commands before trusting them blindly.

---

## Architecture

```
Browser
  ├── xterm.js  ←─ WS /ws/terminal/{id} ─→  pty_manager.py  →  /bin/bash
  └── chat.js   ←─ WS /ws/chat/{id}     ─→  ai_handler.py
                                               ├── cloudai Provider
                                               ├── session_bridge.py
                                               └── pty_manager.py (context)

HTTP
  GET  /                         → index.html
  GET  /sessions                 → list saved sessions
  POST /sessions/{name}/load     → switch to named session
  GET  /health                   → {"status": "ok"}
```

---

## Project structure

```
shellai/
├── main.py              # FastAPI app, HTTP + WebSocket routes
├── pty_manager.py       # Pty process lifecycle + ring buffer
├── ai_handler.py        # cloudai provider wrapper + <run> parsing
├── session_bridge.py    # Maps shellai session IDs to cloudai sessions
├── static/
│   ├── index.html       # Split-pane UI
│   ├── terminal.js      # xterm.js + terminal WebSocket
│   └── chat.js          # Chat panel + chat WebSocket
└── tests/
    ├── test_pty_manager.py
    ├── test_ai_handler.py
    └── test_session_bridge.py
```

---

## Running tests

```bash
source .venv/bin/activate
python -m pytest tests/ -v
```

---

## License

MIT
