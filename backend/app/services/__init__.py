"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.segment import SegmentService
from app.services.crack import CrackService
from app.services.pothole import PotholeService
from app.services.rut import RutService
from app.services.grade import GradeService
from app.services.repair import RepairService
from app.services.texture import TextureService
from app.services.deflection import DeflectionService
from app.services.core import CoreService
from app.services.marking import MarkingService
from app.services.drainage import DrainageService
from app.services.material import MaterialService
from app.services.joint import JointService
from app.services.patrol import PatrolService
from app.services.skid import SkidService
from app.services.roughness import RoughnessService
from app.services.bridge import BridgeService
from app.services.climate import ClimateService
from app.services.accept import AcceptService
from app.services.budget import BudgetService
from app.services.fundwindow import FundWindowService

SERVICES: dict[str, BaseModuleService] = {
    "segment": SegmentService(),
    "crack": CrackService(),
    "pothole": PotholeService(),
    "rut": RutService(),
    "grade": GradeService(),
    "repair": RepairService(),
    "texture": TextureService(),
    "deflection": DeflectionService(),
    "core": CoreService(),
    "marking": MarkingService(),
    "drainage": DrainageService(),
    "material": MaterialService(),
    "joint": JointService(),
    "patrol": PatrolService(),
    "skid": SkidService(),
    "roughness": RoughnessService(),
    "bridge": BridgeService(),
    "climate": ClimateService(),
    "accept": AcceptService(),
    "budget": BudgetService(),
    "fundwindow": FundWindowService(),
}


def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module)
