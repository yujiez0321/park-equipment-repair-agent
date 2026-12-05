from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

AGENT_ROOT = Path(__file__).resolve().parent.parent
if str(AGENT_ROOT) not in sys.path:
    sys.path.insert(0, str(AGENT_ROOT))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _is_8080_alive() -> bool:
    base = os.getenv("PARK_API_BASE", "http://127.0.0.1:8080/api").rstrip("/")
    try:
        with httpx.Client(timeout=2.0, trust_env=False) as client:
            r = client.post(
                f"{base}/sessions",
                json={"username": "supervisor", "password": "Demo2026!", "clientType": "WEB"},
            )
            return r.status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _is_8080_alive(),
    reason="8080 Java 后端未启动；启动后再运行可验证完整端到端联调",
)


def test_live_e2e_with_8080_backend(tmp_path: Path) -> None:
    settings = Settings(
        llm_mode="mock",
        draft_store_path=tmp_path / "live_drafts.json",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        # 1. 健康检查
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["backend_connected"] is True

        # 2. 停用设备 EQ-003 在真实 8080 台账下被自动拦截
        blocked = client.post("/api/agent/chat", json={"message": "请帮我报修 EQ-003 旧会议室空调"})
        assert blocked.status_code == 200
        assert blocked.json()["stage"] == "blocked_equipment"

        # 3. 物料库存查询（真实 8080 /api/materials，若为空自动初始化并检查低库存预警）
        inv = client.post("/api/agent/chat", json={"message": "查一下当前物料库存和低库存预警"})
        assert inv.status_code == 200
        assert inv.json()["stage"] == "inventory_info"
        assert "低库存预警" in inv.json()["reply"]

        # 4. RAG 自助排查 -> 确认建单草稿 -> HITL 确认写库 -> 透传 8080 幂等防重
        step1 = client.post("/api/agent/chat", json={"session_id": "e2e", "message": "大厅照明闪烁怎么排查？"})
        assert step1.json()["stage"] == "self_check"

        step2 = client.post(
            "/api/agent/chat",
            json={
                "session_id": "e2e",
                "message": "已经排查过了还是闪烁，请为 EQ-001 建单",
                "history": [
                    {"role": "user", "content": "大厅照明闪烁怎么排查？"},
                    {"role": "assistant", "content": step1.json()["reply"]},
                ],
            },
        )
        draft = step2.json()["draft"]
        assert draft is not None
        assert draft["equipment_code"] == "EQ-001"

        c1 = client.post(f"/api/agent/drafts/{draft['draft_id']}/confirm", json={})
        assert c1.status_code == 200
        order_no = c1.json()["order"]["orderNo"]
        assert order_no.startswith("WO-")

        c2 = client.post(f"/api/agent/drafts/{draft['draft_id']}/confirm?replay_backend=true", json={})
        assert c2.status_code == 200
        assert c2.json()["idempotent_replay"] is True
        assert c2.json()["order"]["orderNo"] == order_no

        # 5. 验证 /mobile 网页版用户与维修端通过 /park-api 代理走通登录与查询
        m_page = client.get("/mobile")
        assert m_page.status_code == 200
        rep_login = client.post(
            "/park-api/sessions",
            json={"username": "reporter1", "password": "Demo2026!", "clientType": "MINI"},
        )
        assert rep_login.status_code == 200
        rep_token = rep_login.json()["token"]
        my_orders = client.get("/park-api/orders", headers={"Authorization": f"Bearer {rep_token}"})
        assert my_orders.status_code == 200
        assert any(o["orderNo"] == order_no for o in my_orders.json()["items"])

        tech_login = client.post(
            "/park-api/sessions",
            json={"username": "tech1", "password": "Demo2026!", "clientType": "MINI"},
        )
        assert tech_login.status_code == 200
        tech_token = tech_login.json()["token"]
        mats = client.get("/park-api/materials", headers={"Authorization": f"Bearer {tech_token}"})
        assert mats.status_code == 200
        assert len(mats.json()) >= 1

