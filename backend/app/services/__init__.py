"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.hazard_point import HazardPointService
from app.services.monitor_device import MonitorDeviceService
from app.services.displacement_data import DisplacementDataService
from app.services.rainfall_record import RainfallRecordService
from app.services.patrol_route import PatrolRouteService
from app.services.site_inspect import SiteInspectService
from app.services.emergency_plan import EmergencyPlanService
from app.services.evacuation_drill import EvacuationDrillService
from app.services.early_warning import EarlyWarningService
from app.services.relocate_record import RelocateRecordService
from app.services.geology_survey import GeologySurveyService
from app.services.expert_review import ExpertReviewService
from app.services.engineering_treat import EngineeringTreatService
from app.services.fund_allocate import FundAllocateService
from app.services.fund_writeoff import FundWriteoffService
from app.services.fund_correction import FundCorrectionService
from app.services.drone_survey import DroneSurveyService
from app.services.satellite_insar import SatelliteInsarService
from app.services.public_education import PublicEducationService
from app.services.duty_schedule import DutyScheduleService

SERVICES: dict[str, BaseModuleService] = {
    "hazard_point": HazardPointService(),
    "monitor_device": MonitorDeviceService(),
    "displacement_data": DisplacementDataService(),
    "rainfall_record": RainfallRecordService(),
    "patrol_route": PatrolRouteService(),
    "site_inspect": SiteInspectService(),
    "emergency_plan": EmergencyPlanService(),
    "evacuation_drill": EvacuationDrillService(),
    "early_warning": EarlyWarningService(),
    "relocate_record": RelocateRecordService(),
    "geology_survey": GeologySurveyService(),
    "expert_review": ExpertReviewService(),
    "engineering_treat": EngineeringTreatService(),
    "fund_allocate": FundAllocateService(),
    "fund_writeoff": FundWriteoffService(),
    "fund_correction": FundCorrectionService(),
    "drone_survey": DroneSurveyService(),
    "satellite_insar": SatelliteInsarService(),
    "public_education": PublicEducationService(),
    "duty_schedule": DutyScheduleService(),
}


def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module)
