from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import httpx

from app.agent import RepairAgent
from app.backend_client import BackendApiError, ParkBackendClient
from app.config import AI_AGENT_ROOT, Settings
from app.draft_store import DraftStore
from app.models import (
    CancelDraftResponse,
    ChatRequest,
    ChatResponse,
    ConfirmDraftRequest,
    ConfirmDraftResponse,
    OrderDraft,
)
from app.rag import KnowledgeBase
from app.tools import AgentToolbox


def create_app(
    settings: Settings | None = None,
    *,
    backend_client: ParkBackendClient | None = None,
    openai_client: Any | None = None,
) -> FastAPI:
    cfg = settings or Settings()
    kb = KnowledgeBase(cfg.knowledge_path)
    draft_store = DraftStore(cfg.draft_store_path)
    own_backend = backend_client is None
    backend = backend_client or ParkBackendClient(cfg)
    toolbox = AgentToolbox(backend, draft_store)
    agent = RepairAgent(cfg, kb, toolbox, openai_client=openai_client)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        if own_backend:
            await backend.close()

    app = FastAPI(
        title="园区设备报修 AI Agent",
        version="1.0.0",
        description="基于园区设备报修系统 v2.0 8080 真实接口构建的轻量 AI Agent（RAG + Function Calling + HITL + 幂等防重）",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = cfg
    app.state.kb = kb
    app.state.backend = backend
    app.state.draft_store = draft_store
    app.state.agent = agent

    @app.get("/health")
    async def health() -> dict[str, Any]:
        backend_ok = await backend.health_check()
        return {
            "status": "ok",
            "llm_mode": cfg.llm_mode,
            "llm_model": cfg.llm_model,
            "openai_configured": bool(cfg.llm_api_key.strip()),
            "park_api_base": cfg.park_api_base,
            "backend_connected": backend_ok,
            "kb_chunks": len(kb.chunks),
        }

    @app.get("/api/agent/kb/search")
    async def kb_search(q: str, top_k: int = 3) -> dict[str, Any]:
        hits = kb.search(q, top_k=max(1, min(top_k, 10)))
        return {"query": q, "hits": [h.model_dump() for h in hits]}

    @app.post("/api/agent/chat", response_model=ChatResponse)
    async def chat(req: ChatRequest) -> ChatResponse:
        try:
            return await agent.handle_chat(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BackendApiError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.get("/api/agent/drafts/{draft_id}", response_model=OrderDraft)
    async def get_draft(draft_id: str) -> OrderDraft:
        draft = draft_store.get(draft_id)
        if not draft:
            raise HTTPException(status_code=404, detail="工单草稿不存在")
        return draft

    @app.post("/api/agent/drafts/{draft_id}/confirm", response_model=ConfirmDraftResponse)
    async def confirm_draft(
        draft_id: str,
        body: ConfirmDraftRequest | None = None,
        replay_backend: bool = False,
    ) -> ConfirmDraftResponse:
        draft = draft_store.get(draft_id)
        if not draft:
            raise HTTPException(status_code=404, detail="工单草稿不存在")
        if draft.status == "CANCELLED":
            raise HTTPException(status_code=409, detail="该工单草稿已被取消，请重新发起报修")

        # 幂等保护：若已确认，返回已落库结果或透传同一 requestId 至 8080 校验幂等（绝不产生第二张工单）
        if draft.status == "CONFIRMED":
            if replay_backend:
                try:
                    replayed = await backend.create_order(
                        equipment_id=draft.equipment_id,
                        description=draft.description,
                        request_id=draft.request_id,
                        attachment_ids=[],
                    )
                    return ConfirmDraftResponse(
                        draft=draft,
                        idempotent_replay=True,
                        order=replayed,
                        message=f"8080 端透传幂等校验通过：同一 requestId ({draft.request_id}) 仍返回原工单 {replayed.get('orderNo')}。",
                    )
                except BackendApiError as exc:
                    raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
            cached = draft_store.get_confirmed_order(draft_id)
            if cached:
                return ConfirmDraftResponse(
                    draft=draft,
                    idempotent_replay=True,
                    order=cached,
                    message=f"幂等防重生效：工单 {draft.order_no} 已创建（requestId={draft.request_id}），未重复写库。",
                )

        if body and body.description_override and body.description_override.strip():
            draft = draft_store.update_description_if_pending(draft_id, body.description_override) or draft

        try:
            order = await backend.create_order(
                equipment_id=draft.equipment_id,
                description=draft.description,
                request_id=draft.request_id,
                attachment_ids=[],
            )
        except BackendApiError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        updated = draft_store.mark_confirmed(draft_id, order)
        return ConfirmDraftResponse(
            draft=updated,
            idempotent_replay=False,
            order=order,
            message=f"工单 {updated.order_no} 已正式提交至 8080 园区报修系统（幂等号 {updated.request_id}）。",
        )

    @app.post("/api/agent/drafts/{draft_id}/cancel", response_model=CancelDraftResponse)
    async def cancel_draft(draft_id: str) -> CancelDraftResponse:
        draft = draft_store.get(draft_id)
        if not draft:
            raise HTTPException(status_code=404, detail="工单草稿不存在")
        if draft.status == "CONFIRMED":
            raise HTTPException(status_code=409, detail="已提交写库的工单草稿不可取消")
        updated = draft_store.cancel(draft_id)
        assert updated is not None
        return CancelDraftResponse(draft=updated, message="已取消该报修草稿，未向 8080 系统写库。")

    @app.api_route(
        "/park-api/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    async def park_api_proxy(path: str, request: Request) -> Response:
        """同源反向代理 8080 /api/*，供 /mobile H5 网页端无跨域调用真实小程序接口。"""
        target_url = f"{cfg.park_api_base.rstrip('/')}/{path}"
        forward_headers: dict[str, str] = {}
        for h in ("authorization", "content-type", "accept"):
            val = request.headers.get(h)
            if val:
                forward_headers[h] = val
        body = await request.body()
        try:
            async with httpx.AsyncClient(timeout=15.0, trust_env=False) as proxy_client:
                upstream = await proxy_client.request(
                    method=request.method,
                    url=target_url,
                    params=dict(request.query_params),
                    headers=forward_headers,
                    content=body if body else None,
                )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail=f"无法连接 8080 园区报修服务: {exc}") from exc

        resp_headers: dict[str, str] = {}
        ct = upstream.headers.get("content-type")
        if ct:
            resp_headers["content-type"] = ct
        return Response(content=upstream.content, status_code=upstream.status_code, headers=resp_headers)

    static_dir: Path = AI_AGENT_ROOT / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

        @app.get("/", include_in_schema=False)
        async def index() -> FileResponse:
            return FileResponse(static_dir / "index.html")

        @app.get("/mobile", include_in_schema=False)
        async def mobile() -> FileResponse:
            return FileResponse(static_dir / "mobile.html")

    return app


app = create_app()
