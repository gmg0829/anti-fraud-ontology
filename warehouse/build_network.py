"""Materialise entity resolution (ResolvedPerson) and ring detection (Ring) tables.

Inputs (DuckDB): customers, accounts, devices, login_events, cases, meta.
Outputs:
  shared_media             per device/IP degree + city P99 + high-frequency flag + weight
  account_shared_media     account <-> shared media
  resolved_persons         entity-resolution clusters (auto-merged + singletons)
  customer_resolved        Customer -> ResolvedPerson mapping (link type backing table)
  entity_match_candidates  pairs scored >= 0.5 (auto_merged or manual_review)
  rings                    detected account communities (>= 3 accounts)
  ring_members             Ring membership (link type backing table)

Deterministic; run after warehouse/generate.py and warehouse/build_rule_hits.py.
"""
from __future__ import annotations

import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from core.warehouse import connect  # noqa: E402

MIN_HUB_ACCOUNTS = 10            # floor: tight 7-8 account clusters are not "public media"
MIN_RING_ACCOUNTS = 3
DEVICE_EDGE_WEIGHT = 1.0
IP_EDGE_WEIGHT = 0.6
RING_EDGE_MIN_WEIGHT = 0.3

# identity evidence weights (see ontology/public/object_types.yaml resolution.confidence)
W_ID, W_PHONE, W_NAME_AGE_CITY, W_DEVICE = 0.95, 0.60, 0.40, 0.50
AUTO_MERGE_THRESHOLD, REVIEW_THRESHOLD = 0.8, 0.5
EVIDENCE_LABEL = {"id": "证件号一致", "phone": "手机号一致",
                  "name_age_city": "姓名+年龄+城市一致", "device": "设备指纹一致"}


