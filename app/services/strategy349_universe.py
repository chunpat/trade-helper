"""币安机会池。按 5 分钟共用一个真实观测截面，不将当前成交额回填历史。"""

import asyncio
from decimal import Decimal, InvalidOperation
from typing import Dict

import httpx

from app.services.strategy349_market import STEP, SourceConfigError

THRESHOLD = 100_000_000
BASE_URL = "https://fapi.binance.com/fapi/v1"


def liquid_contracts(info: dict, tickers: list, end: int, *, threshold=THRESHOLD) -> Dict[str, float]:
    contracts = {
        item["symbol"]
        for item in info["symbols"]
        if item.get("quoteAsset") == "USDT"
        and item.get("contractType") == "PERPETUAL"
        and item.get("status") == "TRADING"
    }
    if not contracts or not isinstance(tickers, list):
        raise ValueError("币安合约或成交额返回异常")
    found = {}
    seen = False
    for item in tickers:
        symbol = item.get("symbol")
        if symbol not in contracts:
            continue
        try:
            amount = Decimal(str(item["quoteVolume"]))
            if not amount.is_finite() or abs(int(item["closeTime"]) - end) > STEP:
                continue
        except (InvalidOperation, KeyError, ValueError, TypeError):
            continue
        seen = True
        if amount > threshold:
            found[symbol] = float(amount)
    if not seen:
        raise ValueError("币安 24 小时成交额缺失或已过期")
    return dict(sorted(found.items(), key=lambda pair: (-pair[1], pair[0])))


def select_contracts(amounts: Dict[str, float], config: dict) -> Dict[str, float]:
    """尚未指定筛选参数的旧盘继续用 1 亿 USDT。保留原成交额排序。"""
    floor = config.get("min_quote_volume", THRESHOLD)
    excluded = set(config.get("excluded_symbols", ()))
    return {s: amount for s, amount in amounts.items() if amount > floor and s not in excluded}


class BinancePool:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._end = None
        self._snapshot = {}

    async def at(self, end: int) -> Dict[str, float]:
        """机会监控和历史研究沿用原始门槛。"""
        return select_contracts(await self.all_at(end), {})

    async def all_at(self, end: int) -> Dict[str, float]:
        """按收盘周期缓存全量正成交额，多个模拟盘共用。"""
        async with self._lock:
            if self._end != end:
                try:
                    async with httpx.AsyncClient(timeout=8) as client:
                        info, tickers = await asyncio.gather(
                            client.get(BASE_URL + "/exchangeInfo"), client.get(BASE_URL + "/ticker/24hr")
                        )
                    self._snapshot = liquid_contracts(
                        info.raise_for_status().json(), tickers.raise_for_status().json(), end, threshold=0
                    )
                    self._end = end
                except (httpx.HTTPError, ValueError, KeyError, AttributeError, TypeError) as exc:
                    raise SourceConfigError("币安 24 小时成交额不可用，本轮暂停新增机会") from exc
            return self._snapshot


binance_pool = BinancePool()
