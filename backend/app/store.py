"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module, *extra_modules):
        """写事务：主模块连同 extra_modules 在同一事务里读取并整体写回。"""
        names = (module, *extra_modules)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = {name: self.read(db, name) for name in names}
            token = self.active.set((db, names, records))
            try:
                yield
                for name in names:
                    db.execute(
                        "UPDATE modules SET records=? WHERE name=?",
                        (json.dumps(records[name], ensure_ascii=False), name),
                    )
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            db, names, records = active
            if module in records:
                return records[module]
            return self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def find_by_field(self, module, field, value):
        """跨模块查询：按字段值匹配记录"""
        return [row for row in self.rows(module) if str(row.get(field, "")) == str(value)]

    def cross_module_chain(self, hazard_point_id: str) -> dict:
        """围绕一个隐患点，聚合所有相关模块的数据链路。
        
        链接关系：
        hazard_point → monitor_device (关联隐患点)
        hazard_point → displacement_data (关联隐患点)
        hazard_point → rainfall_record (关联隐患点)
        hazard_point → patrol_route (途经隐患点)
        hazard_point → site_inspect (检查隐患点)
        hazard_point → emergency_plan (关联隐患点)
        hazard_point → evacuation_drill (关联隐患点)
        hazard_point → early_warning (隐患点)
        hazard_point → relocate_record (隐患点)
        hazard_point → geology_survey (关联隐患点)
        hazard_point → expert_review (关联隐患点)
        hazard_point → engineering_treat (关联隐患点)
        hazard_point → drone_survey (关联隐患点)
        hazard_point → satellite_insar (关联隐患点)
        hazard_point → public_education (关联隐患点)
        hazard_point → duty_schedule (关联隐患点)
        fund_allocate → (关联工程 → engineering_treat → 关联隐患点)
        """
        # Common foreign key field names used for cross-module linking
        foreign_key_fields = {
            "hazard_point": "隐患点编号",
            "monitor_device": "关联隐患点",
            "displacement_data": "关联隐患点",
            "rainfall_record": "关联隐患点",
            "patrol_route": "途经隐患点",
            "site_inspect": "检查隐患点",
            "emergency_plan": "关联隐患点",
            "evacuation_drill": "关联隐患点",
            "early_warning": "隐患点",
            "relocate_record": "隐患点",
            "geology_survey": "关联隐患点",
            "expert_review": "关联隐患点",
            "engineering_treat": "关联隐患点",
            "drone_survey": "关联隐患点",
            "satellite_insar": "关联隐患点",
            "public_education": "关联隐患点",
            "duty_schedule": "关联隐患点",
        }
        chain = {}
        for module_key, fk_field in foreign_key_fields.items():
            items = self.find_by_field(module_key, fk_field, hazard_point_id)
            if items:
                chain[module_key] = items
        # Fund allocate is linked through engineering_treat → hazard_point
        eng_items = chain.get("engineering_treat", [])
        if eng_items:
            eng_ids = [str(item["id"]) for item in eng_items]
            fund_items = []
            for row in self.rows("fund_allocate"):
                related_eng = row.get("关联工程", "")
                for eng_id in eng_ids:
                    if f"engineering_treat-{eng_id}" == related_eng:
                        fund_items.append(row)
                        break
            if fund_items:
                chain["fund_allocate"] = fund_items
        return chain

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}

    def risk_dashboard(self) -> dict:
        """跨模块聚合的风险仪表板。
        
        聚合所有隐患点的风险数据，包括：
        - 高/极高风险隐患点数量及详情
        - 当前活跃预警数量和最高等级
        - 异常设备数量
        - 正在进行中的搬迁
        - 危险区域值班情况
        """
        danger_statuses = {}
        all_hazard = self.rows("hazard_point")
        high_risk = [h for h in all_hazard if h.get("风险等级") in ("高", "极高")]
        active = [h for h in all_hazard if h.get("status") == "监测中"]

        # 汇总隐患点风险等级分布
        risk_distribution = {}
        for h in all_hazard:
            level = h.get("风险等级", "未知")
            risk_distribution[level] = risk_distribution.get(level, 0) + 1

        # 活跃预警
        all_warnings = self.rows("early_warning")
        active_warnings = [w for w in all_warnings if w.get("status") in ("已发布", "已研判")]
        warning_levels = {}
        for w in active_warnings:
            level = w.get("预警等级", "未知")
            warning_levels[level] = warning_levels.get(level, 0) + 1

        # 异常设备
        all_devices = self.rows("monitor_device")
        abnormal_devices = [d for d in all_devices if d.get("abnormal")]

        # 异常位移数据
        all_displacement = self.rows("displacement_data")
        critical_displacement = [d for d in all_displacement if d.get("status") in ("加速变形", "临滑预警")]

        # 暴雨/特大暴雨降雨记录
        all_rainfall = self.rows("rainfall_record")
        heavy_rain = [r for r in all_rainfall if r.get("status") in ("暴雨预警", "特大暴雨")]

        # 进行中搬迁
        all_relocate = self.rows("relocate_record")
        active_relocate = [r for r in all_relocate if r.get("status") in ("搬迁中", "待搬迁")]

        # 需应急/恶化检查
        all_site_inspect = self.rows("site_inspect")
        urgent_inspects = [s for s in all_site_inspect if s.get("status") in ("需应急", "情况恶化")]

        # 值班中的异常情况
        all_duty = self.rows("duty_schedule")
        active_duty = [d for d in all_duty if d.get("status") == "值班中" and d.get("abnormal")]

        return {
            "risk_distribution": risk_distribution,
            "high_risk_count": len(high_risk),
            "active_monitor_count": len(active),
            "active_warnings": len(active_warnings),
            "warning_levels": warning_levels,
            "abnormal_devices": len(abnormal_devices),
            "critical_displacement": len(critical_displacement),
            "heavy_rain_stations": len(heavy_rain),
            "active_relocate": len(active_relocate),
            "urgent_inspects": len(urgent_inspects),
            "active_abnormal_duty": len(active_duty),
            "high_risk_details": high_risk,
            "active_warning_details": active_warnings,
            "critical_displacement_details": critical_displacement,
            "urgent_inspect_details": urgent_inspects,
        }


store = Store()