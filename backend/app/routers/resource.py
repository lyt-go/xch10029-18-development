"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。
注意：跨模块聚合端点（/chain/*, /dashboard/*, /cross/*）必须在动态 /{module} 之前定义，
否则 FastAPI 会将 "chain"/"dashboard"/"cross" 当作 module 参数匹配。
"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult, PeriodExportPayload
from app.services import service_for
from app.services.fund_flow import effective_period_for, find_arrival, month_of
from app.store import store

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


# ═══════════════════════════════════════════════════════════════
# 跨模块聚合查询端点（必须在 /{module} 之前定义）
# ═══════════════════════════════════════════════════════════════

@router.get("/chain/hazard_point/{hazard_point_id}")
def cross_chain(hazard_point_id: str) -> dict[str, Any]:
    """围绕指定隐患点编号，聚合所有关联模块的数据链路。"""
    hp = None
    for row in store.rows("hazard_point"):
        if row.get("隐患点编号") == hazard_point_id:
            hp = row
            break
    if hp is None:
        raise HTTPException(status_code=404, detail=f"隐患点 {hazard_point_id} 不存在")
    chain = store.cross_module_chain(hazard_point_id)
    return {"hazard_point": hp, "related_data": chain}


@router.get("/dashboard/risk")
def risk_dashboard() -> dict[str, Any]:
    """跨模块风险聚合仪表板。"""
    return store.risk_dashboard()


@router.get("/dashboard/hazard-points")
def hazard_points_summary() -> dict[str, Any]:
    """隐患点全局汇总：列出所有隐患点及其关联模块统计。"""
    all_hp = store.rows("hazard_point")
    all_devices = store.rows("monitor_device")
    all_warnings = store.rows("early_warning")
    all_displacement = store.rows("displacement_data")
    all_relocate = store.rows("relocate_record")

    summary = []
    for hp in all_hp:
        hp_id = hp.get("隐患点编号", "")
        device_count = sum(1 for d in all_devices if d.get("关联隐患点") == hp_id)
        disp_count = sum(1 for d in all_displacement if d.get("关联隐患点") == hp_id)
        warning_count = sum(1 for w in all_warnings if w.get("隐患点") == hp_id)
        active_warnings = [
            w for w in all_warnings
            if w.get("隐患点") == hp_id and w.get("status") in ("已发布", "已研判")
        ]
        relocate = next(
            (r for r in all_relocate
             if r.get("隐患点") == hp_id and r.get("status") in ("搬迁中", "待搬迁")),
            None,
        )
        summary.append({
            "id": hp["id"],
            "编号": hp_id,
            "灾害类型": hp.get("灾害类型"),
            "地理位置": hp.get("地理位置"),
            "风险等级": hp.get("风险等级"),
            "状态": hp.get("status"),
            "关联设备数": device_count,
            "位移数据数": disp_count,
            "预警总次数": warning_count,
            "活跃预警数": len(active_warnings),
            "当前搬迁状态": relocate.get("status") if relocate else "无",
            "最高预警等级": active_warnings[0].get("预警等级") if active_warnings else "无",
        })
    return {"total": len(summary), "items": summary}


@router.get("/cross/device-displacement-warning")
def device_to_warning_chain() -> dict[str, Any]:
    """设备 → 位移 → 预警的数据链路聚合。"""
    all_warnings = store.rows("early_warning")
    all_displacement = store.rows("displacement_data")
    all_devices = store.rows("monitor_device")

    chains = []
    for w in all_warnings:
        chain_item: dict[str, Any] = {"warning": w, "trigger_data": None, "device": None}
        source = w.get("触发来源", "")
        data_id = w.get("触发数据ID", 0)
        if isinstance(data_id, str):
            try:
                data_id = int(data_id)
            except ValueError:
                data_id = 0

        if source == "displacement_data" and data_id:
            disp = next((d for d in all_displacement if d["id"] == data_id), None)
            if disp:
                chain_item["trigger_data"] = disp
                device_code = disp.get("关联设备", "")
                device = next((d for d in all_devices if d.get("设备编号") == device_code), None)
                if device:
                    chain_item["device"] = device
        elif source == "rainfall_record" and data_id:
            rain = next((r for r in store.rows("rainfall_record") if r["id"] == data_id), None)
            chain_item["trigger_data"] = rain
        elif source == "site_inspect" and data_id:
            inspect = next((s for s in store.rows("site_inspect") if s["id"] == data_id), None)
            chain_item["trigger_data"] = inspect
        chains.append(chain_item)
    return {"total": len(chains), "chains": chains}


@router.get("/cross/patrol-inspect-plan")
def patrol_to_inspect_to_plan() -> dict[str, Any]:
    """巡查路线 → 现场检查 → 应急方案的数据链路。"""
    all_patrol = store.rows("patrol_route")
    all_inspect = store.rows("site_inspect")
    all_plans = store.rows("emergency_plan")

    chains = []
    for patrol in all_patrol:
        route_name = patrol.get("路线名称", "")
        related_inspects = [s for s in all_inspect if s.get("关联巡查路线") == route_name]
        hp_id = patrol.get("途经隐患点", "")
        related_plans = [p for p in all_plans if p.get("关联隐患点") == hp_id]
        chains.append({
            "patrol_route": patrol,
            "site_inspects": related_inspects,
            "emergency_plans": related_plans,
            "inspect_count": len(related_inspects),
            "plan_count": len(related_plans),
        })
    return {"total": len(chains), "chains": chains}


@router.get("/cross/survey-review-treat")
def survey_to_review_to_treat() -> dict[str, Any]:
    """地质调查 → 专家评审 → 工程治理的数据链路。"""
    all_surveys = store.rows("geology_survey")
    all_reviews = store.rows("expert_review")
    all_treats = store.rows("engineering_treat")

    chains = []
    for survey in all_surveys:
        hp_id = survey.get("关联隐患点", "")
        related_reviews = [r for r in all_reviews if r.get("关联隐患点") == hp_id]
        related_treats = [t for t in all_treats if t.get("关联隐患点") == hp_id]
        if related_reviews or related_treats:
            chains.append({
                "survey": survey,
                "reviews": related_reviews,
                "treatments": related_treats,
                "review_count": len(related_reviews),
                "treat_count": len(related_treats),
            })
    return {"total": len(chains), "chains": chains}


@router.get("/cross/treat-fund")
def treat_to_fund() -> dict[str, Any]:
    """工程治理 → 资金拨付 → 工程对账核销单的数据链路。"""
    all_treats = store.rows("engineering_treat")
    all_funds = store.rows("fund_allocate")
    all_vouchers = store.rows("fund_writeoff")

    chains = []
    for treat in all_treats:
        treat_id = treat["id"]
        target = f"engineering_treat-{treat_id}"
        related_funds = []
        for fund in all_funds:
            if fund.get("关联工程") != target:
                continue
            vouchers = [
                {
                    "核销单号": v.get("核销单号"),
                    "账期文件号": v.get("账期文件号"),
                    "到账流水号": v.get("到账流水号"),
                    "核销金额": v.get("核销金额"),
                    "归属账期": v.get("归属账期"),
                    "签领班组": v.get("签领班组"),
                    "status": v.get("status"),
                }
                for v in all_vouchers
                if v.get("关联资金台账") == f"fund_allocate-{fund['id']}"
            ]
            related_funds.append({**fund, "核销单": vouchers})
        chains.append({
            "treatment": treat,
            "funds": related_funds,
            "fund_count": len(related_funds),
            "total_allocated": sum(f.get("到账金额", 0) or 0 for f in related_funds),
            "total_written_off": sum(
                v["核销金额"] or 0
                for f in related_funds
                for v in f["核销单"]
                if v["status"] == "已核销"
            ),
        })
    return {"total": len(chains), "chains": chains}


@router.get("/cross/warning-drill-education")
def warning_to_drill_to_education() -> dict[str, Any]:
    """预警 → 疏散演练 → 科普宣传的主动防御链路。"""
    all_warnings = store.rows("early_warning")
    all_drills = store.rows("evacuation_drill")
    all_education = store.rows("public_education")

    chains = []
    for w in all_warnings:
        hp_id = w.get("隐患点", "")
        related_drills = [d for d in all_drills if d.get("关联隐患点") == hp_id]
        related_edu = [e for e in all_education if e.get("关联隐患点") == hp_id]
        chains.append({
            "warning": w,
            "drills": related_drills,
            "education": related_edu,
            "drill_count": len(related_drills),
            "education_count": len(related_edu),
        })
    return {"total": len(chains), "chains": chains}


@router.get("/cross/writeoff-audit")
def writeoff_audit(flow: str | None = Query(default=None)) -> dict[str, Any]:
    """工程核销追溯：按银行流水串联到账原记录、各账期文件核销单与补报记录。

    即使前后文件存在账期冲突，也能查清原文件：实际抵扣哪一期、用在谁的
    结算、双方各自持有的账期文件，以及银行补报后另存的更正记录。
    """
    vouchers = store.rows("fund_writeoff")
    corrections = store.rows("fund_correction")
    flows = sorted({
        str(v.get("到账流水号", ""))
        for v in vouchers
        if str(v.get("到账流水号", "")).strip()
    } | {
        str(c.get("到账流水号", ""))
        for c in corrections
        if str(c.get("到账流水号", "")).strip()
    })
    if flow:
        flows = [f for f in flows if f == flow.strip()]
        if not flows and find_arrival(flow.strip()) is not None:
            flows = [flow.strip()]

    items = []
    for flow_no in flows:
        arrival = find_arrival(flow_no)
        original_period = ""
        if arrival is not None:
            posting = str(arrival.get("实际入账日期", "")).strip()
            original_period = month_of(posting) if posting else ""
        flow_vouchers = [
            {
                "核销单号": v.get("核销单号"),
                "账期文件号": v.get("账期文件号"),
                "签领班组": v.get("签领班组"),
                "抵扣结算": v.get("抵扣结算"),
                "核销金额": v.get("核销金额"),
                "归属账期": v.get("归属账期"),
                "status": v.get("status"),
                "核销日期": v.get("核销日期"),
            }
            for v in vouchers
            if str(v.get("到账流水号", "")) == flow_no
        ]
        settled = next((v for v in flow_vouchers if v["status"] == "已核销"), None)
        items.append({
            "到账流水号": flow_no,
            "到账原记录": arrival,
            "原归账期": original_period,
            "有效账期": effective_period_for(flow_no),
            "补报记录": [
                {
                    "id": c.get("id"),
                    "原账期": c.get("原账期"),
                    "更正后账期": c.get("更正后账期"),
                    "实际入账日期": c.get("实际入账日期"),
                    "补登记日期": c.get("补登记日期"),
                    "原文件号": c.get("原文件号"),
                    "status": c.get("status"),
                }
                for c in corrections
                if str(c.get("到账流水号", "")) == flow_no
            ],
            "核销单": flow_vouchers,
            "原文件": sorted({str(v["账期文件号"]) for v in flow_vouchers if v["账期文件号"]}),
            "实际抵扣": (
                {
                    "账期": settled["归属账期"],
                    "抵扣结算": settled["抵扣结算"],
                    "签领班组": settled["签领班组"],
                    "核销单号": settled["核销单号"],
                    "账期文件号": settled["账期文件号"],
                    "核销日期": settled["核销日期"],
                }
                if settled
                else None
            ),
        })
    return {"total": len(items), "items": items}


# ═══════════════════════════════════════════════════════════════
# 通用 CRUD 端点（动态 /{module} 路由）
# ═══════════════════════════════════════════════════════════════

@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/fund_allocate/export-period", response_model=ActionResult)
def export_period_file(payload: PeriodExportPayload) -> ActionResult:
    """导出账期明细办理：为本账期到账对账行生成工程对账核销单（重导幂等）。"""
    service = require_service("fund_allocate")
    summary, message = service.export_period_file(
        file_no=payload.file_no,
        period=payload.period,
        team=payload.team,
        settlement=payload.settlement,
    )
    return ActionResult(ok=summary is not None, message=message, entry=summary)


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(entry_id, payload.action.strip())
    return ActionResult(ok=entry is not None, message=message, entry=entry)