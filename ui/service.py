"""UI service layer: read-side aggregation over YAML (source of truth), UC backend state & DuckDB.

Guidelines
  * Never mutate YAML here — drafting/approval goes through ui/app.py -> ui/governance (YAML patch + CI + git commit).
  * Restricted data is resolved only when role == strategy_team (see ui.security).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from core.loader import load, load_restricted
from core.warehouse import connect
from sync.ontology_client import RESTRICTED_MARK as UC_RESTRICTED_MARK, get_backend

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "ontology" / "generated"
EVAL = ROOT / "eval"
GAP_QUEUE = ROOT / "sync" / "gap_queue.jsonl"
FEEDBACK_LOG = ROOT / "sync" / "feedback_log.jsonl"
REVIEW_QUEUE = ROOT / "sync" / "review_queue.json"

KINDS = ("Metric", "Typology", "Rule", "ActionType", "ObjectType", "Policy")
KIND_TO_COLL = {"Metric": "metrics", "Typology": "typologies", "Rule": "rules",
                "ActionType": "actions", "Policy": "policies"}
TYPE_LABEL = {"Metric": "指标", "Typology": "手法", "Rule": "规则", "ActionType": "动作",
              "ObjectType": "对象类型", "Policy": "政策"}

DOMAIN_ORDER = ["common", "telecom-fraud", "marketing"]


def domain_name(did: str) -> str:
    for d in load()["domains"]:
        if d["id"] == did:
            return d["name"]
    return did


# ---------------------------------------------------------------- overview
def domain_cards() -> list[dict]:
    o = load()
    kinds = ("metrics", "typologies", "rules", "actions")
    rows = []
    for d in o["domains"]:
        counts = {TYPE_LABEL["Metric"]: 0, TYPE_LABEL["Typology"]: 0, TYPE_LABEL["Rule"]: 0, TYPE_LABEL["ActionType"]: 0}
        owners = set()
        certified = 0
        total = 0
        for col, label in (("metrics", "指标"), ("typologies", "手法"), ("rules", "规则"), ("actions", "动作")):
            for c in o[col]:
                if c.get("domain") == d["id"]:
                    counts[label] += 1
                    total += 1
                    certified += 1 if (c.get("certified") or col == "actions") else 0
                    if c.get("owner"):
                        owners.add(c["owner"])
        counts[TYPE_LABEL["ObjectType"]] = sum(1 for ot in o["objects"]["object_types"] if ot.get("domain", "common") == d["id"]) if d["id"] == "common" else 0
        rows.append({
            "id": d["id"], "name": d["name"], "subtitle": d.get("subtitle"), "description": d.get("description"),
            "owner": d.get("owner"), "version": d.get("version"),
            "counts": counts,
            "cert_rate": round(certified / total, 3) if total else 0,
            "owners": sorted(owners),
        })
    return rows


def health_metrics() -> dict:
    """Retrieval / citation counts for published concept pages, from search over the configured backend."""
    counts = {"retrieved": 0, "cited": 0, "by_domain": {}}
    try:
        be = get_backend()
        pages = be.list_concepts() if hasattr(be, "list_concepts") else []
        for _ in pages:
            counts["retrieved"] += 1
        # citation counts from feedback log (same source ranking.py uses)
        if FEEDBACK_LOG.exists():
            ids = [json.loads(l)["id"] for l in FEEDBACK_LOG.read_text().splitlines() if l.strip()]
            counts["cited"] = len(set(ids))
    except Exception:  # noqa: BLE001 - backend down shouldn't kill the overview
        pass
    counts["gap_count"] = gap_count()
    counts["citation_rate"] = round(counts["cited"] / counts["retrieved"], 3) if counts["retrieved"] else 0
    return counts


def recent_changes(limit: int = 10) -> list[dict]:
    """Concepts sorted by recorded_at desc (YAML-side; no backend needed)."""
    o = load()
    rows = []
    for col, kind in (("metrics", "Metric"), ("typologies", "Typology"), ("rules", "Rule"),
                      ("actions", "ActionType"), ("policies", "Policy")):
        for c in o[col]:
            rows.append({"id": c["id"], "name": c.get("name"), "kind": kind, "type_label": TYPE_LABEL[kind],
                         "domain": c.get("domain"), "domain_name": domain_name(c.get("domain", "")),
                         "version": c.get("version"), "owner": c.get("owner"), "recorded_at": c.get("recorded_at")})
    rows.sort(key=lambda r: str(r.get("recorded_at") or ""), reverse=True)
    return rows[:limit]


# ---------------------------------------------------------------- concepts
def _obj_types() -> list[dict]:
    return load()["objects"]["object_types"]


def _link_types() -> list[dict]:
    return load()["objects"]["link_types"]


def aspect_valid(asof: date | None, vf: str | None, vt: str | None) -> tuple[bool, str]:
    """Bitemporal: is the version valid at `asof` (valid_from <= asof < valid_to)?"""
    if asof is None:
        return True, "current"
    try:
        d = asof  # date
        if vf and date.fromisoformat(_date_only(vf)) > d:
            return False, f"not yet valid (valid_from {_date_only(vf)})"
        if vt and d >= date.fromisoformat(_date_only(vt)):
            return False, f"expired (valid_to {_date_only(vt)})"
    except ValueError:
        pass
    return True, "current"


def _date_only(v: str) -> str:
    return str(v)[:10]


def asof_date(asof: str | None) -> date | None:
    if not asof:
        return None
    try:
        return date.fromisoformat(str(asof)[:10])
    except ValueError:
        return None


def effective_version(c: dict, asd: date | None) -> tuple[str, str]:
    """For rules with change_history: version in effect at `asd` + annotation.

    The YAML stores only the current logic + change notes; full rollback of old logic
    would need git history (noted in the annotation).
    """
    hist = c.get("change_history") or []
    if not asd or not hist:
        return c.get("version", ""), ""
    eff = None
    for h in sorted(hist, key=lambda x: str(x.get("date", ""))):
        try:
            if date.fromisoformat(str(h["date"])[:10]) <= asd:
                eff = h["version"]
        except ValueError:
            continue
    if eff is None:
        return c.get("version", ""), f"查看日期 {asd} 早于该规则变更历史起点；当前文件未存更早版本"
    if eff != c.get("version"):
        return eff, (f"查看日期 {asd}：当日生效版本为 {eff}（当前文件仅存 {c.get('version')} 的逻辑与变更说明；"
                     f"旧版逻辑完整回放需借助 git 历史还原）")
    return eff, ""


def list_concepts(type: str | None, domain: str | None, q: str | None,
                  asof: str | None) -> list[dict]:
    o = load()
    asd = asof_date(asof)
    out = []
    for col, kind in (("metrics", "Metric"), ("typologies", "Typology"), ("rules", "Rule"),
                      ("actions", "ActionType"), ("policies", "Policy")):
        if type and kind != type:
            continue
        for c in o[col]:
            if domain == "common" and kind in ("Metric", "Typology", "Rule", "ActionType", "Policy") and c.get("domain") != "common":
                continue
            if domain and c.get("domain") != domain:
                continue
            if q:
                hay = (c.get("name", "") + " " + " ".join(c.get("synonyms") or []) + " " + c["id"]).lower()
                if q.lower() not in hay:
                    continue
            valid, _ = aspect_valid(asd, c.get("valid_from"), c.get("valid_to"))
            if not valid:
                continue
            out.append({
                "id": c["id"], "name": c.get("name"), "kind": kind, "type_label": TYPE_LABEL[kind],
                "domain": c.get("domain"), "domain_name": domain_name(c.get("domain", "")),
                "version": c.get("version"), "certified": bool(c.get("certified")),
                "owner": c.get("owner"), "valid_from": c.get("valid_from"), "valid_to": c.get("valid_to"),
            })
    # object types (domain=common only unless filtered otherwise)
    if not type or type == "ObjectType":
        for ot in _obj_types():
            if domain and ot.get("domain", "common") != domain:
                continue
            if q and q.lower() not in (ot.get("name", "") + " " + ot["id"]).lower():
                continue
            out.append({
                "id": ot["id"], "name": ot.get("name"), "kind": "ObjectType", "type_label": TYPE_LABEL["ObjectType"],
                "domain": ot.get("domain", "common"), "domain_name": domain_name(ot.get("domain", "common")),
                "version": o["objects"].get("version", "1.0.0"), "certified": True,
                "owner": o["objects"].get("owner", ""), "valid_from": o["objects"].get("valid_from"),
                "valid_to": o["objects"].get("valid_to"),
            })
    return sorted(out, key=lambda r: (r["type_label"], r["id"]))


def get_concept(cid: str, role: str, asof: str | None) -> dict | None:
    o = load()
    c = o["by_id"].get(cid)
    asd = asof_date(asof)

    if c is None:
        for ot in _obj_types():
            if ot["id"] == cid:
                return _object_detail(ot, role, asd)
        return None

    kind = {"M": "Metric", "T": "Typology", "R": "Rule", "A": "ActionType", "P": "Policy"}[cid[0]]
    base = {"id": c["id"], "name": c.get("name"), "kind": kind, "type_label": TYPE_LABEL[kind],
            "domain": c.get("domain"), "domain_name": domain_name(c.get("domain", "")),
            "synonyms": c.get("synonyms") or [], "owner": c.get("owner"), "version": c.get("version"),
            "certified": bool(c.get("certified")), "valid_from": c.get("valid_from"), "valid_to": c.get("valid_to"),
            "recorded_at": c.get("recorded_at")}

    if kind == "Metric":
        base.update({
            "definition": c.get("definition"), "grain": c.get("grain"), "window": c.get("window"),
            "latency": c.get("latency"), "sql": c.get("sql"), "change_log": c.get("change_log") or [],
            "redefines": c.get("redefines"),
            "referenced_by_rules": sorted(r["id"] for r in o["rules"] if c["id"] in r.get("metric_refs", [])),
            "referenced_by_typologies": sorted(t["id"] for t in o["typologies"] if any(f.get("metric") == c["id"] for f in t.get("features", []))),
            "tables": _tables_in_sql(c.get("sql") or ""),
        })
    elif kind == "Typology":
        feats = []
        for f in c.get("features", []):
            m = o["by_id"].get(f.get("metric"))
            feats.append({
                "feature": f.get("feature"),
                "metric": f.get("metric"),
                "metric_name": m["name"] if m else None,
                "threshold_ref": f.get("threshold_ref"),
                "threshold": _resolve_threshold_ref(f.get("threshold_ref"), role),
            })
        base.update({
            "description": c.get("description"), "features": feats,
            "benign_explanations": c.get("benign_explanations") or [],
        })
    elif kind == "Rule":
        eff_version, eff_note = effective_version(c, asd)
        base.update({
            "scenario": c.get("scenario"), "metric_refs": c.get("metric_refs") or [],
            "metric_ref_names": [f"{m} {o['by_id'][m]['name']}" if m in o["by_id"] else m for m in c.get("metric_refs", [])],
            "logic": _rule_logic_for(c, role),
            "logic_masked": c.get("logic", ""),
            "typologies": c.get("typologies") or [],
            "action": c.get("action"),
            "action_name": o["by_id"][c["action"]]["name"] if c.get("action") in o["by_id"] else c.get("action"),
            "rationale": c.get("rationale"),
            "fp_rate_metric": c.get("fp_rate_metric"),
            "fp_rate": _fp_rate(c.get("fp_rate_metric"), c["id"]),
            "conflict_resolution": c.get("conflict_resolution"),
            "change_history": c.get("change_history") or [],
            "effective_version": eff_version,
            "effective_note": eff_note,
        })
    elif kind == "ActionType":
        base.update({
            "meaning": c.get("meaning"), "polarity": c.get("polarity"),
            "parameters": c.get("parameters") or [], "preconditions": c.get("preconditions") or [],
            "roles": c.get("roles"), "side_effects": c.get("side_effects") or [],
            "audit_fields": c.get("audit_fields") or [],
        })
    elif kind == "Policy":
        base.update({"body": c.get("body"), "description": c.get("description")})
    return base


def _object_detail(ot: dict, role: str, asd: date | None) -> dict:
    o = load()
    props = []
    for p in ot.get("properties", []):
        masked = (p.get("sensitivity") == "pii")
        props.append({
            "id": p["id"], "name": p.get("name"), "datatype": p.get("datatype"), "column": p.get("column"),
            "sensitivity": p.get("sensitivity"),
            "value": "[PII已脱敏]" if masked and role != "strategy_team" else None,
        })
    rels = []
    for lt in _link_types():
        if lt["from"] == ot["id"]:
            rels.append({"id": lt["id"], "name": lt.get("name"), "direction": "out",
                         "from": lt["from"], "to": lt["to"],
                         "cardinality": lt.get("cardinality"),
                         "to_name": _obj_name(lt["to"])})
        if lt["to"] == ot["id"]:
            rels.append({"id": lt["id"], "name": lt.get("name"), "direction": "in",
                         "from": lt["from"], "to": lt["to"],
                         "cardinality": lt.get("cardinality"),
                         "from_name": _obj_name(lt["from"])})
    detail = {
        "id": ot["id"], "name": ot.get("name"), "kind": "ObjectType", "type_label": TYPE_LABEL["ObjectType"],
        "domain": ot.get("domain", "common"), "domain_name": domain_name(ot.get("domain", "common")),
        "primary_key": ot.get("primary_key"), "backing_table": ot.get("backing_table"),
        "fibo_ref": ot.get("fibo_ref"), "derived": bool(ot.get("derived")), "description": ot.get("description"),
        "sensitivity": ot.get("sensitivity"),
        "properties": props, "relations": rels,
        "owner": o["objects"].get("owner"), "version": o["objects"].get("version"),
        "valid_from": o["objects"].get("valid_from"), "valid_to": o["objects"].get("valid_to"),
        "recorded_at": o["objects"].get("recorded_at"),
        "resolution": ot.get("resolution"), "downweight": ot.get("downweight"),
        "detection": ot.get("detection"),
    }
    if ot["id"] in ("ResolvedPerson", "Ring"):
        detail["materialized"] = _materialized(ot["id"])
    return detail


def _obj_name(oid: str) -> str:
    for ot in _obj_types():
        if ot["id"] == oid:
            return ot.get("name", oid)
    return oid


# ---------------------------------------------------------------- network (entity resolution + rings)
def _rows(sql: str) -> list[dict]:
    con = connect()
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        con.close()


def _network_tables_ready() -> bool:
    return bool(_rows("SELECT table_name FROM information_schema.tables WHERE table_name IN "
                      "('resolved_persons','customer_resolved','entity_match_candidates','rings','ring_members',"
                      "'shared_media','account_shared_media')"))


def network_summary() -> dict:
    """Counts + the high-frequency media list (downweighted hubs that must not form rings)."""
    if not _network_tables_ready():
        return {"ready": False, "resolved_persons": 0, "auto_merged_persons": 0, "review_candidates": 0,
                "rings": 0, "ring_accounts": 0, "high_frequency_media_count": 0, "high_frequency_media": []}
    row = _rows(
        "SELECT (SELECT COUNT(*) FROM resolved_persons) AS resolved_persons,"
        " (SELECT COUNT(*) FROM resolved_persons WHERE status='auto_merged') AS auto_merged_persons,"
        " (SELECT COUNT(*) FROM entity_match_candidates WHERE decision='manual_review') AS review_candidates,"
        " (SELECT COUNT(*) FROM rings) AS rings,"
        " (SELECT COUNT(*) FROM ring_members) AS ring_accounts,"
        " (SELECT COUNT(*) FROM shared_media WHERE high_frequency) AS high_frequency_media_count")[0]
    row["high_frequency_media"] = _rows(
        "SELECT media_type, media_value, city, account_count, city_p99, high_frequency, weight_factor, flag_reason "
        "FROM shared_media WHERE high_frequency ORDER BY account_count DESC, media_value LIMIT 20")
    row["ready"] = True
    return row


def list_rings() -> list[dict]:
    if not _network_tables_ready():
        return []
    return _rows("SELECT ring_id, name, account_count, device_count, ip_count, case_accounts, risk_score, "
                 "status, summary, detected_at FROM rings ORDER BY risk_score DESC, ring_id")


def get_ring(ring_id: str) -> dict | None:
    if not _network_tables_ready():
        return None
    rows = _rows("SELECT ring_id, name, account_count, device_count, ip_count, case_accounts, risk_score, "
                 "status, summary, detected_at FROM rings WHERE ring_id = '" + _lit(ring_id) + "'")
    if not rows:
        return None
    ring = rows[0]
    members = _rows("SELECT ring_id, account_id, customer_id, shared_devices, shared_ips, case_count "
                    "FROM ring_members WHERE ring_id = '" + _lit(ring_id) + "' ORDER BY account_id")
    media = _rows(
        "SELECT sm.media_type, sm.media_value, sm.city, sm.account_count, sm.city_p99, sm.high_frequency, "
        "sm.weight_factor, sm.flag_reason, COUNT(DISTINCT asm.account_id) AS member_accounts "
        "FROM account_shared_media asm JOIN shared_media sm "
        "ON sm.media_type = asm.media_type AND sm.media_value = asm.media_value "
        "WHERE asm.account_id IN (SELECT account_id FROM ring_members WHERE ring_id = '" + _lit(ring_id) + "') "
        "GROUP BY 1,2,3,4,5,6,7,8 HAVING COUNT(DISTINCT asm.account_id) >= 2 "
        "ORDER BY sm.high_frequency, sm.media_type, sm.media_value")
    nodes = [{"id": m["account_id"], "label": m["account_id"], "kind": "account"} for m in members]
    edges = []
    for m in media:
        nid = f"{m['media_type']}:{m['media_value']}"
        nodes.append({"id": nid, "label": m["media_value"], "kind": m["media_type"]})
        for acc in _rows("SELECT account_id FROM account_shared_media WHERE media_type = '"
                         + _lit(m["media_type"]) + "' AND media_value = '" + _lit(m["media_value"]) + "' "
                         "AND account_id IN (SELECT account_id FROM ring_members WHERE ring_id = '"
                         + _lit(ring_id) + "')"):
            edges.append({"source": acc["account_id"], "target": nid,
                          "label": "共用设备" if m["media_type"] == "device" else "共用IP"})
    ring.update({"members": members, "media": media, "graph": {"nodes": nodes, "edges": edges}})
    return ring


def resolved_persons(limit: int = 50) -> dict:
    if not _network_tables_ready():
        return {"resolved": [], "review_candidates": []}
    resolved = _rows("SELECT resolved_id, display_name, confidence, status, evidence, customer_count, "
                     "account_count FROM resolved_persons WHERE status = 'auto_merged' "
                     "ORDER BY confidence DESC, resolved_id LIMIT " + str(int(limit)))
    for r in resolved:
        r["members"] = _rows("SELECT customer_id, confidence, evidence FROM customer_resolved "
                             "WHERE resolved_id = '" + _lit(r["resolved_id"]) + "' ORDER BY customer_id")
    candidates = _rows("SELECT candidate_id, customer_a, customer_b, confidence, evidence, decision "
                       "FROM entity_match_candidates WHERE decision = 'manual_review' "
                       "ORDER BY confidence DESC, candidate_id LIMIT " + str(int(limit)))
    return {"resolved": resolved, "review_candidates": candidates}


def account_network(account_id: str) -> dict | None:
    if not _network_tables_ready():
        return None
    acc = _rows("SELECT account_id, customer_id FROM accounts WHERE account_id = '" + _lit(account_id) + "'")
    if not acc:
        return None
    out = {"account_id": account_id, "customer_id": acc[0]["customer_id"], "ring": None, "resolved": None,
           "shared_media": _rows(
               "SELECT sm.media_type, sm.media_value, sm.city, sm.account_count, sm.high_frequency, "
               "sm.weight_factor, sm.flag_reason FROM account_shared_media asm JOIN shared_media sm "
               "ON sm.media_type = asm.media_type AND sm.media_value = asm.media_value "
               "WHERE asm.account_id = '" + _lit(account_id) + "' ORDER BY sm.media_type, sm.media_value")}
    ring = _rows("SELECT r.ring_id, r.name, r.risk_score, r.status, r.summary, r.account_count FROM ring_members rm "
                 "JOIN rings r ON r.ring_id = rm.ring_id WHERE rm.account_id = '" + _lit(account_id) + "'")
    out["ring"] = ring[0] if ring else None
    rp = _rows("SELECT rp.resolved_id, rp.display_name, rp.confidence, rp.status, rp.evidence, rp.customer_count "
               "FROM customer_resolved cr JOIN resolved_persons rp ON rp.resolved_id = cr.resolved_id "
               "WHERE cr.customer_id = '" + _lit(acc[0]["customer_id"]) + "'")
    out["resolved"] = rp[0] if rp else None
    return out


def _lit(v: str) -> str:
    """Escape a value used inside a single-quoted SQL literal (ids are internal, but be safe)."""
    return str(v).replace("'", "''")


def _materialized(ot_id: str) -> dict:
    """Small materialized snapshot attached to the ResolvedPerson / Ring concept pages."""
    summary = network_summary()
    if ot_id == "ResolvedPerson":
        data = resolved_persons(limit=5)
        return {"type": "resolved", "total": summary.get("resolved_persons", 0),
                "auto_merged": summary.get("auto_merged_persons", 0),
                "review_candidates": summary.get("review_candidates", 0),
                "samples": data["resolved"], "candidates": data["review_candidates"]}
    return {"type": "ring", "total": summary.get("rings", 0),
            "account_total": summary.get("ring_accounts", 0),
            "high_frequency_media": summary.get("high_frequency_media_count", 0),
            "samples": list_rings()[:5]}


def _tables_in_sql(sql: str) -> list[str]:
    from sync.render import TABLES
    return sorted({t for t in TABLES if re.search(rf"\b{t}\b", sql)})


def _resolve_threshold_ref(ref: str | None, role: str) -> str | None:
    if not ref:
        return None
    val = load_restricted().get("typology_thresholds", {}).get(ref)
    if val is None:
        return None
    return val if role == "strategy_team" else UC_RESTRICTED_MARK


def _rule_logic_for(c: dict, role: str) -> str:
    logic = c.get("logic", "")
    if role == "strategy_team":
        params = load_restricted().get("rule_thresholds", {}).get(c["id"], {})
        for k, v in params.items():
            logic = logic.replace("{" + k + "}", f"{v}")
    return logic


def _fp_rate(mid: str | None, rid: str) -> float | None:
    if not mid:
        return None
    try:
        m = load()["by_id"][mid]
        cols, rows = _run_sql(f"WITH m AS (\n{m['sql']}\n) SELECT value FROM m WHERE rule_id = '{rid}'")
        return rows[0][0] if rows and rows[0][0] is not None else None
    except Exception:  # noqa: BLE001 - fp rate is best-effort
        return None


def _run_sql(sql: str, timeout_ms: int = 10_000):
    from core.warehouse import run_sql

    con = connect()
    try:
        con.execute(f"SET statement_timeout='{timeout_ms}ms'")
    except Exception:  # noqa: BLE001 - older duckdb has no statement_timeout
        pass
    try:
        return run_sql(sql, con)
    finally:
        con.close()


# ---------------------------------------------------------------- metric run
def run_metric(mid: str, limit: int = 20) -> dict:
    m = load()["by_id"].get(mid)
    if not m or m["id"][0] != "M":
        raise KeyError(f"metric not found: {mid}")
    cols, rows = _run_sql(m["sql"])
    data = [dict(zip(cols, r)) for r in rows[:limit]]
    return {
        "columns": cols, "total_rows": len(rows), "rows": data,
        "summary": summarize(cols, rows),
    }


def summarize(cols: list[str], rows: list) -> dict:
    """Small distribution summary over numeric columns; count distinct for key col."""
    if not rows:
        return {"n": 0}
    n = len(rows)
    out = {"n": n}
    vi = cols.index("value") if "value" in cols else None
    if vi is not None and vi < len(cols):
        vals = [r[vi] for r in rows if r[vi] is not None]
        out["value_min"], out["value_max"] = (round(min(vals), 4), round(max(vals), 4)) if vals else (None, None)
        out["value_avg"] = round(sum(vals) / len(vals), 4) if vals else None
        out["value_nonzero"] = sum(1 for v in vals if v != 0)
    return out


# ---------------------------------------------------------------- graph
def build_graph(domain: str | None, types: list[str]) -> dict:
    o = load()
    nodes, edges = [], []
    added = set()

    def add_node(nid: str, label: str, kind: str, d: str | None, extra: dict | None = None):
        if nid in added:
            return
        added.add(nid)
        nodes.append({"id": nid, "label": label, "kind": kind, "domain": d or "common", **(extra or {})})

    def add_edge(sid: str, tid: str, label: str, etype: str):
        edges.append({"source": sid, "target": tid, "label": label, "etype": etype})

    # concepts
    for col, kind, etype in (("metrics", "Metric", "metric"), ("typologies", "Typology", "typology"),
                             ("rules", "Rule", "rule"), ("actions", "ActionType", "action"),
                             ("policies", "Policy", "policy")):
        if types and kind not in types:
            continue
        for c in o[col]:
            if domain and c.get("domain") != domain:
                continue
            add_node(c["id"], f"{c['id']} {c.get('name', '')}", kind, c.get("domain"))
            if kind == "Rule":
                for m in c.get("metric_refs", []):
                    add_edge(c["id"], m, "引用指标", "rule->metric")
                for t in c.get("typologies", []):
                    add_edge(c["id"], t, "覆盖手法", "rule->typology")
                if c.get("action"):
                    add_edge(c["id"], c["action"], "处置", "rule->action")
            if kind == "Typology":
                for f in c.get("features", []):
                    add_edge(c["id"], f["metric"], "特征→指标", "typology->metric")
    # object types + link types (common domain)
    if not types or "ObjectType" in types:
        for ot in o["objects"]["object_types"]:
            if domain and ot.get("domain", "common") != domain:
                continue
            add_node(ot["id"], f"{ot['id']} {ot['name']}", "ObjectType", "common",
                     {"derived": bool(ot.get("derived"))})
        for lt in o["objects"]["link_types"]:
            add_edge(lt["from"], lt["to"], lt.get("name", ""), "link")
    # Drop dangling edges: a domain/type filter may exclude one endpoint
    # (e.g. telecom-fraud rules referencing common-domain metrics, or links
    # whose ObjectType nodes are filtered out). Cytoscape throws on dangling edges.
    node_ids = {n["id"] for n in nodes}
    edges = [e for e in edges if e["source"] in node_ids and e["target"] in node_ids]
    return {"nodes": nodes, "edges": edges}


# ---------------------------------------------------------------- gaps / drafts / eval
def gap_count() -> int:
    if not GAP_QUEUE.exists():
        return 0
    return sum(1 for _ in GAP_QUEUE.open(encoding="utf-8"))


def list_gaps() -> list[dict]:
    if not GAP_QUEUE.exists():
        return []
    out = []
    for i, line in enumerate(GAP_QUEUE.open(encoding="utf-8")):
        line = line.strip()
        if not line:
            continue
        try:
            g = json.loads(line)
        except json.JSONDecodeError:
            g = {"question": line}
        out.append({"id": f"gap-{i}", "question": g.get("question"), "terms": g.get("terms") or [],
                    "owner": g.get("owner") or ""})
    return out


def assign_gap(gid: str, owner: str) -> dict:
    gaps = list_gaps()
    idx = int(gid.removeprefix("gap-"))
    if idx >= len(gaps):
        raise KeyError(gid)
    lines = GAP_QUEUE.read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[idx])
    rec["owner"] = owner
    lines[idx] = json.dumps(rec, ensure_ascii=False)
    GAP_QUEUE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"id": gid, "owner": owner}


def list_drafts(role: str = "strategy_team") -> list[dict]:
    """Candidate snippets/draft pages: review queue (connector-derived)."""
    out = []
    if REVIEW_QUEUE.exists():
        try:
            q = json.loads(REVIEW_QUEUE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            q = {}
        for ext_id, v in q.items():
            item = v.get("item", {})
            body = item.get("body") or ""
            out.append({
                "id": ext_id, "title": item.get("display_name") or ext_id,
                "source": v.get("connector", ""), "status": v.get("status", ""),
                "body": body[:4000],
                "synonyms": item.get("synonyms") or [],
                "authority": round(_authority_for(item), 4),
                "updated": item.get("source_update_time") or "",
            })
    out.sort(key=lambda r: -r["authority"])
    return out


def set_draft_status(draft_id: str, status: str, reviewer: str, note: str = "") -> None:
    if not REVIEW_QUEUE.exists():
        return
    q = json.loads(REVIEW_QUEUE.read_text(encoding="utf-8"))
    if draft_id in q:
        q[draft_id]["status"] = status
        q[draft_id]["reviewed_by"] = reviewer
        if note:
            q[draft_id]["review_note"] = note
        REVIEW_QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")


def reset_drafts() -> int:
    """Move every entry back to `pending` (demo helper so the review UI is usable)."""
    if not REVIEW_QUEUE.exists():
        return 0
    q = json.loads(REVIEW_QUEUE.read_text(encoding="utf-8"))
    n = 0
    for v in q.values():
        if v.get("status") == "pending":
            continue
        v["status"] = "pending"
        v.pop("reviewed_by", None)
        v.pop("review_note", None)
        n += 1
    REVIEW_QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")
    return n


def _authority_for(item: dict) -> float:
    from ranking import authority_score
    src = "案件" if "case" in str(item.get("source") or "") else ("规则配置" if item.get("source") == "rule_config" else "已发布Page")
    try:
        return authority_score({"meta": {"source_type": src, "recorded_at": item.get("source_update_time")}})
    except Exception:  # noqa: BLE001
        return 0.0


def eval_report() -> dict | None:
    p = EVAL / "report.json"
    if not p.exists():
        return None
    try:
        r = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return r