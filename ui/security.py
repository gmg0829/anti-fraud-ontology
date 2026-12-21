"""Role resolution + restricted-value scrubbing (backend-enforced).

analyst  → threshold placeholders stay as-is; restricted values/expressions never leave this process.
strategy_team → real values are returned for restricted fields.

Every API response passes through serialize()/scrub() so the front-end can never read a value the
role is not allowed to see. Tests in tests/test_ui_api.py walk every endpoint and assert the
restricted literals never appear for analyst.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from core.loader import load_restricted

ROLES = ("analyst", "strategy_team")
RESTRICTED_MARK = "[受限]"
# CI check [6] allows public rules to use `>= 1` / `= 1` existence checks; those typology
# reference expressions are therefore NOT secrets and must not mask legitimate public logic
# (e.g. R011 `M006 >= 1`) as "[受限]".
EXISTENCE_CHECK_RE = re.compile(r"^M\d{3}(?:_[A-Z]+)?\s*(?:>=|=)\s*1$")


def resolve_role(header: str | None) -> str:
    role = (header or "analyst").strip().lower()
    return role if role in ROLES else "analyst"


def restricted_literals() -> set[str]:
    """Literals that must never appear in analyst-visible responses."""
    r = load_restricted()
    out = {v for v in r.get("typology_thresholds", {}).values()
           if isinstance(v, str) and not EXISTENCE_CHECK_RE.match(v.strip())}
    for params in r.get("rule_thresholds", {}).values():
        for k, v in params.items():
            out.add(f"{k}={v}")
            out.add(f"{k}: {v}")
            out.add(f"{k}:{v}")
    return out | {"t1=0.8", "t2=5", "t1: 0.8"}


def scrub(obj: Any, role: str, literals: set[str] | None = None) -> Any:
    """Recursively replace any restricted literal with the masked marker when role != strategy_team."""
    if role == "strategy_team":
        return obj
    lits = literals if literals is not None else restricted_literals()
    if isinstance(obj, dict):
        return {k: scrub(v, role, lits) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v, role, lits) for v in obj]
    if isinstance(obj, str):
        out = obj
        for lit in sorted(lits, key=len, reverse=True):
            if lit and lit in out:
                out = out.replace(lit, RESTRICTED_MARK)
        return out
    return obj


# ------------------------------------------------------------------ role-aware concept masks
def rule_logic(c: dict, role: str) -> str:
    """Rule logic string: placeholders `{t1}` for analyst; real values substituted for strategy_team."""
    from core.loader import load_restricted

    logic = c.get("logic", "")
    if role == "strategy_team":
        params = load_restricted().get("rule_thresholds", {}).get(c["id"], {})
        for k, v in params.items():
            logic = logic.replace("{" + k + "}", f"{v}")
    return logic


def typology_feature(f: dict, role: str) -> dict:
    """Feature with threshold_ref + resolved expression (role-aware)."""
    from core.loader import load_restricted

    ref = f.get("threshold_ref")
    expr = load_restricted().get("typology_thresholds", {}).get(ref) if ref else None
    return {
        "feature": f.get("feature"),
        "metric": f.get("metric"),
        "threshold_ref": ref,
        "threshold": expr if (role == "strategy_team" and expr) else (RESTRICTED_MARK if ref else None),
    }


def is_restricted_literal_present(text: str | None) -> bool:
    if not text:
        return False
    return any(lit in text for lit in restricted_literals())