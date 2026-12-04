"""资金拨付领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

到账对账行（已拨付的资金台账）可办理"导出账期明细"：按有效归属账期把银行
到账生成工程对账核销单，交给工程班组签领核销。重导同一账期文件幂等，不会
重复出单；已被银行补报更正归期的到账不再进入本期文件。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.fund_flow import effective_period_for, month_of, valid_period
from app.store import store


class FundAllocateService(BaseModuleService):
    MODULE = "fund_allocate"
    ENTITY = "资金台账"
    OPERATION_TERM = "提交申请"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "项目名称", "资金来源", "申请金额", "批准金额", "到账金额",
        "到账流水号", "实际入账日期", "经办人", "登记日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["项目名称", "资金来源", "申请金额"]
    STATUS_ORDER = ["待申请", "已申请", "已批准", "已拨付", "已使用"]
    ACTION_RULES = {"提交申请": "已申请", "批准拨付": "已批准", "到账登记": "已拨付", "使用登记": "已使用"}
    NEGATIVE_ACTIONS = []

    def export_period_file(
        self,
        *,
        file_no: str,
        period: str,
        team: str = "",
        settlement: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """导出账期明细：为本账期的到账对账行生成工程对账核销单。

        - 到账归期按有效归属账期（实际入账日期，已生效补报优先），补登记日
          不能把上一期钱款挪进当前文件；
        - 同一（账期文件号, 到账流水号）只出一张核销单，重导幂等；
        - 已更正归属其他账期的到账不纳入本期文件。
        """
        file_no = file_no.strip()
        period = period.strip()
        team = team.strip()
        settlement = settlement.strip()
        if not file_no:
            return None, "账期文件号不能为空"
        if not valid_period(period):
            return None, f"归属账期「{period}」格式应为 YYYY-MM"
        with store.edit(self.MODULE, "fund_writeoff"):
            vouchers = store.rows("fund_writeoff")
            created: list[dict[str, Any]] = []
            skipped: list[str] = []
            corrected: list[str] = []
            for row in store.rows(self.MODULE):
                flow = str(row.get("到账流水号", "")).strip()
                if row.get("status") != "已拨付" or not flow:
                    continue
                effective = effective_period_for(flow)
                if effective != period:
                    posting = str(row.get("实际入账日期", "")).strip()
                    original = month_of(posting) if posting else ""
                    if original == period and effective is not None:
                        corrected.append(flow)
                    continue
                if any(
                    str(v.get("账期文件号", "")) == file_no
                    and str(v.get("到账流水号", "")) == flow
                    for v in vouchers
                ):
                    skipped.append(flow)
                    continue
                next_id = max((int(v.get("id", 0)) for v in vouchers), default=0) + 1
                voucher = {
                    "id": next_id,
                    "status": "待签领",
                    "pending": True,
                    "abnormal": False,
                    "核销单号": f"WO-{next_id:04d}",
                    "账期文件号": file_no,
                    "到账流水号": flow,
                    "关联资金台账": f"fund_allocate-{row['id']}",
                    "核销金额": row.get("到账金额", 0),
                    "归属账期": effective,
                    "签领班组": team,
                    "抵扣结算": settlement or str(row.get("关联工程", "")),
                    "核销日期": "",
                    "备注说明": f"{file_no}账期文件导出，{period}账期",
                }
                vouchers.append(voucher)
                created.append(voucher)
        parts = [f"账期文件 {file_no}（{period}）导出完成：生成核销单 {len(created)} 张"]
        if skipped:
            parts.append(f"重导跳过已出单 {len(skipped)} 笔（{'、'.join(skipped)}）")
        if corrected:
            parts.append(f"更正归期排除 {len(corrected)} 笔（{'、'.join(corrected)}）")
        summary = {
            "账期文件号": file_no,
            "归属账期": period,
            "签领班组": team,
            "生成": len(created),
            "重导跳过": skipped,
            "更正排除": corrected,
            "核销单": created,
        }
        return summary, "；".join(parts)
