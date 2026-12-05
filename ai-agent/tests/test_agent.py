from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi.testclient import TestClient

AGENT_ROOT = Path(__file__).resolve().parent.parent
if str(AGENT_ROOT) not in sys.path:
    sys.path.insert(0, str(AGENT_ROOT))

from app.backend_client import ParkBackendClient  # noqa: E402
from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


class FakePark8080Server:
    """高保真模拟 8080 Java 后端的 Auth / Equipment / Materials / Orders 行为，用于离线自动化回归评测。"""

    def __init__(self) -> None:
        self.devices = [
            {"id": 1, "code": "EQ-001", "name": "大厅照明", "category": "照明", "building": "综合楼", "floor": "1", "enabled": True},
            {"id": 2, "code": "EQ-002", "name": "地下室排风机", "category": "通风", "building": "综合楼", "floor": "B1", "enabled": True},
            {"id": 3, "code": "EQ-003", "name": "旧会议室空调", "category": "空调", "building": "教学楼", "floor": "3", "enabled": False},
        ]
        self.materials = [
            {"id": 1, "code": "MAT-LIGHT-01", "name": "LED T8 日光灯管（18W）", "unit": "支", "location": "综合楼B1仓库-A01架", "quantity": 18, "minimumQuantity": 5},
            {"id": 2, "code": "MAT-VENT-01", "name": "排风机专用 V 型传动皮带", "unit": "条", "location": "综合楼B1仓库-B03架", "quantity": 2, "minimumQuantity": 4},
        ]
        self.orders: list[dict[str, Any]] = []
        self.idempotency_map: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        self.sup_token = "S" * 43
        self.rep_token = "R" * 43

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/api"):
            path = path[4:]
        method = request.method.upper()

        if method == "POST" and path == "/sessions":
            body = json.loads(request.content.decode("utf-8"))
            if body.get("clientType") == "WEB" and body.get("username") == "supervisor":
                return httpx.Response(200, json={"token": self.sup_token, "role": "SUPERVISOR"})
            if body.get("clientType") == "MINI" and body.get("username") == "reporter1":
                return httpx.Response(200, json={"token": self.rep_token, "role": "REPORTER"})
            return httpx.Response(401, json={"code": "BAD_LOGIN", "message": "账号或密码错误"})

        auth = request.headers.get("Authorization", "")
        role = "SUPERVISOR" if auth == f"Bearer {self.sup_token}" else ("REPORTER" if auth == f"Bearer {self.rep_token}" else None)
        if not role:
            return httpx.Response(401, json={"code": "UNAUTHORIZED", "message": "请重新登录"})

        if method == "GET" and path == "/equipment":
            kw = (request.url.params.get("keyword") or "").strip().lower()
            rows = [
                d for d in self.devices
                if (role == "SUPERVISOR" or d["enabled"])
                and (not kw or kw in d["code"].lower() or kw in d["name"].lower())
            ]
            return httpx.Response(200, json=rows)

        if method == "GET" and path == "/materials":
            if role not in ("SUPERVISOR", "TECH"):
                return httpx.Response(403, json={"code": "FORBIDDEN", "message": "没有权限访问该资源"})
            kw = (request.url.params.get("keyword") or "").strip().lower()
            rows = [
                m for m in self.materials
                if not kw or kw in m["code"].lower() or kw in m["name"].lower() or kw in m["location"].lower()
            ]
            return httpx.Response(200, json=rows)

        if method == "POST" and path == "/orders":
            if role != "REPORTER":
                return httpx.Response(403, json={"code": "FORBIDDEN", "message": "没有权限访问该资源"})
            body = json.loads(request.content.decode("utf-8"))
            req_id = body.get("requestId", "")
            try:
                uuid.UUID(req_id)
            except Exception:
                return httpx.Response(400, json={"code": "INVALID_INPUT", "message": "requestId 必须是 UUID"})
            eq_id = body.get("equipmentId")
            dev = next((d for d in self.devices if d["id"] == eq_id and d["enabled"]), None)
            if not dev:
                return httpx.Response(400, json={"code": "INVALID_INPUT", "message": "设备不存在或已停用"})

            payload_sig = f"{eq_id}|{body.get('description')}"
            key = (role, req_id.lower())
            if key in self.idempotency_map:
                old_sig, old_order = self.idempotency_map[key]
                if old_sig != payload_sig:
                    return httpx.Response(409, json={"code": "CONFLICT", "message": "此提交编号已用于另一份表单"})
                return httpx.Response(201, json=old_order)

            order = {
                "id": len(self.orders) + 1,
                "orderNo": f"WO-TEST-{len(self.orders) + 1:04d}",
                "equipmentId": dev["id"],
                "equipmentCode": dev["code"],
                "equipmentName": dev["name"],
                "description": body["description"],
                "status": "NEW",
                "version": 0,
            }
            self.orders.append(order)
            self.idempotency_map[key] = (payload_sig, order)
            return httpx.Response(201, json=order)

        return httpx.Response(404, json={"code": "NOT_FOUND", "message": "记录不存在"})


