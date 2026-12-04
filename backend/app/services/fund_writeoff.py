"""工程对账核销单：账期文件签领与银行到账核销的领域规则。

核心约束：
- 同一银行到账只可核销一次，重导出单、重复点确认都不能形成两次结算；
- 到账归期按实际入账日期，涉及更正的上期款在本期不得被核销；
- 核销成立时同步把关联资金台账登记为已使用（真实核销），资金结算登记
  不覆盖原核销单已签过的值。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.services.fund_flow import effective_period_for, find_arrival
from app.store import store


class FundWriteoffService(BaseModuleService):
    MODULE = "fund_writeoff"
    ENTITY = "工程对账核销单"
    OPERATION_TERM = "签领文件"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "核销单号", "账期文件号", "到账流水号", "关联资金台账", "核销金额",
        "归属账期", "签领班组", "抵扣结算", "核销日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["账期文件号", "到账流水号"]
    STATUS_ORDER = ["待签领", "已签领", "已冻结", "已核销"]
    ACTION_RULES = {"签领文件": "已签领", "确认核销": "已核销"}
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------
    # 登记（含手工补单）：归属账期一律按到账有效归期推导，不接受页面指定
    # ------------------------------------------------------------------
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        flow = str(values.get("到账流水号", "")).strip()
        file_no = str(values.get("账期文件号", "")).strip()
        arrival = find_arrival(flow)
        if arrival is None:
            return None, [f"到账流水号 {flow} 在资金台账中不存在"]
        posting = str(arrival.get("实际入账日期", "")).strip()
        if not posting:
            return None, [f"到账 {flow} 缺少实际入账日期，无法归期"]
        effective = effective_period_for(flow)
        rows = store.rows(self.MODULE)
        if any(
            str(v.get("账期文件号", "")) == file_no
            and str(v.get("到账流水号", "")) == flow
            for v in rows
        ):
            return None, [f"账期文件 {file_no} 已包含到账 {flow} 的核销单，重导不再出单"]
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["核销单号"] = str(entry.get("核销单号") or "").strip() or f"WO-{entry['id']:04d}"
        entry["关联资金台账"] = f"fund_allocate-{arrival['id']}"
        entry["核销金额"] = entry.get("核销金额") or arrival.get("到账金额", 0)
        entry["归属账期"] = effective
        entry["抵扣结算"] = str(entry.get("抵扣结算") or "").strip() or str(arrival.get("关联工程", ""))
        entry["核销日期"] = str(entry.get("核销日期") or "").strip()
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    # ------------------------------------------------------------------
    # 动作：签领走通用流转；确认核销需要联动资金台账，单独开多模块事务
    # ------------------------------------------------------------------
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "确认核销":
            with store.edit(self.MODULE, "fund_allocate"):
                return self._confirm(entry_id)
        if action == "签领文件":
            with store.edit(self.MODULE):
                return self._sign(entry_id)
        return super().run_action(entry_id, action)

    def _sign(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "待签领":
            return None, f"核销单 {entry.get('核销单号')} 当前为「{entry.get('status')}」，不能重复签领"
        flow = str(entry.get("到账流水号", ""))
        effective = effective_period_for(flow)
        if effective is not None and effective != entry.get("归属账期"):
            return None, (
                f"到账 {flow} 经银行补报更正归属 {effective}，"
                f"本期文件 {entry.get('账期文件号')} 不得签领核销"
            )
        entry["status"] = "已签领"
        entry["pending"] = True
        return entry, f"{self.ENTITY} {entry.get('核销单号')} 已签领"

    def _confirm(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        flow = str(entry.get("到账流水号", ""))
        file_no = str(entry.get("账期文件号", ""))
        # 重复点确认：已核销的单据原样返回，不再形成第二次结算
        if entry.get("status") == "已核销":
            return entry, (
                f"核销单 {entry.get('核销单号')} 已于 {entry.get('核销日期')} 完成核销，"
                "重复确认不再生成结算"
            )
        if entry.get("status") == "已冻结":
            return None, (
                f"核销单 {entry.get('核销单号')} 已冻结：到账 {flow} 涉及账期更正，"
                f"本期文件 {file_no} 不得核销"
            )
        if entry.get("status") != "已签领":
            return None, f"核销单 {entry.get('核销单号')} 尚未签领，请先办理签领"
        # 涉及更正的上期款在本期不得被核销：归期以已生效补报为准
        effective = effective_period_for(flow)
        if effective is not None and effective != entry.get("归属账期"):
            entry["status"] = "已冻结"
            entry["pending"] = False
            entry["abnormal"] = True
            return None, (
                f"到账 {flow} 经银行补报更正归属 {effective}，"
                f"本期文件 {file_no} 不得核销，核销单已冻结"
            )
        # 同一到账只可核销一次：其他核销单（含重导出的独立凭单）已核销即拒绝
        for other in store.rows(self.MODULE):
            if (
                other.get("id") != entry.get("id")
                and str(other.get("到账流水号", "")) == flow
                and other.get("status") == "已核销"
            ):
                return None, (
                    f"到账 {flow} 已由核销单 {other.get('核销单号')}"
                    f"（{other.get('账期文件号')}，{other.get('签领班组')}）完成核销，"
                    "同一银行到账只可核销一次"
                )
        # 资金台账侧同样只能结算一次，防止重导/重复确认形成两次结算
        fund = self._linked_fund(entry)
        if fund is None:
            return None, f"核销单 {entry.get('核销单号')} 的关联资金台账不存在"
        if fund.get("status") == "已使用":
            return None, f"到账 {flow} 的资金已登记使用，不得重复结算"
        if fund.get("status") != "已拨付":
            return None, f"到账 {flow} 尚未拨付到账（当前「{fund.get('status')}」），不能核销"
        entry["status"] = "已核销"
        entry["核销日期"] = date.today().isoformat()
        entry["pending"] = False
        fund["status"] = "已使用"
        fund["pending"] = False
        return entry, (
            f"核销单 {entry.get('核销单号')} 已核销：到账 {flow} 抵扣"
            f" {entry.get('抵扣结算')}（账期 {entry.get('归属账期')}），"
            "资金台账同步登记使用"
        )

    @staticmethod
    def _linked_fund(entry: dict[str, Any]) -> dict[str, Any] | None:
        ref = str(entry.get("关联资金台账", ""))
        if ref.startswith("fund_allocate-"):
            try:
                return store.find("fund_allocate", int(ref.split("-", 1)[1]))
            except ValueError:
                return None
        return find_arrival(str(entry.get("到账流水号", "")))
