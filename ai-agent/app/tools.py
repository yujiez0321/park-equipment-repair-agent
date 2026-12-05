from __future__ import annotations

from typing import Any

from app.backend_client import BackendApiError, ParkBackendClient
from app.draft_store import DraftStore
from app.models import OrderDraft, ToolTrace

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "query_equipment_status",
            "description": "查询园区设备台账与启用状态（调用真实 8080 GET /api/equipment）。若设备 enabled=false（如 EQ-003 旧会议室空调），必须自动拦截建单。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {
                        "type": "string",
                        "description": "设备编号（如 EQ-001、EQ-003）或设备名称关键词（如 大厅照明、排风机、空调）。留空则返回全部设备。",
                    }
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_material_inventory",
            "description": "查询园区维修物料库存（调用真实 8080 GET /api/materials），返回当前余量、单位、存放位置、预警库存与低库存预警标记。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {
                        "type": "string",
                        "description": "物料编号、名称或存放位置关键词（如 灯管、皮带、排水管、B1）。留空查询全部物料。",
                    }
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_repair_order_draft",
            "description": "生成结构化报修工单草稿（Human-in-the-Loop），不会直接写入 8080 数据库，而是预分配幂等 requestId (UUID) 并返回人工确认卡片。若设备已停用，必须拒绝生成草稿。",
            "parameters": {
                "type": "object",
                "properties": {
                    "equipment_keyword": {
                        "type": "string",
                        "description": "目标设备编号或名称关键词（例如 EQ-001 或 大厅照明）。",
                    },
                    "description": {
                        "type": "string",
                        "description": "结构化故障描述（需简明包含现象、位置与已排查情况，1~500字）。",
                    },
                    "self_check_advice": {
                        "type": "string",
                        "description": "已向用户提供的 RAG 自助排查建议摘要。",
                    },
                    "material_keyword": {
                        "type": "string",
                        "description": "关联备件检索关键词（可选），用于附带备件库存提示。",
                    },
                },
                "required": ["equipment_keyword", "description"],
            },
        },
    },
]


def _normalize_device(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(raw["id"]),
        "code": str(raw["code"]),
        "name": str(raw["name"]),
        "category": str(raw.get("category", "")),
        "building": str(raw.get("building", "")),
        "floor": str(raw.get("floor", "")),
        "enabled": bool(raw.get("enabled", False)),
    }


def _match_device(devices: list[dict[str, Any]], keyword: str) -> dict[str, Any] | None:
    if not devices:
        return None
    kw = keyword.strip().lower()
    for d in devices:
        if d["code"].lower() == kw:
            return d
    for d in devices:
        if kw and (kw in d["code"].lower() or kw in d["name"].lower() or d["name"].lower() in kw):
            return d
    return devices[0] if len(devices) == 1 else None


def _enrich_material(raw: dict[str, Any]) -> dict[str, Any]:
    qty = int(raw.get("quantity", 0))
    min_qty = int(raw.get("minimumQuantity", 0))
    return {
        "id": int(raw["id"]),
        "code": str(raw["code"]),
        "name": str(raw["name"]),
        "unit": str(raw.get("unit", "")),
        "location": str(raw.get("location", "")),
        "quantity": qty,
        "minimumQuantity": min_qty,
        "lowStock": qty <= min_qty,
    }


