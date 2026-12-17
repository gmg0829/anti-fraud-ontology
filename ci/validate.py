"""Ontology CI: run with `python ci/validate.py` (exit 1 on any error).

Checks
 1 metric SQL executes on DuckDB and returns (key, value)
 2 object-type backing tables / property columns / link-type keys exist
 3 link-type endpoints exist and key column types match endpoint primary keys
 4 every concept has owner + version (+ bitemporal valid_from/recorded_at on metrics & rules)
 5 references resolve: rule metric_refs/typologies/action, typology metrics/threshold_refs, rule thresholds
 6 no thresholds leaked into public files or generated Turtle
 7 rule conflicts: same scenario + overlapping metrics + contradictory action polarity need conflict_resolution
 8 decision-engine config thresholds == restricted ontology file (drift)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.loader import PUBLIC, load, load_restricted  # noqa: E402
from core.warehouse import connect  # noqa: E402


def validate(o=None, restricted=None, public_texts=None) -> tuple[list[str], list[str]]:
    o = o or load()
    restricted = restricted or load_restricted()
    errors, warns = [], []
    con = connect()
    tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    cols = {}
    for t, c, typ in con.execute("SELECT table_name, column_name, data_type FROM information_schema.columns").fetchall():
        cols.setdefault(t, {})[c] = typ
    ids = o["by_id"]
    domains = {d["id"] for d in o["domains"]}

    # 1 metric SQL
    for m in o["metrics"]:
        try:
            cur = con.execute(m["sql"])
            names = [d[0] for d in cur.description]
            cur.fetchmany(1)
            if len(names) != 2 or names[1] != "value":
                errors.append(f"[1] {m['id']} SQL must return (key, value), got {names}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"[1] {m['id']} SQL failed: {e}")

    # 2/3 object & link types
    ots = {ot["id"]: ot for ot in o["objects"]["object_types"]}
    for ot in ots.values():
        bt = ot.get("backing_table")
        if bt is None:
            if not ot.get("derived"):
                errors.append(f"[2] {ot['id']} has no backing_table and is not derived")
            continue
        if bt not in tables:
            errors.append(f"[2] {ot['id']} backing table {bt} missing")
            continue
        if ot["primary_key"] not in cols[bt]:
            errors.append(f"[2] {ot['id']} primary key {ot['primary_key']} not in {bt}")
        for p in ot.get("properties", []):
            if p["column"] not in cols[bt]:
                errors.append(f"[2] {ot['id']}.{p['id']} column {bt}.{p['column']} missing")
    for lt in o["objects"]["link_types"]:
        for end in ("from", "to"):
            if lt[end] not in ots:
                errors.append(f"[3] link {lt['id']} {end}={lt[end]} is not an object type")
        if lt.get("backing_table") and lt.get("keys"):
            bt = lt["backing_table"]
            for key, end in zip(lt["keys"], ("from", "to")):
                pk_ot = ots[lt[end]]
                if key not in cols.get(bt, {}):
                    errors.append(f"[3] link {lt['id']} key {bt}.{key} missing")
                elif cols[bt][key] != cols[pk_ot["backing_table"]][pk_ot["primary_key"]]:
                    errors.append(f"[3] link {lt['id']} key {key} type {cols[bt][key]} != {lt[end]}.{pk_ot['primary_key']}")
        if lt.get("derived_from"):
            t, c = lt["derived_from"].split(".")
            if c not in cols.get(t, {}):
                errors.append(f"[3] link {lt['id']} derived_from {lt['derived_from']} missing")

    # 4 governance fields
    for kind in ("metrics", "typologies", "rules", "actions", "policies"):
        for c in o[kind]:
            for f in ("owner", "version"):
                if not c.get(f):
                    errors.append(f"[4] {c['id']} missing {f}")
            if kind in ("metrics", "rules") and not (c.get("valid_from") and c.get("recorded_at")):
                errors.append(f"[4] {c['id']} missing bitemporal valid_from/recorded_at")
            if c.get("valid_to") and str(c["valid_to"]) < str(c["valid_from"]):
                errors.append(f"[4] {c['id']} valid_to before valid_from")
            if c.get("domain") and c["domain"] not in domains:
                errors.append(f"[4] {c['id']} unknown domain {c['domain']}")

    # 5 references
    th = restricted["rule_thresholds"]
    for r in o["rules"]:
        for m in r["metric_refs"]:
            if m not in ids or not m.startswith("M"):
                errors.append(f"[5] {r['id']} metric ref {m} unresolved")
            elif m not in r["logic"]:
                warns.append(f"[5] {r['id']} references {m} but logic does not mention it")
        for t in r["typologies"]:
            if t not in ids:
                errors.append(f"[5] {r['id']} typology {t} unresolved")
        if r["action"] not in ids:
            errors.append(f"[5] {r['id']} action {r['action']} unresolved")
        placeholders = set(re.findall(r"\{(t\d)\}", r["logic"]))
        if placeholders and (r["id"] not in th or set(th[r["id"]]) != placeholders):
            errors.append(f"[5] {r['id']} placeholders {sorted(placeholders)} not matched in restricted thresholds")
        if r.get("fp_rate_metric") and r["fp_rate_metric"] not in ids:
            errors.append(f"[5] {r['id']} fp_rate_metric unresolved")
    for t in o["typologies"]:
        for f in t["features"]:
            if f["metric"] not in ids:
                errors.append(f"[5] {t['id']} feature metric {f['metric']} unresolved")
            if f["threshold_ref"] not in restricted["typology_thresholds"]:
                errors.append(f"[5] {t['id']} threshold_ref {f['threshold_ref']} missing in restricted file")

    # 6 leaks
    texts = public_texts if public_texts is not None else {
        **{p.name: p.read_text(encoding="utf-8") for p in PUBLIC.glob("*.yaml")},
        **{p.name: p.read_text(encoding="utf-8") for p in (ROOT / "ontology" / "generated").glob("*.ttl")},
    }
    leak_exprs = list(restricted["typology_thresholds"].values())
    for name, txt in texts.items():
        for e in leak_exprs:
            if e in txt and not re.fullmatch(r"M\d+ (>=|=) 1", e):
                errors.append(f"[6] restricted threshold expression '{e}' found in public {name}")
    existence = re.compile(r"(>=\s*1|=\s*1|>\s*0)(?!\d|\.)")
    for r in o["rules"]:
        for m in re.finditer(r"(>=|<=|>|<|=)\s*(\d+(\.\d+)?)", r["logic"]):
            if not existence.fullmatch(m.group(0).replace(" ", "")) and not existence.match(m.group(0)):
                errors.append(f"[6] {r['id']} logic leaks numeric threshold '{m.group(0)}' (use {{tN}} placeholder)")
    for t in o["typologies"]:
        for f in t["features"]:
            if re.search(r"(>=|<=|>|<)\s*\d", f["feature"]):
                errors.append(f"[6] {t['id']} feature text leaks a numeric threshold")

    # 7 rule conflicts
    pol = {a["id"]: a.get("polarity") for a in o["actions"]}
    rules = o["rules"]
    for i, a in enumerate(rules):
        for b in rules[i + 1:]:
            if a["scenario"] != b["scenario"] or not set(a["metric_refs"]) & set(b["metric_refs"]):
                continue
            pa, pb = pol.get(a["action"]), pol.get(b["action"])
            if "permissive" in (pa, pb) and pa != pb:
                resolved = (a.get("conflict_resolution", {}).get("with") == b["id"]
                            or b.get("conflict_resolution", {}).get("with") == a["id"])
                (warns if resolved else errors).append(
                    f"[7] conflict {a['id']}({a['action']}) vs {b['id']}({b['action']}) in scenario {a['scenario']}"
                    + (" — resolved by declared conflict_resolution" if resolved else " — no conflict_resolution declared"))

    # 8 drift vs decision engine config
    cfgp = ROOT / "warehouse" / "sources" / "decision_engine_rules.json"
    if cfgp.exists():
        for r in json.loads(cfgp.read_text()):
            if th.get(r["rule_id"]) != r["params"]:
                errors.append(f"[8] drift: {r['rule_id']} engine params {r['params']} != ontology {th.get(r['rule_id'])}")
    return errors, warns


def main():
    errors, warns = validate()
    for w in warns:
        print("WARN ", w)
    for e in errors:
        print("ERROR", e)
    o = load()
    print(f"validated {len(o['metrics'])} metrics, {len(o['typologies'])} typologies, {len(o['rules'])} rules, "
          f"{len(o['actions'])} actions, {len(o['objects']['object_types'])} object types, {len(o['objects']['link_types'])} link types: "
          f"{len(errors)} errors, {len(warns)} warnings")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
