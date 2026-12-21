# UC_BACKEND=mock (default, needs only Python) | real (UC OSS ontology branch on :8080)
UC_BACKEND ?= mock
export UC_BACKEND
export NO_PROXY := localhost,127.0.0.1
PY ?= python

.PHONY: setup data validate test sync demo eval mock-up mock-down uc-up ui ui-dev web-build all clean

setup:
	$(PY) -m pip install -q -r requirements.txt
	bash scripts/setup_upstream.sh

data:
	$(PY) warehouse/generate.py
	$(PY) warehouse/build_rule_hits.py
	$(PY) warehouse/build_network.py

validate:
	$(PY) ci/validate.py
	$(PY) -m pytest -q tests

test: validate

mock-up:
	@curl -sf --noproxy '*' localhost:8090/api/2.1/unity-catalog/domains >/dev/null || \
	 (nohup $(PY) -m uvicorn uc_mock.server:app --port 8090 > /tmp/uc_mock.log 2>&1 & sleep 3)

mock-down:
	-pkill -f "[u]vicorn uc_mock.server"; rm -f uc_mock/state.json sync/state.mock.json

uc-up:
	bash scripts/start_uc_real.sh

sync: $(if $(filter mock,$(UC_BACKEND)),mock-up)
	$(PY) -m sync.push
	$(PY) -m connectors.review extract rule_config
	$(PY) -m connectors.review extract case_closure
	$(PY) -m connectors.review approve --all --source rule_config
	$(PY) -m connectors.review approve --all --source case_closure
	$(PY) -m connectors.review sync

demo:
	$(PY) -m agent.cli "过账快是什么意思？" "电诈域新开户的账户有多少个？" "营销口径下新开户账户有多少？" "规则R005为什么会触发？" "R001的阈值是多少？"
	$(PY) -m agent.cli "R001的阈值是多少？" --role strategy_team

eval:
	$(PY) eval/run_eval.py

# ---------------------------------------------------------------- UI
# One command up: mock backend + built frontend hosted by FastAPI on :8000. No Java required.
ui:
	bash scripts/ui_up.sh

# vite dev server (5173) + FastAPI backend (8000) with hot reload
ui-dev:
	bash scripts/node_install.sh
	cd ui/web && npm install --no-audit --no-fund
	bash scripts/dev_frontend.sh
	bash scripts/start_backend.sh

# build the vite bundle into ui/web/dist (hosted by the backend)
web-build:
	bash scripts/node_install.sh
	cd ui/web && npm install --no-audit --no-fund && npm run build

all: data validate sync demo eval

clean: mock-down
	rm -f warehouse/antifraud.duckdb sync/feedback_log.jsonl sync/gap_queue.jsonl
