"""Load the YAML ontology (single source of truth). Backend-agnostic."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "ontology" / "public"
RESTRICTED = ROOT / "ontology" / "restricted"


def _y(p: Path):
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def _items(p: Path) -> list[dict]:
    """Load a `kind: ... / items:` YAML; items inherit the file-level `domain:` if any.

    (typologies/rules/actions declare `domain` once at the top of the file, not per item.)
    """
    d = _y(p)
    dom = d.get("domain")
    items = d["items"]
    if dom:
        for it in items:
            it.setdefault("domain", dom)
    return items


@lru_cache(maxsize=1)
def load() -> dict:
    o = {
        "domains": _y(PUBLIC / "domains.yaml")["items"],
        "objects": _y(PUBLIC / "object_types.yaml"),
        "metrics": _items(PUBLIC / "metrics.yaml"),
        "typologies": _items(PUBLIC / "typologies.yaml"),
        "rules": _items(PUBLIC / "rules.yaml"),
        "actions": _items(PUBLIC / "actions.yaml"),
        "policies": _items(PUBLIC / "policies.yaml"),
    }
    o["by_id"] = {c["id"]: c for k in ("metrics", "typologies", "rules", "actions", "policies") for c in o[k]}
    return o


def load_restricted() -> dict:
    return _y(RESTRICTED / "thresholds.yaml")


def concept_kind(cid: str) -> str:
    return {"M": "Metric", "T": "Typology", "R": "Rule", "A": "ActionType", "P": "Policy"}[cid[0]]
