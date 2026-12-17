"""Authority score for search results.

score = source_weight x certified_boost x citation_factor x freshness
  source_weight : 制度 1.0 > 已发布Page 0.8 > 规则配置 0.6 > 草稿Page 0.5 > 案件 0.4 > SQL日志 0.2
  certified     : x1.5 when the concept is certified (from YAML `certified`)
  citation      : 1 + log(1 + n) where n = times cited in answers (local feedback log)
  freshness     : 0.5 ** (age_days / 180), floor 0.3, from recorded_at / source_update_time
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

SOURCE_WEIGHT = {"制度": 1.0, "已发布Page": 0.8, "规则配置": 0.6, "草稿Page": 0.5, "案件": 0.4, "SQL日志": 0.2}
NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)  # fixed "as of" so the demo is reproducible


def source_type(row: dict) -> str:
    meta = row.get("meta") or {}
    if meta.get("source_type"):
        return meta["source_type"]
    if row.get("kind") == "page":
        return "已发布Page"
    for link in row.get("links") or []:
        url = str(link.get("asset_id", ""))
        if "decision-engine" in url:
            return "规则配置"
        if "case-system" in url:
            return "案件"
        if "sql-log" in url:
            return "SQL日志"
    return "案件"


def _age_days(ts: str | None) -> float:
    if not ts:
        return 90.0
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return max(0.0, (NOW - t).total_seconds() / 86400)
    except ValueError:
        return 90.0


def authority_score(row: dict, citations: int = 0) -> float:
    meta = row.get("meta") or {}
    w = SOURCE_WEIGHT.get(source_type(row), 0.3)
    cert = 1.5 if meta.get("certified") else 1.0
    cit = 1 + math.log1p(citations)
    fresh = max(0.3, 0.5 ** (_age_days(meta.get("recorded_at") or row.get("source_update_time")) / 180))
    return round(w * cert * cit * fresh, 4)
