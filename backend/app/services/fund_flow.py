"""银行到账共享规则：归期只认实际入账日期，补报更正另有自己的记录。

资金台账的到账行是银行到账的原始记录，任何模块都不得回写覆盖；
补报更正存放在 fund_correction，生效后通过 effective_period_for 参与归期判定。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.store import store


def valid_date(value: str) -> bool:
    try:
        date.fromisoformat(str(value).strip())
    except ValueError:
        return False
    return True


def valid_period(value: str) -> bool:
    """账期格式 YYYY-MM，且必须是真实月份。"""
    text = str(value).strip()
    if len(text) != 7 or text[4] != "-":
        return False
    return valid_date(f"{text}-01")


def month_of(date_str: str) -> str:
    """实际入账日期 -> 归属账期（YYYY-MM）。归期只由实际入账日期决定。"""
    return str(date_str).strip()[:7]


def find_arrival(flow_no: str) -> dict[str, Any] | None:
    """按银行流水号在资金台账里查到账行（原始记录，只读）。"""
    flow = str(flow_no).strip()
    for row in store.rows("fund_allocate"):
        if str(row.get("到账流水号", "")).strip() == flow:
            return row
    return None


def effective_period_for(flow_no: str) -> str | None:
    """到账的有效归属账期。

    已生效的银行补报优先（以补报记录里的实际入账日期推导，与补登记日无关），
    否则按资金台账到账行的实际入账日期归期。
    """
    flow = str(flow_no).strip()
    corrections = [
        row for row in store.rows("fund_correction")
        if str(row.get("到账流水号", "")).strip() == flow and row.get("status") == "已生效"
    ]
    if corrections:
        return str(corrections[-1].get("更正后账期", "")).strip() or None
    arrival = find_arrival(flow)
    if arrival is None:
        return None
    posting = str(arrival.get("实际入账日期", "")).strip()
    return month_of(posting) if posting else None
