"""Entity resolution (ResolvedPerson) + ring detection (Ring) materialization tests.

Covers warehouse/build_network.py output on the synthetic warehouse and CI check [9].
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb  # noqa: E402

from ci.validate import NETWORK_TABLES, network_errors, validate  # noqa: E402
from core.warehouse import connect  # noqa: E402
from warehouse.build_network import compute_media_stats  # noqa: E402


def _rows(sql: str) -> list[tuple]:
    con = connect()
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_network_tables_exist():
    names = {r[0] for r in _rows("SELECT table_name FROM information_schema.tables")}
    missing = [t for t in NETWORK_TABLES if t not in names]
    assert missing == [], f"missing network tables: {missing}"


def test_repo_ci_has_no_network_errors():
    errors, _ = validate()
    assert [e for e in errors if e.startswith("[9]")] == []


def test_every_customer_maps_to_exactly_one_resolved_person():
    n_customers = _rows("SELECT COUNT(*) FROM customers")[0][0]
    n_mapped = _rows("SELECT COUNT(*) FROM customer_resolved")[0][0]
    dupes = _rows("SELECT customer_id, COUNT(*) FROM customer_resolved GROUP BY 1 HAVING COUNT(*) <> 1")
    assert n_mapped == n_customers
    assert dupes == []


def test_auto_merged_persons_are_high_confidence_and_contain_two_customers():
    rows = _rows("SELECT resolved_id, confidence, customer_count FROM resolved_persons WHERE status='auto_merged'")
    assert rows, "expected planted same-ID pairs to be auto merged"
    for _, conf, n in rows:
        assert conf >= 0.8
        assert n >= 2


def test_review_candidates_stay_in_the_manual_band():
    rows = _rows("SELECT confidence, decision FROM entity_match_candidates WHERE decision='manual_review'")
    assert rows, "expected planted phone/device pairs in the manual-review band"
    for conf, decision in rows:
        assert decision == "manual_review"
        assert 0.5 <= conf < 0.8


def test_public_wifi_hub_is_flagged_and_downweighted():
    rows = _rows("SELECT media_value, account_count, high_frequency, weight_factor "
                 "FROM shared_media WHERE media_value = '10.99.0.1'")
    assert len(rows) == 1
    _, n, high, factor = rows[0]
    assert n >= 10 and high is True and factor == 0.1


def test_hub_accounts_are_not_pulled_into_any_ring():
    n = _rows("SELECT COUNT(*) FROM ring_members rm JOIN account_shared_media asm USING(account_id) "
              "WHERE asm.media_value = '10.99.0.1'")[0][0]
    assert n == 0


def test_rings_are_consistent_and_evidence_backed():
    rings = _rows("SELECT ring_id, account_count FROM rings")
    assert rings, "expected mule rings to be detected"
    for rid, declared in rings:
        members = _rows(f"SELECT COUNT(*) FROM ring_members WHERE ring_id = '{rid}'")[0][0]
        assert members == declared >= 3
        evidence = _rows(
            "SELECT COUNT(*) FROM ("
            "  SELECT asm.media_type, asm.media_value FROM ring_members rm"
            "  JOIN account_shared_media asm ON asm.account_id = rm.account_id"
            "  JOIN shared_media sm ON sm.media_type = asm.media_type AND sm.media_value = asm.media_value"
            f"  WHERE rm.ring_id = '{rid}' AND NOT sm.high_frequency"
            "  GROUP BY 1, 2 HAVING COUNT(DISTINCT rm.account_id) >= 2)")
        assert evidence[0][0] >= 1, f"ring {rid} has no non-high-frequency media evidence"


def test_ring_members_are_unique_per_account():
    dupes = _rows("SELECT account_id, COUNT(*) FROM ring_members GROUP BY 1 HAVING COUNT(*) > 1")
    assert dupes == []


def test_compute_media_stats_only_flags_large_hubs():
    media_accounts = {
        ("ip", "hub"): {f"A{i}" for i in range(30)},
        ("ip", "small"): {f"A{i}" for i in range(7)},
        ("ip", "solo"): {"A99"},
    }
    cities = {k: Counter({"杭州": 1}) for k in media_accounts}
    shared_rows, _, info = compute_media_stats(media_accounts, cities)
    flags = {r["media_value"]: (r["high_frequency"], r["weight_factor"]) for r in shared_rows}
    assert flags["hub"] == (True, 0.1)      # > city P99 and >= 10 accounts
    assert flags["small"] == (False, 1.0)   # > P99 but below the absolute floor
    assert flags["solo"] == (False, 1.0)
    assert info[("ip", "hub")]["high_frequency"] is True


def _mini_db() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE customers (customer_id VARCHAR)")
    con.execute("CREATE TABLE accounts (account_id VARCHAR, customer_id VARCHAR)")
    con.execute("CREATE TABLE resolved_persons (resolved_id VARCHAR, confidence DOUBLE, customer_count INTEGER)")
    con.execute("CREATE TABLE customer_resolved (customer_id VARCHAR, resolved_id VARCHAR, confidence DOUBLE)")
    con.execute("CREATE TABLE entity_match_candidates (candidate_id VARCHAR, confidence DOUBLE, decision VARCHAR)")
    con.execute("CREATE TABLE rings (ring_id VARCHAR, account_count INTEGER)")
    con.execute("CREATE TABLE ring_members (ring_id VARCHAR, account_id VARCHAR)")
    con.execute("CREATE TABLE shared_media (media_type VARCHAR, media_value VARCHAR, "
                "high_frequency BOOLEAN, weight_factor DOUBLE)")
    con.execute("CREATE TABLE account_shared_media (account_id VARCHAR, media_type VARCHAR, media_value VARCHAR)")
    return con


def test_check9_detects_broken_materialization():
    con = _mini_db()
    tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    con.execute("INSERT INTO customers VALUES ('C1'), ('C2')")
    con.execute("INSERT INTO accounts VALUES ('A1','C1'), ('A2','C2')")
    con.execute("INSERT INTO resolved_persons VALUES ('RP1', 0.95, 1)")
    con.execute("INSERT INTO customer_resolved VALUES ('C1','RP1',0.95), ('C2','RP1',0.95)")
    con.execute("INSERT INTO rings VALUES ('RING-001', 3)")           # declared 3 members, only 2 below
    con.execute("INSERT INTO ring_members VALUES ('RING-001','A1'), ('RING-001','A2')")
    con.execute("INSERT INTO shared_media VALUES ('device','D1', FALSE, 1.0)")
    con.execute("INSERT INTO account_shared_media VALUES ('A1','device','D1'), ('A2','device','D1')")
    errors = network_errors(con, tables)
    assert any("account_count 3 != members 2" in e for e in errors), errors

    # customer mapped twice + orphan ring member + hub not downweighted
    con.execute("INSERT INTO customer_resolved VALUES ('C1','RP1',0.95)")
    con.execute("INSERT INTO ring_members VALUES ('RING-001','A_GHOST')")
    con.execute("INSERT INTO shared_media VALUES ('ip','10.0.0.1', TRUE, 1.0)")
    errors = network_errors(con, tables)
    assert any("maps to 2 resolved persons" in e for e in errors), errors
    assert any("orphan rows" in e for e in errors), errors
    assert any("not downweighted" in e for e in errors), errors


def test_check9_is_clean_on_consistent_data():
    con = _mini_db()
    tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    con.execute("INSERT INTO customers VALUES ('C1'), ('C2'), ('C3')")
    con.execute("INSERT INTO accounts VALUES ('A1','C1'), ('A2','C2'), ('A3','C3')")
    con.execute("INSERT INTO resolved_persons VALUES ('RP1', 1.0, 3)")
    con.execute("INSERT INTO customer_resolved VALUES ('C1','RP1',1.0), ('C2','RP1',1.0), ('C3','RP1',1.0)")
    con.execute("INSERT INTO entity_match_candidates VALUES ('EM1', 0.6, 'manual_review')")
    con.execute("INSERT INTO rings VALUES ('RING-001', 3)")
    con.execute("INSERT INTO ring_members VALUES ('RING-001','A1'), ('RING-001','A2'), ('RING-001','A3')")
    con.execute("INSERT INTO shared_media VALUES ('device','D1', FALSE, 1.0), ('ip','10.0.0.1', TRUE, 0.1)")
    con.execute("INSERT INTO account_shared_media VALUES ('A1','device','D1'), ('A2','device','D1'), "
                "('A3','device','D1'), ('A1','ip','10.0.0.1')")
    assert network_errors(con, tables) == []
