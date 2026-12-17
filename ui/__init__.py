"""反欺诈本体 · 管理与问答界面 (FastAPI backend).

Read-only over the YAML ontology (source of truth) + UC/mock backend + DuckDB warehouse.
Role filtering happens HERE (X-Role header, default analyst): restricted thresholds in
ontology/restricted/thresholds.yaml are only exposed to `strategy_team`.
"""