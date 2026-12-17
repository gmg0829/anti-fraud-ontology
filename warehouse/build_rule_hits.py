"""Replay decision-engine rules over ontology metrics to synthesise `rule_hits` (seeded).

Disposition: 确认欺诈 if the account is in a case or on the 涉诈账户 list, else 误报 (10% left 待定).
"""
import json
import random
import re
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd  # noqa: E402

from core.loader import load, load_restricted  # noqa: E402
from core.warehouse import connect, metric_values  # noqa: E402

rng = random.Random(7)
cfg = json.loads((Path(__file__).parent / "sources" / "decision_engine_rules.json").read_text())
th = load_restricted()["rule_thresholds"]
con = connect(read_only=False)
cache = {}
accounts = [r[0] for r in con.execute("SELECT account_id FROM accounts").fetchall()]
fraud = {r[0] for r in con.execute("SELECT account_id FROM cases UNION SELECT entity_value FROM watchlists WHERE entity_type='account'").fetchall()}
as_of = con.execute("SELECT as_of FROM meta").fetchone()[0]
rows = []
for r in cfg:
    expr = r["expression"].format(**th[r["rule_id"]])
    for mid in r["metrics"]:
        cache.setdefault(mid, metric_values(mid, con))
    py = re.sub(r"\bAND\b", "and", expr).replace(" = ", " == ")
    for a in accounts:
        env = {mid: (cache[mid].get(a) or 0) for mid in r["metrics"]}
        if eval(py, {}, env):  # noqa: S307 (trusted synthetic config)
            disp = "待定" if rng.random() < .1 else ("确认欺诈" if a in fraud else "误报")
            rows.append(dict(hit_id=f"H{len(rows) + 1:06d}", rule_id=r["rule_id"], account_id=a,
                             hit_time=as_of - timedelta(days=rng.randint(0, 29), minutes=rng.randint(0, 1400)),
                             action=r["action"], disposition=disp))
con.execute("DROP TABLE IF EXISTS rule_hits")
df = pd.DataFrame(rows)
for c in df.columns:
    df[c] = df[c].astype(object)  # pandas>=3.0 `str` dtype is not ingestible by duckdb register()
con.register("df", df)
con.execute("CREATE TABLE rule_hits AS SELECT * FROM df")
print("rule_hits:", con.execute("SELECT rule_id, COUNT(*), SUM(CASE WHEN disposition='误报' THEN 1 ELSE 0 END) FROM rule_hits GROUP BY 1 ORDER BY 1").fetchall())
