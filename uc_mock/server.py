"""uc_mock — a small FastAPI stand-in for the Unity Catalog OSS ontology API (branch `ontology`).

Implements only the subset this repo uses, with the same paths and JSON shapes as upstream
api/all.yaml + the MCP endpoint (JSON-RPC 2.0 over HTTP POST):
  /api/2.1/unity-catalog/{catalogs,schemas,tables,.../tags/...,metastore_summary}
  /api/2.1/unity-catalog/domains[/{id}]
  /api/2.1/unity-catalog/knowledge/pages[/{id}[/asset-link-categories/{cat}/asset-links]]
  /api/2.1/unity-catalog/knowledge/sources[/{id}[/runs[/{run}/finish]|/merge]], /knowledge/snippets, /knowledge/export
  /api/2.1/unity-catalog/mcp/ontology  tools: ontology_search, ontology_get_asset_info,
      ontology_list_domains, ontology_create_page, ontology_submit_feedback
NOT implemented: authorization/grants, request_id idempotency, fail-safe share, pagination tokens.
State is in memory and persisted to uc_mock/state.json.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

BASE = "/api/2.1/unity-catalog"
STATE = Path(__file__).with_name("state.json")
app = FastAPI(title="uc_mock")
METASTORE = "00000000-0000-4000-8000-000000000001"


def now():
    return datetime.now(timezone.utc).isoformat()


def _load():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"catalogs": {}, "schemas": {}, "tables": {}, "tags": [], "domains": {}, "pages": {}, "links": {},
            "sources": {}, "runs": {}, "snippets": {}, "feedback": []}


S = _load()


def save():
    STATE.write_text(json.dumps(S, ensure_ascii=False))


def err(status, code, msg):
    return JSONResponse({"error_code": code, "message": msg}, status_code=status)


# ------------------------------------------------------------------ core catalog
@app.get(BASE + "/metastore_summary")
def metastore():
    return {"metastore_id": METASTORE}


@app.post(BASE + "/catalogs")
async def create_catalog(req: Request):
    b = await req.json()
    if b["name"] in S["catalogs"]:
        return err(409, "ALREADY_EXISTS", "catalog exists")
    S["catalogs"][b["name"]] = {**b, "id": str(uuid.uuid4())}
    save()
    return S["catalogs"][b["name"]]


@app.post(BASE + "/schemas")
async def create_schema(req: Request):
    b = await req.json()
    full = f"{b['catalog_name']}.{b['name']}"
    if full in S["schemas"]:
        return err(409, "ALREADY_EXISTS", "schema exists")
    S["schemas"][full] = {**b, "full_name": full}
    save()
    return S["schemas"][full]


@app.post(BASE + "/tables")
async def create_table(req: Request):
    b = await req.json()
    full = f"{b['catalog_name']}.{b['schema_name']}.{b['name']}"
    if full in S["tables"]:
        return err(409, "ALREADY_EXISTS", "table exists")
    S["tables"][full] = {**b, "full_name": full, "table_id": str(uuid.uuid4())}
    save()
    return S["tables"][full]


@app.get(BASE + "/tables/{full}")
def get_table(full: str):
    return S["tables"].get(full) or err(404, "NOT_FOUND", f"Table not found: {full}")


@app.put(BASE + "/{kind}/{full}/tags/{key}")
def set_tag(kind: str, full: str, key: str):
    S["tags"] = [t for t in S["tags"] if not (t["full"] == full and t["key"] == key)] + [{"kind": kind, "full": full, "key": key}]
    save()
    return {"tag_key": key}


def table_domains(full: str) -> list[str]:
    parts = full.split(".")
    scopes = {full, ".".join(parts[:2]), parts[0]}
    keys = {t["key"] for t in S["tags"] if t["full"] in scopes}
    return [f"domains/{d['domain_id']}" for d in S["domains"].values() if d["tag_key"] in keys]


# ------------------------------------------------------------------ domains
@app.post(BASE + "/domains")
async def create_domain(req: Request, domain_id: str | None = None):
    b = await req.json()
    did = domain_id or str(uuid.uuid4())
    if did in S["domains"]:
        return err(409, "ALREADY_EXISTS", "domain exists")
    if any(d["tag_key"] == b["tag_key"] for d in S["domains"].values()):
        return err(409, "ALREADY_EXISTS", "tag_key in use")
    S["domains"][did] = {"name": f"domains/{did}", "domain_id": did, "tag_key": b["tag_key"], "effective_draft": b.get("draft", False),
                         "subtitle": b.get("subtitle"), "description": b.get("description"), "create_time": now(), "update_time": now()}
    save()
    return S["domains"][did]


@app.get(BASE + "/domains")
def list_domains():
    return {"domains": list(S["domains"].values()), "next_page_token": None}


@app.get(BASE + "/domains/{did}")
def get_domain(did: str):
    return S["domains"].get(did) or err(404, "NOT_FOUND", "domain not found")


# ------------------------------------------------------------------ pages
TYPED = {"PROPERTY": {"datatype", "applies_to", "data_mapping", "column"},
         "RELATIONSHIP": {"origin", "destination", "cardinality", "axioms"}}


def _validate_page(p):
    if not p.get("domain") or not p.get("display_name"):
        return "domain and display_name are required"
    if p["domain"].removeprefix("domains/") not in S["domains"]:
        return f"domain not found: {p['domain']}"
    t = p.get("page_type", "DEFAULT")
    for typ, fields in TYPED.items():
        if t != typ and fields & set(k for k, v in p.items() if v is not None):
            return f"typed field not allowed on {t}"
    if t == "CLASS" and not (p.get("description") or "").strip():
        return "a CLASS page requires a description"
    if t == "PROPERTY" and not (p.get("datatype") and p.get("applies_to")):
        return "PROPERTY requires datatype and applies_to"
    if t == "RELATIONSHIP" and not (p.get("origin") and p.get("destination")):
        return "RELATIONSHIP requires origin and destination"
    if p.get("data_mapping") and p["data_mapping"]["asset_id"] not in S["tables"]:
        return "data_mapping table not found"
    if p.get("state") == "PUBLISHED":
        for q in S["pages"].values():
            if (q["domain"] == p["domain"] and q["display_name"] == p["display_name"] and q["state"] == "PUBLISHED"
                    and q.get("page_type", "DEFAULT") in ("DEFAULT", "CLASS") and t in ("DEFAULT", "CLASS") and q["name"] != p.get("name")):
                return "display_name must be unique among published pages in the domain"
    return None


@app.post(BASE + "/knowledge/pages")
async def create_page(req: Request):
    b = await req.json()
    pid = str(uuid.uuid4())
    p = {"state": "DRAFT", "page_type": "DEFAULT", "owner_ids": ["mock-user@example.com"], **b, "name": f"pages/{pid}",
         "create_time": now(), "update_time": now()}
    if e := _validate_page(p):
        return err(400, "INVALID_ARGUMENT", e)
    S["pages"][pid] = p
    save()
    return p


def _parse_filter(f: str | None) -> dict:
    return dict(re.findall(r'(\w+)\s*=\s*"((?:[^"\\]|\\.)*)"', f or ""))


@app.get(BASE + "/knowledge/pages")
def list_pages(filter: str | None = None):
    cond = _parse_filter(filter)
    out = [{k: v for k, v in p.items() if k != "body"} for p in S["pages"].values()
           if all(str(p.get(k, "")) == v for k, v in cond.items())]
    return {"pages": out, "next_page_token": None}


@app.get(BASE + "/knowledge/pages/{pid}")
def get_page(pid: str):
    return S["pages"].get(pid) or err(404, "NOT_FOUND", "page not found")


@app.patch(BASE + "/knowledge/pages/{pid}")
async def update_page(pid: str, update_mask: str, req: Request):
    if pid not in S["pages"]:
        return err(404, "NOT_FOUND", "page not found")
    b = await req.json()
    p = dict(S["pages"][pid])
    for f in update_mask.split(","):
        if f == "page_type":
            return err(400, "INVALID_ARGUMENT", "page_type is immutable")
        p[f] = b.get(f)
    p["update_time"] = now()
    if e := _validate_page(p):
        return err(400, "INVALID_ARGUMENT", e)
    S["pages"][pid] = p
    save()
    return p


@app.delete(BASE + "/knowledge/pages/{pid}")
def delete_page(pid: str):
    S["pages"].pop(pid, None)
    S["links"].pop(pid, None)
    save()
    return {}


@app.post(BASE + "/knowledge/pages/{pid}/asset-link-categories/{cat}/asset-links")
async def add_link(pid: str, cat: str, req: Request):
    b = await req.json()
    if b["asset_type"] == "ASSET_TYPE_UC_TABLE" and b["asset_id"] not in S["tables"]:
        return err(404, "NOT_FOUND", "table not found")
    link = {"category": cat, **b, "name": str(uuid.uuid4())}
    S["links"].setdefault(pid, []).append(link)
    save()
    return link


@app.get(BASE + "/knowledge/pages/{pid}/asset-link-categories/{cat}/asset-links")
def list_links(pid: str, cat: str):
    return {"asset_links": [l for l in S["links"].get(pid, []) if l["category"] == cat], "next_page_token": None}


# ------------------------------------------------------------------ sources / snippets
@app.post(BASE + "/knowledge/sources")
async def create_source(req: Request):
    b = await req.json()
    sid = str(uuid.uuid4())
    S["sources"][sid] = {"name": f"sources/{sid}", "display_name": b["display_name"], "max_merge_items": 100}
    save()
    return S["sources"][sid]


@app.get(BASE + "/knowledge/sources")
def list_sources():
    return {"sources": list(S["sources"].values()), "next_page_token": None}


@app.get(BASE + "/knowledge/sources/{sid}")
def get_source(sid: str):
    return S["sources"].get(sid) or err(404, "NOT_FOUND", "source not found")


@app.post(BASE + "/knowledge/sources/{sid}/runs")
def start_run(sid: str):
    rid = str(uuid.uuid4())
    S["runs"][rid] = {"run_id": rid, "source": sid, "seen": [], "state": "RUNNING"}
    return {"run_id": rid, "name": f"sources/{sid}/runs/{rid}", "state": "RUNNING"}


@app.post(BASE + "/knowledge/sources/{sid}/merge")
async def merge(sid: str, req: Request):
    b = await req.json()
    run = S["runs"][b["run_id"]]
    results = []
    for it in b["items"]:
        key = f"{sid}:{it['external_id']}"
        sn = it["snippet"]
        for l in sn.get("asset_links") or []:
            if l["asset_type"] == "ASSET_TYPE_UC_TABLE" and l["asset_id"] not in S["tables"]:
                results.append({"external_id": it["external_id"], "outcome": "FAILED", "message": "table NOT_FOUND"})
                break
        else:
            old = S["snippets"].get(key)
            new = {"name": old["name"] if old else f"snippets/{uuid.uuid4()}", "source": f"sources/{sid}",
                   "external_id": it["external_id"], "source_update_time": it.get("source_update_time"), **sn}
            outcome = "CREATED" if not old else ("UNCHANGED" if {k: old.get(k) for k in sn} == sn else "REPLACED")
            S["snippets"][key] = new
            run["seen"].append(key)
            results.append({"external_id": it["external_id"], "outcome": outcome})
    save()
    return {"results": results}


@app.post(BASE + "/knowledge/sources/{sid}/runs/{rid}/finish")
def finish(sid: str, rid: str, force: str = "false"):
    run = S["runs"].pop(rid)
    for key in [k for k in S["snippets"] if k.startswith(sid + ":") and k not in run["seen"]]:
        del S["snippets"][key]
    save()
    return {"run_id": rid, "state": "FINISHED"}


@app.get(BASE + "/knowledge/snippets")
def list_snippets(filter: str | None = None):
    return {"snippets": list(S["snippets"].values()), "next_page_token": None}


@app.get(BASE + "/knowledge/export")
def export(format: str = "TURTLE"):
    lines = ["@prefix uc: <urn:uc:> .", "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
             "@prefix owl: <http://www.w3.org/2002/07/owl#> ."]
    typ = {"CLASS": "owl:Class", "PROPERTY": "owl:DatatypeProperty", "RELATIONSHIP": "owl:ObjectProperty", "DEFAULT": "uc:Page"}
    for pid, p in S["pages"].items():
        lbl = json.dumps(p["display_name"], ensure_ascii=False)
        lines.append(f"<urn:uc:page:{pid}> a {typ[p.get('page_type', 'DEFAULT')]} ; rdfs:label {lbl} ; uc:domain \"{p['domain']}\" .")
    lines.append("[] a uc:ExportPage .")
    return PlainTextResponse("\n".join(lines) + "\n")


# ------------------------------------------------------------------ MCP
def _page_domains(p):
    return [p["domain"]]


def _snip_domains(s):
    out = set()
    for l in s.get("asset_links") or []:
        if l["asset_type"] == "ASSET_TYPE_UC_TABLE":
            out.update(table_domains(l["asset_id"]))
    return sorted(out)


def search(q: str, n: int):
    terms = [t.lower() for t in q.split() if t]
    rows = []
    for p in S["pages"].values():
        hay = " ".join([p["display_name"], p.get("description") or "", p.get("body") or "", " ".join(p.get("synonyms") or [])]).lower()
        if terms and all(t in hay for t in terms):
            score = sum(3 if t in p["display_name"].lower() else 1 for t in terms) + (1 if p["state"] == "PUBLISHED" else 0)
            rows.append((score, {"kind": "page", "id": p["name"], "title": p["display_name"],
                                 "domains": _page_domains(p), "description": p.get("description"), "synonyms": p.get("synonyms") or []}))
    for s in S["snippets"].values():
        hay = " ".join([s["display_name"], s.get("body") or "", " ".join(s.get("synonyms") or [])]).lower()
        if terms and all(t in hay for t in terms):
            rows.append((sum(2 if t in s["display_name"].lower() else 1 for t in terms),
                         {"kind": "snippet", "id": s["name"], "title": s["display_name"], "domains": _snip_domains(s),
                          "body": s.get("body"), "synonyms": s.get("synonyms") or [], "links": s.get("asset_links") or [],
                          "source_update_time": s.get("source_update_time")}))
    rows.sort(key=lambda r: (-r[0], r[1]["title"]))
    return {"results": [dict(r, rank=i + 1) for i, (_, r) in enumerate(rows[:n])], "partial": False}


def call_tool(name: str, a: dict):
    if name == "ontology_search":
        return search(a["search_query"], a.get("max_results", 5))
    if name == "ontology_list_domains":
        return {"domains": [{"id": d["name"], "tag_key": d["tag_key"], "subtitle": d.get("subtitle"), "description": d.get("description")}
                            for d in S["domains"].values()]}
    if name == "ontology_get_asset_info":
        if a["asset_type"] == "knowledge_page":
            pid = a["asset_id"].removeprefix("pages/")
            p = S["pages"].get(pid)
            if not p:
                raise KeyError("page not found")
            return {**p, "asset_links": S["links"].get(pid, [])}
        if a["asset_type"] == "table":
            t = S["tables"][a["asset_id"]]
            return {"name": t["full_name"], "columns": [{"name": c["name"], "type": c["type_text"]} for c in t["columns"]],
                    "domains": table_domains(t["full_name"]), "tags": []}
        raise KeyError("unsupported asset_type in mock")
    if name == "ontology_create_page":
        pid = str(uuid.uuid4())
        dom = a["domain"] if a["domain"].startswith("domains/") else f"domains/{a['domain']}"
        S["pages"][pid] = {"name": f"pages/{pid}", "domain": dom, "display_name": a["title"], "body": a["content"],
                           "description": a.get("description"), "synonyms": a.get("synonyms") or [], "state": "DRAFT",
                           "page_type": "DEFAULT", "create_time": now(), "update_time": now()}
        save()
        return {"name": f"pages/{pid}", "state": "DRAFT", "asset_link_errors": []}
    if name == "ontology_submit_feedback":
        S["feedback"].append(a)  # upstream logs and stores nothing; the mock keeps it for inspection
        save()
        return {"accepted": True}
    raise KeyError(f"unknown tool {name}")


TOOLS = ["ontology_search", "ontology_get_asset_info", "ontology_list_domains", "ontology_create_page", "ontology_submit_feedback"]


@app.post(BASE + "/mcp/ontology")
async def mcp(req: Request):
    m = await req.json()
    mid, method = m.get("id"), m.get("method")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                                         "serverInfo": {"name": "uc_mock-ontology", "version": "0.1"}}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [{"name": t, "inputSchema": {"type": "object"}} for t in TOOLS]}}
    if method == "tools/call":
        p = m["params"]
        try:
            content = call_tool(p["name"], p.get("arguments") or {})
            return {"jsonrpc": "2.0", "id": mid, "result": {"structuredContent": content,
                                                             "content": [{"type": "text", "text": json.dumps(content, ensure_ascii=False)}]}}
        except Exception as e:  # noqa: BLE001
            return {"jsonrpc": "2.0", "id": mid, "result": {"isError": True, "content": [{"type": "text", "text": str(e)}]}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}}
