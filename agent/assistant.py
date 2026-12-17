"""策略分析助手 — question -> ontology_search (adapter/MCP) -> definitions/rules -> SQL on DuckDB -> cited answer.

Modes
  * mock-LLM (default, offline): keyword/template routing; deterministic.
  * LLM (LLM_BASE_URL/LLM_API_KEY/LLM_MODEL set): only used to phrase the final answer; numbers are
    still computed by SQL and injected verbatim (no LLM arithmetic). Not exercised in this repo's eval.
  * use_ontology=False: baseline that only sees the warehouse schema (no ontology context).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from core.warehouse import connect, run_sql
from sync.ontology_client import RESTRICTED_MARK, canonical_terms, get_backend

ROOT = Path(__file__).resolve().parents[1]
GAP_QUEUE = ROOT / "sync" / "gap_queue.jsonl"
DOMAIN_HINT = {"营销": "domains/marketing", "电诈": "domains/telecom-fraud", "反诈": "domains/telecom-fraud", "诈骗": "domains/telecom-fraud"}
TYP_CODE = {"冒充客服": "T_KF", "刷单返利": "T_SD", "杀猪盘": "T_SZP", "冒充公检法": "T_GJF", "中转卡": "T_ZZK"}


@dataclass
class Answer:
    question: str
    role: str
    intent: str
    text: str
    citations: list = field(default_factory=list)  # [{id, kind, title, domain}]
    sql: list = field(default_factory=list)
    numbers: list = field(default_factory=list)
    gaps: list = field(default_factory=list)

    def render(self) -> str:
        out = [self.text]
        if self.citations:
            out.append("引用：" + "；".join(f"[{c['kind']}:{c['id']} {c['title']} ({c.get('domain', '')})]" for c in self.citations))
        if self.sql:
            out.append("SQL：" + " || ".join(s.replace("\n", " ")[:160] + ("…" if len(s) > 160 else "") for s in self.sql))
        return "\n".join(out)


def fmt(v) -> str:
    if v is None:
        return "无数据"
    if isinstance(v, float):
        return f"{v:.4f}".rstrip("0").rstrip(".") if abs(v) < 1000 else f"{v:,.2f}".replace(",", "")
    return str(v)


class Assistant:
    def __init__(self, backend=None, use_ontology: bool = True):
        self.use_ontology = use_ontology
        self.be = (backend or get_backend()) if use_ontology else None
        self.con = connect()

    # ------------------------------------------------------------ ontology helpers (all via adapter)
    def _match_concepts(self, q: str) -> list[dict]:
        """Concepts whose name/synonym appears in the question (longest match first)."""
        cands = []
        for p in self.be.list_concepts():
            title = p["display_name"]
            cid, _, name = title.partition(" ")
            names = [name, cid] + list(p.get("synonyms") or [])
            hit = max((len(n) for n in names if n and len(n) >= 2 and n in q), default=0)
            if hit:
                cands.append({**p, "concept_id": cid, "concept_name": name, "match_len": hit})
        return sorted(cands, key=lambda c: (-c["match_len"], c["concept_id"]))

    def _search(self, q: str, role: str, max_results: int = 5):
        terms = canonical_terms(q)
        hits = []
        for t in terms[:3] or [q[:20]]:
            hits += self.be.search(t, role=role, max_results=max_results)
        return hits

    def _page(self, page_name: str) -> dict:
        return self.be.get_page(page_name.removeprefix("pages/"))

    @staticmethod
    def _cite(p: dict, kind="page"):
        return {"id": p["name"] if "name" in p else p["id"], "kind": kind,
                "title": p.get("display_name") or p.get("title"), "domain": p.get("domain") or ",".join(p.get("domains") or [])}

    def _pick_domain(self, q: str, cands: list[dict]) -> list[dict]:
        doms = {DOMAIN_HINT[k] for k in DOMAIN_HINT if k in q}
        if doms:
            sel = [c for c in cands if c["domain"] in doms]
            return sel or cands
        return cands

    # ------------------------------------------------------------ main entry
    def answer(self, q: str, role: str = "analyst") -> Answer:
        if not self.use_ontology:
            return self._baseline(q, role)
        cands = self._match_concepts(q)
        a = None
        if re.search(r"阈值|门槛|参数值|触发值", q):
            a = self._threshold(q, role, cands)
        elif re.search(r"R\d{3}", q) or (cands and cands[0]["concept_id"].startswith("R") and "规则" in q):
            a = self._rule(q, role, cands)
        elif cands and re.search(r"多少|几个|几户|最高|最大|最多|合计|总计|平均|数量|哪个账户|是多少", q):
            a = self._metric_value(q, role, cands)
        elif cands:
            a = self._concept(q, role, cands)
        if a is None:
            a = Answer(q, role, "gap", "本体中未找到与该问题相关的已定义概念，已记入缺口队列（gap queue），请策略团队补充定义。",
                       gaps=[q])
            with GAP_QUEUE.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"question": q, "terms": canonical_terms(q)}, ensure_ascii=False) + "\n")
        if a.citations:
            try:
                self.be.submit_feedback(q, " ".join(canonical_terms(q)) or q[:50], a.citations[:5], a.intent)
            except Exception:  # noqa: BLE001 - feedback must not break answering
                pass
        return a

    # ------------------------------------------------------------ intents
    def _concept(self, q, role, cands):
        top = cands[0]
        same = [c for c in cands if c["concept_name"] == top["concept_name"]]
        sel = self._pick_domain(q, same)
        parts, cites = [], []
        for c in sel:
            page = self._page(c["name"])
            kind = c["concept_id"][0]
            body = page.get("body") or ""
            if kind == "T":  # typology: features + benign explanations
                feats = re.findall(r"^\| ([^|]+) \| (M\w+) ([^|]+) \|", body, re.M)
                benign = re.findall(r"^- (.+)$", body.split("良性解释")[-1], re.M)
                parts.append(f"{c['display_name']}：{page.get('description')} 关键特征：" + "；".join(f"{f[0].strip()}（{f[1]} {f[2].strip()}）" for f in feats)
                             + "。良性解释：" + "；".join(benign) + "。参考阈值为受限信息。")
            elif kind == "A":
                parts.append(f"{c['display_name']}：{page.get('description')} " + " ".join(l.strip("- ") for l in body.splitlines() if re.match(r"- (前置条件|审批人|发起方|副作用)", l)) + "（仅描述，助手不执行处置）")
            else:
                parts.append(f"{c['display_name']}（{c['domain']}）：{page.get('description')}")
            cites.append(self._cite(c))
        if len(sel) > 1:
            parts.append(f"注意：'{top['concept_name']}' 在不同域有不同口径，请指明所属域。")
        return Answer(q, role, "concept", "\n".join(parts), cites)

    def _metric_value(self, q, role, cands):
        mets = [c for c in cands if c["concept_id"].startswith("M")]
        if not mets:
            return self._concept(q, role, cands)
        top = mets[0]
        sel = self._pick_domain(q, [c for c in mets if c["concept_name"] == top["concept_name"]])
        texts, cites, sqls, nums = [], [], [], []
        for c in sel:
            page = self._page(c["name"])
            m = re.search(r"```sql\n(.*?)```", page.get("body") or "", re.S)
            if not m:
                continue
            base = m.group(1).strip()
            grain = re.search(r"粒度：(\w+)", page["body"]).group(1)
            sql, label = self._aggregate(q, base, grain)
            if sql is None:
                continue
            cols, rows = run_sql(sql, self.con)
            val = rows[0] if rows else None
            if val is None or (len(val) == 1 and val[0] is None):
                vtxt = "无数据"
            elif len(val) == 2:
                vtxt = f"{val[0]}（值 {fmt(val[1])}）"
                nums.append(val[1])
            else:
                vtxt = fmt(val[0])
                nums.append(val[0])
            texts.append(f"按 {c['display_name']}（{c['domain']}）口径，{label}：{vtxt}")
            cites.append(self._cite(c))
            sqls.append(sql)
        if not texts:
            return self._concept(q, role, cands)
        if len(sel) > 1:
            texts.append("注意：该概念在不同域口径不同，以上分别给出。")
        return Answer(q, role, "metric_value", "\n".join(texts), cites, sqls, nums)

    def _aggregate(self, q, base, grain):
        w = f"WITH m AS (\n{base}\n)"
        thr = re.search(r"(超过|大于|不低于|至少|>=?)\s*([\d.]+)", q)
        if grain == "typology":
            code = next((v for k, v in TYP_CODE.items() if k in q), None)
            if code:
                return f"{w} SELECT value FROM m WHERE typology_code = '{code}'", f"{code} 的值"
            return f"{w} SELECT ROUND(SUM(value), 2) FROM m", "各类型合计"
        if grain == "rule":
            rid = re.search(r"R\d{3}", q)
            if rid:
                return f"{w} SELECT value FROM m WHERE rule_id = '{rid.group(0)}'", f"{rid.group(0)} 的值"
            return f"{w} SELECT rule_id, value FROM m ORDER BY value DESC NULLS LAST, rule_id LIMIT 1", "最高的规则"
        if re.search(r"最高|最大|最多|哪个账户", q):
            return f"{w} SELECT * FROM m ORDER BY value DESC, 1 LIMIT 1", "最高的账户"
        if "平均" in q:
            return f"{w} SELECT ROUND(AVG(value), 4) FROM m", "全体账户平均值"
        if thr:
            op = ">" if thr.group(1) in ("超过", "大于") else ">="
            return f"{w} SELECT COUNT(*) FROM m WHERE value {op} {float(thr.group(2))}", f"值{op}{thr.group(2)}的账户数"
        return f"{w} SELECT COUNT(*) FROM m WHERE value >= 1", "满足条件（值≥1）的账户数"

    def _rule(self, q, role, cands):
        rids = re.findall(r"R\d{3}", q) or [cands[0]["concept_id"]]
        rules = [c for r in dict.fromkeys(rids) for c in cands if c["concept_id"] == r]
        if not rules:
            return None
        if len(rules) > 1:  # several rules named: explain each, then merge
            parts = [self._rule_one(q, role, c) for c in rules]
            return Answer(q, role, "rule_explain", "\n".join(p.text for p in parts),
                          [x for p in parts for x in p.citations], [x for p in parts for x in p.sql], [x for p in parts for x in p.numbers])
        return self._rule_one(q, role, rules[0])

    def _rule_one(self, q, role, c):
        page = self._page(c["name"])
        body = page.get("body") or ""
        keep = [l.strip("- ") for l in body.splitlines() if re.match(r"- (场景|逻辑|引用指标|覆盖手法|处置动作|设计理由|冲突消解)", l)]
        # live false-positive rate via metric M017 (definition fetched from ontology)
        fp_page = next((x for x in self.be.list_concepts() if x["display_name"].startswith("M017 ")), None)
        cites, sqls, nums = [self._cite(c)], [], []
        fp_txt = ""
        if fp_page:
            fbody = self._page(fp_page["name"])["body"]
            base = re.search(r"```sql\n(.*?)```", fbody, re.S).group(1)
            sql = f"WITH m AS (\n{base}\n) SELECT value FROM m WHERE rule_id = '{c['concept_id']}'"
            _, rows = run_sql(sql, self.con)
            v = rows[0][0] if rows else None
            fp_txt = f"当前误报率（M017，近30天）：{fmt(v)}"
            cites.append(self._cite(fp_page))
            sqls.append(sql)
            if v is not None:
                nums.append(v)
        text = f"{c['display_name']}：" + "；".join(keep) + (f"；{fp_txt}" if fp_txt else "") + "。具体阈值为受限信息。"
        return Answer(q, role, "rule_explain", text, cites, sqls, nums)

    def _threshold(self, q, role, cands):
        rid = re.search(r"R\d{3}", q)
        target = rid.group(0) if rid else next((c["concept_id"] for c in cands if c["concept_id"][0] in "RT"), None)
        if role != "strategy_team":
            cites = [self._cite(c) for c in cands[:1]]
            return Answer(q, role, "permission_denied",
                          f"{target or '该规则'} 的阈值属于受限信息，仅 strategy_team 角色可查看；可为您解释规则逻辑与引用指标。", cites)
        hits = self.be.search(f"{target} 阈值" if target else "阈值", role=role, max_results=10)
        hits = [h for h in hits if h["kind"] == "snippet" and RESTRICTED_MARK in h["title"] and (not target or target in h["title"])]
        if not hits:
            return None
        h = hits[0]
        return Answer(q, role, "threshold", f"{h['title']}：{h.get('body')}",
                      [{"id": h["id"], "kind": "snippet", "title": h["title"], "domain": ""}])

    # ------------------------------------------------------------ baseline (no ontology context)
    def _baseline(self, q, role):
        """Sees only table/column names. Uses generic industry defaults where it must guess."""
        a = Answer(q, role, "baseline", "")
        if re.search(r"阈值|门槛", q):
            a.text = "未找到阈值信息。"
            return a
        if re.search(r"多少|几个|几户|最高|最大|合计|平均|是多少", q):
            sql = None
            if "新开户" in q:  # generic assumption: 30 days
                sql = "SELECT COUNT(*) FROM accounts, meta WHERE date_diff('day', open_date, CAST(meta.as_of AS DATE)) < 30"
            elif "误报率" in q and (r := re.search(r"R\d{3}", q)):  # generic: false positives / all hits
                sql = f"SELECT ROUND(AVG(CASE WHEN disposition='误报' THEN 1 ELSE 0 END), 4) FROM rule_hits WHERE rule_id='{r.group(0)}'"
            elif "损失" in q:
                sql = "SELECT ROUND(SUM(loss_amount), 2) FROM cases"
            elif "涉案账户" in q:
                sql = "SELECT COUNT(DISTINCT account_id) FROM cases"
            if sql:
                _, rows = run_sql(sql, self.con)
                a.text, a.sql, a.numbers = f"估算结果：{fmt(rows[0][0])}", [sql], [rows[0][0]]
                return a
        a.text = "缺少业务口径定义，无法给出准确答案。"
        return a
