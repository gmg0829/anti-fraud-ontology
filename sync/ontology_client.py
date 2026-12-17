"""Adapter layer — the ONLY module that talks to an ontology backend.

The Git YAML ontology is the source of truth; backends are compile targets.

Backends
  UC_BACKEND=real  -> open-source Unity Catalog (ontology branch) at UC_URI (default http://localhost:8080)
  UC_BACKEND=mock  -> uc_mock FastAPI server (same REST + MCP shapes) at UC_URI (default http://localhost:8090)
  (future) UC_BACKEND=openspg -> OpenSPGBackend (stub below)

Both UC variants go through the upstream Python `KnowledgeClient` (REST) and the MCP
Streamable-HTTP endpoint /api/2.1/unity-catalog/mcp/ontology (JSON-RPC 2.0 POST).

Role handling: UC OSS hides a *snippet* from callers who cannot read every table it links.
With UC authorization off (as in this demo) everyone could read it, so the adapter ALSO
enforces the `strategy_team` rule client-side for content linked to RESTRICTED_TABLES.
"""
from __future__ import annotations

import itertools
import json
import os
import re
from abc import ABC, abstractmethod
from pathlib import Path

import httpx

# Local backends must never go through a corporate/sandbox HTTP proxy.
for _k in ("NO_PROXY", "no_proxy"):
    os.environ[_k] = ",".join(filter(None, [os.environ.get(_k), "localhost", "127.0.0.1"]))

from ranking import authority_score

ROOT = Path(__file__).resolve().parents[1]
CATALOG, SCHEMA, RSCHEMA = "antifraud", "dw", "restricted"
RESTRICTED_TABLES = {f"{CATALOG}.{RSCHEMA}.rule_thresholds", f"{CATALOG}.{RSCHEMA}.watchlists"}
RESTRICTED_MARK = "[受限]"
FEEDBACK_LOG = ROOT / "sync" / "feedback_log.jsonl"
MCP_PATH = "/api/2.1/unity-catalog/mcp/ontology"

# Chinese synonym table used to expand search terms (query side). Canonical term first.
SYNONYMS: list[list[str]] = [
    ["快进快出", "过账快", "资金快速过渡", "即进即出", "资金过渡", "过渡户"],
    ["中转卡", "跑分", "卡农", "出租出借银行卡", "两卡", "资金过渡账户"],
    ["新开户", "新开账户", "新户", "新开卡", "新客"],
    ["夜间交易", "深夜交易", "凌晨交易", "夜间"],
    ["误报率", "误杀率", "假阳性率", "FP率"],
    ["远程控制", "屏幕共享", "远程协助", "远控", "共享屏幕"],
    ["冒充客服", "假客服", "注销会员", "退款诈骗"],
    ["刷单返利", "刷单", "做任务", "兼职刷单", "返利"],
    ["杀猪盘", "虚假投资", "投资理财诈骗", "婚恋交友投资"],
    ["冒充公检法", "冒充公安", "冒充警察", "安全账户"],
    ["止付", "紧急止付", "冻结"],
    ["拦截", "交易拦截", "阻断"],
    ["加强验证", "加验", "二次验证", "增强认证"],
    ["延迟到账", "延时到账", "暂缓入账"],
    ["电话核实", "外呼核实", "人工核实", "回访"],
    ["共用设备", "一机多号", "设备关联", "设备聚集"],
    ["共用IP", "同IP", "IP关联"],
    ["入账交易对手", "入账对手", "多对一入账", "资金归集"],
    ["名单", "黑名单", "涉诈名单", "灰名单"],
    ["损失金额", "被骗金额", "涉案损失"],
    ["递增转账", "逐笔加码", "金额递增", "加码"],
    ["团伙", "犯罪网络", "关联网络"],
    ["解析实体", "实体解析", "同一自然人"],
]


def expand(term: str) -> list[str]:
    for group in SYNONYMS:
        if term in group or any(g in term for g in group if len(g) >= 2 and g == term):
            return group
    return [term]


