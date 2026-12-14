#!/usr/bin/env bash
# shellai launcher — creates venv if needed, installs deps, starts server

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

VENV="$SCRIPT_DIR/.venv"

# ── Create venv if missing ──────────────────────────────────────────────────
if [ ! -f "$VENV/bin/activate" ]; then
  echo "Creating virtual environment…"
  python3 -m venv "$VENV"
fi

source "$VENV/bin/activate"

# ── Install / upgrade deps ──────────────────────────────────────────────────
echo "Installing dependencies…"
pip install -e "$SCRIPT_DIR/../cloudai" --quiet
pip install -e . --quiet

# ── Check for API keys ──────────────────────────────────────────────────────
if [ -z "${GROQ_API_KEY:-}" ] && [ -z "${GEMINI_API_KEY:-}" ]; then
  echo ""
  echo "⚠  No API keys found."
  echo "   Set at least one of:"
  echo "     export GROQ_API_KEY=gsk_..."
  echo "     export GEMINI_API_KEY=AIza..."
  echo ""
fi

PROVIDER="${SHELLAI_PROVIDER:-groq}"
MODEL="${SHELLAI_MODEL:-llama3-8b-8192}"

echo ""
echo "  ⚡ shellai"
echo "  Provider : $PROVIDER"
echo "  Model    : $MODEL"
echo "  URL      : http://127.0.0.1:7777"
echo ""

# ── Launch ──────────────────────────────────────────────────────────────────
exec uvicorn main:app \
  --host 127.0.0.1 \
  --port 7777 \
  --reload \
  --log-level info
