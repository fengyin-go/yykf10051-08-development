# 养护窗口资金占款与费用台账接续测试
# 场景：K15 同一夜间窗口，甲 600 元、乙 800 元两笔合格方案，余额 1000 元，
# 并发办理只允许一份有效占款，占款结果同步费用台账并按责任方案核销。
from __future__ import annotations

import threading

import pytest

from app.services import SERVICES
from app.store import store


@pytest.fixture()
def window_case(tmp_path, monkeypatch):
    db_path = tmp_path / "reservation.sqlite3"
    monkeypatch.setenv("WORKBENCH_DB", str(db_path))
    # 重新初始化 Store，使每个用例拿到独立且只含种子数据的库。
    import app.store as store_module

    fresh = store_module.Store()
    monkeypatch.setattr(store_module, "store", fresh)
    import app.services.base as base_module
    import app.services.fundwindow as fund_module
    import app.services.repair as repair_module
    import app.services.budget as budget_module

    monkeypatch.setattr(base_module, "store", fresh)
    monkeypatch.setattr(fund_module, "store", fresh)
    monkeypatch.setattr(repair_module, "store", fresh)
    monkeypatch.setattr(budget_module, "store", fresh)

    fund = SERVICES["fundwindow"]
    repair = SERVICES["repair"]
    budget = SERVICES["budget"]

    window, missing = fund.create_entry(
        {"窗口编号": "K15-NIGHT", "养护窗口": "K15 夜间窗口", "初始余额": 1000}
    )
    assert not missing
    plan_a, _ = repair.create_entry(
        {
            "方案编号": "JIA-600",
            "养护窗口": "K15-NIGHT",
            "病害类型": "裂缝",
            "处置措施": "当晚灌缝施工",
            "预估造价": 600,
            "负责人": "甲",
        }
    )
    plan_b, _ = repair.create_entry(
        {
            "方案编号": "YI-800",
            "养护窗口": "K15-NIGHT",
            "病害类型": "雨季积水",
            "处置措施": "一并疏通排水",
            "预估造价": 800,
            "负责人": "乙",
        }
    )
    return {
        "fund": fund,
        "repair": repair,
        "budget": budget,
        "window": window,
        "plan_a": plan_a,
        "plan_b": plan_b,
    }


def _refresh(case):
    fund = case["fund"]
    repair = case["repair"]
    budget = case["budget"]
    case["window"] = fund.get_entry(case["window"]["id"])
    case["plan_a"] = repair.get_entry(case["plan_a"]["id"])
    case["plan_b"] = repair.get_entry(case["plan_b"]["id"])
    return case


def test_single_plan_reservation_reduces_balance(window_case):
    """只提交 600 元方案并确认，余额 1000 -> 400。"""
    case = window_case
    repair = case["repair"]
    entry, message = repair.run_action(case["plan_a"]["id"], "方案确认")
    assert entry is not None
    assert entry["status"] == "已确认"
    assert entry["占款状态"] == "已占款"
    assert entry["占款金额"] == 600.0
    assert entry["占款回执"] == f"OCC-{case['plan_a']['id']:04d}"
    case = _refresh(case)
    assert case["window"]["当前余额"] == 400.0
    assert case["window"]["已占款金额"] == 600.0
    assert "余额 400" in message


def test_retry_same_confirmation_is_idempotent(window_case):
    """同一方案重复确认不新增预留，余额保持 400。"""
    case = window_case
    repair = case["repair"]
    first, _ = repair.run_action(case["plan_a"]["id"], "方案确认")
    receipt = first["占款回执"]
    second, message = repair.run_action(case["plan_a"]["id"], "方案确认")
    assert second is not None
    assert second["占款回执"] == receipt
    case = _refresh(case)
    assert case["window"]["当前余额"] == 400.0
    assert case["window"]["已占款金额"] == 600.0
    ledgers = [
        row for row in case["budget"].list_entries()[0] if row["占款回执"] == receipt
    ]
    assert len(ledgers) == 1
    assert "重复确认不重复占款" in message