class AgentToolbox:
    """执行 Function Calling 工具调用，封装设备拦截、库存预警与草稿生成。"""

    def __init__(self, backend: ParkBackendClient, draft_store: DraftStore) -> None:
        self.backend = backend
        self.draft_store = draft_store

    async def query_equipment_status(self, keyword: str = "") -> tuple[dict[str, Any], ToolTrace]:
        kw = keyword.strip()
        try:
            raw_list = await self.backend.list_equipment(kw)
        except BackendApiError as exc:
            err = {"ok": False, "error": exc.message, "code": exc.code}
            return err, ToolTrace(
                tool_name="query_equipment_status",
                arguments={"keyword": kw},
                status="error",
                summary=f"查询设备失败: {exc.message}",
                result=err,
            )

        devices = [_normalize_device(item) for item in raw_list]
        matched = _match_device(devices, kw) if kw else None
        disabled_list = [d for d in devices if not d["enabled"]]

        if matched and not matched["enabled"]:
            payload = {
                "ok": False,
                "blocked": True,
                "reason": f"设备 {matched['code']}（{matched['name']}，位于{matched['building']}{matched['floor']}层）在台账中状态为【已停用】，系统已自动拦截报修。",
                "matched": matched,
                "devices": devices,
            }
            return payload, ToolTrace(
                tool_name="query_equipment_status",
                arguments={"keyword": kw},
                status="blocked",
                summary=f"已拦截停用设备 {matched['code']}（{matched['name']}）",
                result=payload,
            )

        payload = {
            "ok": True,
            "blocked": False,
            "matched": matched,
            "devices": devices,
            "disabled_codes": [d["code"] for d in disabled_list],
        }
        summary = (
            f"设备 {matched['code']}（{matched['name']}）状态正常（已启用）"
            if matched
            else f"共查询到 {len(devices)} 台设备"
        )
        return payload, ToolTrace(
            tool_name="query_equipment_status",
            arguments={"keyword": kw},
            status="ok",
            summary=summary,
            result=payload,
        )

    async def query_material_inventory(self, keyword: str = "") -> tuple[dict[str, Any], ToolTrace]:
        kw = keyword.strip()
        try:
            raw_list = await self.backend.list_materials(kw)
        except BackendApiError as exc:
            err = {"ok": False, "error": exc.message, "code": exc.code}
            return err, ToolTrace(
                tool_name="query_material_inventory",
                arguments={"keyword": kw},
                status="error",
                summary=f"查询物料失败: {exc.message}",
                result=err,
            )

        items = [_enrich_material(item) for item in raw_list]
        low_stock_items = [item for item in items if item["lowStock"]]
        payload = {
            "ok": True,
            "total": len(items),
            "low_stock_count": len(low_stock_items),
            "items": items,
            "low_stock_items": low_stock_items,
        }
        summary = f"查询到 {len(items)} 项物料，其中 {len(low_stock_items)} 项触发低库存预警"
        return payload, ToolTrace(
            tool_name="query_material_inventory",
            arguments={"keyword": kw},
            status="ok",
            summary=summary,
            result=payload,
        )

    async def create_repair_order_draft(
        self,
        *,
        session_id: str,
        equipment_keyword: str,
        description: str,
        self_check_advice: str = "",
        material_keyword: str = "",
    ) -> tuple[dict[str, Any], ToolTrace, OrderDraft | None]:
        eq_res, eq_trace = await self.query_equipment_status(equipment_keyword)
        if not eq_res.get("ok") and eq_res.get("blocked"):
            blocked_payload = {
                "ok": False,
                "blocked": True,
                "reason": eq_res["reason"],
                "equipment": eq_res.get("matched"),
            }
            return (
                blocked_payload,
                ToolTrace(
                    tool_name="create_repair_order_draft",
                    arguments={"equipment_keyword": equipment_keyword, "description": description},
                    status="blocked",
                    summary=f"建单草稿被拦截：{eq_res['reason']}",
                    result=blocked_payload,
                ),
                None,
            )

        if not eq_res.get("ok"):
            return (
                eq_res,
                ToolTrace(
                    tool_name="create_repair_order_draft",
                    arguments={"equipment_keyword": equipment_keyword, "description": description},
                    status="error",
                    summary=f"设备校验失败：{eq_res.get('error', '未知错误')}",
                    result=eq_res,
                ),
                None,
            )

        device = eq_res.get("matched")
        if not device:
            missing_payload = {
                "ok": False,
                "blocked": False,
                "error": f"未精确匹配到设备“{equipment_keyword}”，请提供明确设备编号（如 EQ-001 或 EQ-002）。",
                "candidates": eq_res.get("devices", []),
            }
            return (
                missing_payload,
                ToolTrace(
                    tool_name="create_repair_order_draft",
                    arguments={"equipment_keyword": equipment_keyword, "description": description},
                    status="error",
                    summary=missing_payload["error"],
                    result=missing_payload,
                ),
                None,
            )

        suggested_materials: list[dict[str, Any]] = []
        if material_keyword.strip():
            mat_res, _ = await self.query_material_inventory(material_keyword.strip())
            if mat_res.get("ok"):
                suggested_materials = mat_res.get("items", [])[:3]

        clean_desc = (description or "").strip()
        if not clean_desc:
            clean_desc = f"{device['name']}故障报修（已核实自助排查无效）"

        draft = self.draft_store.create_draft(
            session_id=session_id,
            equipment=device,
            description=clean_desc[:500],
            self_check_advice=self_check_advice,
            suggested_materials=suggested_materials,
        )
        draft_payload = {
            "ok": True,
            "requires_human_confirmation": True,
            "draft_id": draft.draft_id,
            "request_id": draft.request_id,
            "equipment": device,
            "description": draft.description,
            "suggested_materials": suggested_materials,
            "message": "已生成结构化报修工单草稿，等待人工点击确认后才会提交至 8080 工单系统。",
        }
        return (
            draft_payload,
            ToolTrace(
                tool_name="create_repair_order_draft",
                arguments={"equipment_keyword": equipment_keyword, "description": draft.description},
                status="ok",
                summary=f"已生成待确认草稿 {draft.draft_id}（幂等号 {draft.request_id[:8]}...）",
                result=draft_payload,
            ),
            draft,
        )

    async def dispatch_openai_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        session_id: str,
    ) -> tuple[dict[str, Any], ToolTrace, OrderDraft | None]:
        if tool_name == "query_equipment_status":
            res, trace = await self.query_equipment_status(str(arguments.get("keyword", "")))
            return res, trace, None
        if tool_name == "query_material_inventory":
            res, trace = await self.query_material_inventory(str(arguments.get("keyword", "")))
            return res, trace, None
        if tool_name == "create_repair_order_draft":
            return await self.create_repair_order_draft(
                session_id=session_id,
                equipment_keyword=str(arguments.get("equipment_keyword", "")),
                description=str(arguments.get("description", "")),
                self_check_advice=str(arguments.get("self_check_advice", "")),
                material_keyword=str(arguments.get("material_keyword", "")),
            )
        unknown = {"ok": False, "error": f"未知工具: {tool_name}"}
        return (
            unknown,
            ToolTrace(
                tool_name=tool_name,
                arguments=arguments,
                status="error",
                summary=f"未知工具 {tool_name}",
                result=unknown,
            ),
            None,
        )
