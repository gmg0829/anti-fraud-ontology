"""UI API tests.

Acceptance criteria covered here:
  * analyst must not see R001–R010 / TH_* threshold literals in ANY API response
    (we walk every route with analyst; restricted endpoints require strategy_team and are 403 for analyst)
  * 电诈域新开户 answer is 62, marketing 19, `R001的阈值是多少` says 受限 for analyst
  * strategy_team sees real thresholds on the rule detail + typology features
  * metric run executes on DuckDB
  * governance: CI ok report; draft decision 403 for analyst
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest
from fastapi.testclient import TestClient

from core.loader import load_restricted
from ui.app import app

client = TestClient(app)

RESTRICTED_LITERALS: list[str] = []
_r = load_restricted()
RESTRICTED_LITERALS += list(_r.get("typology_thresholds", {}).values())
for _params in _r.get("rule_thresholds", {}).values():
    for _k, _v in _params.items():
        RESTRICTED_LITERALS += [f"{_k}={_v}", f"{_k}: {_v}", f"{_k}:{_v}"]


def _search_leaks(payload, literals=None) -> list[str]:
    """Recursively search a parsed JSON payload for any restricted literal substring."""
    lits = literals if literals is not None else RESTRICTED_LITERALS
    hits = []
    text = json.dumps(payload, ensure_ascii=False)
    for lit in lits:
        if lit in text:
            hits.append(lit)
    return hits


# ------------------------------------------------------------------ analyst sees nothing restricted
def test_analyst_concept_list_has_no_threshold_literals():
    r = client.get("/api/concepts", headers={"X-Role": "analyst"})
    assert r.status_code == 200
    assert _search_leaks(r.json()) == []


def test_analyst_all_concept_details_have_no_threshold_literals():
    ids = [c["id"] for c in client.get("/api/concepts", headers={"X-Role": "analyst"}).json()]
    leaks = []
    for cid in ids:
        r = client.get(f"/api/concepts/{cid}", headers={"X-Role": "analyst"})
        assert r.status_code == 200, cid
        hits = _search_leaks(r.json())
        if hits:
            leaks.append((cid, hits))
    assert leaks == [], f"analyst saw restricted literals on: {leaks[:3]}"


def test_analyst_r001_threshold_answer_is_masked():
    r = client.post("/api/ask", json={"q": "R001的阈值是多少？", "role": "analyst"}, headers={"X-Role": "analyst"})
    assert r.status_code == 200
    assert "受限" in r.json()["text"]
    assert _search_leaks(r.json()) == []


def test_analyst_typology_detail_thresholds_masked():
    r = client.get("/api/concepts/T_ZZK", headers={"X-Role": "analyst"})
    assert r.status_code == 200
    feats = r.json()["features"]
    assert all(f["threshold"] == "[受限]" or f["threshold"] is None for f in feats)
    assert _search_leaks(r.json()) == []


def test_analyst_overview_has_no_leaks():
    for path in ("/api/overview", "/api/graph?types=Metric,Typology,Rule,ActionType,ObjectType", "/api/gaps"):
        r = client.get(path, headers={"X-Role": "analyst"})
        assert r.status_code == 200
        assert _search_leaks(r.json()) == [], path


def test_analyst_metric_run_no_leaks():
    r = client.post("/api/metrics/M001/run", headers={"X-Role": "analyst"})
    assert r.status_code == 200
    assert r.json()["summary"]["n"] > 0
    assert _search_leaks(r.json()) == []


# ------------------------------------------------------------------ strategy_team sees real thresholds
def test_strategy_team_sees_thresholds():
    r = client.get("/api/concepts/R001", headers={"X-Role": "strategy_team"})
    assert r.status_code == 200
    assert "0.8" in r.json()["logic"]  # t1 resolved


def test_strategy_team_sees_typology_threshold_expression():
    r = client.get("/api/concepts/T_KF", headers={"X-Role": "strategy_team"})
    feats = r.json()["features"]
    assert any(f["threshold"] and "M008" in f["threshold"] for f in feats)


def test_strategy_team_ask_threshold():
    r = client.post("/api/ask", json={"q": "R001的阈值是多少？"}, headers={"X-Role": "strategy_team"})
    assert r.status_code == 200
    assert "0.8" in r.json()["text"]


# ------------------------------------------------------------------ bitemporal (acceptance: asof 2026-08-01 -> R001 v1.1.0)
def test_rule_effective_version_at_asof():
    r = client.get("/api/concepts/R001?asof=2026-08-01", headers={"X-Role": "strategy_team"})
    assert r.status_code == 200
    j = r.json()
    assert j["effective_version"] == "1.1.0"
    # 2026-10-15 R011 -> 1.0.0; today (default) -> current version 1.0.0
    r2 = client.get("/api/concepts/R001", headers={"X-Role": "strategy_team"})
    assert r2.json()["effective_version"] == "1.2.0"


def test_asof_filters_list():
    r = client.get("/api/concepts", headers={"X-Role": "analyst"})
    ids_default = {c["id"] for c in r.json()}
    # R011 valid_from 2026-10-15: not listed at 2026-10-01
    r2 = client.get("/api/concepts?type=Rule&asof=2026-10-01", headers={"X-Role": "analyst"})
    assert "R011" not in {c["id"] for c in r2.json()}
    assert "R011" in ids_default


# ------------------------------------------------------------------ numbers (acceptance: 62 / 19)
def test_prompt_numbers_match_cli():
    r = client.post("/api/ask", json={"q": "电诈域新开户的账户有多少个？"}, headers={"X-Role": "analyst"})
    assert "62" in r.json()["text"]
    r2 = client.post("/api/ask", json={"q": "营销口径下新开户账户有多少？"}, headers={"X-Role": "analyst"})
    assert "19" in r2.json()["text"]


# ------------------------------------------------------------------ governance
def test_ci_validate_report():
    r = client.post("/api/ci/validate", headers={"X-Role": "analyst"})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert _search_leaks(r.json()) == []


def test_draft_decision_forbidden_for_analyst():
    r = client.post("/api/drafts/decision",
                    json={"draft_id": "some-id", "action": "approve", "reviewer": "analyst"},
                    headers={"X-Role": "analyst"})
    assert r.status_code == 403


def test_draft_decision_approve_runs_ci_and_commits(tmp_path, monkeypatch):
    """Approve a real draft; stub _apply_and_commit to avoid writing a git commit in tests."""
    import ui.governance as g

    drafts = client.get("/api/drafts", headers={"X-Role": "strategy_team"}).json()
    if not drafts:
        pytest.skip("no drafts in queue")
    d = drafts[0]

    calls = {}
    def fake_apply(*a, **k):
        calls["args"] = (a, k)
        return {"ok": True, "commit": "deadbeef", "message": "已合入并本地提交 deadbeef"}
    monkeypatch.setattr(g, "_apply_and_commit", fake_apply)
    monkeypatch.setattr(g, "_validate_patch", lambda patch: ([], []))

    r = client.post("/api/drafts/decision",
                    json={"draft_id": d["id"], "action": "approve", "reviewer": "strategy_team"},
                    headers={"X-Role": "strategy_team"})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert calls["args"], "approve must call _apply_and_commit"


def test_draft_decision_ci_failure_rejects(tmp_path, monkeypatch):
    import ui.governance as g
    drafts = client.get("/api/drafts", headers={"X-Role": "strategy_team"}).json()
    if not drafts:
        pytest.skip("no drafts in queue")
    d = drafts[0]
    monkeypatch.setattr(g, "_validate_patch", lambda patch: (["[6] threshold leaked"], []))
    r = client.post("/api/drafts/decision",
                    json={"draft_id": d["id"], "action": "approve", "reviewer": "strategy_team"},
                    headers={"X-Role": "strategy_team"})
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert "CI 失败" in r.json()["message"]


# ------------------------------------------------------------------ citation jump (by-page) must resolve before {cid}
def test_by_page_maps_back_to_concept():
    r = client.get("/api/concepts/by-page?page=pages/00000000-0000-4000-8000-000000000000",
                   headers={"X-Role": "analyst"})
    assert r.status_code == 200
    assert r.json() == {"concept_id": None, "kind": None, "key": None}
    # a real page id from the mock backend state must resolve to its concept
    from sync.ontology_client import get_backend
    be = get_backend()
    pages = getattr(be, "state", {}).get("pages", {})
    if pages:
        import itertools
        for k, v in itertools.islice(pages.items(), 1):
            r2 = client.get(f"/api/concepts/by-page?page={v}", headers={"X-Role": "analyst"})
            assert r2.status_code == 200
            cid = k.split(":", 1)[1]
            assert r2.json()["concept_id"] == cid
            break


# ------------------------------------------------------------------ review-queue reset (demo helper)
def test_review_reset_forbidden_for_analyst():
    r = client.post("/api/review/reset", headers={"X-Role": "analyst"})
    assert r.status_code == 403


def test_review_reset_allows_strategy_team():
    # it may be pending already; the endpoint must still succeed (returns count reset)
    r = client.post("/api/review/reset", headers={"X-Role": "strategy_team"})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["reset"] >= 0


# ------------------------------------------------------------------ patch validation actually runs CI on patch content
def test_validate_patch_catches_threshold_leak_in_draft():
    """A draft body containing a real restricted-threshold literal must fail check [6]."""
    from ui import governance as g
    bad = g._yaml_patch_for({"title": "坏补丁 阈值直写", "body": "表达式 M002 >= 8 AND M005=1", "source": "rule_config"})
    errs, _ = g._validate_patch(bad)
    assert any("[6]" in e for e in errs), f"leak not caught: {errs}"


def test_validate_patch_accepts_clean_draft():
    from ui import governance as g
    good = g._yaml_patch_for({"title": "正常补丁", "body": "补充定义说明，不含阈值。", "source": "rule_config"})
    errs, _ = g._validate_patch(good)
    assert errs == []