def make_test_client(tmp_path: Path, *, mode: str = "mock", openai_client: Any = None) -> tuple[TestClient, FakePark8080Server]:
    fake_8080 = FakePark8080Server()
    settings = Settings(
        llm_mode=mode,  # type: ignore[arg-type]
        llm_api_key="test-key" if mode == "openai" else "",
        draft_store_path=tmp_path / "drafts.json",
    )
    transport = httpx.MockTransport(fake_8080.handler)
    async_http = httpx.AsyncClient(transport=transport)
    backend = ParkBackendClient(settings, http_client=async_http)
    app = create_app(settings, backend_client=backend, openai_client=openai_client)
    return TestClient(app), fake_8080


def test_rag_self_check_before_order(tmp_path: Path) -> None:
    client, fake = make_test_client(tmp_path)
    resp = client.post("/api/agent/chat", json={"message": "综合楼1楼大厅照明一直闪烁，怎么先排查？"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["stage"] == "self_check"
    assert data["draft"] is None
    assert len(data["rag_hits"]) >= 1
    assert data["rag_hits"][0]["doc_id"] == "KB-LIGHT-01"
    assert "空气开关" in data["reply"] or "漏电保护器" in data["reply"]
    # 自助排查阶段绝不写库
    assert len(fake.orders) == 0


def test_disabled_equipment_eq003_is_blocked(tmp_path: Path) -> None:
    client, fake = make_test_client(tmp_path)
    resp = client.post("/api/agent/chat", json={"message": "请帮我报修 EQ-003 旧会议室空调，不制冷"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["stage"] == "blocked_equipment"
    assert data["draft"] is None
    assert "停用" in data["reply"]
    assert any(t["tool_name"] == "query_equipment_status" and t["status"] == "blocked" for t in data["tool_traces"])
    assert len(fake.orders) == 0


def test_material_inventory_and_low_stock_alert(tmp_path: Path) -> None:
    client, _ = make_test_client(tmp_path)
    resp = client.post("/api/agent/chat", json={"message": "查一下当前维修物料库存和低库存预警情况"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["stage"] == "inventory_info"
    assert "MAT-VENT-01" in data["reply"]
    assert "低库存预警" in data["reply"]
    assert "综合楼B1仓库-B03架" in data["reply"]
    assert any(t["tool_name"] == "query_material_inventory" and t["status"] == "ok" for t in data["tool_traces"])


def test_hitl_draft_confirm_and_idempotent_replay(tmp_path: Path) -> None:
    client, fake = make_test_client(tmp_path)
    # 第1步：先排查
    r1 = client.post(
        "/api/agent/chat",
        json={"session_id": "s-hitl", "message": "大厅照明有点闪烁怎么办？"},
    )
    assert r1.json()["stage"] == "self_check"
    assert len(fake.orders) == 0

    # 第2步：用户反馈排查无效要求建单 -> 生成草稿，仍未写库
    r2 = client.post(
        "/api/agent/chat",
        json={
            "session_id": "s-hitl",
            "message": "按步骤排查过了还是闪烁，请帮忙建单",
            "history": [
                {"role": "user", "content": "大厅照明有点闪烁怎么办？"},
                {"role": "assistant", "content": r1.json()["reply"]},
            ],
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["stage"] == "draft_ready"
    draft = d2["draft"]
    assert draft is not None
    assert draft["equipment_code"] == "EQ-001"
    assert draft["status"] == "PENDING_CONFIRMATION"
    uuid.UUID(draft["request_id"])
    assert len(fake.orders) == 0  # HITL：确认前绝对不写库

    # 第3步：人工确认 -> 真实写入 8080
    c1 = client.post(f"/api/agent/drafts/{draft['draft_id']}/confirm", json={})
    assert c1.status_code == 200
    cd1 = c1.json()
    assert cd1["idempotent_replay"] is False
    assert cd1["draft"]["status"] == "CONFIRMED"
    assert cd1["order"]["orderNo"] == "WO-TEST-0001"
    assert len(fake.orders) == 1

    # 第4步：重复确认 & 透传 backend 校验幂等防重 -> 仍只有 1 张工单
    c2 = client.post(f"/api/agent/drafts/{draft['draft_id']}/confirm?replay_backend=true", json={})
    assert c2.status_code == 200
    cd2 = c2.json()
    assert cd2["idempotent_replay"] is True
    assert cd2["order"]["orderNo"] == "WO-TEST-0001"
    assert len(fake.orders) == 1


def test_cancel_draft_never_writes_to_backend(tmp_path: Path) -> None:
    client, fake = make_test_client(tmp_path)
    r = client.post("/api/agent/chat", json={"message": "请为 EQ-002 地下室排风机建单，运行有异响"})
    draft_id = r.json()["draft"]["draft_id"]
    cancel = client.post(f"/api/agent/drafts/{draft_id}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["draft"]["status"] == "CANCELLED"
    assert len(fake.orders) == 0
    # 已取消草稿不可再确认
    confirm_after_cancel = client.post(f"/api/agent/drafts/{draft_id}/confirm", json={})
    assert confirm_after_cancel.status_code == 409


def test_openai_compatible_function_calling_loop(tmp_path: Path) -> None:
    """验证标准 OpenAI 兼容模式的 multi-turn tool_calls 循环与草稿产出。"""

    class FakeOpenAIClient:
        def __init__(self) -> None:
            self.calls = 0
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        async def _create(self, **kwargs: Any) -> Any:
            self.calls += 1
            if self.calls == 1:
                tc1 = SimpleNamespace(
                    id="call_eq_1",
                    function=SimpleNamespace(name="query_equipment_status", arguments='{"keyword": "EQ-002"}'),
                )
                tc2 = SimpleNamespace(
                    id="call_draft_1",
                    function=SimpleNamespace(
                        name="create_repair_order_draft",
                        arguments=json.dumps(
                            {
                                "equipment_keyword": "EQ-002",
                                "description": "地下室排风机运行刺耳异响，外部清理后仍未消除",
                                "material_keyword": "皮带",
                            },
                            ensure_ascii=False,
                        ),
                    ),
                )
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc1, tc2]))]
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="已通过工具核验 EQ-002 状态并生成待人工确认的工单草稿，请核对卡片后提交。",
                            tool_calls=[],
                        )
                    )
                ]
            )

    client, fake = make_test_client(tmp_path, mode="openai", openai_client=FakeOpenAIClient())
    resp = client.post("/api/agent/chat", json={"message": "EQ-002 排风机异响且已排查外部无遮挡，请帮我建单"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "openai"
    assert data["stage"] == "draft_ready"
    assert data["draft"]["equipment_code"] == "EQ-002"
    assert any(t["tool_name"] == "query_equipment_status" for t in data["tool_traces"])
    assert any(t["tool_name"] == "create_repair_order_draft" for t in data["tool_traces"])
    assert len(fake.orders) == 0


def test_web_ui_and_kb_endpoint(tmp_path: Path) -> None:
    client, _ = make_test_client(tmp_path)
    page = client.get("/")
    assert page.status_code == 200
    assert "园区设备报修 AI Agent" in page.text

    mobile = client.get("/mobile")
    assert mobile.status_code == 200
    assert "进入 AI 智能报修助手" in mobile.text

    kb_res = client.get("/api/agent/kb/search", params={"q": "排风机异响"})
    assert kb_res.status_code == 200
    hits = kb_res.json()["hits"]
    assert len(hits) >= 1
    assert hits[0]["doc_id"] == "KB-VENT-01"


def test_openai_mode_without_api_key_returns_clear_error(tmp_path: Path) -> None:
    fake_8080 = FakePark8080Server()
    settings = Settings(llm_mode="openai", llm_api_key="", draft_store_path=tmp_path / "drafts.json")
    backend = ParkBackendClient(settings, http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake_8080.handler)))
    client = TestClient(create_app(settings, backend_client=backend))
    resp = client.post("/api/agent/chat", json={"message": "大厅照明闪烁"})
    assert resp.status_code == 400
    assert "LLM_API_KEY" in resp.json()["detail"]


def test_consult_how_to_repair_after_material_query_does_not_leak_history(tmp_path: Path) -> None:
    """回归：先问物料库存再问‘大厅损坏了怎么报修？’，应先给自助排查建议且不把库存提问串台进故障描述。"""
    client, _ = make_test_client(tmp_path)
    r1 = client.post("/api/agent/chat", json={"message": "还有多少物料库存？"})
    assert r1.json()["stage"] == "inventory_info"

    history = [
        {"role": "user", "content": "还有多少物料库存？"},
        {"role": "assistant", "content": r1.json()["reply"]},
    ]
    r2 = client.post("/api/agent/chat", json={"message": "大厅损坏了怎么报修？", "history": history})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["stage"] == "self_check"
    assert d2["draft"] is None

    # 明确确认建单后，草稿描述中绝不能出现无关的“还有多少物料库存”
    history.extend([
        {"role": "user", "content": "大厅损坏了怎么报修？"},
        {"role": "assistant", "content": d2["reply"]},
    ])
    r3 = client.post("/api/agent/chat", json={"message": "排查无效，帮我建单", "history": history})
    assert r3.status_code == 200
    draft = r3.json()["draft"]
    assert draft is not None
    assert "物料库存" not in draft["description"]


