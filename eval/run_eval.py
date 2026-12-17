"""Eval: with-ontology agent vs no-ontology baseline on 50 Chinese questions.

Gold numbers are computed independently in Python from the authoritative metric definitions
(metric SQL -> per-entity dict -> Python aggregation), not from the agent's SQL aggregation.
Writes eval/report.json and eval/report.md.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from agent.assistant import GAP_QUEUE, Assistant  # noqa: E402
from core.warehouse import metric_values  # noqa: E402
from sync.ontology_client import canonical_terms  # noqa: E402

QS = yaml.safe_load((ROOT / "eval" / "questions.yaml").read_text(encoding="utf-8"))


def gold_number(spec):
    vals = metric_values(spec["metric"])
    agg = spec["agg"]
    if agg == "count_ge1":
        return sum(1 for v in vals.values() if v is not None and v >= 1)
    if agg.startswith("count_gt:"):
        return sum(1 for v in vals.values() if v is not None and v > float(agg.split(":")[1]))
    if agg.startswith("count_ge:"):
        return sum(1 for v in vals.values() if v is not None and v >= float(agg.split(":")[1]))
    if agg == "max":
        return max(v for v in vals.values() if v is not None)
    if agg == "sum":
        return round(sum(v for v in vals.values() if v is not None), 2)
    if agg.startswith(("typ:", "rule:")):
        return vals.get(agg.split(":")[1])
    raise ValueError(agg)


def numbers_in(text: str) -> list[float]:
    return [float(x) for x in re.findall(r"(?<![A-Z\d_])\d+(?:\.\d+)?", text.replace(",", ""))]


def has_number(text: str, g) -> bool:
    if g is None:
        return "无数据" in text
    return any(abs(n - float(g)) <= max(1e-3, 1e-4 * abs(float(g))) for n in numbers_in(text))


def grade(item, ans) -> tuple[bool, list[str]]:
    why = []
    text = ans.text
    for s in item.get("contains", []):
        if s not in text:
            why.append(f"missing '{s}'")
    for s in item.get("not_contains", []):
        if s in text:
            why.append(f"LEAK/forbidden '{s}'")
    for key in ("number", "also_number"):
        if key in item:
            g = gold_number(item[key])
            if not has_number(text, g):
                why.append(f"number {g} not found")
    if item.get("intent") and ans.intent != item["intent"]:
        why.append(f"intent {ans.intent} != {item['intent']}")
    return not why, why


def main():
    GAP_QUEUE.unlink(missing_ok=True)
    onto, base = Assistant(use_ontology=True), Assistant(use_ontology=False)
    rows, by_cat = [], defaultdict(lambda: {"n": 0, "onto": 0, "base": 0})
    retrieval = defaultdict(lambda: {"retrieved": 0, "cited": 0})
    leaks = 0
    for it in QS:
        role = it.get("role", "analyst")
        a1, a0 = onto.answer(it["q"], role), base.answer(it["q"], role)
        ok1, why1 = grade(it, a1)
        ok0, why0 = grade(it, a0)
        leaks += any("LEAK" in w for w in why1)
        c = by_cat[it["cat"]]
        c["n"] += 1
        c["onto"] += ok1
        c["base"] += ok0
        # health: retrieval vs citation per domain
        cited = {x["id"] for x in a1.citations}
        seen = set()
        for t in canonical_terms(it["q"])[:3]:
            for h in onto.be.search(t, role=role, max_results=5):
                if h["id"] in seen:
                    continue
                seen.add(h["id"])
                for d in h.get("domains") or ["(无域)"]:
                    retrieval[d]["retrieved"] += 1
                    retrieval[d]["cited"] += h["id"] in cited
        rows.append({"id": it["id"], "cat": it["cat"], "role": role, "q": it["q"], "onto_ok": ok1, "onto_why": why1,
                     "base_ok": ok0, "base_why": why0, "onto_answer": a1.render(), "base_answer": a0.text})
    n = len(QS)
    s1, s0 = sum(r["onto_ok"] for r in rows), sum(r["base_ok"] for r in rows)
    gaps = [json.loads(l) for l in GAP_QUEUE.read_text(encoding="utf-8").splitlines()] if GAP_QUEUE.exists() else []
    report = {
        "backend": onto.be.name, "n": n, "with_ontology_acc": round(s1 / n, 3), "baseline_acc": round(s0 / n, 3),
        "threshold_leaks_with_ontology": leaks,
        "by_category": {k: {**v, "onto_acc": round(v["onto"] / v["n"], 3), "base_acc": round(v["base"] / v["n"], 3)} for k, v in by_cat.items()},
        "retrieval_vs_citation": {d: {**v, "citation_rate": round(v["cited"] / v["retrieved"], 3) if v["retrieved"] else None} for d, v in retrieval.items()},
        "gap_queue": gaps, "rows": rows,
    }
    (ROOT / "eval" / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    md = [f"# Eval report (backend: {report['backend']}, mock-LLM routing)", "",
          f"- 题数 {n}；有本体准确率 **{report['with_ontology_acc']:.0%}**；无本体基线 **{report['baseline_acc']:.0%}**；阈值泄露 {leaks}", "",
          "| 类别 | 题数 | 有本体 | 基线 |", "|---|---|---|---|"]
    md += [f"| {k} | {v['n']} | {v['onto']} | {v['base']} |" for k, v in report["by_category"].items()]
    md += ["", "## 检索 vs 引用（按域）", "| 域 | 检索命中 | 被引用 | 引用率 |", "|---|---|---|---|"]
    md += [f"| {d} | {v['retrieved']} | {v['cited']} | {v['citation_rate']} |" for d, v in report["retrieval_vs_citation"].items()]
    md += ["", "## 缺口队列（无定义的问题）"] + [f"- {g['question']}" for g in gaps]
    md += ["", "## 未通过（有本体）"] + [f"- {r['id']} {r['q']}: {'; '.join(r['onto_why'])}" for r in rows if not r["onto_ok"]]
    (ROOT / "eval" / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md[:12 + len(by_cat)]))
    print(f"\nfailures(with ontology): {[r['id'] for r in rows if not r['onto_ok']]}")
    for r in rows:
        if not r["onto_ok"]:
            print(" ", r["id"], r["onto_why"], "|", r["onto_answer"][:160].replace("\n", " "))


if __name__ == "__main__":
    main()
