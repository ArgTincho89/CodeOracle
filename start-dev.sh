#!/usr/bin/env bash
set -eu

ROOT="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"
BACKEND_VENV="$BACKEND_DIR/.venv"

PYTHON_BIN="python3"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python"
fi

if [ ! -d "$BACKEND_VENV" ]; then
  echo "Creating Python virtual environment for backend..."
  "$PYTHON_BIN" -m venv "$BACKEND_VENV"
fi

"$BACKEND_VENV/bin/python" -m pip install --upgrade pip
"$BACKEND_VENV/bin/python" -m pip install -r "$BACKEND_DIR/requirements.txt"

if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
  echo "Installing frontend dependencies..."
  (cd "$FRONTEND_DIR" && npm install)
fi

echo "Starting backend on http://localhost:8000"
(cd "$BACKEND_DIR" && "$BACKEND_VENV/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port 8000) &

echo "Starting frontend on http://localhost:5173"
(cd "$FRONTEND_DIR" && npm run dev -- --host 0.0.0.0 --port 5173) &

echo "CodeOracle is starting. Open http://localhost:5173"
wait
