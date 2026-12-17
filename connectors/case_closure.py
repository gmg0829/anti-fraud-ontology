"""Snippet connector: synthetic case-closure notes -> candidate snippets.

Extraction: an OpenAI-compatible LLM when LLM_BASE_URL / LLM_API_KEY / LLM_MODEL are set,
otherwise deterministic rule-based extraction (keyword -> typology / metric mapping).
Candidates go to the review queue (connectors/review.py), not straight into UC.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from unitycatalog.knowledge.connectors.framework import Connector, SnippetItem, rfc3339_utc

DEFAULT = Path(__file__).resolve().parents[1] / "warehouse" / "sources" / "case_notes.jsonl"
CASE_URL = "https://case-system.example/cases/"
TYPOLOGY = {"T_KF": "冒充客服", "T_SD": "刷单返利", "T_SZP": "杀猪盘/投资理财", "T_GJF": "冒充公检法", "T_ZZK": "中转卡/跑分"}
KEYWORD_TYPOLOGY = [("屏幕共享", "T_KF"), ("客服", "T_KF"), ("刷单", "T_SD"), ("返利", "T_SD"), ("投资", "T_SZP"),
                    ("婚恋", "T_SZP"), ("公安", "T_GJF"), ("安全账户", "T_GJF"), ("跑分", "T_ZZK"), ("出借银行卡", "T_ZZK")]
KEYWORD_METRIC = [("屏幕共享", "M008"), ("不足10分钟", "M020"), ("陌生账户", "M007"), ("逐笔递增", "M016"), ("加大投入", "M016"),
                  ("深夜", "M004"), ("夜间", "M004"), ("数分钟内全额转出", "M001"), ("多名陌生人转入", "M002"),
                  ("共用同一模拟器设备", "M010"), ("IP", "M011"), ("开户", "M005"), ("一次性转出", "M021"),
                  ("新设备异地登录", "M009"), ("多个不同账户", "M003"), ("安全账户", "M022"), ("返利", "M022")]


def rule_based(note: str, hinted: str | None) -> dict:
    typ = next((t for k, t in KEYWORD_TYPOLOGY if k in note), hinted)
    metrics = sorted({m for k, m in KEYWORD_METRIC if k in note})
    amount = re.findall(r"(\d+(?:\.\d+)?)元", note)
    return {"typology": typ, "metrics": metrics, "loss": float(amount[-1]) if amount else None, "extractor": "rule-based"}


def llm_extract(note: str) -> dict | None:
    base, key, model = (os.environ.get(k) for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"))
    if not (base and key and model):
        return None
    import httpx
    prompt = ("从以下反诈案件结案记录中抽取JSON：{typology: 取值 T_KF/T_SD/T_SZP/T_GJF/T_ZZK, metrics: 涉及的指标ID列表"
              "(M001快进快出,M002入账对手数,M003出账对手数,M004夜间交易,M005新开户,M007新收款人,M008远程控制,M009异地登录,"
              "M010共用设备,M016递增转账,M020登录后快速转账,M021老年大额,M022敏感备注), loss: 数字或null}。只输出JSON。\n\n" + note)
    try:
        r = httpx.post(base.rstrip("/") + "/chat/completions", headers={"Authorization": f"Bearer {key}"}, timeout=60,
                       json={"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0})
        txt = r.json()["choices"][0]["message"]["content"]
        d = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
        d["extractor"] = f"llm:{model}"
        return d
    except Exception:  # noqa: BLE001 - fall back to rules on any LLM failure
        return None


class CaseClosureConnector(Connector):
    """One candidate snippet per closed case note."""

    name = "case_closure"
    description = "Closed fraud case notes -> typology/metric evidence snippets"

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else DEFAULT

    @classmethod
    def from_options(cls, path: str | None = None) -> "Connector":
        return cls(path)

    def extract(self, rec: dict) -> dict:
        return llm_extract(rec["note"]) or rule_based(rec["note"], rec.get("typology_code"))

    def items(self) -> list[SnippetItem]:
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            ex = self.extract(rec)
            typ = ex.get("typology")
            body = (f"结案经验（{TYPOLOGY.get(typ, '未识别')}）：{rec['note']}\n\n"
                    f"- 抽取手法：{typ}\n- 关联指标：{', '.join(ex.get('metrics') or []) or '无'}\n"
                    f"- 抽取方式：{ex['extractor']}\n")
            out.append(SnippetItem(
                external_id=f"case/{rec['case_id']}",
                display_name=f"案件经验 {rec['case_id']} {TYPOLOGY.get(typ, '未识别')}",
                body=body,
                synonyms=[TYPOLOGY[typ]] if typ in TYPOLOGY else None,
                asset_links=[{"category": "SOURCE", "asset_type": "ASSET_TYPE_EXTERNAL_URL", "asset_id": CASE_URL + rec["case_id"]}],
                source_update_time=rfc3339_utc(datetime.fromisoformat(rec["closed_date"]).replace(tzinfo=timezone.utc)),
            ))
        return out
