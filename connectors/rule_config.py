"""Snippet connector: synthetic decision-engine rule config JSON -> snippets (upstream connector style).

Thresholds are MASKED: the public snippet never carries parameter values (they live in the
restricted ontology file / restricted UC table).
"""
from __future__ import annotations

import json
from pathlib import Path

from unitycatalog.knowledge.connectors.framework import Connector, SnippetItem, rfc3339_utc  # upstream framework

ENGINE_URL = "https://decision-engine.example/rules/"
DEFAULT = Path(__file__).resolve().parents[1] / "warehouse" / "sources" / "decision_engine_rules.json"


class RuleConfigConnector(Connector):
    """One snippet per rule in a decision-engine config export."""

    name = "rule_config"
    description = "Decision-engine rule config (thresholds masked)"

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else DEFAULT
        if not self.path.exists():
            raise ValueError("the path option must point to a rule config JSON: --option path=<file>")

    @classmethod
    def from_options(cls, path: str | None = None) -> "Connector":
        return cls(path)

    def items(self) -> list[SnippetItem]:
        out = []
        for r in sorted(json.loads(self.path.read_text(encoding="utf-8")), key=lambda r: r["rule_id"]):
            expr = r["expression"]
            for k in r["params"]:
                expr = expr.replace("{" + k + "}", f"<{k}:受限>")
            body = (f"决策引擎规则配置 `{r['rule_id']}`（{'启用' if r['enabled'] else '停用'}）\n\n"
                    f"- 表达式：`{expr}`\n- 引用指标：{', '.join(r['metrics'])}\n- 覆盖手法：{', '.join(r['typologies'])}\n"
                    f"- 引擎处置：{r['action']}\n- 配置负责人：{r['owner']}\n")
            from datetime import datetime
            out.append(SnippetItem(
                external_id=f"rule-config/{r['rule_id']}",
                display_name=f"规则配置 {r['rule_id']} {r['name']}",
                body=body,
                synonyms=[r["rule_id"], r["name"]],
                asset_links=[{"category": "SOURCE", "asset_type": "ASSET_TYPE_EXTERNAL_URL", "asset_id": ENGINE_URL + r["rule_id"]},
                             {"category": "RELATED_ASSETS", "asset_type": "ASSET_TYPE_UC_TABLE", "asset_id": "antifraud.dw.rule_hits"}],
                source_update_time=rfc3339_utc(datetime.fromisoformat(r["updated_at"].replace("Z", "+00:00"))),
            ))
        return out
