"""FastAPI app: read-only API over YAML ontology + UC/mock + DuckDB, plus static web hosting.

Run:  UC_BACKEND=mock uvicorn ui.app:app --port 8000    (or `make ui`)
Every request reads X-Role (default analyst). Restricted data is resolved only for strategy_team in
the service layer and additionally scrubbed here for analyst as a belt-and-suspenders.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SWD = ROOT / "ui" / "web" / "dist"

from core import loader  # noqa: E402
from ui import governance, security, service  # noqa: E402

app = FastAPI(title="反欺诈本体 · 管理与问答界面", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _role(x_role: str | None) -> str:
    return security.resolve_role(x_role)


def _scrub(payload, role: str):
    return security.scrub(payload, role)


# ---------------------------------------------------------------- overview
@app.get("/api/domains")
def api_domains(x_role: str | None = Header(default=None)):
    role = _role(x_role)
    return _scrub(service.domain_cards(), role)


@app.get("/api/overview")
def api_overview(x_role: str | None = Header(default=None)):
    role = _role(x_role)
    return _scrub({
        "domains": service.domain_cards(),
        "health": service.health_metrics(),
        "recent_changes": service.recent_changes(10),
    }, role)


# ---------------------------------------------------------------- concepts
@app.get("/api/concepts")
def api_concepts(type: str | None = Query(default=None),
                 domain: str | None = Query(default=None),
                 q: str | None = Query(default=None),
                 asof: str | None = Query(default=None),
                 x_role: str | None = Header(default=None)):
    role = _role(x_role)
    return _scrub(service.list_concepts(type, domain, q, asof), role)


# NOTE: /api/concepts/by-page must be declared BEFORE /api/concepts/{cid},
# otherwise FastAPI matches "by-page" as a concept id and this endpoint 404s.
@app.get("/api/concepts/by-page")
def api_concept_by_page(page: str = Query(...),
                        x_role: str | None = Header(default=None)):
    """Map a backend page id (from a citation) back to a concept id for navigation."""
    role = _role(x_role)
    key = page.removeprefix("pages/")
    try:
        from sync.ontology_client import get_backend
        be = get_backend()
        state = getattr(be, "state", {})
        pages = state.get("pages", {}) if isinstance(state, dict) else {}
    except Exception:  # noqa: BLE001
        pages = {}
    for k, v in pages.items():
        if v == page or v == key:
            cid = k.split(":", 1)[1] if ":" in k else k
            kind = k.split(":", 1)[0] if ":" in k else "concept"
            return _scrub({"concept_id": cid, "kind": kind, "key": k}, role)
    # fall back: try object types / concepts by scanning ids
    return _scrub({"concept_id": None, "kind": None, "key": None}, role)


@app.get("/api/concepts/{cid}")
def api_concept(cid: str, asof: str | None = Query(default=None),
                x_role: str | None = Header(default=None)):
    role = _role(x_role)
    c = service.get_concept(cid, role, asof)
    if not c:
        raise HTTPException(404, f"concept not found: {cid}")
    return _scrub(c, role)


@app.post("/api/metrics/{mid}/run")
def api_metric_run(mid: str, limit: int = Query(default=20, le=200),
                   x_role: str | None = Header(default=None)):
    role = _role(x_role)
    try:
        # run happens on read-only DuckDB; only strategy/analyst may see the (non-restricted) SQL anyway
        result = service.run_metric(mid, limit=limit)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except Exception as e:  # noqa: BLE001 - SQL errors surface to the UI
        raise HTTPException(422, f"metric run failed: {e}")
    return _scrub(result, role)


# ---------------------------------------------------------------- graph
@app.get("/api/graph")
def api_graph(domain: str | None = Query(default=None),
              types: str | None = Query(default=None),
              x_role: str | None = Header(default=None)):
    role = _role(x_role)
    tlist = [t for t in (types or "").split(",") if t] or None
    return _scrub(service.build_graph(domain, tlist), role)


# ---------------------------------------------------------------- network (entity resolution + rings)
@app.get("/api/network/summary")
def api_network_summary(x_role: str | None = Header(default=None)):
    role = _role(x_role)
    return _scrub(service.network_summary(), role)


@app.get("/api/network/rings")
def api_network_rings(x_role: str | None = Header(default=None)):
    role = _role(x_role)
    return _scrub(service.list_rings(), role)


@app.get("/api/network/rings/{ring_id}")
def api_network_ring(ring_id: str, x_role: str | None = Header(default=None)):
    role = _role(x_role)
    ring = service.get_ring(ring_id)
    if not ring:
        raise HTTPException(404, f"ring not found: {ring_id}")
    return _scrub(ring, role)


@app.get("/api/network/resolved")
def api_network_resolved(limit: int = Query(default=50, le=200),
                         x_role: str | None = Header(default=None)):
    role = _role(x_role)
    return _scrub(service.resolved_persons(limit=limit), role)


@app.get("/api/network/account/{account_id}")
def api_network_account(account_id: str, x_role: str | None = Header(default=None)):
    role = _role(x_role)
    data = service.account_network(account_id)
    if not data:
        raise HTTPException(404, f"account not found: {account_id}")
    return _scrub(data, role)


# ---------------------------------------------------------------- ask
class AskBody(BaseModel):
    q: str
    role: str | None = None
    compare_baseline: bool = False


@app.post("/api/ask")
def api_ask(body: AskBody, x_role: str | None = Header(default=None)):
    role = body.role or _role(x_role)
    q = body.q.strip()
    if not q:
        raise HTTPException(400, "empty question")
    from agent.assistant import Answer, Assistant

    try:
        onto = Assistant(use_ontology=True)
    except Exception as e:  # noqa: BLE001 - backend down should not 500 the page
        raise HTTPException(503, f"本体后端不可用（{type(e).__name__}），请确认 uc_mock(:8090) 或 UC OSS(:8080) 已启动")
    baseline = Assistant(use_ontology=False) if body.compare_baseline else None
    try:
        ans: Answer = onto.answer(q, role)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - connection errors should degrade to 503, not 500
        raise HTTPException(503, f"本体后端调用失败，请稍后重试；详细信息：{type(e).__name__}: {e}")
    base_ans: Answer | None = baseline.answer(q, role) if baseline else None
    payload = {
        "question": q, "role": role, "intent": ans.intent, "text": ans.text,
        "citations": ans.citations, "sql": ans.sql, "numbers": ans.numbers, "gaps": ans.gaps,
        "baseline": {"text": base_ans.text} if base_ans else None,
    }
    return _scrub(payload, role)


# ---------------------------------------------------------------- governance
@app.post("/api/ci/validate")
def api_ci(x_role: str | None = Header(default=None)):
    role = _role(x_role)
    return _scrub(governance.run_ci(), role)


@app.get("/api/gaps")
def api_gaps(x_role: str | None = Header(default=None)):
    role = _role(x_role)
    return _scrub(service.list_gaps(), role)


class GapAssignBody(BaseModel):
    owner: str


@app.post("/api/gaps/{gid}/assign")
def api_gap_assign(gid: str, body: GapAssignBody, x_role: str | None = Header(default=None)):
    role = _role(x_role)
    try:
        return _scrub(service.assign_gap(gid, body.owner), role)
    except KeyError as e:
        raise HTTPException(404, str(e))


@app.get("/api/drafts")
def api_drafts(x_role: str | None = Header(default=None)):
    role = _role(x_role)
    return _scrub(service.list_drafts(role), role)


@app.post("/api/review/reset")
def api_review_reset(x_role: str | None = Header(default=None)):
    """Demo convenience: move all reviewed queue entries back to pending so the review
    buttons are usable again (the connector sources are static; without this the queue
    stays fully-approved and the UI has nothing to review). strategy_team only."""
    role = _role(x_role)
    if role != "strategy_team":
        raise HTTPException(403, "仅 strategy_team 可操作待审队列")
    n = service.reset_drafts()
    return _scrub({"ok": True, "reset": n}, role)


class DraftDecisionBody(BaseModel):
    draft_id: str
    action: str  # approve | reject | revise
    reviewer: str = "strategy_team"
    note: str = ""


@app.post("/api/drafts/decision")
def api_draft_decision(body: DraftDecisionBody,
                       x_role: str | None = Header(default=None)):
    role = _role(x_role)
    if role != "strategy_team":
        raise HTTPException(403, "仅 strategy_team 可审核草稿")
    if body.action not in ("approve", "reject", "revise"):
        raise HTTPException(400, "action must be approve|reject|revise")
    try:
        return _scrub(governance.decision(body.draft_id, body.action, body.reviewer, body.note), role)
    except KeyError as e:
        raise HTTPException(404, str(e))


# ---------------------------------------------------------------- eval
@app.get("/api/eval")
def api_eval(x_role: str | None = Header(default=None)):
    role = _role(x_role)
    report = service.eval_report()
    if report is None:
        return _scrub({"error": "eval/report.json 不存在，请先运行 make eval 或点击重跑"}, role)
    return _scrub(report, role)


@app.post("/api/eval/run")
def api_eval_run(x_role: str | None = Header(default=None)):
    role = _role(x_role)
    env = dict(os.environ)
    env["UC_BACKEND"] = os.environ.get("UC_BACKEND", "mock")
    try:
        r = subprocess.run([sys.executable, "eval/run_eval.py"], cwd=str(ROOT),
                           env=env, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "eval 超时")
    if r.returncode != 0:
        raise HTTPException(422, f"eval 运行失败：{r.stderr[-800:]}")
    return _scrub(service.eval_report() or {"error": "report 未生成"}, role)


# ---------------------------------------------------------------- static web hosting
@app.get("/")
def index():
    idx = SWD / "index.html"
    if idx.exists():
        return FileResponse(idx)
    return JSONResponse({"service": "反欺诈本体 UI", "status": "前端未构建（make ui 或 make web-build）",
                         "api": "/docs", "hint": "后端 API 已就绪"})


@app.get("/assets/{name}")
def asset(name: str):
    f = SWD / "assets" / name
    if f.exists():
        return FileResponse(f)
    raise HTTPException(404, "asset not found")


# SPA fallback for client-side routes
@app.get("/{path:path}")
def spa(path: str):
    idx = SWD / "index.html"
    if idx.exists() and not path.startswith("api/"):
        return FileResponse(idx)
    raise HTTPException(404, "not found")