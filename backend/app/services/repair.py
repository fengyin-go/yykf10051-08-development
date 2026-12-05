"""养护方案领域服务：方案确认即按养护窗口办理资金占款，并向费用台账接续登记。

规则：
- 同一养护窗口的多笔方案共用一份窗口余额，一笔有效占款不得超过当时余额；
- 同一次占款确认里只有一份方案能拿到钱，余额不足的合格方案保留待确认并排队；
- 重复确认同一方案按原回执幂等返回，不多占一笔预留；
- 占款结果与费用台账在同一事务内落库，台账继承责任方案与已确认金额。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.fundwindow import FUND_MODULE
from app.services.money import ZERO, parse_amount, to_number
from app.store import store

BUDGET_MODULE = "budget"


class RepairService(BaseModuleService):
    MODULE = "repair"
    ENTITY = "养护方案"
    OPERATION_TERM = "方案确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "方案编号", "养护窗口", "病害类型", "处置措施", "预估造价",
        "负责人", "占款状态", "占款金额", "占款回执", "附注",
    ]
    REQUIRED_FIELDS = ["方案编号", "养护窗口", "病害类型", "处置措施", "预估造价"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"方案确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    CONFIRM_ACTION = "方案确认"

    def run_action(
        self,
        entry_id: int,
        action: str,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "撤回记录":
            with store.edit(self.MODULE):
                entry = store.find(self.MODULE, entry_id)
                if entry is not None and entry.get("占款状态") == "已占款":
                    return None, (
                        "方案已占款且费用台账已接续，不能撤回；"
                        "请凭占款回执在费用台账完成核销"
                    )
        if action != self.CONFIRM_ACTION:
            return super().run_action(entry_id, action, params)
        # 方案确认要同时写方案、窗口资金和费用台账，三处必须在同一事务内提交。
        with store.edit(self.MODULE, extra_modules=(FUND_MODULE, BUDGET_MODULE)):
            return self._confirm_plan(entry_id)

    def _confirm_plan(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 幂等：已确认方案的重复确认直接回原回执，余额与台账都不再变动。
        if entry.get("status") == "已确认" and entry.get("占款状态") == "已占款":
            return entry, (
                f"方案{entry['方案编号']}已持有占款回执{entry['占款回执']}，"
                "重复确认不重复占款"
            )

        if entry.get("status") not in ("草稿", "待确认"):
            return None, f"方案当前状态为{entry.get('status')}，不能再办理方案确认"

        amount = parse_amount(entry.get("预估造价"))
        if amount is None or amount <= ZERO:
            return None, "预估造价必须是大于 0 的金额，无法办理占款"

        window_code = str(entry.get("养护窗口") or "").strip()
        window = next(
            (row for row in store.rows(FUND_MODULE) if row.get("窗口编号") == window_code),
            None,
        )
        if window is None:
            return None, f"养护窗口 {window_code} 未登记资金台账，无法占款"

        balance = parse_amount(window["当前余额"])
        if amount > balance:
            # 合格方案不因余额不足作废：转入待确认队列，等窗口补款后再确认。
            entry["status"] = "待确认"
            entry["占款状态"] = "排队中"
            entry["占款说明"] = (
                f"窗口 {window_code} 当前余额 {to_number(balance)} 元，"
                f"不足以占用 {to_number(amount)} 元，继续排队"
            )
            entry["pending"] = True
            return None, (
                f"窗口 {window_code} 余额 {to_number(balance)} 元，"
                f"不足方案{entry['方案编号']}申请的 {to_number(amount)} 元，方案继续排队"
            )

        receipt = f"OCC-{entry['id']:04d}"
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["占款状态"] = "已占款"
        entry["占款金额"] = to_number(amount)
        entry["占款回执"] = receipt
        entry["占款说明"] = f"窗口 {window_code} 已确认占款 {to_number(amount)} 元"

        window["当前余额"] = to_number(balance - amount)
        window["已占款金额"] = to_number(
            parse_amount(window.get("已占款金额")) + amount
        )

        self._open_budget_ledger(entry, window_code, amount, receipt)
        return entry, (
            f"方案{entry['方案编号']}确认成功，占款回执 {receipt}，"
            f"占用 {to_number(amount)} 元，窗口余额 {window['当前余额']} 元"
        )

    def _open_budget_ledger(
        self,
        entry: dict[str, Any],
        window_code: str,
        amount: Any,
        receipt: str,
    ) -> None:
        """占款确认同步登记费用台账，结算员凭回执在可核销额度内接续支出落账。"""
        store.touch_module(BUDGET_MODULE)
        budgets = store.rows(BUDGET_MODULE)
        if any(row.get("占款回执") == receipt for row in budgets):
            return
        ledger = {
            "id": max((int(row.get("id", 0)) for row in budgets), default=0) + 1,
            "台账编号": f"BUDG-{receipt}",
            "费用类别": "养护工程占款",
            "关联方案": entry["方案编号"],
            "责任方案id": entry["id"],
            "养护窗口": window_code,
            "占款回执": receipt,
            "占款金额": to_number(amount),
            "可核销额度": to_number(amount),
            "已发生金额": to_number(ZERO),
            "发生金额": to_number(ZERO),
            "负责人": entry.get("负责人"),
            "附注": f"由方案确认占款自动登记，窗口 {window_code}",
            "status": "待确认",
            "pending": True,
            "abnormal": False,
        }
        budgets.append(ledger)