class UnionFind:
    def __init__(self):
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra

    def groups(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = defaultdict(list)
        for x in list(self.parent):
            out[self.find(x)].append(x)
        return out


def _p99(values: list[int]) -> int:
    if not values:
        return 0
    s = sorted(values)
    return s[max(0, math.ceil(0.99 * len(s)) - 1)]


def compute_media_stats(media_accounts: dict[tuple[str, str], set[str]],
                        media_cities: dict[tuple[str, str], Counter]):
    """Flag high-frequency shared media: account_count > city P99 AND >= MIN_HUB_ACCOUNTS.

    Returns (shared_media_rows, account_media_rows, media_info).
    media_info[(type, value)] = {accounts, city, account_count, high_frequency, weight_factor}
    """
    per_city: dict[tuple[str, str], list[int]] = defaultdict(list)
    cities: dict[tuple[str, str], str] = {}
    for key, accts in media_accounts.items():
        mtype = key[0]
        city = media_cities.get(key, Counter()).most_common(1)[0][0] if media_cities.get(key) else ""
        cities[key] = city or ""
        per_city[(mtype, cities[key])].append(len(accts))

    shared_rows, account_rows, info = [], [], {}
    for key in sorted(media_accounts):
        mtype, mval = key
        accts = media_accounts[key]
        city = cities[key]
        n = len(accts)
        # leave-one-out city P99: a hub must not mask itself by dominating its own city sample
        peers = list(per_city[(mtype, city)])
        if n in peers:
            peers.remove(n)
        p99 = _p99(peers) if peers else 0
        high = n > p99 and n >= MIN_HUB_ACCOUNTS
        factor = 0.1 if high else 1.0
        if high:
            reason = "公共WiFi/公共出口IP" if mtype == "ip" else "公用设备/热门设备"
        else:
            reason = ""
        shared_rows.append({
            "media_type": mtype, "media_value": mval, "city": city,
            "account_count": n, "city_p99": p99,
            "high_frequency": high, "weight_factor": factor, "flag_reason": reason,
        })
        info[key] = {"accounts": accts, "city": city, "account_count": n,
                     "high_frequency": high, "weight_factor": factor}
        for aid in sorted(accts):
            account_rows.append({
                "account_id": aid, "media_type": mtype, "media_value": mval,
                "high_frequency": high, "weight_factor": factor,
            })
    return shared_rows, account_rows, info


def load_media(con) -> tuple[dict, dict]:
    """Collect login-event device/IP usage per account (source: login_events)."""
    media_accounts: dict[tuple[str, str], set[str]] = defaultdict(set)
    media_cities: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for device_id, account_id, city in con.execute(
            "SELECT l.device_id, l.account_id, c.city FROM login_events l "
            "JOIN customers c ON c.customer_id = l.customer_id").fetchall():
        if device_id:
            media_accounts[("device", device_id)].add(account_id)
            media_cities[("device", device_id)][city] += 1
    for ip, account_id, ip_city in con.execute(
            "SELECT ip, account_id, ip_city FROM login_events").fetchall():
        if ip:
            media_accounts[("ip", ip)].add(account_id)
            media_cities[("ip", ip)][ip_city] += 1
    return media_accounts, media_cities


def resolve_entities(con, media_info: dict):
    customers = con.execute(
        "SELECT customer_id, name, id_no_masked, phone, age, city FROM customers ORDER BY customer_id").fetchall()
    cust = {r[0]: {"name": r[1], "id_no_masked": r[2], "phone": r[3], "age": r[4], "city": r[5]} for r in customers}
    acct_count: Counter = Counter()
    for cid, in con.execute("SELECT customer_id FROM accounts").fetchall():
        acct_count[cid] += 1
    devices = {r[0]: bool(r[1]) for r in con.execute("SELECT device_id, is_emulator FROM devices").fetchall()}
    device_customers: dict[str, set[str]] = defaultdict(set)
    for cid, did in con.execute("SELECT DISTINCT customer_id, device_id FROM login_events").fetchall():
        if did:
            device_customers[did].add(cid)

    groups: dict[str, dict[str, list[str]]] = {"id": defaultdict(list), "phone": defaultdict(list),
                                               "name_age_city": defaultdict(list), "device": defaultdict(list)}
    for cid, c in cust.items():
        if c["id_no_masked"]:
            groups["id"][c["id_no_masked"]].append(cid)
        if c["phone"]:
            groups["phone"][c["phone"]].append(cid)
        groups["name_age_city"][f"{c['name']}|{c['age']}|{c['city']}"].append(cid)
    for did, cids in device_customers.items():
        # device is identity evidence only when it is a non-emulator device used by <= 2 customers
        # and not flagged as high-frequency shared media
        minfo = media_info.get(("device", did))
        if len(cids) <= 2 and not devices.get(did) and not (minfo and minfo["high_frequency"]):
            groups["device"][did] = sorted(cids)

    pair_evidence: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
    for etype, buckets in groups.items():
        for cids in buckets.values():
            if len(cids) < 2:
                continue
            for i in range(len(cids)):
                for j in range(i + 1, len(cids)):
                    a, b = sorted((cids[i], cids[j]))
                    pair_evidence[(a, b)][etype] = {
                        "id": W_ID, "phone": W_PHONE,
                        "name_age_city": W_NAME_AGE_CITY, "device": W_DEVICE,
                    }[etype]

    candidates = []
    uf = UnionFind()
    for cid in cust:
        uf.find(cid)
    for (a, b), ev in sorted(pair_evidence.items()):
        miss = 1.0
        for w in ev.values():
            miss *= (1.0 - w)
        conf = round(1.0 - miss, 4)
        if conf < REVIEW_THRESHOLD:
            continue
        labels = [f"{EVIDENCE_LABEL[k]}({ev[k]:.2f})" for k in ("id", "phone", "name_age_city", "device") if k in ev]
        evidence = "；".join(labels)
        decision = "auto_merged" if conf >= AUTO_MERGE_THRESHOLD else "manual_review"
        candidates.append({"customer_a": a, "customer_b": b, "confidence": conf,
                           "evidence": evidence, "decision": decision})
        if decision == "auto_merged":
            uf.union(a, b)

    candidate_rows = []
    for i, c in enumerate(sorted(candidates, key=lambda r: (-r["confidence"], r["customer_a"], r["customer_b"])), 1):
        candidate_rows.append({"candidate_id": f"EM{i:04d}", **c})

    comps = sorted(uf.groups().values(), key=lambda g: min(g))
    resolved_rows, mapping_rows = [], []
    for i, members in enumerate(comps, 1):
        rid = f"RP{i:04d}"
        members = sorted(members)
        if len(members) == 1:
            conf, evidence, status = 1.0, "唯一客户记录", "singleton"
            customer_conf = {members[0]: (1.0, evidence)}
        else:
            edge_confs = []
            ev_labels: list[str] = []
            for idx in range(len(members)):
                for j in range(idx + 1, len(members)):
                    a, b = sorted((members[idx], members[j]))
                    ev = pair_evidence.get((a, b))
                    if not ev:
                        continue
                    miss = 1.0
                    for w in ev.values():
                        miss *= (1.0 - w)
                    edge_confs.append(round(1.0 - miss, 4))
                    for k in ("id", "phone", "name_age_city", "device"):
                        if k in ev and EVIDENCE_LABEL[k] not in ev_labels:
                            ev_labels.append(EVIDENCE_LABEL[k])
            conf = min(edge_confs) if edge_confs else 0.0
            evidence, status = "；".join(ev_labels), "auto_merged"
            customer_conf = {m: (conf, evidence) for m in members}
        resolved_rows.append({
            "resolved_id": rid, "display_name": f"解析实体 {rid}",
            "confidence": conf, "status": status, "evidence": evidence,
            "customer_count": len(members),
            "account_count": sum(acct_count.get(m, 0) for m in members),
        })
        for m in members:
            c_conf, c_ev = customer_conf[m]
            mapping_rows.append({"customer_id": m, "resolved_id": rid,
                                 "confidence": c_conf, "evidence": c_ev})
    return resolved_rows, mapping_rows, candidate_rows


def detect_rings(con, media_info: dict, account_media_rows: list[dict]):
    accounts = {r[0]: r[1] for r in con.execute("SELECT account_id, customer_id FROM accounts").fetchall()}
    devices = {r[0]: bool(r[1]) for r in con.execute("SELECT device_id, is_emulator FROM devices").fetchall()}
    case_counts: Counter = Counter()
    for aid, n in con.execute("SELECT account_id, COUNT(*) FROM cases GROUP BY 1").fetchall():
        case_counts[aid] = n
    as_of = con.execute("SELECT as_of FROM meta").fetchone()[0]

    # ring-forming edges: only non-high-frequency media (high-frequency weight < 0.3)
    uf = UnionFind()
    for aid in accounts:
        uf.find(aid)
    for (mtype, mval), minfo in media_info.items():
        base = DEVICE_EDGE_WEIGHT if mtype == "device" else IP_EDGE_WEIGHT
        weight = base * minfo["weight_factor"]
        if weight < RING_EDGE_MIN_WEIGHT:
            continue
        accts = sorted(minfo["accounts"])
        for other in accts[1:]:
            uf.union(accts[0], other)

    acct_media: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in account_media_rows:
        acct_media[r["account_id"]].append((r["media_type"], r["media_value"]))

    comps = [sorted(g) for g in uf.groups().values() if len(g) >= MIN_RING_ACCOUNTS]
    comps.sort(key=lambda g: (-len(g), g[0]))

    ring_rows, member_rows = [], []
    for i, members in enumerate(comps, 1):
        ring_id = f"RING-{i:03d}"
        member_set = set(members)
        shared = []
        for (mtype, mval), minfo in media_info.items():
            if minfo["high_frequency"]:
                continue
            inter = minfo["accounts"] & member_set
            if len(inter) >= 2:
                shared.append((mtype, mval, len(inter)))
        dev_shared = [s for s in shared if s[0] == "device"]
        ip_shared = [s for s in shared if s[0] == "ip"]
        emulator = any(devices.get(mval) for _, mval, _ in dev_shared)
        case_accts = sum(1 for a in members if case_counts.get(a, 0) > 0)
        case_ratio = case_accts / len(members) if members else 0.0
        risk = 20 * len(dev_shared) + 10 * len(ip_shared) + 30 * case_ratio + (20 if emulator else 0)
        risk = round(min(100.0, risk), 1)
        status = "已确认" if case_accts > 0 else "待核查"
        summary = (f"共用 {len(dev_shared)} 台设备 / {len(ip_shared)} 个 IP；{len(members)} 个账户，"
                   f"其中 {case_accts} 个涉案；{'含模拟器设备' if emulator else '无模拟器设备'}")
        ring_rows.append({
            "ring_id": ring_id, "name": f"疑似共用设备团伙 {ring_id}",
            "account_count": len(members), "device_count": len(dev_shared), "ip_count": len(ip_shared),
            "case_accounts": case_accts, "risk_score": risk, "status": status,
            "summary": summary, "detected_at": str(as_of)[:10],
        })
        for aid in members:
            mdev = [m for m in acct_media.get(aid, []) if m[0] == "device" and not media_info[m]["high_frequency"]
                    and len(media_info[m]["accounts"] & member_set) >= 2]
            mip = [m for m in acct_media.get(aid, []) if m[0] == "ip" and not media_info[m]["high_frequency"]
                   and len(media_info[m]["accounts"] & member_set) >= 2]
            member_rows.append({
                "ring_id": ring_id, "account_id": aid, "customer_id": accounts.get(aid, ""),
                "shared_devices": len(set(mdev)), "shared_ips": len(set(mip)),
                "case_count": case_counts.get(aid, 0),
            })
    return ring_rows, member_rows


def _write(con, name: str, rows: list[dict]) -> None:
    df = pd.DataFrame(rows)
    for c in df.columns:
        df[c] = df[c].astype(object)
    con.execute(f"DROP TABLE IF EXISTS {name}")
    con.register("df", df)
    con.execute(f"CREATE TABLE {name} AS SELECT * FROM df")
    con.unregister("df")


def build(con=None) -> dict:
    own = con is None
    con = con or connect(read_only=False)
    try:
        media_accounts, media_cities = load_media(con)
        shared_rows, account_media_rows, media_info = compute_media_stats(media_accounts, media_cities)
        resolved_rows, mapping_rows, candidate_rows = resolve_entities(con, media_info)
        ring_rows, member_rows = detect_rings(con, media_info, account_media_rows)
        _write(con, "shared_media", shared_rows)
        _write(con, "account_shared_media", account_media_rows)
        _write(con, "resolved_persons", resolved_rows)
        _write(con, "customer_resolved", mapping_rows)
        _write(con, "entity_match_candidates", candidate_rows)
        _write(con, "rings", ring_rows)
        _write(con, "ring_members", member_rows)
        return {
            "shared_media": len(shared_rows),
            "high_frequency_media": sum(1 for r in shared_rows if r["high_frequency"]),
            "resolved_persons": len(resolved_rows),
            "auto_merged_persons": sum(1 for r in resolved_rows if r["status"] == "auto_merged"),
            "review_candidates": sum(1 for r in candidate_rows if r["decision"] == "manual_review"),
            "rings": len(ring_rows),
            "ring_members": len(member_rows),
        }
    finally:
        if own:
            con.close()


if __name__ == "__main__":
    import json

    print(json.dumps(build(), ensure_ascii=False, indent=1))
