from __future__ import annotations

import json
import re
from typing import Any

from openai import AsyncOpenAI

from app.config import Settings
from app.models import ChatMessage, ChatRequest, ChatResponse, OrderDraft, RagSnippet, ToolTrace
from app.rag import KnowledgeBase
from app.tools import TOOL_SCHEMAS, AgentToolbox

DEVICE_ALIASES: list[tuple[str, str]] = [
    (r"eq[-_]?001|大厅照明|大厅|照明|灯管|灯闪烁|不亮|灯具", "EQ-001"),
    (r"eq[-_]?002|地下室排风机|排风机|风机|通风|换气", "EQ-002"),
    (r"eq[-_]?003|旧会议室空调|会议室空调|空调", "EQ-003"),
]

MATERIAL_HINT_BY_DEVICE: dict[str, str] = {
    "EQ-001": "灯管",
    "EQ-002": "皮带",
    "EQ-003": "空调",
}

MATERIAL_KEYWORDS = ("物料", "库存", "备件", "配件", "余量", "仓库", "低库存", "缺货", "灯管", "皮带", "软管", "过滤网")
EXPLICIT_DRAFT_TRIGGERS = (
    "建单",
    "提交工单",
    "创建工单",
    "生成工单",
    "帮我报修",
    "请报修",
    "直接报修",
    "确认报修",
    "发起报修",
    "排查无效",
    "还是不行",
    "没解决",
    "未解决",
    "无法恢复",
    "试过了",
    "排查过了",
    "确认提交",
)
EMERGENCY_KEYWORDS = ("冒烟", "起火", "火花", "焦糊", "焦味", "漏电", "触电")
CONSULT_ONLY_HINTS = ("怎么办", "怎么排查", "如何排查", "什么原因", "怎么处理", "如何处理", "怎么报修", "如何报修", "怎么修", "如何修", "能不能先看看")
FOLLOWUP_CONTEXT_HINTS = ("排查无效", "还是不行", "没解决", "未解决", "建单", "提交", "试过了", "排查过了", "仍需", "依然", "仍然")


