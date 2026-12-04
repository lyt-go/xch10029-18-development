"""工程对账核销场景验证：FN-348 账期文件、18 万双重核销拦截、RC-724 补报归期。

运行：.venv/bin/python -m tests.verify_fund_writeoff（在 backend/ 目录下）
使用独立临时数据库，不影响 runtime/ 下的运行数据。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

_tmp = tempfile.NamedTemporaryFile(prefix="workbench-test-", suffix=".sqlite3", delete=False)
_tmp.close()
os.environ["WORKBENCH_DB"] = _tmp.name

from app.services import service_for  # noqa: E402
from app.services.fund_flow import effective_period_for  # noqa: E402
from app.store import store  # noqa: E402

fund = service_for("fund_allocate")
writeoff = service_for("fund_writeoff")
correction = service_for("fund_correction")

passed = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global passed
    mark = "✓" if condition else "✗"
    print(f"  {mark} {label}" + (f" —— {detail}" if detail else ""))
    if not condition:
        raise AssertionError(f"{label}: {detail}")
    passed += 1


def voucher(no: str) -> dict:
    return next(v for v in store.rows("fund_writeoff") if v["核销单号"] == no)


def fund_row(row_id: int) -> dict:
    return store.find("fund_allocate", row_id)


print("一、初始状态：FN-348 本期文件已签领，RC-724 与 18 万实到尚未核销")
check("WO-0001（18万/RC-731）甲班组已签领", voucher("WO-0001")["status"] == "已签领")
check("WO-0002（RC-724）甲班组已签领", voucher("WO-0002")["status"] == "已签领")
check("资金台账 4（RC-731）已拨付", fund_row(4)["status"] == "已拨付")
check("资金台账 5（RC-724）已拨付", fund_row(5)["status"] == "已拨付")

print("二、重导 FN-348：同一（文件, 到账）只出一张单，重导幂等")
summary, message = fund.export_period_file(file_no="FN-348", period="2026-12", team="甲班组")
check("重导生成 0 张", summary["生成"] == 0, message)
check("重导跳过 RC-731、RC-724", summary["重导跳过"] == ["RC-731", "RC-724"], message)
check("核销单总数仍为 2", len(store.rows("fund_writeoff")) == 2)

print("三、乙班组持另一份导出的独立凭单（FN-349）核同一笔 18 万")
summary, message = fund.export_period_file(
    file_no="FN-349", period="2026-12", team="乙班组", settlement="engineering_treat-3",
)
check("FN-349 导出 2 张独立凭单", summary["生成"] == 2, message)
check("乙的 18 万凭单抵扣另一项结算", voucher("WO-0003")["抵扣结算"] == "engineering_treat-3")
entry, message = writeoff.run_action(3, "确认核销")
check("未签领不能直接核销", entry is None, message)
entry, message = writeoff.run_action(3, "签领文件")
check("乙签领 WO-0003", entry is not None and entry["status"] == "已签领", message)
entry, message = writeoff.run_action(3, "确认核销")
check("乙核销 WO-0003 成功", entry is not None and entry["status"] == "已核销", message)
check("资金台账 4 同步登记使用（真实核销）", fund_row(4)["status"] == "已使用")

print("四、重复点确认与甲的重复核销：都不能形成第二次结算")
entry, message = writeoff.run_action(3, "确认核销")
check("乙重复点确认幂等返回", entry is not None and entry["status"] == "已核销", message)
check("重复确认后仍只有一张已核销单",
      sum(1 for v in store.rows("fund_writeoff") if v["status"] == "已核销") == 1)
entry, message = writeoff.run_action(1, "确认核销")
check("甲核销同一笔 18 万被拒绝", entry is None, message)
check("拒绝原因说明同一到账只可核销一次", "只可核销一次" in message, message)
check("甲的 WO-0001 保持已签领原值",
      voucher("WO-0001")["status"] == "已签领" and voucher("WO-0001")["抵扣结算"] == "engineering_treat-1",
      "资金结算登记不覆盖原来签过的值")

print("五、银行补报 RC-724 应归上一期：按实际入账归期，补登记日不能挪期")
entry, missing = correction.create_entry({
    "到账流水号": "RC-724",
    "实际入账日期": "2026-11-28",
    "补登记日期": "2026-12-04",
    "更正后账期": "2026-12",
    "补报银行": "省分行营业部",
})
check("补报登记成功", entry is not None and not missing, "、".join(missing))
check("更正后账期按实际入账日期推导为 2026-11", entry["更正后账期"] == "2026-11",
      "页面传入的 2026-12 不生效，补登记日不能把上一期钱款挪进当前文件")
check("原账期自动带出 2026-12", entry["原账期"] == "2026-12")
check("原文件号自动带出 FN-348、FN-349", entry["原文件号"] == "FN-348、FN-349")
check("原到账记录未被补报改动", fund_row(5)["实际入账日期"] == "2026-12-01",
      "补录内容另有自己的记录，不覆盖原到账行")
entry, message = correction.run_action(entry["id"], "确认生效")
check("补报确认生效", entry is not None and entry["status"] == "已生效", message)
check("WO-0002（甲/FN-348）被冻结", voucher("WO-0002")["status"] == "已冻结")
check("WO-0004（乙/FN-349）被冻结", voucher("WO-0004")["status"] == "已冻结")
check("RC-724 有效账期变为 2026-11", effective_period_for("RC-724") == "2026-11")

print("六、更正后再恢复甲的核销：上期款在本期不得被核销")
entry, message = writeoff.run_action(2, "确认核销")
check("甲核销 RC-724 被拒绝", entry is None, message)
check("拒绝原因说明本期文件不得核销", "不得核销" in message, message)
entry, message = writeoff.run_action(4, "签领文件")
check("乙签领被冻结的 RC-724 凭单同样被拒绝", entry is None, message)
summary, message = fund.export_period_file(file_no="FN-350", period="2026-12", team="丙班组")
check("本期再导出时 RC-724 被更正排除", summary["更正排除"] == ["RC-724"], message)
check("本期再导出生成 0 张（18 万已使用、RC-724 已更正）", summary["生成"] == 0, message)

print("七、核销追溯：核实际抵扣哪一期、用在谁的结算、双方原文件")
from app.routers.resource import writeoff_audit  # noqa: E402

audit_731 = next(i for i in writeoff_audit(flow=None)["items"] if i["到账流水号"] == "RC-731")
check("RC-731 实际抵扣账期 2026-12", audit_731["实际抵扣"]["账期"] == "2026-12")
check("RC-731 用在乙的结算 engineering_treat-3", audit_731["实际抵扣"]["抵扣结算"] == "engineering_treat-3")
check("RC-731 双方原文件可追溯", audit_731["原文件"] == ["FN-348", "FN-349"])
check("RC-731 到账原记录未覆盖", audit_731["到账原记录"]["实际入账日期"] == "2026-12-02")
audit_724 = next(i for i in writeoff_audit(flow=None)["items"] if i["到账流水号"] == "RC-724")
check("RC-724 有效账期 2026-11（上期）", audit_724["有效账期"] == "2026-11")
check("RC-724 原归账期 2026-12 仍可查", audit_724["原归账期"] == "2026-12")
check("RC-724 补报另有自己的记录", len(audit_724["补报记录"]) == 1
      and audit_724["补报记录"][0]["补登记日期"] == "2026-12-04")
check("RC-724 两张核销单均已冻结、未形成抵扣",
      all(v["status"] == "已冻结" for v in audit_724["核销单"]) and audit_724["实际抵扣"] is None)
check("旧核销 WO-0003 仍按原文件与到账行核对",
      voucher("WO-0003")["账期文件号"] == "FN-349" and voucher("WO-0003")["到账流水号"] == "RC-731")

from app.routers.resource import treat_to_fund  # noqa: E402

chain = next(c for c in treat_to_fund()["chains"] if c["treatment"]["id"] == 1)
check("工程治理链路可见 18 万已真实核销", chain["total_written_off"] == 18.0)
check("工程治理链路核销单关联银行流水",
      any(v["到账流水号"] == "RC-731" and v["status"] == "已核销"
          for f in chain["funds"] for v in f["核销单"]))

print("八、边界：未知流水、非法账期、未生效补报不影响归期")
entry, missing = correction.create_entry({"到账流水号": "RC-999", "实际入账日期": "2026-12-01"})
check("未知流水补报被拒绝", entry is None and any("不存在" in m for m in missing))
entry, missing = writeoff.create_entry({"账期文件号": "FN-348", "到账流水号": "RC-731"})
check("同一文件重复出单被拒绝", entry is None and any("重导不再出单" in m for m in missing))
summary, message = fund.export_period_file(file_no="FN-351", period="2026-13")
check("非法账期被拒绝", summary is None, message)
entry, missing = correction.create_entry({"到账流水号": "RC-731", "实际入账日期": "2026-11-30"})
check("RC-731 补报登记成功（未生效）", entry is not None)
check("未生效补报不改变有效账期", effective_period_for("RC-731") == "2026-12")

print(f"\n全部 {passed} 项检查通过。")
os.unlink(_tmp.name)
