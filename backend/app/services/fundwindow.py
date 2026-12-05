"""养护窗口资金服务：同一养护窗口的方案确认共用一份余额，只允许一笔有效占款。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService, DomainError
from app.services.money import ZERO, parse_amount, to_number
from app.store import store

FUND_MODULE = "fundwindow"
REPAIR_MODULE = "repair"


class FundWindowService(BaseModuleService):
    MODULE = FUND_MODULE
    ENTITY = "养护窗口资金"
    OPERATION_TERM = "窗口确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "窗口编号", "养护窗口", "初始余额", "当前余额", "已占款金额", "排队方案数", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["窗口编号", "养护窗口", "初始余额"]
    STATUS_ORDER = ["启用中", "已停用"]
    ACTION_RULES = {"窗口补款": "启用中", "停用窗口": "已停用"}
    NEGATIVE_ACTIONS = ["停用窗口"]
    TOPUP_ACTION = "窗口补款"

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        amount = parse_amount(values.get("初始余额"))
        if amount is None or amount < ZERO:
            raise DomainError("初始余额必须是不小于 0 的金额")
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            code = str(values["窗口编号"]).strip()
            if any(row.get("窗口编号") == code for row in rows):
                raise DomainError(f"窗口编号 {code} 已登记，不能重复建窗")
            entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
            entry.update({
                "窗口编号": code,
                "养护窗口": str(values["养护窗口"]).strip(),
                "初始余额": to_number(amount),
                "当前余额": to_number(amount),
                "已占款金额": to_number(ZERO),
                "负责人": values.get("负责人"),
                "附注": values.get("附注"),
            })
            entry["status"] = self.STATUS_ORDER[0]
            entry["pending"] = False
            entry["abnormal"] = False
            rows.append(entry)
            return entry, []

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        items, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
        for item in items:
            item["排队方案数"] = self._queue_count(item["窗口编号"])
        return items, total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = super().get_entry(entry_id)
        if entry is not None:
            entry["排队方案数"] = self._queue_count(entry["窗口编号"])
        return entry

    def _queue_count(self, window_code: str) -> int:
        return sum(
            1 for row in store.rows(REPAIR_MODULE)
            if row.get("养护窗口") == window_code
            and row.get("占款状态") == "排队中"
            and row.get("status") == "待确认"
        )

    def run_action(
        self,
        entry_id: int,
        action: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action != self.TOPUP_ACTION:
            return super().run_action(entry_id, action, params)
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            amount = parse_amount((params or {}).get("补款金额"))
            if amount is None or amount <= ZERO:
                return None, "补款金额必须是大于 0 的金额"
            entry["当前余额"] = to_number(parse_amount(entry["当前余额"]) + amount)
            entry["status"] = self.STATUS_ORDER[0]
            entry["pending"] = False
            return entry, f"窗口已补款 {to_number(amount)} 元，当前余额 {entry['当前余额']} 元"

    def window_snapshot(self, window_code: str) -> dict[str, Any]:
        """结算员核对同一养护窗口本轮占款结果的统一视图。"""
        window = next(
            (row for row in store.rows(self.MODULE) if row.get("窗口编号") == window_code),
            None,
        )
        if window is None:
            raise DomainError(f"养护窗口 {window_code} 未登记资金台账")
        plans = [row for row in store.rows(REPAIR_MODULE) if row.get("养护窗口") == window_code]
        occupied = [row for row in plans if row.get("占款状态") == "已占款"]
        queued = [
            row for row in plans
            if row.get("占款状态") == "排队中" and row.get("status") == "待确认"
        ]
        return {
            "窗口编号": window_code,
            "养护窗口": window.get("养护窗口"),
            "初始余额": window.get("初始余额"),
            "当前余额": window.get("当前余额"),
            "已占款金额": window.get("已占款金额"),
            "有效占款": [
                {
                    "方案编号": row.get("方案编号"),
                    "方案id": row.get("id"),
                    "占款金额": row.get("占款金额"),
                    "占款回执": row.get("占款回执"),
                }
                for row in occupied
            ],
            "排队方案": [
                {
                    "方案编号": row.get("方案编号"),
                    "方案id": row.get("id"),
                    "申请金额": row.get("预估造价"),
                    "占款状态说明": row.get("占款说明"),
                }
                for row in queued
            ],
            "排队方案数": len(queued),
        }
