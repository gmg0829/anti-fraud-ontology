"""DuckDB access + metric execution. Numbers always come from SQL, never from an LLM."""
from __future__ import annotations

from pathlib import Path

import duckdb

from core.loader import load

DB = Path(__file__).resolve().parents[1] / "warehouse" / "antifraud.duckdb"


def connect(read_only=True):
    return duckdb.connect(str(DB), read_only=read_only)


def metric_values(mid: str, con=None) -> dict:
    """Return {entity_key: value} for a metric by running its ontology SQL."""
    m = load()["by_id"][mid]
    con = con or connect()
    rows = con.execute(m["sql"]).fetchall()
    return {r[0]: r[1] for r in rows}


def run_sql(sql: str, con=None):
    con = con or connect()
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return cols, cur.fetchall()
