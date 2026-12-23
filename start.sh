#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "Error: Python 3 is required. Please install Python 3 first." >&2
  exit 1
fi

PORT="${PORT:-8000}"
URL="http://127.0.0.1:${PORT}"

if [ ! -f "web/data/cities/shanghai/graph.bin" ]; then
  echo "Local binary data (*.bin) not found. Downloading from GitHub Releases..."
  "$PY" scripts/download_data.py
fi

echo "Starting Where2Go local server at ${URL} ..."
echo "Press Ctrl+C to stop."

# 延迟 1 秒后尝试自动打开默认浏览器 (macOS: open, Linux: xdg-open)
(
  sleep 1
  if command -v open >/dev/null 2>&1; then
    open "$URL" >/dev/null 2>&1 || true
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL" >/dev/null 2>&1 || true
  fi
) &

exec "$PY" -m http.server "$PORT" --directory web
