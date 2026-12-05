from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from app.models import OrderDraft


class DraftStore:
    """工单草稿与 Human-in-the-Loop 状态持久化存储，保障确认前不写库与幂等重放。"""

    def __init__(self, store_path: Path | None = None) -> None:
        self._store_path = store_path
        self._lock = Lock()
        self._drafts: dict[str, OrderDraft] = {}
        self._confirmed_orders: dict[str, dict[str, Any]] = {}
        if self._store_path and self._store_path.exists():
            self._load()

    def _load(self) -> None:
        assert self._store_path is not None
        try:
            raw = json.loads(self._store_path.read_text(encoding="utf-8"))
            for k, v in raw.get("drafts", {}).items():
                self._drafts[k] = OrderDraft.model_validate(v)
            self._confirmed_orders = dict(raw.get("confirmed_orders", {}))
        except Exception:
            self._drafts = {}
            self._confirmed_orders = {}

    def _save(self) -> None:
        if not self._store_path:
            return
        self._store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "drafts": {k: v.model_dump(mode="json") for k, v in self._drafts.items()},
            "confirmed_orders": self._confirmed_orders,
        }
        self._store_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def create_draft(
        self,
        *,
        session_id: str,
        equipment: dict[str, Any],
        description: str,
        self_check_advice: str = "",
        suggested_materials: list[dict[str, Any]] | None = None,
    ) -> OrderDraft:
        draft_id = f"DRF-{uuid.uuid4().hex[:10].upper()}"
        request_id = str(uuid.uuid4())
        draft = OrderDraft(
            draft_id=draft_id,
            request_id=request_id,
            session_id=session_id,
            equipment_id=int(equipment["id"]),
            equipment_code=str(equipment["code"]),
            equipment_name=str(equipment["name"]),
            building=str(equipment.get("building", "")),
            floor=str(equipment.get("floor", "")),
            category=str(equipment.get("category", "")),
            description=description.strip(),
            self_check_advice=self_check_advice.strip(),
            suggested_materials=suggested_materials or [],
            status="PENDING_CONFIRMATION",
            created_at=datetime.now(timezone.utc),
        )
        with self._lock:
            self._drafts[draft_id] = draft
            self._save()
        return draft

    def get(self, draft_id: str) -> OrderDraft | None:
        with self._lock:
            return self._drafts.get(draft_id)

    def get_confirmed_order(self, draft_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._confirmed_orders.get(draft_id)

    def update_description_if_pending(self, draft_id: str, description: str) -> OrderDraft | None:
        with self._lock:
            draft = self._drafts.get(draft_id)
            if not draft or draft.status != "PENDING_CONFIRMATION":
                return draft
            updated = draft.model_copy(update={"description": description.strip()})
            self._drafts[draft_id] = updated
            self._save()
            return updated

    def mark_confirmed(self, draft_id: str, order: dict[str, Any]) -> OrderDraft:
        with self._lock:
            draft = self._drafts[draft_id]
            updated = draft.model_copy(
                update={
                    "status": "CONFIRMED",
                    "confirmed_at": datetime.now(timezone.utc),
                    "order_id": int(order["id"]),
                    "order_no": str(order["orderNo"]),
                    "backend_status": str(order.get("status", "NEW")),
                }
            )
            self._drafts[draft_id] = updated
            self._confirmed_orders[draft_id] = order
            self._save()
            return updated

    def cancel(self, draft_id: str) -> OrderDraft | None:
        with self._lock:
            draft = self._drafts.get(draft_id)
            if not draft:
                return None
            if draft.status == "PENDING_CONFIRMATION":
                draft = draft.model_copy(update={"status": "CANCELLED"})
                self._drafts[draft_id] = draft
                self._save()
            return draft
