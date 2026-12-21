"""Render YAML concepts to backend-neutral page dicts + Turtle. No backend calls here."""
from __future__ import annotations

import re

import yaml

from core.loader import load

TABLES = ["customers", "accounts", "cards", "devices", "merchants", "txns", "login_events", "cases", "watchlists",
          "rule_hits", "rule_thresholds", "shared_media", "account_shared_media", "resolved_persons",
          "customer_resolved", "entity_match_candidates", "rings", "ring_members"]
RESTRICTED = {"watchlists", "rule_thresholds"}
DOMAIN_OF_TABLE = {}  # filled lazily


def fq(table: str) -> str:
    return f"antifraud.{'restricted' if table in RESTRICTED else 'dw'}.{table}"


def tables_in_sql(sql: str) -> list[str]:
    return sorted({t for t in TABLES if re.search(rf"\b{t}\b", sql)})


TEMPORAL = ("owner", "version", "valid_from", "valid_to", "recorded_at")


def _meta_table(c: dict) -> str:
    rows = [f"| {k} | {c.get(k)} |" for k in TEMPORAL if k in c]
    return "| 字段 | 值 |\n|---|---|\n" + "\n".join(rows)


def metric_page(m: dict) -> dict:
    body = (f"**口径定义**：{m['definition']}\n\n- 粒度：{m['grain']}\n- 窗口：{m['window']}\n- 时效：{m['latency']}\n"
            f"- 认证：{'已认证' if m.get('certified') else '未认证'}\n")
    if m.get("redefines"):
        r = m["redefines"]
        body += f"- 域内重定义：本口径与 {r['other']} 同名（{r['concept']}），原因：{r['reason']}\n"
    if m.get("change_log"):
        body += "- 变更：" + "；".join(m["change_log"]) + "\n"
    body += f"\n```sql\n{m['sql'].strip()}\n```\n\n{_meta_table(m)}\n\n<!-- concept_id: {m['id']} kind: Metric -->"
    return {"display_name": f"{m['id']} {m['name']}", "domain": f"domains/{m['domain']}", "body": body,
            "synonyms": m.get("synonyms", []), "description": m["definition"][:4000],
            "state": "PUBLISHED" if m.get("certified") else "DRAFT"}


def typology_page(t: dict) -> dict:
    o = load()["by_id"]
    feats = "\n".join(f"| {f['feature']} | {f['metric']} {o[f['metric']]['name']} | 受限（{f['threshold_ref']}） |" for f in t["features"])
    body = (f"{t['description']}\n\n| 特征 | 指标 | 参考阈值 |\n|---|---|---|\n{feats}\n\n**良性解释（易混淆正常行为）**：\n"
            + "\n".join(f"- {b}" for b in t["benign_explanations"]) + f"\n\n{_meta_table(t)}\n\n<!-- concept_id: {t['id']} kind: Typology -->")
    return {"display_name": f"{t['id']} {t['name']}", "domain": "domains/telecom-fraud", "body": body,
            "synonyms": t.get("synonyms", []), "description": t["description"], "state": "PUBLISHED"}


def rule_page(r: dict) -> dict:
    o = load()["by_id"]
    hist = "\n".join(f"- {h['version']} ({h['date']}): {h['change']}" for h in r["change_history"])
    body = (f"- 场景：{r['scenario']}\n- 逻辑：`{r['logic']}`（阈值为受限信息）\n- 引用指标："
            + "、".join(f"{x} {o[x]['name']}" for x in r["metric_refs"])
            + "\n- 覆盖手法：" + ("、".join(f"{x} {o[x]['name']}" for x in r["typologies"]) or "无（放行类规则）")
            + f"\n- 处置动作：{r['action']} {o[r['action']]['name']}\n- 设计理由：{r['rationale']}\n"
            f"- 当前误报率：由指标 {r['fp_rate_metric']} 在 rule_hits 上实时计算\n"
            + (f"- 冲突消解：与 {r['conflict_resolution']['with']} — {r['conflict_resolution']['resolution']}\n" if r.get("conflict_resolution") else "")
            + f"\n**变更历史**\n{hist}\n\n{_meta_table(r)}\n\n<!-- concept_id: {r['id']} kind: Rule -->")
    return {"display_name": f"{r['id']} {r['name']}", "domain": "domains/telecom-fraud", "body": body,
            "synonyms": [r["name"]], "description": f"规则 {r['id']}：{r['name']}", "state": "PUBLISHED"}


