"""Compile the YAML ontology into the configured backend (UC real or mock) and export Turtle.

Usage: python -m sync.push [--turtle-only]
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from unitycatalog.knowledge.connectors.framework import Connector, SnippetItem  # noqa: E402

from core.loader import load, load_restricted  # noqa: E402
from core.warehouse import connect  # noqa: E402
from sync import render  # noqa: E402
from sync.ontology_client import RESTRICTED_MARK, get_backend  # noqa: E402

GEN = ROOT / "ontology" / "generated"
PARQUET = ROOT / "warehouse" / "parquet"


class RestrictedThresholdConnector(Connector):
    """Rule/typology thresholds as snippets linked to a restricted table (visibility follows table grants)."""

    name = "restricted_thresholds"
    description = "Restricted rule and typology thresholds"

    def items(self):
        r = load_restricted()
        link = [{"category": "RELATED_ASSETS", "asset_type": "ASSET_TYPE_UC_TABLE",
                 "asset_id": "antifraud.restricted.rule_thresholds"}]
        for rid, params in sorted(r["rule_thresholds"].items()):
            body = "规则阈值（受限，仅 strategy_team）：" + "，".join(f"{k}={v}" for k, v in params.items())
            yield SnippetItem(f"threshold:{rid}", f"{RESTRICTED_MARK} {rid} 规则阈值", body, [f"{rid} 阈值"], link)
        for tid, expr in sorted(r["typology_thresholds"].items()):
            yield SnippetItem(f"threshold:{tid}", f"{RESTRICTED_MARK} {tid} 参考阈值", f"参考阈值（受限）：`{expr}`", None, link)


def export_parquet() -> dict:
    PARQUET.mkdir(parents=True, exist_ok=True)
    con = connect()
    tables = {}
    for t in render.TABLES:
        con.execute(f"COPY {t} TO '{PARQUET / (t + '.parquet')}' (FORMAT PARQUET)")
        tables[render.fq(t)] = [(r[0], r[1]) for r in con.execute(f"DESCRIBE {t}").fetchall()]
    return tables


def main():
    GEN.mkdir(parents=True, exist_ok=True)
    (GEN / "ontology.ttl").write_text(render.to_turtle(), encoding="utf-8")
    print("turtle (from YAML) ->", GEN / "ontology.ttl")
    if "--turtle-only" in sys.argv:
        return
    o = load()
    be = get_backend()
    print("backend:", be.name, getattr(be, "uri", ""))
    # 1) physical tables + domain tags (tag-backed domains)
    be.register_tables(export_parquet(), PARQUET)
    be.set_tag("schema", "antifraud.dw", "af_common")
    for t in ("txns", "cases", "rule_hits", "login_events"):
        be.set_tag("table", f"antifraud.dw.{t}", "af_telecom_fraud")
    be.set_tag("table", "antifraud.dw.accounts", "af_marketing")
    # 2) domains
    for d in o["domains"]:
        be.ensure_domain(d)
    n = 0
    # 3) object types -> CLASS / PROPERTY / RELATIONSHIP typed pages
    hdr = o["objects"]
    cls_name = {}
    for ot in hdr["object_types"]:
        links = []
        if ot.get("backing_table"):
            links.append({"category": "DATA_MAPPING", "asset_type": "ASSET_TYPE_UC_TABLE", "asset_id": render.fq(ot["backing_table"])})
        name = be.upsert_page(f"class:{ot['id']}", {
            "display_name": f"{ot['name']} ({ot['id']})", "domain": "domains/common", "page_type": "CLASS",
            "description": ot["description"], "body": render.object_type_body(ot, hdr), "state": "PUBLISHED",
            "synonyms": [ot["id"]]}, links)
        cls_name[ot["id"]] = name
        be.set_meta(name, {"concept_id": ot["id"], "kind": "ObjectType", "certified": True,
                           "recorded_at": str(hdr["recorded_at"]), "source_type": "已发布Page"})
        n += 1
        for p in ot.get("properties", []):
            page = {"display_name": p["name"], "domain": "domains/common", "page_type": "PROPERTY",
                    "datatype": render.DT[p["datatype"]], "applies_to": name, "state": "PUBLISHED",
                    "description": f"{ot['name']}.{p['name']}" + ("（受限字段）" if p.get("sensitivity") == "restricted" else "")}
            if ot.get("backing_table"):
                page["data_mapping"] = {"asset_type": "ASSET_TYPE_UC_TABLE", "asset_id": render.fq(ot["backing_table"])}
                page["column"] = p["column"]
            be.upsert_page(f"prop:{ot['id']}.{p['id']}", page)
            n += 1
    for lt in hdr["link_types"]:
        be.upsert_page(f"rel:{lt['id']}", {
            "display_name": lt["name"], "domain": "domains/common", "page_type": "RELATIONSHIP",
            "origin": cls_name[lt["from"]], "destination": cls_name[lt["to"]], "cardinality": lt["cardinality"],
            "description": f"{lt['from']} —{lt['name']}→ {lt['to']}", "state": "PUBLISHED"})
        n += 1
    # 4) anti-fraud concepts -> DEFAULT pages
    renderers = [("metrics", render.metric_page), ("typologies", render.typology_page), ("rules", render.rule_page),
                 ("actions", render.action_page), ("policies", render.policy_page)]
    for kind, fn in renderers:
        for c in o[kind]:
            page = fn(c)
            links = []
            if kind == "metrics":
                links = [{"category": "RELATED_ASSETS", "asset_type": "ASSET_TYPE_UC_TABLE", "asset_id": render.fq(t)}
                         for t in render.tables_in_sql(c["sql"]) if t not in render.RESTRICTED]
            name = be.upsert_page(f"{kind}:{c['id']}", page, links)
            st = "制度" if kind == "policies" else ("已发布Page" if page["state"] == "PUBLISHED" else "草稿Page")
            be.set_meta(name, {"concept_id": c["id"], "kind": kind, "certified": bool(c.get("certified", kind != "metrics")),
                               "recorded_at": str(c.get("recorded_at")), "source_type": st, "domain": page["domain"]})
            n += 1
    print("pages upserted:", n)
    # 5) restricted thresholds -> snippets linked to restricted table
    print("restricted snippets:", be.sync_snippets("策略阈值(受限)", RestrictedThresholdConnector(), force=True))
    # 6) server-side Turtle export (round-trip evidence)
    try:
        ttl = be.export_turtle()
        (GEN / f"export_{be.name}.ttl").write_text(ttl, encoding="utf-8")
        print("server export ->", GEN / f"export_{be.name}.ttl", len(ttl), "chars")
    except Exception as e:  # noqa: BLE001
        print("server export failed:", e)


if __name__ == "__main__":
    main()