class RepairAgent:
    """园区设备报修智能助手：支持离线规则+Mock模式与标准 OpenAI 兼容 API 模式。"""

    def __init__(
        self,
        settings: Settings,
        kb: KnowledgeBase,
        toolbox: AgentToolbox,
        openai_client: Any | None = None,
    ) -> None:
        self.settings = settings
        self.kb = kb
        self.toolbox = toolbox
        self._injected_openai_client = openai_client

    def _get_openai_client(self) -> AsyncOpenAI:
        if self._injected_openai_client is not None:
            return self._injected_openai_client
        if not self.settings.llm_api_key.strip():
            raise ValueError("当前处于 OpenAI 模式，但尚未配置 LLM_API_KEY。请在 ai-agent/.env 中填写，或切换为 LLM_MODE=mock。")
        return AsyncOpenAI(
            api_key=self.settings.llm_api_key,
            base_url=self.settings.llm_base_url,
            timeout=self.settings.llm_timeout_seconds,
        )

    async def handle_chat(self, req: ChatRequest) -> ChatResponse:
        mode = req.mode_override or self.settings.llm_mode
        if mode == "openai":
            return await self._run_openai(req)
        return await self._run_mock(req)

    @staticmethod
    def _extract_equipment_from_single_text(text: str) -> str:
        explicit = re.search(r"\b(eq[-_]?\d{3,})\b", text, re.IGNORECASE)
        if explicit:
            code = explicit.group(1).upper().replace("_", "-")
            if "-" not in code:
                code = f"EQ-{code[2:]}"
            return code
        for pattern, code in DEVICE_ALIASES:
            if re.search(pattern, text, re.IGNORECASE):
                return code
        return ""

    @classmethod
    def _extract_equipment_keyword(cls, text: str, history: list[ChatMessage]) -> str:
        # 1. 优先从当前消息中识别设备
        direct = cls._extract_equipment_from_single_text(text)
        if direct:
            return direct
        # 2. 仅当当前消息属于多轮追问/确认建单时，才从历史对话继承设备（避免跨话题串台）
        if any(k in text for k in FOLLOWUP_CONTEXT_HINTS):
            for msg in reversed(history[-6:]):
                found = cls._extract_equipment_from_single_text(msg.content)
                if found:
                    return found
        return ""

    @staticmethod
    def _extract_material_keyword(text: str) -> str:
        for word in ("灯管", "皮带", "软管", "排水管", "过滤网", "B1", "综合楼", "教学楼", "MAT-LIGHT-01", "MAT-VENT-01", "MAT-HVAC-01"):
            if word.lower() in text.lower():
                return word
        return ""

    @classmethod
    def _build_fault_description(cls, text: str, history: list[ChatMessage], device: dict[str, Any]) -> str:
        cleaned = text.strip()
        # 只有当前输入主要是简短建单确认词时，才回溯同设备的历史故障描述，绝不拼接物料查询等无关话题
        short_confirm_only = len(cleaned) <= 24 and any(k in cleaned for k in ("建单", "排查无效", "还是不行", "没解决", "未解决"))
        prior_symptom = ""
        if short_confirm_only:
            target_code = str(device["code"]).upper()
            for msg in reversed(history[-6:]):
                if msg.role != "user":
                    continue
                content = msg.content.strip()
                if len(content) <= 6 or content == cleaned:
                    continue
                if any(k in content for k in MATERIAL_KEYWORDS) and not cls._extract_equipment_from_single_text(content):
                    continue
                hist_code = cls._extract_equipment_from_single_text(content)
                if hist_code == target_code:
                    prior_symptom = content
                    break
        if prior_symptom:
            desc = f"{device['name']}（{device['code']}）故障：{prior_symptom}；现场反馈：{cleaned}"
        else:
            desc = f"{device['name']}（{device['code']}）报修：{cleaned}"
        return desc[:480]

    async def _run_mock(self, req: ChatRequest) -> ChatResponse:
        text = req.message.strip()
        eq_keyword = self._extract_equipment_keyword(text, req.history)
        mat_keyword = self._extract_material_keyword(text)

        is_material_query = any(k in text for k in MATERIAL_KEYWORDS)
        has_draft_trigger = any(k in text for k in EXPLICIT_DRAFT_TRIGGERS)
        is_emergency = any(k in text for k in EMERGENCY_KEYWORDS)
        is_consult_only = any(k in text for k in CONSULT_ONLY_HINTS)

        # 构建 RAG 查询（结合上下文中的设备线索，提升短追问的召回精度）
        rag_query = f"{eq_keyword} {text}".strip()
        rag_hits = self.kb.search(rag_query, top_k=2)
        tool_traces: list[ToolTrace] = []

        # 场景 A：纯物料库存查询（如“查一下当前物料库存 / 哪些物料低库存预警 / 查灯管余量”）
        if is_material_query and not has_draft_trigger and not eq_keyword:
            mat_res, mat_trace = await self.toolbox.query_material_inventory(mat_keyword)
            tool_traces.append(mat_trace)
            if not mat_res.get("ok"):
                return ChatResponse(
                    reply=f"查询物料库存失败：{mat_res.get('error', '请检查 8080 后端服务是否已启动')}",
                    mode="mock",
                    stage="inventory_info",
                    rag_hits=rag_hits,
                    tool_traces=tool_traces,
                )
            items = mat_res.get("items", [])
            if not items:
                reply = "当前园区物料库暂无匹配记录，可联系园区主管在后台「物料库存」页面新增物料。"
            else:
                lines = ["已为您从园区系统查询到实时物料库存："]
                for item in items:
                    warn_tag = "【低库存预警】" if item["lowStock"] else "正常"
                    lines.append(
                        f"- {item['code']} {item['name']}：当前余量 {item['quantity']} {item['unit']}"
                        f"（预警阈值 {item['minimumQuantity']} {item['unit']}，状态：{warn_tag}），存放位置：{item['location']}"
                    )
                if mat_res.get("low_stock_count", 0) > 0:
                    lines.append("提示：存在低库存预警物料，请提醒园区主管及时采购补货入库。")
                reply = "\n".join(lines)
            return ChatResponse(
                reply=reply,
                mode="mock",
                stage="inventory_info",
                rag_hits=rag_hits,
                tool_traces=tool_traces,
            )

        # 场景 B：涉及设备查询 / 故障排查 / 报修工单
        if eq_keyword:
            eq_res, eq_trace = await self.toolbox.query_equipment_status(eq_keyword)
            tool_traces.append(eq_trace)

            # B1: 停用设备自动拦截（如 EQ-003 旧会议室空调）
            if eq_res.get("blocked"):
                reason = eq_res["reason"]
                kb_tip = (
                    f"\n\n依据知识库【{rag_hits[0].title}】规范：停用设备禁止新建维修工单；"
                    "如需恢复使用或移交处置，请联系园区主管在管理后台调整设备状态。"
                    if rag_hits
                    else ""
                )
                return ChatResponse(
                    reply=f"已自动拦截本次报修申请：{reason}{kb_tip}",
                    mode="mock",
                    stage="blocked_equipment",
                    rag_hits=rag_hits,
                    tool_traces=tool_traces,
                )

            if not eq_res.get("ok"):
                return ChatResponse(
                    reply=f"无法校验设备 {eq_keyword} 状态：{eq_res.get('error', '请确认 8080 服务已运行')}",
                    mode="mock",
                    stage="general",
                    rag_hits=rag_hits,
                    tool_traces=tool_traces,
                )

            device = eq_res.get("matched")
            if not device:
                return ChatResponse(
                    reply=f"未在园区台账中找到编号或名称匹配“{eq_keyword}”的设备，请确认设备编号（例如 EQ-001、EQ-002）。",
                    mode="mock",
                    stage="general",
                    rag_hits=rag_hits,
                    tool_traces=tool_traces,
                )

            # 同时支持“查设备状态 + 顺便问对应物料库存”
            hint_mat = mat_keyword or MATERIAL_HINT_BY_DEVICE.get(device["code"], "")

            # B2: 若明确要求建单（如“排查无效，请建单”/“直接帮我报修”/紧急安全情况），且非单纯“怎么排查”提问
            should_draft = is_emergency or (has_draft_trigger and not is_consult_only)
            if should_draft:
                advice_summary = "；".join(rag_hits[0].self_check_steps[:3]) if rag_hits else ""
                description = self._build_fault_description(text, req.history, device)
                draft_res, draft_trace, draft = await self.toolbox.create_repair_order_draft(
                    session_id=req.session_id,
                    equipment_keyword=device["code"],
                    description=description,
                    self_check_advice=advice_summary,
                    material_keyword=hint_mat,
                )
                tool_traces.append(draft_trace)
                if draft is None:
                    return ChatResponse(
                        reply=f"未能生成工单草稿：{draft_res.get('reason') or draft_res.get('error', '请核实设备信息')}",
                        mode="mock",
                        stage="blocked_equipment" if draft_res.get("blocked") else "general",
                        rag_hits=rag_hits,
                        tool_traces=tool_traces,
                    )

                mat_note = ""
                if draft.suggested_materials:
                    m0 = draft.suggested_materials[0]
                    warn = "（当前处于低库存预警，请留意备料）" if m0.get("lowStock") else ""
                    mat_note = f"\n关联备件参考：{m0['name']} 余量 {m0['quantity']} {m0['unit']}，位置 {m0['location']}{warn}。"

                reply = (
                    f"已核实设备 {device['code']}（{device['name']}，{device['building']}{device['floor']}层）处于启用状态，"
                    f"并为您生成结构化报修工单草稿（草稿号 `{draft.draft_id}`，幂等请求号 `{draft.request_id}`）。\n"
                    f"为防止误操作写库，系统已开启 **Human-in-the-Loop 人工确认机制**：请在下方确认卡片核对内容并点击「确认提交工单」，"
                    f"确认后才会正式写入 8080 报修系统。{mat_note}"
                )
                return ChatResponse(
                    reply=reply,
                    mode="mock",
                    stage="draft_ready",
                    rag_hits=rag_hits,
                    tool_traces=tool_traces,
                    draft=draft,
                )

            # B3: 初次故障咨询 —— 先给 RAG 自助排查建议，再让用户决定是否建单
            if hint_mat:
                _, mat_trace = await self.toolbox.query_material_inventory(hint_mat)
                tool_traces.append(mat_trace)

            steps = rag_hits[0].self_check_steps if rag_hits else []
            if steps:
                step_lines = "\n".join(f"{idx}. {step}" for idx, step in enumerate(steps, start=1))
                source_title = rag_hits[0].title
            else:
                step_lines = "1. 确认设备供电与控制开关处于正常合闸位置。\n2. 观察是否存在异响、异味或跳闸报警。"
                source_title = "通用排查规范"

            reply = (
                f"已核查设备 **{device['code']} {device['name']}**（位于{device['building']}{device['floor']}层），当前台账状态：**已启用**。\n\n"
                f"根据知识库【{source_title}】，建议您先按以下步骤进行自助排查：\n{step_lines}\n\n"
                f"完成排查后若故障仍未解决，请回复 **「排查无效，帮我建单」**，我将为您生成待人工确认的报修工单草稿。"
            )
            return ChatResponse(
                reply=reply,
                mode="mock",
                stage="self_check",
                rag_hits=rag_hits,
                tool_traces=tool_traces,
            )

        # 场景 C：未识别出明确设备，但命中知识库或用户问一般性问题
        if rag_hits:
            hit = rag_hits[0]
            steps_text = "\n".join(f"{i}. {s}" for i, s in enumerate(hit.self_check_steps, start=1))
            reply = (
                f"为您检索到知识库参考【{hit.title}】：\n{steps_text}\n\n"
                "如需查询设备状态或发起报修，请告知设备编号（如 `EQ-001` 大厅照明、`EQ-002` 地下室排风机、`EQ-003` 旧会议室空调）。"
            )
            return ChatResponse(
                reply=reply,
                mode="mock",
                stage="self_check",
                rag_hits=rag_hits,
                tool_traces=tool_traces,
            )

        return ChatResponse(
            reply=(
                "您好，我是园区设备报修 AI 助手。我可以帮您：\n"
                "1. **故障自助排查**：描述设备故障现象，我先基于知识库提供排查步骤；\n"
                "2. **设备状态核查与停用拦截**：核验 EQ-001/EQ-002/EQ-003 等台账状态；\n"
                "3. **物料库存查询**：查询维修备件余量、存放位置及低库存预警；\n"
                "4. **人工确认建单**：生成带唯一幂等 UUID 的工单草稿，由您确认后安全写入 8080 系统。"
            ),
            mode="mock",
            stage="general",
            rag_hits=[],
            tool_traces=[],
        )

    async def _run_openai(self, req: ChatRequest) -> ChatResponse:
        client = self._get_openai_client()
        rag_hits = self.kb.search(req.message, top_k=2)
        kb_context = "\n\n".join(
            f"[{h.doc_id}] {h.title}\n{h.content}" for h in rag_hits
        ) or "暂无直接匹配的知识库段落。"

        system_prompt = (
            "你是《园区设备报修与维修工单管理系统》的 AI 智能报修助手。请严格遵循以下工作流与安全约束：\n"
            "1. 先参考下方【知识库检索结果】为用户提供清晰分步的自助排查建议；只有当用户反馈排查无效/仍需报修/情况紧急时，才生成报修工单草稿。\n"
            "2. 涉及具体设备时，必须调用 `query_equipment_status` 核验 8080 真实设备台账；若设备 `enabled=false`（如 EQ-003），必须明确告知用户已被自动拦截，禁止生成工单草稿。\n"
            "3. 用户询问维修备件、物料余量、位置或低库存预警时，调用 `query_material_inventory`。\n"
            "4. 建单只能调用 `create_repair_order_draft` 生成待人工确认的工单草稿（Human-in-the-Loop），绝对不能声称已直接写入正式工单库。\n"
            "5. 回复保持简洁、专业、使用简体中文。\n\n"
            f"【知识库检索结果】\n{kb_context}"
        )

        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for item in req.history[-8:]:
            messages.append({"role": item.role, "content": item.content})
        messages.append({"role": "user", "content": req.message})

        tool_traces: list[ToolTrace] = []
        created_draft: OrderDraft | None = None
        final_reply = ""

        for _ in range(self.settings.llm_max_tool_rounds):
            completion = await client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                tools=TOOL_SCHEMAS,
                tool_choice="auto",
                temperature=self.settings.llm_temperature,
            )
            choice = completion.choices[0].message
            tool_calls = getattr(choice, "tool_calls", None) or []

            if not tool_calls:
                final_reply = (choice.content or "").strip()
                break

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": choice.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in tool_calls
                ],
            }
            messages.append(assistant_msg)

            for tc in tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result_payload, trace, maybe_draft = await self.toolbox.dispatch_openai_tool(
                    tc.function.name,
                    args,
                    session_id=req.session_id,
                )
                tool_traces.append(trace)
                if maybe_draft is not None:
                    created_draft = maybe_draft
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result_payload, ensure_ascii=False),
                    }
                )

        if not final_reply:
            final_reply = "已完成工具核查，请查看下方状态与确认信息。"

        stage = self._infer_stage(tool_traces, created_draft, rag_hits)
        return ChatResponse(
            reply=final_reply,
            mode="openai",
            stage=stage,
            rag_hits=rag_hits,
            tool_traces=tool_traces,
            draft=created_draft,
        )

    @staticmethod
    def _infer_stage(
        tool_traces: list[ToolTrace],
        created_draft: OrderDraft | None,
        rag_hits: list[RagSnippet],
    ) -> str:
        if any(t.status == "blocked" for t in tool_traces):
            return "blocked_equipment"
        if created_draft is not None:
            return "draft_ready"
        if any(t.tool_name == "query_material_inventory" for t in tool_traces):
            return "inventory_info"
        if rag_hits:
            return "self_check"
        return "general"