def test_concurrent_confirmation_only_one_wins(window_case):
    """两笔都已送达未签发时并发确认同一窗口，只允许一份有效占款。"""
    case = window_case
    repair = case["repair"]
    # 两笔方案都先进入待确认（模拟已送达、未签发）。
    repair.run_action(case["plan_a"]["id"], "提交确认")
    repair.run_action(case["plan_b"]["id"], "提交确认")
    results: dict[str, tuple] = {}
    barrier = threading.Barrier(2)

    def confirm(key, plan_id):
        barrier.wait()
        results[key] = repair.run_action(plan_id, "方案确认")

    t_a = threading.Thread(target=confirm, args=("a", case["plan_a"]["id"]))
    t_b = threading.Thread(target=confirm, args=("b", case["plan_b"]["id"]))
    t_a.start()
    t_b.start()
    t_a.join(timeout=30)
    t_b.join(timeout=30)

    case = _refresh(case)
    outcomes = {
        "a": (case["plan_a"]["status"], case["plan_a"].get("占款状态")),
        "b": (case["plan_b"]["status"], case["plan_b"].get("占款状态")),
    }
    winners = [key for key, value in outcomes.items() if value == ("已确认", "已占款")]
    queued = [key for key, value in outcomes.items() if value == ("待确认", "排队中")]
    assert len(winners) == 1
    assert len(queued) == 1

    winner_key = winners[0]
    loser_key = queued[0]
    winner_plan = case["plan_a"] if winner_key == "a" else case["plan_b"]
    loser_plan = case["plan_b"] if loser_key == "b" else case["plan_a"]
    winner_amount = winner_plan["占款金额"]
    loser_amount = loser_plan["预估造价"]

    winner_entry, winner_message = results[winner_key]
    loser_entry, loser_message = results[loser_key]
    assert winner_entry is not None
    assert loser_entry is None
    # 窗口余额只被扣一笔，且总占用不超过当时余额 1000 元。
    assert case["window"]["当前余额"] == 1000.0 - winner_amount
    assert case["window"]["已占款金额"] == winner_amount
    assert winner_amount <= 1000.0
    assert loser_amount > case["window"]["当前余额"]
    assert "余额" in loser_message and "继续排队" in loser_message

    # 台账可核对本轮谁拿到钱、拿了多少，以及排队方与剩余额度。
    snapshot = case["fund"].window_snapshot("K15-NIGHT")
    assert snapshot["当前余额"] == 1000.0 - winner_amount
    assert len(snapshot["有效占款"]) == 1
    occupied = snapshot["有效占款"][0]
    assert occupied["方案编号"] == winner_plan["方案编号"]
    assert occupied["占款金额"] == winner_amount
    assert occupied["占款回执"] == winner_plan["占款回执"]
    assert len(snapshot["排队方案"]) == 1
    queued_row = snapshot["排队方案"][0]
    assert queued_row["方案编号"] == loser_plan["方案编号"]
    assert queued_row["申请金额"] == loser_amount
    assert str(snapshot["当前余额"]) in queued_row["占款状态说明"]
    assert snapshot["排队方案数"] == 1


def test_loser_cannot_take_more_than_available_balance(window_case):
    """有效占用不得超过当时余额：800 元方案在只剩 400 元时必须排队。"""
    case = window_case
    repair = case["repair"]
    repair.run_action(case["plan_a"]["id"], "方案确认")
    entry, message = repair.run_action(case["plan_b"]["id"], "方案确认")
    assert entry is None
    case = _refresh(case)
    assert case["plan_b"]["status"] == "待确认"
    assert case["plan_b"]["占款状态"] == "排队中"
    assert case["plan_b"].get("占款回执") is None
    assert case["window"]["当前余额"] == 400.0


def test_budget_ledger_follows_confirmed_plan(window_case):
    """占款确认同步登记台账，结算员凭回执核对可核销额度。"""
    case = window_case
    repair = case["repair"]
    budget = case["budget"]
    confirmed, _ = repair.run_action(case["plan_a"]["id"], "方案确认")
    receipt = confirmed["占款回执"]

    items, _ = budget.list_entries()
    ledger = next(row for row in items if row["占款回执"] == receipt)
    assert ledger["台账编号"] == f"BUDG-{receipt}"
    assert ledger["关联方案"] == "JIA-600"
    assert ledger["责任方案id"] == case["plan_a"]["id"]
    assert ledger["占款金额"] == 600.0
    assert ledger["可核销额度"] == 600.0
    assert ledger["已发生金额"] == 0.0
    assert ledger["养护窗口"] == "K15-NIGHT"
    assert ledger["status"] == "待确认"

    # 刷新台账后金额口径仍与确认回执一致。
    again = budget.get_entry(ledger["id"])
    assert again["占款回执"] == receipt
    assert again["可核销额度"] == confirmed["占款金额"]