def action_page(a: dict) -> dict:
    roles = a["roles"]
    body = (f"**含义**：{a['meaning']}\n\n> 仅描述，不执行。\n\n- 参数：" + "、".join(f"{p['name']}({p['type']})" for p in a["parameters"])
            + "\n- 前置条件：" + "；".join(a["preconditions"])
            + f"\n- 发起方：{roles['proposer']}\n- 审批人：{roles['approver']}\n- 复核：{roles['reviewer']}"
            + "\n- 副作用：" + "；".join(a["side_effects"]) + "\n- 审计字段：" + "、".join(a["audit_fields"])
            + f"\n\n{_meta_table(a)}\n\n<!-- concept_id: {a['id']} kind: ActionType -->")
    return {"display_name": f"{a['id']} {a['name']}", "domain": "domains/telecom-fraud", "body": body,
            "synonyms": a.get("synonyms", []), "description": a["meaning"], "state": "PUBLISHED"}


def policy_page(p: dict) -> dict:
    return {"display_name": f"{p['id']} {p['name']}", "domain": f"domains/{p['domain']}",
            "body": p["body"] + f"\n\n{_meta_table(p)}\n\n<!-- concept_id: {p['id']} kind: Policy -->",
            "synonyms": p.get("synonyms", []), "description": p["name"], "state": "PUBLISHED"}


DT = {"STRING": "STRING", "INTEGER": "INT", "DOUBLE": "DECIMAL", "BOOLEAN": "BOOLEAN", "DATE": "DATE", "TIMESTAMP": "DATETIME"}


def object_type_body(ot: dict, header: dict) -> str:
    extra = {k: ot[k] for k in ("primary_key", "backing_table", "fibo_ref", "derived", "resolution", "downweight", "sensitivity") if k in ot}
    return (f"{ot['description']}\n\n```yaml\n{yaml.safe_dump(extra, allow_unicode=True, sort_keys=False)}```\n\n"
            f"{_meta_table(header)}\n\n<!-- concept_id: {ot['id']} kind: ObjectType -->")


# ------------------------------------------------------------------ Turtle (backend-agnostic)
def to_turtle() -> str:
    from rdflib import Graph, Literal, Namespace, URIRef
    from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

    AF = Namespace("https://example.org/antifraud#")
    g = Graph()
    g.bind("af", AF), g.bind("owl", OWL), g.bind("skos", SKOS)
    o = load()
    xsd = {"STRING": XSD.string, "INTEGER": XSD.integer, "DOUBLE": XSD.decimal, "BOOLEAN": XSD.boolean,
           "DATE": XSD.date, "TIMESTAMP": XSD.dateTime}
    for ot in o["objects"]["object_types"]:
        c = AF[ot["id"]]
        g.add((c, RDF.type, OWL.Class)); g.add((c, RDFS.label, Literal(ot["name"], lang="zh")))
        g.add((c, RDFS.comment, Literal(ot["description"], lang="zh")))
        if ot.get("fibo_ref"):
            g.add((c, RDFS.seeAlso, URIRef(ot["fibo_ref"])))
        for p in ot.get("properties", []):
            pp = AF[f"{ot['id']}_{p['id']}"]
            g.add((pp, RDF.type, OWL.DatatypeProperty)); g.add((pp, RDFS.domain, c))
            g.add((pp, RDFS.range, xsd[p["datatype"]])); g.add((pp, RDFS.label, Literal(p["name"], lang="zh")))
    for lt in o["objects"]["link_types"]:
        r = AF[lt["id"]]
        g.add((r, RDF.type, OWL.ObjectProperty)); g.add((r, RDFS.label, Literal(lt["name"], lang="zh")))
        g.add((r, RDFS.domain, AF[lt["from"]])); g.add((r, RDFS.range, AF[lt["to"]]))
    for kind in ("metrics", "typologies", "rules", "actions", "policies"):
        for cpt in o[kind]:
            n = AF[cpt["id"]]
            g.add((n, RDF.type, SKOS.Concept)); g.add((n, SKOS.prefLabel, Literal(cpt["name"], lang="zh")))
            g.add((n, SKOS.inScheme, AF[kind]))
            for s in cpt.get("synonyms", []):
                g.add((n, SKOS.altLabel, Literal(s, lang="zh")))
            d = cpt.get("definition") or cpt.get("description") or cpt.get("meaning") or cpt.get("rationale")
            if d:
                g.add((n, SKOS.definition, Literal(d, lang="zh")))
            for ref in cpt.get("metric_refs", []) + [f["metric"] for f in cpt.get("features", [])]:
                g.add((n, SKOS.related, AF[ref]))
    return g.serialize(format="turtle")
