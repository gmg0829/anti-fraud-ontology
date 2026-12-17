#!/usr/bin/env bash
# Run only the FastAPI backend (:8000) with the pre-configured mock/real UC backend.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export UC_BACKEND="${UC_BACKEND:-mock}"
export NO_PROXY="${NO_PROXY:-localhost,127.0.0.1},localhost,127.0.0.1"
PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then PY="${PYTHON:-python3}"; fi
if [ "$UC_BACKEND" = "mock" ]; then
  curl -sf --noproxy '*' localhost:8090/api/2.1/unity-catalog/metastore_summary >/dev/null 2>&1 || \
    (setsid nohup "$PY" -m uvicorn uc_mock.server:app --port 8090 >/tmp/uc_mock.log 2>&1 &)
  sleep 2
fi
exec "$PY" -m uvicorn ui.app:app --host 0.0.0.0 --port 8000