def test_expenditure_posting_validates_plan_and_amount(window_case):
    """核销校验责任方案与已发生金额，超额支出被拒绝且不改动已发生金额。"""
    case = window_case
    repair = case["repair"]
    budget = case["budget"]
    confirmed, _ = repair.run_action(case["plan_a"]["id"], "方案确认")
    receipt = confirmed["占款回执"]
    ledger = next(
        row for row in budget.list_entries()[0] if row["占款回执"] == receipt
    )

    posted, message = budget.run_action(
        ledger["id"], "支出落账", {"支出金额": 200}
    )
    assert posted is not None
    assert posted["已发生金额"] == 200.0
    assert posted["发生金额"] == 200.0
    assert "责任方案仍为JIA-600" in message

    # 再落 500 会累计到 700，超出 600 的可核销额度。
    blocked, block_message = budget.run_action(
        ledger["id"], "支出落账", {"支出金额": 500}
    )
    assert blocked is None
    assert "超过可核销额度" in block_message
    refreshed = budget.get_entry(ledger["id"])
    assert refreshed["已发生金额"] == 200.0

    # 补齐到额度上限可以成功。
    rest, _ = budget.run_action(ledger["id"], "支出落账", {"支出金额": 400})
    assert rest["已发生金额"] == 600.0
    assert rest["关联方案"] == "JIA-600"


def test_queued_plan_cannot_inherit_old_receipt(window_case):
    """排队方案没有自己的回执，旧方案已入账款项保持原归属。"""
    case = window_case
    repair = case["repair"]
    budget = case["budget"]
    confirmed, _ = repair.run_action(case["plan_a"]["id"], "方案确认")
    receipt = confirmed["占款回执"]
    ledger = next(
        row for row in budget.list_entries()[0] if row["占款回执"] == receipt
    )
    budget.run_action(ledger["id"], "支出落账", {"支出金额": 200})

    # 乙仍排队，未生成乙的台账。
    blocked, _ = repair.run_action(case["plan_b"]["id"], "方案确认")
    assert blocked is None
    items, _ = budget.list_entries()
    yi_ledgers = [row for row in items if row["关联方案"] == "YI-800"]
    assert yi_ledgers == []

    # 给乙补余额后乙拿到自己的新回执；甲的旧材料和已发生金额仍归甲。
    fund = case["fund"]
    fund.run_action(case["window"]["id"], "窗口补款", {"补款金额": 500})
    yi_confirmed, yi_message = repair.run_action(case["plan_b"]["id"], "方案确认")
    assert yi_confirmed is not None
    assert yi_confirmed["占款回执"] != receipt
    assert "OCC-" in yi_confirmed["占款回执"]

    items, _ = budget.list_entries()
    jia = next(row for row in items if row["占款回执"] == receipt)
    yi = next(row for row in items if row["关联方案"] == "YI-800")
    assert jia["关联方案"] == "JIA-600"
    assert jia["已发生金额"] == 200.0
    assert jia["占款金额"] == 600.0
    assert yi["占款回执"] == yi_confirmed["占款回执"]
    assert yi["已发生金额"] == 0.0
    assert yi["可核销额度"] == 800.0

    snapshot = fund.window_snapshot("K15-NIGHT")
    assert snapshot["排队方案数"] == 0
    assert snapshot["当前余额"] == 100.0
    assert {row["方案编号"] for row in snapshot["有效占款"]} == {
        "JIA-600",
        "YI-800",
    }


def test_queued_plan_reuses_nothing_after_new_plan_approved(window_case):
    """新方案批准不换名：旧台账的责任方案与回执不被后续确认改写。"""
    case = window_case
    repair = case["repair"]
    budget = case["budget"]
    fund = case["fund"]
    confirmed, _ = repair.run_action(case["plan_a"]["id"], "方案确认")
    old_receipt = confirmed["占款回执"]
    old_ledger = next(
        row for row in budget.list_entries()[0] if row["占款回执"] == old_receipt
    )
    budget.run_action(old_ledger["id"], "支出落账", {"支出金额": 200})

    fund.run_action(case["window"]["id"], "窗口补款", {"补款金额": 500})
    repair.run_action(case["plan_b"]["id"], "方案确认")

    old_after = budget.get_entry(old_ledger["id"])
    assert old_after["责任方案id"] == case["plan_a"]["id"]
    assert old_after["关联方案"] == "JIA-600"
    assert old_after["占款回执"] == old_receipt
    assert old_after["已发生金额"] == 200.0


