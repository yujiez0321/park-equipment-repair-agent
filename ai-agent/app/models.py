from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000, description="用户当前输入")
    session_id: str = Field(default="default", max_length=64, description="会话标识")
    history: list[ChatMessage] = Field(default_factory=list, description="可选上下文消息历史")
    mode_override: Literal["mock", "openai"] | None = Field(
        default=None, description="可选运行模式临时覆盖"
    )


class RagSnippet(BaseModel):
    doc_id: str
    title: str
    category: str
    score: float
    content: str
    self_check_steps: list[str] = Field(default_factory=list)


class ToolTrace(BaseModel):
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: Literal["ok", "blocked", "error"]
    summary: str
    result: dict[str, Any] = Field(default_factory=dict)


class OrderDraft(BaseModel):
    draft_id: str
    request_id: str
    session_id: str
    equipment_id: int
    equipment_code: str
    equipment_name: str
    building: str
    floor: str
    category: str
    description: str
    self_check_advice: str = ""
    suggested_materials: list[dict[str, Any]] = Field(default_factory=list)
    status: Literal["PENDING_CONFIRMATION", "CONFIRMED", "CANCELLED"] = "PENDING_CONFIRMATION"
    created_at: datetime
    confirmed_at: datetime | None = None
    order_id: int | None = None
    order_no: str | None = None
    backend_status: str | None = None


class ChatResponse(BaseModel):
    reply: str
    mode: Literal["mock", "openai"]
    stage: Literal[
        "self_check",
        "draft_ready",
        "blocked_equipment",
        "inventory_info",
        "general",
    ]
    rag_hits: list[RagSnippet] = Field(default_factory=list)
    tool_traces: list[ToolTrace] = Field(default_factory=list)
    draft: OrderDraft | None = None


class ConfirmDraftRequest(BaseModel):
    description_override: str | None = Field(
        default=None, max_length=500, description="可选人工微调后的故障描述（仅待确认态可改）"
    )


class ConfirmDraftResponse(BaseModel):
    draft: OrderDraft
    idempotent_replay: bool = False
    order: dict[str, Any]
    message: str


class CancelDraftResponse(BaseModel):
    draft: OrderDraft
    message: str
