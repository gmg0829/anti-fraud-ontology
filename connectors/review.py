"""Review queue CLI for candidate snippets.

  python -m connectors.review extract rule_config|case_closure   # connector -> queue (status=pending)
  python -m connectors.review list [--status pending]
  python -m connectors.review approve <external_id>|--all [--source rule_config]
  python -m connectors.review reject <external_id>
  python -m connectors.review sync                                # approved -> UC snippets (one source per connector)
  python -m connectors.review promote <external_id>               # snippet -> DRAFT page via MCP ontology_create_page
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from unitycatalog.knowledge.connectors.framework import Connector, SnippetItem  # noqa: E402

from connectors.case_closure import CaseClosureConnector  # noqa: E402
from connectors.rule_config import RuleConfigConnector  # noqa: E402

QUEUE = ROOT / "sync" / "review_queue.json"
CONNECTORS = {"rule_config": (RuleConfigConnector, "决策引擎规则配置"), "case_closure": (CaseClosureConnector, "案件结案记录")}


def load_q() -> dict:
    return json.loads(QUEUE.read_text(encoding="utf-8")) if QUEUE.exists() else {}


def save_q(q):
    QUEUE.write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")


class QueueConnector(Connector):
    name = "review_queue"
    description = "Approved candidates from the review queue"

    def __init__(self, items):
        self._items = items

    def items(self):
        return [SnippetItem(**i) for i in self._items]


def main(argv):
    cmd, args = argv[0], argv[1:]
    q = load_q()
    if cmd == "extract":
        name = args[0]
        n = 0
        for it in CONNECTORS[name][0]().items():
            prev = q.get(it.external_id)
            item = asdict(it)
            if not prev or prev["item"] != item:
                q[it.external_id] = {"connector": name, "status": "pending", "item": item}
                n += 1
        save_q(q)
        print(f"{name}: {n} new/changed candidates queued")
    elif cmd == "list":
        st = args[1] if len(args) > 1 and args[0] == "--status" else None
        for k, v in q.items():
            if not st or v["status"] == st:
                print(f"{v['status']:9} {k:28} {v['item']['display_name']}")
    elif cmd in ("approve", "reject"):
        status = "approved" if cmd == "approve" else "rejected"
        src = args[args.index("--source") + 1] if "--source" in args else None
        keys = [k for k, v in q.items() if v["status"] == "pending" and (not src or v["connector"] == src)] if "--all" in args else [args[0]]
        for k in keys:
            q[k]["status"] = status
        save_q(q)
        print(f"{status}: {len(keys)}")
    elif cmd == "sync":
        from sync.ontology_client import get_backend
        be = get_backend()
        for name, (_, display) in CONNECTORS.items():
            items = [v["item"] for v in q.values() if v["connector"] == name and v["status"] in ("approved", "promoted")]
            if items:
                print(name, be.sync_snippets(display, QueueConnector(items), force=True))
    elif cmd == "promote":
        from sync.ontology_client import get_backend
        v = q[args[0]]
        it = v["item"]
        res = get_backend().create_draft(it["display_name"], it["body"] or "", "telecom-fraud", it.get("synonyms"))
        v["status"], v["page"] = "promoted", res.get("name")
        save_q(q)
        print("draft page:", res)
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:] or ["help"])
