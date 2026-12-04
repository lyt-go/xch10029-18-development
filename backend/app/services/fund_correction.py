"""银行补报记录：到账归期更正另有自己的记录，不回写原到账行。

- 更正后账期只由补报的实际入账日期推导，补登记日不能把上一期钱款
  挪进当前文件；
- 补报确认生效时，归属账期不符且尚未核销的工程对账核销单一律冻结，
  已核销的旧单保持原值，仍可按原文件与到账行核对。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.services.fund_flow import find_arrival, month_of, valid_date
from app.store import store


class FundCorrectionService(BaseModuleService):
    MODULE = "fund_correction"
    ENTITY = "银行补报记录"
    OPERATION_TERM = "确认生效"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "到账流水号", "原账期", "更正后账期", "实际入账日期",
        "补登记日期", "原文件号", "补报银行", "备注说明",
    ]
    REQUIRED_FIELDS = ["到账流水号", "实际入账日期"]
    STATUS_ORDER = ["已登记", "已生效"]
    ACTION_RULES = {"确认生效": "已生效"}
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        flow = str(values.get("到账流水号", "")).strip()
        posting = str(values.get("实际入账日期", "")).strip()
        if not valid_date(posting):
            return None, ["实际入账日期格式应为 YYYY-MM-DD"]
        arrival = find_arrival(flow)
        if arrival is None:
            return None, [f"到账流水号 {flow} 在资金台账中不存在"]
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        # 归期只认实际入账日期：更正后账期由补报的实际入账日期推导，
        # 与补登记日无关，页面传入的更正后账期不生效。
        entry["更正后账期"] = month_of(posting)
        original_posting = str(arrival.get("实际入账日期", "")).strip()
        entry["原账期"] = str(entry.get("原账期") or "").strip() or (
            month_of(original_posting) if original_posting else ""
        )
        entry["补登记日期"] = str(entry.get("补登记日期") or "").strip() or date.today().isoformat()
        if not str(entry.get("原文件号") or "").strip():
            files = sorted({
                str(v.get("账期文件号", ""))
                for v in store.rows("fund_writeoff")
                if str(v.get("到账流水号", "")).strip() == flow and str(v.get("账期文件号", ""))
            })
            entry["原文件号"] = "、".join(files)
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "确认生效":
            with store.edit(self.MODULE, "fund_writeoff"):
                return self._take_effect(entry_id)
        return super().run_action(entry_id, action)

    def _take_effect(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") == "已生效":
            return entry, f"补报记录 {entry_id} 已生效，重复确认不再冻结核销单"
        if entry.get("status") != "已登记":
            return None, f"补报记录 {entry_id} 当前为「{entry.get('status')}」，不能确认生效"
        entry["status"] = "已生效"
        entry["pending"] = False
        flow = str(entry.get("到账流水号", ""))
        target = str(entry.get("更正后账期", ""))
        frozen: list[str] = []
        for voucher in store.rows("fund_writeoff"):
            if str(voucher.get("到账流水号", "")) != flow:
                continue
            if voucher.get("status") not in ("待签领", "已签领"):
                continue
            if voucher.get("归属账期") == target:
                continue
            voucher["status"] = "已冻结"
            voucher["pending"] = False
            voucher["abnormal"] = True
            frozen.append(str(voucher.get("核销单号", "")))
        message = (
            f"补报已生效：到账 {flow} 归属 {target}（按实际入账日期归期）"
        )
        if frozen:
            message += f"，已冻结归属不符的核销单 {len(frozen)} 张（{'、'.join(frozen)}）"
        else:
            message += "，无需冻结的核销单"
        return entry, message