def canonical_terms(text: str) -> list[str]:
    """Find every synonym-table term contained in free text; return canonical terms."""
    found = []
    for group in SYNONYMS:
        if any(g in text for g in group):
            found.append(group[0])
    return found


class OntologyBackend(ABC):
    """Backend-neutral interface used by sync/push.py, connectors, agent and eval."""

    name = "abstract"

    @abstractmethod
    def ensure_domain(self, domain: dict) -> str: ...

    @abstractmethod
    def register_tables(self, tables: dict[str, list[tuple[str, str]]], parquet_dir: Path) -> None: ...

    @abstractmethod
    def set_meta(self, name: str, meta: dict):
        self.state.setdefault("meta", {})[name] = meta
        self._save_state()

    def upsert_page(self, key: str, page: dict, links: list[dict] | None = None) -> str: ...

    @abstractmethod
    def sync_snippets(self, source_name: str, connector, force: bool = False) -> dict: ...

    @abstractmethod
    def search(self, query: str, role: str = "analyst", max_results: int = 5) -> list[dict]: ...

    @abstractmethod
    def get_page(self, page_id: str) -> dict: ...

    @abstractmethod
    def submit_feedback(self, question: str, query: str, citations: list[dict], outcome: str) -> dict: ...

    @abstractmethod
    def create_draft(self, title: str, content: str, domain: str, synonyms=None) -> dict: ...

    @abstractmethod
    def export_turtle(self) -> str: ...


