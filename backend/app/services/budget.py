"""费用台账领域服务：从批准方案的占款回执接续，按责任方案和可核销额度核销支出。

规则：
- 台账由方案确认占款时自动登记，绑定责任方案与占款回执，可核销额度等于占款金额；
- 支出落账必须带责任方案的占款回执，累计已发生金额不得超过可核销额度；
- 已入账款项始终归原责任方案，其他排队方案不能继承旧回执；
- 台账刷新后金额口径与占款确认回执保持一致，原金额和责任方案可继续追查。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.money import ZERO, parse_amount, to_number
from app.store import store

REPAIR_MODULE = "repair"
POST_ACTION = "支出落账"


class BudgetService(BaseModuleService):
    MODULE = "budget"
    ENTITY = "费用台账"
    OPERATION_TERM = "台账确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "台账编号", "费用类别", "关联方案", "养护窗口", "占款回执",
        "占款金额", "可核销额度", "已发生金额", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["台账编号", "费用类别", "关联方案", "占款回执", "可核销额度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "台账确认": "已确认",
        POST_ACTION: "待确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action != POST_ACTION:
            return super().run_action(entry_id, action, params)
        with store.edit(self.MODULE, extra_modules=(REPAIR_MODULE,)):
            return self._post_expense(entry_id, params or {})

    def _post_expense(
        self,
        entry_id: int,
        params: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if not entry.get("占款回执"):
            return None, "该台账没有方案占款回执，不能办理支出落账"

        amount = parse_amount(params.get("支出金额"))
        if amount is None or amount <= ZERO:
            return None, "支出金额必须是大于 0 的金额"

        plan = next(
            (row for row in store.rows(REPAIR_MODULE)
             if row.get("id") == entry.get("责任方案id")),
            None,
        )
        if plan is None or plan.get("占款回执") != entry.get("占款回执"):
            # 排队方案没有自己的回执，旧方案已入账款项不随新方案批准换名。
            return None, "占款回执与责任方案不匹配，不能借用其他方案的回执核销"
        if plan.get("status") != "已确认":
            return None, f"责任方案{plan.get('方案编号')}尚未确认占款，不能核销"

        spent = parse_amount(entry.get("已发生金额"))
        limit = parse_amount(entry.get("可核销额度"))
        if spent + amount > limit:
            return None, (
                f"本次支出 {to_number(amount)} 元后累计 {to_number(spent + amount)} 元，"
                f"超过可核销额度 {to_number(limit)} 元"
            )

        entry["已发生金额"] = to_number(spent + amount)
        # 发生金额保留与已发生金额同口径，列表和导出仍能按原字段追查金额。
        entry["发生金额"] = entry["已发生金额"]
        entry["status"] = "待确认"
        entry["pending"] = True
        entry["abnormal"] = False
        return entry, (
            f"台账{entry['台账编号']}支出落账 {to_number(amount)} 元，"
            f"累计已发生 {entry['已发生金额']} 元，"
            f"剩余可核销 {to_number(limit - spent - amount)} 元，"
            f"责任方案仍为{entry['关联方案']}"
        )
