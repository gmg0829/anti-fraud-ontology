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


@lru_cache(maxsize=1)
def load() -> dict:
    o = {
        "domains": _y(PUBLIC / "domains.yaml")["items"],
        "objects": _y(PUBLIC / "object_types.yaml"),
        "metrics": _y(PUBLIC / "metrics.yaml")["items"],
        "typologies": _y(PUBLIC / "typologies.yaml")["items"],
        "rules": _y(PUBLIC / "rules.yaml")["items"],
        "actions": _y(PUBLIC / "actions.yaml")["items"],
        "policies": _y(PUBLIC / "policies.yaml")["items"],
    }
    o["by_id"] = {c["id"]: c for k in ("metrics", "typologies", "rules", "actions", "policies") for c in o[k]}
    return o


def load_restricted() -> dict:
    return _y(RESTRICTED / "thresholds.yaml")


def concept_kind(cid: str) -> str:
    return {"M": "Metric", "T": "Typology", "R": "Rule", "A": "ActionType", "P": "Policy"}[cid[0]]
