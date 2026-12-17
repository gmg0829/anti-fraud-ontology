import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ci.validate import validate  # noqa: E402
from core.loader import load, load_restricted  # noqa: E402


def _o():
    o = copy.deepcopy(load())
    o["by_id"] = {c["id"]: c for k in ("metrics", "typologies", "rules", "actions", "policies") for c in o[k]}
    return o


def test_repo_ontology_is_valid():
    errors, _ = validate()
    assert errors == []


def test_numeric_threshold_leak_detected():
    o = _o()
    o["rules"][0]["logic"] = "M001 >= 0.8 AND M005 = 1"
    errors, _ = validate(o, public_texts={})
    assert any(e.startswith("[6]") and "R001" in e for e in errors)


def test_restricted_expression_in_public_text_detected():
    errors, _ = validate(_o(), public_texts={"x.yaml": "参考阈值 M001 >= 0.8"})
    assert any(e.startswith("[6]") for e in errors)


def test_unresolved_metric_ref_detected():
    o = _o()
    o["rules"][1]["metric_refs"].append("M999")
    errors, _ = validate(o, public_texts={})
    assert any(e.startswith("[5]") and "M999" in e for e in errors)


def test_rule_conflict_without_resolution_detected():
    o = _o()
    r11 = next(r for r in o["rules"] if r["id"] == "R011")
    r11.pop("conflict_resolution")
    errors, _ = validate(o, public_texts={})
    assert any(e.startswith("[7]") and "R011" in e for e in errors)


def test_missing_owner_detected():
    o = _o()
    o["metrics"][0]["owner"] = ""
    errors, _ = validate(o, public_texts={})
    assert any(e.startswith("[4]") for e in errors)


def test_restricted_file_not_in_public():
    assert "rule_thresholds" in load_restricted()
    pub = (Path(__file__).resolve().parents[1] / "ontology" / "public")
    assert not any("t1: 0.8" in p.read_text() for p in pub.glob("*.yaml"))