class UCBackend(OntologyBackend):
    """Unity Catalog OSS ontology (real) or uc_mock (same wire format)."""

    def __init__(self, uri: str, token: str | None = None, flavor: str = "real"):
        from unitycatalog.knowledge.client import KnowledgeClient  # upstream package

        self.name = f"uc-{flavor}"
        self.uri = uri.rstrip("/")
        self.kc = KnowledgeClient(self.uri, token, max_retries=1)
        self.http = httpx.Client(timeout=60, headers={"Authorization": f"Bearer {token}"} if token else {})
        self._ids = itertools.count(1)
        self.state_file = state_file(flavor)
        self.state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {"pages": {}, "meta": {}}

    # ---------------- helpers
    def _save_state(self):
        self.state_file.write_text(json.dumps(self.state, ensure_ascii=False, indent=1))

    def _exists(self, e) -> bool:
        return getattr(e, "status", None) == 409 or "ALREADY_EXISTS" in str(getattr(e, "error_code", ""))

    def mcp(self, tool: str, args: dict) -> dict:
        body = {"jsonrpc": "2.0", "id": next(self._ids), "method": "tools/call", "params": {"name": tool, "arguments": args}}
        r = self.http.post(self.uri + MCP_PATH, json=body, headers={"Accept": "application/json, text/event-stream"})
        r.raise_for_status()
        res = r.json()
        if "error" in res:
            raise RuntimeError(res["error"])
        result = res["result"]
        if result.get("isError"):
            raise RuntimeError(result["content"][0]["text"])
        return result.get("structuredContent") or json.loads(result["content"][0]["text"])

    # ---------------- write side
    def ensure_domain(self, d: dict) -> str:
        from unitycatalog.knowledge.errors import KnowledgeApiError
        try:
            self.kc.create_domain(d["id"], tag_key=d["tag_key"], description=d["description"], subtitle=d["subtitle"])
        except KnowledgeApiError as e:
            if not self._exists(e):
                raise
        return f"domains/{d['id']}"

    def register_tables(self, tables, parquet_dir):
        """Register warehouse tables as EXTERNAL PARQUET UC tables so CLASS pages can DATA_MAP to them."""
        from unitycatalog.knowledge.errors import KnowledgeApiError
        for fn, args in [(self.kc.create_catalog, (CATALOG,)), (self.kc.create_schema, (CATALOG, SCHEMA)),
                         (self.kc.create_schema, (CATALOG, RSCHEMA))]:
            try:
                fn(*args, comment="合成反欺诈数仓 (synthetic)")
            except KnowledgeApiError as e:
                if not self._exists(e):
                    raise
        tmap = {"VARCHAR": ("STRING", "string"), "BIGINT": ("LONG", "long"), "INTEGER": ("INT", "integer"),
                "DOUBLE": ("DOUBLE", "double"), "BOOLEAN": ("BOOLEAN", "boolean"), "DATE": ("DATE", "date"),
                "TIMESTAMP": ("TIMESTAMP", "timestamp")}
        for full, cols in tables.items():
            cat, sch, name = full.split(".")
            try:
                self.kc.get_table(full)
                continue
            except KnowledgeApiError as e:
                if e.status != 404:
                    raise
            columns = []
            for pos, (c, t) in enumerate(cols):
                tn, js = tmap.get(t.upper().split("(")[0], ("STRING", "string"))
                columns.append({"name": c, "type_name": tn, "type_text": js, "position": pos, "nullable": True,
                                "type_json": json.dumps({"name": c, "type": js, "nullable": True, "metadata": {}})})
            self.kc.create_table({"name": name, "catalog_name": cat, "schema_name": sch, "table_type": "EXTERNAL",
                                  "data_source_format": "PARQUET",
                                  "storage_location": (parquet_dir / f"{name}.parquet").resolve().as_uri(),
                                  "columns": columns})

    def set_tag(self, securable: str, full: str, key: str):
        self.kc.set_tag(securable, full, key)

    def set_meta(self, name: str, meta: dict):
        self.state.setdefault("meta", {})[name] = meta
        self._save_state()

    def upsert_page(self, key: str, page: dict, links: list[dict] | None = None) -> str:
        """Create or update a page; `key` is our stable concept key (e.g. 'metric:M001')."""
        from unitycatalog.knowledge.errors import KnowledgeApiError
        name = self.state["pages"].get(key)
        if name:
            try:
                self.kc.get_page(name)
                fields = {k: page[k] for k in ("display_name", "body", "synonyms", "description", "state") if k in page}
                self.kc.update_page(name, fields)
                return name
            except KnowledgeApiError as e:
                if e.status != 404:
                    raise
        p = dict(page)
        created = self.kc.create_page(p.pop("domain"), p.pop("display_name"), **p)
        name = created["name"]
        self.state["pages"][key] = name
        self._save_state()
        for link in links or []:
            try:
                self.kc.create_page_asset_link(name, link["category"], link["asset_type"], link["asset_id"])
            except KnowledgeApiError as e:
                if not self._exists(e):
                    raise
        return name

    def sync_snippets(self, source_name, connector, force=False):
        from unitycatalog.knowledge.connectors.framework import sync
        src = next((s["name"] for s in self.kc.list_sources() if s.get("display_name") == source_name), None)
        src = src or self.kc.create_source(source_name)["name"]
        summary = sync(self.kc, src, connector, force=force)
        return {"source": src, "counts": dict(summary.counts)}

    def create_draft(self, title, content, domain, synonyms=None):
        args = {"title": title, "content": content, "domain": domain}
        if synonyms:
            args["synonyms"] = synonyms
        return self.mcp("ontology_create_page", args)

    def export_turtle(self) -> str:
        return self.kc.export_turtle()

    # ---------------- read side
    def list_concepts(self) -> list[dict]:
        """Titles/synonyms/domains of all non-typed pages the caller can list (REST, no bodies)."""
        if not hasattr(self, "_concepts"):
            self._concepts = [p for p in self.kc.list_pages() if p.get("page_type", "DEFAULT") == "DEFAULT"]
        return self._concepts

    def list_domains(self):
        return self.mcp("ontology_list_domains", {}).get("domains", [])

    def get_page(self, page_id: str) -> dict:
        return self.mcp("ontology_get_asset_info", {"asset_type": "knowledge_page", "asset_id": page_id})

    def _visible(self, row: dict, role: str) -> bool:
        if role == "strategy_team":
            return True
        restricted = any(l.get("asset_id") in RESTRICTED_TABLES for l in row.get("links") or [])
        return not restricted and RESTRICTED_MARK not in (row.get("title") or "")

    def search(self, query: str, role: str = "analyst", max_results: int = 5) -> list[dict]:
        """Synonym-expanded keyword search over MCP, filtered by role, re-ranked by authority score."""
        terms = [t for t in re.split(r"\s+", query.strip()) if t]
        variants = {" ".join(terms)}
        for i, t in enumerate(terms):
            for alt in expand(t):
                variants.add(" ".join(terms[:i] + [alt] + terms[i + 1:]))
        hits: dict[str, dict] = {}
        for v in variants:
            try:
                res = self.mcp("ontology_search", {"search_query": v, "max_results": 10})
            except Exception:  # noqa: BLE001 - one bad variant must not kill the search
                continue
            for row in res.get("results", []):
                if self._visible(row, role):
                    row.setdefault("matched_query", v)
                    hits.setdefault(row["id"], row)
        cites = citation_counts()
        meta = self.state.get("meta", {})
        for row in hits.values():
            row["meta"] = meta.get(f"pages/{row['id']}") or meta.get(row["id"]) or {}
            row["authority"] = authority_score(row, cites.get(row["id"], 0))
        return sorted(hits.values(), key=lambda r: (-r["authority"], r.get("rank", 99)))[:max_results]

    def submit_feedback(self, question, query, citations, outcome):
        cits = [{"id": c["id"], "kind": c["kind"], "rank": i + 1} for i, c in enumerate(citations)][:20]
        fb = [{"id": c["id"], "kind": c["kind"], "rating": "positive", "reason": "cited in answer"} for c in citations][:20]
        res = self.mcp("ontology_submit_feedback", {"user_question": question[:2000], "search_query": query[:1000],
                                                    "citations": cits, "feedback": fb, "outcome": outcome[:200]})
        # UC logs feedback and stores nothing, so we keep a local log for citation counts (ranking).
        with FEEDBACK_LOG.open("a", encoding="utf-8") as f:
            for c in citations:
                f.write(json.dumps({"id": c["id"], "question": question}, ensure_ascii=False) + "\n")
        return res