def test_invalid_amounts_are_rejected(window_case):
    """金额字段必须可解析为正数，非法造价不能占款。"""
    case = window_case
    repair = case["repair"]
    repair.run_action(case["plan_a"]["id"], "方案确认")
    bad, missing = repair.create_entry(
        {
            "方案编号": "BAD-001",
            "养护窗口": "K15-NIGHT",
            "病害类型": "坑槽",
            "处置措施": "修补",
            "预估造价": "不是金额",
        }
    )
    assert not missing
    entry, message = repair.run_action(bad["id"], "方案确认")
    assert entry is None
    assert "预估造价" in message
    case = _refresh(case)
    assert case["window"]["当前余额"] == 400.0


def test_unknown_window_blocks_confirmation(window_case):
    """方案指向未登记资金窗口时不能占款，余额不受影响。"""
    case = window_case
    repair = case["repair"]
    orphan, _ = repair.create_entry(
        {
            "方案编号": "ORPHAN-1",
            "养护窗口": "NO-SUCH-WINDOW",
            "病害类型": "车辙",
            "处置措施": "铣刨",
            "预估造价": 100,
        }
    )
    entry, message = repair.run_action(orphan["id"], "方案确认")
    assert entry is None
    assert "未登记资金台账" in message
    case = _refresh(case)
    assert case["window"]["当前余额"] == 1000.0


def test_window_topup_then_queued_plan_succeeds(window_case):
    """补余额后排队方案可接续确认，占用后剩余额度重新核算。"""
    case = window_case
    repair = case["repair"]
    fund = case["fund"]
    repair.run_action(case["plan_a"]["id"], "方案确认")
    blocked, _ = repair.run_action(case["plan_b"]["id"], "方案确认")
    assert blocked is None
    fund.run_action(case["window"]["id"], "窗口补款", {"补款金额": 500})
    case = _refresh(case)
    assert case["window"]["当前余额"] == 900.0

    confirmed, message = repair.run_action(case["plan_b"]["id"], "方案确认")
    assert confirmed is not None
    assert confirmed["占款金额"] == 800.0
    case = _refresh(case)
    assert case["window"]["当前余额"] == 100.0
    assert case["window"]["已占款金额"] == 1400.0
    assert "余额 100" in message


def test_occupied_plan_cannot_be_withdrawn(window_case):
    """已占款方案的撤回被拒绝，预留资金和接续台账不脱离跟踪。"""
    case = window_case
    repair = case["repair"]
    repair.run_action(case["plan_a"]["id"], "方案确认")
    entry, message = repair.run_action(case["plan_a"]["id"], "撤回记录")
    assert entry is None
    assert "不能撤回" in message
    case = _refresh(case)
    assert case["plan_a"]["status"] == "已确认"
    assert case["plan_a"]["占款状态"] == "已占款"
    assert case["window"]["当前余额"] == 400.0


def test_manual_ledger_without_receipt_cannot_post_expense(window_case):
    """没有真实占款回执的台账不能核销：伪造回执会被责任方案校验拦下。"""
    case = window_case
    budget = case["budget"]
    manual, missing = budget.create_entry(
        {
            "台账编号": "MANUAL-1",
            "费用类别": "其他费用",
            "关联方案": "JIA-600",
            "占款回执": "OCC-FAKE",
            "可核销额度": 100,
        }
    )
    assert not missing
    entry, message = budget.run_action(
        manual["id"], "支出落账", {"支出金额": 50}
    )
    assert entry is None
    assert "回执" in message


def test_duplicate_window_registration_rejected(tmp_path, monkeypatch):
    db_path = tmp_path / "dup.sqlite3"
    monkeypatch.setenv("WORKBENCH_DB", str(db_path))
    import app.store as store_module

    fresh = store_module.Store()
    monkeypatch.setattr(store_module, "store", fresh)
    import app.services.base as base_module
    import app.services.fundwindow as fund_module

    monkeypatch.setattr(base_module, "store", fresh)
    monkeypatch.setattr(fund_module, "store", fresh)
    fund = SERVICES["fundwindow"]
    fund.create_entry(
        {"窗口编号": "DUP-1", "养护窗口": "重复窗口", "初始余额": 100}
    )
    with pytest.raises(Exception):
        fund.create_entry(
            {"窗口编号": "DUP-1", "养护窗口": "重复窗口", "初始余额": 200}
        )
