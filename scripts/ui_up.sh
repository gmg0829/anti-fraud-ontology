#!/usr/bin/env bash
# Bring the anti-fraud ontology UI up with one command (mock backend, no Java).
#   UC_BACKEND=mock make ui
# Starts:
#   1) Node (auto-downloaded into .tools/node)
#   2) synthetic warehouse + CI + pytest
#   3) uc_mock (FastAPI :8090) + ontology sync + review-queue sync
#   4) built frontend (vite bundle) hosted by the FastAPI backend on :8000
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export UC_BACKEND="${UC_BACKEND:-mock}"
export NO_PROXY="${NO_PROXY:-localhost,127.0.0.1},localhost,127.0.0.1"

PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then PY="${PYTHON:-python3}"; fi
node_bin="$ROOT/.tools/node/bin"
if [ ! -x "$node_bin/node" ]; then
  bash "$ROOT/scripts/node_install.sh"
fi
export PATH="$node_bin:$PATH"

echo "== data =="
"$PY" warehouse/generate.py
"$PY" warehouse/build_rule_hits.py
"$PY" warehouse/build_network.py
echo "== validate =="
"$PY" ci/validate.py
if [ -d .venv ]; then "$PY" -m pytest -q tests --no-header -q; fi

echo "== sync (backend=$UC_BACKEND) =="
if [ "$UC_BACKEND" = "mock" ]; then
  curl -sf --noproxy '*' localhost:8090/api/2.1/unity-catalog/metastore_summary >/dev/null 2>&1 || \
    (setsid nohup "$PY" -m uvicorn uc_mock.server:app --port 8090 >/tmp/uc_mock.log 2>&1 &)
  sleep 2
fi
"$PY" -m sync.push
"$PY" -m connectors.review sync || true

echo "== web =="
if [ ! -f ui/web/dist/index.html ]; then
  ( cd ui/web && npm install --no-audit --no-fund && npm run build )
fi

echo "== UI on http://localhost:8000 (backend $UC_BACKEND) =="
exec "$PY" -m uvicorn ui.app:app --host 0.0.0.0 --port 8000