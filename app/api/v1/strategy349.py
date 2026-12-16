import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.deps import get_current_user
from app.services.strategy349_market import SourceConfigError
from app.services.strategy349_service import InvalidBacktest, strategy349_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/strategy-349", tags=["349 战法监控"], dependencies=[Depends(get_current_user)])


@router.get("/scan")
async def scan():
    try:
        return await asyncio.wait_for(strategy349_service.scan(), 45)
    except SourceConfigError as exc:
        raise HTTPException(503, str(exc)) from None
    except Exception:
        logger.warning("349 扫描失败", exc_info=True)
        raise HTTPException(503, "扫描暂不可用或正在切换收盘周期，请稍后刷新") from None


@router.get("/backtest")
async def history(symbol: str = Query(..., max_length=24), days: int = 7):
    try:
        return await asyncio.wait_for(strategy349_service.history(symbol, days), 50)
    except InvalidBacktest as exc:
        raise HTTPException(422, str(exc)) from None
    except SourceConfigError as exc:
        raise HTTPException(503, str(exc)) from None
    except Exception:
        logger.warning("349 回测失败 %s", symbol, exc_info=True)
        raise HTTPException(503, "历史行情不完整或请求超时，未生成回测，请稍后重试") from None
