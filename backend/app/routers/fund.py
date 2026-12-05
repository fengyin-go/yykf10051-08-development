"""养护窗口资金查询：结算员核对同一窗口本轮实际占款、排队方案与剩余额度。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.services import SERVICES
from app.services.base import DomainError

router = APIRouter(prefix="/api/fundwindow", tags=["养护窗口资金"])


@router.get("/snapshot")
def window_snapshot(window_code: str) -> dict:
    service = SERVICES.get("fundwindow")
    if service is None:
        raise HTTPException(status_code=404, detail="资金窗口模块未启用")
    try:
        return service.window_snapshot(window_code.strip())
    except DomainError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
