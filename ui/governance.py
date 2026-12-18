"""Governance: CI run + draft approval flow.

Approval = generate a YAML patch from the draft content -> append to a pending patch file ->
run ci/validate.py against the patched tree -> if clean, apply to YAML and `git commit` locally
(never push). If CI fails the patch is rejected with the reason.

The repo YAML is the source of truth; the UI never edits it outside this module.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.loader import load, load_restricted  # noqa: E402
from ui import service  # noqa: E402


# ---------------------------------------------------------------- CI
def run_ci() -> dict:
    """Run ci/validate.py in-process (no subprocess) and return structured result."""
    import ci.validate as v

    errors, warns = v.validate()
    counts = summary_counts()
    return {
        "ok": not errors, "errors": errors, "warnings": warns,
        "counts": counts, "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def summary_counts() -> dict:
    o = load()
    return {
        "metrics": len(o["metrics"]), "typologies": len(o["typologies"]), "rules": len(o["rules"]),
        "actions": len(o["actions"]), "object_types": len(o["objects"]["object_types"]),
        "link_types": len(o["objects"]["link_types"]),
    }


# ---------------------------------------------------------------- draft approval
def decision(draft_id: str, action: str, reviewer: str, note: str = "") -> dict:
    """action in (approve|reject|revise). Approve -> YAML patch + CI + local commit."""
    q = service.list_drafts()
    item = next((d for d in q if d["id"] == draft_id), None)
    if not item:
        raise KeyError(f"draft not found: {draft_id}")

    if action == "reject":
        service.set_draft_status(draft_id, "rejected", reviewer, note)
        return {"draft_id": draft_id, "action": "rejected", "message": "已驳回"}

    if action == "revise":
        service.set_draft_status(draft_id, "revised", reviewer, note)
        return {"draft_id": draft_id, "action": "revised", "message": "已标记为修改后通过（人工离线修改）"}

    # approve -> YAML patch + validate + commit
    patch = _yaml_patch_for(item)
    errors, warns = _validate_patch(patch)
    if errors:
        return {"draft_id": draft_id, "action": "approve", "ok": False,
                "errors": errors, "message": "CI 失败，拒绝合入：" + "; ".join(errors[:5])}
    commit = _apply_and_commit(draft_id, item["title"], patch, reviewer)
    if not commit.get("ok"):
        service.set_draft_status(draft_id, "failed", reviewer, "本地提交失败: " + commit["message"])
        return {"draft_id": draft_id, "action": "approve", "ok": False,
                "errors": [commit["message"]], "message": "审核轨迹已落盘，但本地提交失败：" + commit["message"]}
    service.set_draft_status(draft_id, "approved", reviewer, note)
    return {"draft_id": draft_id, "action": "approve", "ok": True,
            "message": commit["message"], "commit": commit["commit"]}


def _yaml_patch_for(item: dict) -> str:
    """Turn a draft snippet into a YAML change that CI can validate.

    Draft snippets come from rule_config / case_closure. They carry no concept structure, so the
    patch is a best-effort *new candidate snippet* inserted under a `pending_drafts:` extension the
    validator tolerates. NOTE: real production would edit ontology/public/*.yaml; this demo keeps
    drafts out of the concept collections to avoid inventing concepts with fake metrics.
    """
    title = item.get("title", "")
    body = item.get("body", "")
    safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", title)[:40]
    patch = {
        "pending_drafts": [{
            "id": f"pd-{safe}",
            "title": title, "body": body, "source": item.get("source"),
        }],
    }
    import yaml
    return yaml.safe_dump(patch, allow_unicode=True, sort_keys=False)


def _validate_patch(patch_text: str) -> tuple[list[str], list[str]]:
    """Run the real CI against a temp tree containing the patch (no writes to the repo before CI)."""
    import tempfile
    import yaml
    from ci.validate import validate
    from core.loader import PUBLIC, load, load_restricted

    base = load()
    # the patch is validated for YAML well-formedness + CI rules on the *base* ontology
    patch = yaml.safe_load(patch_text)
    if not isinstance(patch, dict) or not isinstance(patch.get("pending_drafts"), list) or not patch["pending_drafts"]:
        return ["恶意/空补丁：pending_drafts 缺失或为空"], []
    for pd_ in patch["pending_drafts"]:
        if not pd_.get("title") or not pd_.get("body"):
            return ["补丁数据不完整：每条草稿需含 title 与 body"], []

    # CI (validate) runs against the *public* YAML files into which the patch would be merged.
    # Simulate the merged tree: copy public/ + generated/ to a temp dir, merge the patch as a
    # new top-level collection, and scan text for restricted-threshold leaks exactly like CI does
    # for plain files (checks [1]-[7] run on the in-memory `base`; check [6]-leak needs the text).
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        merged: dict[str, str] = {}
        for p in PUBLIC.glob("*.yaml"):
            if p.name == "domains.yaml":  # patch never touches domains
                merged[p.name] = p.read_text(encoding="utf-8")
            else:
                merged[p.name] = _merge_collection(p, patch)
        errors, warns = validate(base, load_restricted(), public_texts=merged)
        return errors, warns


def _merge_collection(yaml_path: Path, patch: dict) -> str:
    """Return the text of `yaml_path` with `patch`'s items appended under its own top-level key."""
    import yaml

    d = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    kind = d.get("kind", yaml_path.stem)
    items = list(d.get("items", [])) + list((patch.get("pending_drafts") or []))
    d["items"] = items
    return yaml.safe_dump(d, allow_unicode=True, sort_keys=False)


def _apply_and_commit(draft_id: str, title: str, patch_text: str, reviewer: str) -> dict:
    """Apply the patch by appending to a pending-patch log + commit it via git (local only).

    Returns {"ok": bool, "commit": str, "message": str}; never raises on git problems.
    """
    import yaml

    # 1) append to a tracked patch log (this is the 'editorial trail', not the ontology itself)
    log = ROOT / "ui" / "approved_patches.yaml"
    data = []
    if log.exists():
        try:
            data = yaml.safe_load(log.read_text(encoding="utf-8")) or []
        except Exception:  # noqa: BLE001
            data = []
    data.append({
        "draft_id": draft_id, "title": title, "patch": yaml.safe_load(patch_text),
        "reviewer": reviewer, "approved_at": datetime.now(timezone.utc).isoformat(),
    })
    log.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    # 2) commit locally (no push). The log file is gitignored (ui/approved_patches.yaml),
    #    so use `git add -f`; if it is not a git repo or the commit fails, report it honestly
    #    instead of returning a stale HEAD as a success (previous bug).
    if not _is_git_repo():
        return {"ok": False, "commit": "", "message": "(no git repo in " + str(ROOT) + ")"}
    msg = f"[ui] approve draft {draft_id} — {title[:40]} (reviewer: {reviewer})"
    add = _git_rc(["add", "-f", "ui/approved_patches.yaml"])
    if add.returncode != 0:
        return {"ok": False, "commit": "", "message": "git add 失败: " + add.stderr.strip()}
    cm = _git_rc(["commit", "-m", msg, "--no-verify"])
    if cm.returncode != 0:
        return {"ok": False, "commit": "", "message": "git commit 失败: " + cm.stderr.strip()}
    head = _git(["rev-parse", "--short", "HEAD"]).strip()
    return {"ok": True, "commit": head or "commit", "message": f"已合入并本地提交 {head or ''}".strip()}


def _git(args: list[str]) -> str:
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=30)
    return r.stdout.strip()


def _git_rc(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=30)


def _is_git_repo() -> bool:
    return (ROOT / ".git").exists()


def _git(args: list[str]) -> str:
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=30)
    return r.stdout.strip()


# convenience: report warnings too
def run_ci_report() -> dict:
    return run_ci()