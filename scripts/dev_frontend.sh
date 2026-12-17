#!/usr/bin/env bash
# Start the vite dev server (5173) in the background (frontend hot-reload for make ui-dev).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$ROOT/.tools/node/bin:$PATH"
cd "$ROOT/ui/web"
if [ ! -d node_modules ]; then npm install --no-audit --no-fund; fi
setsid nohup npx vite --port 5173 >/tmp/vite.log 2>&1 &
sleep 3
echo "vite dev server: http://localhost:5173 (log: /tmp/vite.log)"