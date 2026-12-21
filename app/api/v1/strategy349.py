import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.deps import get_current_user
from app.schemas.strategy349_paper import Paper349Config, Paper349Control
from app.services.strategy349_market import SourceConfigError, closed_at
from app.services.strategy349_paper_runner import control_run, create_run, list_runs, paper_report
from app.services.strategy349_universe import binance_pool
from app.services.strategy349_service import InvalidBacktest, strategy349_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/strategy-349", tags=["349 战法监控"], dependencies=[Depends(get_current_user)])


@router.get("/scan")
async def scan(side: Literal["both", "long", "short"] = "both"):
    try:
        return await asyncio.wait_for(strategy349_service.scan(side), 110)
    except SourceConfigError as exc:
        raise HTTPException(503, str(exc)) from None
    except Exception:
        logger.warning("349 扫描失败", exc_info=True)
        raise HTTPException(503, "扫描暂不可用或正在切换收盘周期，请稍后刷新") from None


@router.get("/backtest")
async def history(
    symbol: str = Query(..., max_length=64), days: int = 7, side: Literal["both", "long", "short"] = "both"
):
    try:
        return await asyncio.wait_for(strategy349_service.history(symbol, days, side), 50)
    except InvalidBacktest as exc:
        raise HTTPException(422, str(exc)) from None
    except SourceConfigError as exc:
        raise HTTPException(503, str(exc)) from None
    except Exception:
        logger.warning("349 回测失败 %s", symbol, exc_info=True)
        raise HTTPException(503, "历史行情不完整或请求超时，未生成回测，请稍后重试") from None


@router.get("/paper")
def paper(
    page: int = Query(1, ge=1, le=100000),
    run_id: int = Query(0, ge=0),
    days: int = Query(1, ge=0, le=30),
    user=Depends(get_current_user),
):
    """run_id=0 只读兼容原来的共享盘。"""
    result = paper_report(page, user_id=user.id if run_id else None, run_id=run_id, days=days)
    if result is None:
        raise HTTPException(404, "找不到模拟盘")
    return result


@router.get("/paper/universe")
async def preview_pool():
    """提供最近 5 分钟周期的公开快照，预览不创建订单、不更改监控配置。"""
    end = closed_at()
    try:
        return {"end": end, "amounts": await binance_pool.all_at(end)}
    except SourceConfigError as exc:
        raise HTTPException(503, str(exc)) from None


@router.get("/paper/runs")
def runs(user=Depends(get_current_user)):
    return list_runs(user.id)


@router.post("/paper/runs", status_code=201)
def launch(payload: Paper349Config, user=Depends(get_current_user)):
    return create_run(user.id, payload)


@router.patch("/paper/runs/{run_id}")
def change(run_id: int, payload: Paper349Control, user=Depends(get_current_user)):
    result = control_run(user.id, run_id, payload.status)
    if result is None:
        raise HTTPException(404, "找不到模拟盘")
    return result
