from __future__ import annotations

from typing import Any
import httpx

from app.config import Settings


class BackendApiError(RuntimeError):
    """封装 8080 园区报修后端返回的 HTTP 业务错误或网络异常。"""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class ParkBackendClient:
    """对接真实 8080 Spring Boot 接口的客户端，按角色管理 Bearer 会话。

    权限映射依据 server/src/main/java/cn/park/repair/:
    - Directory.java: GET /api/equipment 仅 SUPERVISOR 可查出 enabled=false 的停用设备（如 EQ-003）。
    - Materials.java: GET /api/materials 仅允许 SUPERVISOR / TECH；POST /api/materials 仅 SUPERVISOR。
    - Orders.java:    POST /api/orders 仅允许 REPORTER，并要求 UUID requestId 与启用的设备。
    """

    DEFAULT_DEMO_MATERIALS = [
        {
            "code": "MAT-LIGHT-01",
            "name": "LED T8 日光灯管（18W）",
            "unit": "支",
            "location": "综合楼B1仓库-A01架",
            "minimumQuantity": 5,
            "initialQuantity": 18,
        },
        {
            "code": "MAT-VENT-01",
            "name": "排风机专用 V 型传动皮带",
            "unit": "条",
            "location": "综合楼B1仓库-B03架",
            "minimumQuantity": 4,
            "initialQuantity": 2,
        },
        {
            "code": "MAT-HVAC-01",
            "name": "空调冷凝水排水软管",
            "unit": "米",
            "location": "教学楼1层维修间-C02箱",
            "minimumQuantity": 10,
            "initialQuantity": 10,
        },
    ]

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self.base_url = settings.park_api_base.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=10.0, trust_env=False)
        self._tokens: dict[str, str] = {}

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _login(self, role_key: str) -> str:
        if role_key == "supervisor":
            payload = {
                "username": self.settings.park_supervisor_user,
                "password": self.settings.park_supervisor_pass,
                "clientType": "WEB",
            }
        elif role_key == "reporter":
            payload = {
                "username": self.settings.park_reporter_user,
                "password": self.settings.park_reporter_pass,
                "clientType": "MINI",
            }
        else:
            raise ValueError(f"Unsupported role key: {role_key}")

        resp = await self._client.post(f"{self.base_url}/sessions", json=payload)
        if resp.status_code >= 400:
            data = self._safe_json(resp)
            raise BackendApiError(
                resp.status_code,
                str(data.get("code", "LOGIN_FAILED")),
                str(data.get("message", "登录 8080 后端失败")),
            )
        token = resp.json()["token"]
        self._tokens[role_key] = token
        return token

    async def _request(
        self,
        method: str,
        path: str,
        role_key: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        token = self._tokens.get(role_key) or await self._login(role_key)
        headers = {"Authorization": f"Bearer {token}"}
        try:
            resp = await self._client.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                params=params,
                json=json_body,
            )
            if resp.status_code == 401:
                token = await self._login(role_key)
                headers["Authorization"] = f"Bearer {token}"
                resp = await self._client.request(
                    method,
                    f"{self.base_url}{path}",
                    headers=headers,
                    params=params,
                    json=json_body,
                )
        except httpx.HTTPError as exc:
            raise BackendApiError(503, "BACKEND_UNREACHABLE", f"无法连接 8080 园区报修服务: {exc}") from exc

        if resp.status_code >= 400:
            data = self._safe_json(resp)
            raise BackendApiError(
                resp.status_code,
                str(data.get("code", "API_ERROR")),
                str(data.get("message", f"HTTP {resp.status_code}")),
            )
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    @staticmethod
    def _safe_json(resp: httpx.Response) -> dict[str, Any]:
        try:
            parsed = resp.json()
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    async def health_check(self) -> bool:
        try:
            await self._login("supervisor")
            return True
        except Exception:
            return False

    async def list_equipment(self, keyword: str = "") -> list[dict[str, Any]]:
        """使用主管会话查询全量设备（包含 enabled=false 的停用设备，便于准确识别并拦截 EQ-003）。"""
        params = {"keyword": keyword} if keyword else None
        return await self._request("GET", "/equipment", "supervisor", params=params)

    async def list_materials(self, keyword: str = "") -> list[dict[str, Any]]:
        """查询物料库存（若演示库尚未建料且启用了自动初始化，则先幂等补齐演示物料）。"""
        params = {"keyword": keyword} if keyword else None
        items = await self._request("GET", "/materials", "supervisor", params=params)
        if not items and not keyword and self.settings.auto_seed_demo_materials:
            await self.ensure_demo_materials()
            items = await self._request("GET", "/materials", "supervisor", params=params)
        return items

    async def ensure_demo_materials(self) -> list[dict[str, Any]]:
        """当物料库为空时，按幂等 requestId 初始化 3 条标准演示物料（含低库存样例）。"""
        existing = await self._request("GET", "/materials", "supervisor")
        if existing:
            return existing
        import uuid

        created_list: list[dict[str, Any]] = []
        for item in self.DEFAULT_DEMO_MATERIALS:
            created = await self._request(
                "POST",
                "/materials",
                "supervisor",
                json_body={
                    "code": item["code"],
                    "name": item["name"],
                    "unit": item["unit"],
                    "location": item["location"],
                    "minimumQuantity": item["minimumQuantity"],
                },
            )
            qty = item["initialQuantity"]
            if qty > 0:
                seed_req_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"park-repair-seed-{item['code']}"))
                await self._request(
                    "POST",
                    f"/materials/{created['id']}/movements",
                    "supervisor",
                    json_body={
                        "requestId": seed_req_id,
                        "direction": "IN",
                        "quantity": qty,
                        "note": "AI Agent 演示环境初始化库存",
                    },
                )
            created_list.append(created)
        return await self._request("GET", "/materials", "supervisor")

    async def create_order(
        self,
        *,
        equipment_id: int,
        description: str,
        request_id: str,
        attachment_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """以报修人身份提交真实工单，透传 UUID requestId 触发 8080 端 order_request 幂等防重。"""
        return await self._request(
            "POST",
            "/orders",
            "reporter",
            json_body={
                "equipmentId": equipment_id,
                "description": description,
                "attachmentIds": attachment_ids or [],
                "requestId": request_id,
            },
        )

    async def get_order(self, order_id: int) -> dict[str, Any]:
        return await self._request("GET", f"/orders/{order_id}", "reporter")