class OpenSPGBackend(OntologyBackend):  # pragma: no cover - placeholder for a future target
    """Future compile target. Mapping plan (not implemented):
    ObjectType -> SPG EntityType (primary_key -> id, properties -> attributes, fibo_ref -> semantic relation)
    LinkType -> SPG Relation; Metric/Rule -> SPG Concept + logical rule (KGDSL); Typology -> ConceptType w/ features.
    Snippets -> OpenSPG KAG chunks. Search -> KAG retrieval API.
    """

    name = "openspg"

    def __init__(self, *a, **k):
        raise NotImplementedError("OpenSPG adapter not implemented yet; see class docstring for the mapping plan")

    ensure_domain = register_tables = upsert_page = sync_snippets = search = get_page = None  # type: ignore
    submit_feedback = create_draft = export_turtle = None  # type: ignore


def state_file(flavor: str) -> Path:
    return ROOT / "sync" / f"state.{flavor}.json"


def citation_counts() -> dict:
    counts: dict[str, int] = {}
    if FEEDBACK_LOG.exists():
        for line in FEEDBACK_LOG.read_text(encoding="utf-8").splitlines():
            i = json.loads(line)["id"]
            counts[i] = counts.get(i, 0) + 1
    return counts


def get_backend() -> OntologyBackend:
    kind = os.environ.get("UC_BACKEND", "real")
    if kind == "openspg":
        return OpenSPGBackend()
    default = "http://localhost:8080" if kind == "real" else "http://localhost:8090"
    return UCBackend(os.environ.get("UC_URI", default), os.environ.get("UC_TOKEN"), flavor=kind)
