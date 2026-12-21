"""349 监控和回测共用配置指定的公开永续行情，只接收连续、已收盘的 K 线。"""

import asyncio
import logging
import math
import os
import time
from typing import List, NamedTuple

import httpx

logger = logging.getLogger(__name__)

STEP = 300_000
DAY = 288
WARMUP = 600
HOUR = 12 * STEP
FOUR_HOURS = 4 * HOUR
UTC_DAY = DAY * STEP
INTERVALS = {
    60_000: ("1m", "1m"),
    STEP: ("5m", "5m"),
    HOUR: ("1h", "1H"),
    FOUR_HOURS: ("4h", "4H"),
    UTC_DAY: ("1d", "1Dutc"),
}
BASES = (
    "BTC",
    "ETH",
    "SOL",
    "XRP",
    "DOGE",
    "BNB",
    "ADA",
    "LINK",
    "AVAX",
    "LTC",
    "BCH",
    "SUI",
    "TRX",
    "DOT",
    "NEAR",
    "UNI",
)


class SourceConfigError(ValueError):
    """行情源配置错误只影响 349 模块。"""


class Candle(NamedTuple):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


def closed_at() -> int:
    return int(time.time() * 1000) // STEP * STEP


def parse_rows(rows: list, end: int, count: int, source: str = "okx", step: int = STEP) -> List[Candle]:
    bars = {}
    for row in rows:
        at = int(row[0])
        if not end - count * step <= at < end:
            continue
        # 两家均用基础币成交量。币安第 7 列是结束时间，OKX 第 7 列是基础币数量。
        if source == "binance":
            if int(row[6]) != at + step - 1:
                raise ValueError("币安 K 线结束时间错误")
            volume = row[5]
        elif source == "okx":
            if row[8] != "1":
                continue
            volume = row[6]
        else:
            raise SourceConfigError("349 行情源无效")
        bar = Candle(at, *map(float, row[1:5]), float(volume))
        if (
            not all(math.isfinite(x) for x in bar[1:])
            or bar.volume < 0
            or bar.low <= 0
            or not bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
            or bars.get(at, bar) != bar
        ):
            raise ValueError("K 线价格、成交量或重复数据异常")
        bars[at] = bar
    if sorted(bars) != list(range(end - count * step, end, step)):
        raise ValueError("收盘数据延迟或历史 K 线有缺口")
    return [bars[t] for t in sorted(bars)]


class CandleFeed:
    def __init__(self, source, suffix, page_size):
        self.source = source
        self.symbols = tuple(base + suffix for base in BASES)
        self.page_size = page_size
        self._lock = asyncio.Lock()
        self._next_request = 0.0
        self._slots = asyncio.Semaphore(6)
        self._frames = {}
        self._recent = {}
        self._recent_locks = {}

    async def _page(self, client, symbol, end, count, step=STEP):
        async with self._slots:
            for attempt in range(3):
                async with self._lock:
                    await asyncio.sleep(max(0, self._next_request - time.monotonic()))
                    self._next_request = time.monotonic() + 0.14
                try:
                    if self.source == "binance":
                        response = await client.get(
                            "https://fapi.binance.com/fapi/v1/klines",
                            params={
                                "symbol": symbol,
                                "interval": INTERVALS[step][0],
                                "limit": count,
                                "startTime": end - count * step,
                                "endTime": end - 1,
                            },
                        )
                    else:
                        response = await client.get(
                            "https://www.okx.com/api/v5/market/history-candles",
                            params={
                                "instId": symbol,
                                "bar": INTERVALS[step][1],
                                "after": end,
                                "limit": count,
                            },
                        )
                    response.raise_for_status()
                    payload = response.json()
                    if self.source == "okx":
                        if payload.get("code") != "0":
                            raise ValueError("OKX 公开行情请求失败")
                        payload = payload["data"]
                    if not isinstance(payload, list):
                        raise ValueError("行情数据格式错误")
                    return parse_rows(payload, end, count, self.source, step)
                except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
                    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (
                        400,
                        403,
                        418,
                        429,
                        451,
                    ):
                        raise
                    if attempt == 2:
                        raise
                    await asyncio.sleep(1 + attempt)

    async def load(self, client, symbol: str, end: int, days: int) -> List[Candle]:
        count = WARMUP + days * DAY
        if days != 1 or self.source != "binance":
            return await self._series(client, symbol, end, count, STEP)
        # 模拟盘和机会监控共用整段，后续每个收盘只增量取新 K 线。
        async with self._recent_locks.setdefault(symbol, asyncio.Lock()):
            bars = self._recent.get(symbol, [])
            if bars:
                missing = (end - bars[-1].time) // STEP - 1
                if missing == 0:
                    return bars
                if 0 < missing < count:
                    bars = bars[missing:] + await self._series(client, symbol, end, missing, STEP)
                else:
                    bars = []
            if not bars:
                bars = await self._series(client, symbol, end, count, STEP)
            self._recent[symbol] = bars
            return bars

    async def minutes(self, client, symbol, start, end):
        return await self._series(client, symbol, end, (end - start) // 60_000, 60_000)

    async def context(self, client, symbol, end, days):
        # 仅监控需要日线和完整的多周期评分。回测只取同向判定所需的 MA20 和 3 根斜率预热。
        async def frame(step):
            cutoff = end // step * step
            key = (symbol, step, days)
            if days in (0, 1) and key in self._frames:
                cached = self._frames[key]
                if cached[-1].time + step == cutoff:
                    return cached
            # 23 根计算均线与斜率，另覆盖最长 96 根持仓、6 根确认和突破回看。
            count = 150 if days == 1 else 35 + days * UTC_DAY // step
            bars = await self._series(client, symbol, cutoff, count, step)
            if days in (0, 1):
                self._frames[key] = bars
            return bars

        steps = (HOUR, FOUR_HOURS, UTC_DAY) if days == 1 else (HOUR, FOUR_HOURS)
        frames = await asyncio.gather(*(frame(step) for step in steps), return_exceptions=True)
        result = {}
        for step, data in zip(steps, frames):
            if isinstance(data, Exception):
                logger.warning("349 %s 缺少 %s 行情，%s", symbol, INTERVALS[step][0], data)
            elif isinstance(data, BaseException):
                raise data
            else:
                result[step] = data
        return result

    async def _series(self, client, symbol, end, count, step):
        pages = await asyncio.gather(
            *(
                self._page(client, symbol, end - offset * step, min(self.page_size, count - offset), step)
                for offset in range(0, count, self.page_size)
            ),
            return_exceptions=True,
        )
        for page in pages:
            if isinstance(page, BaseException):
                raise page
        return [bar for page in reversed(pages) for bar in page]


binance_candles = CandleFeed("binance", "USDT", 1000)
okx_candles = CandleFeed("okx", "-USDT-SWAP", 300)


def configured_feed() -> CandleFeed:
    source = os.getenv("STRATEGY349_MARKET_SOURCE", "binance").strip().lower()
    if source == "binance":
        return binance_candles
    if source == "okx":
        return okx_candles
    raise SourceConfigError("请将 STRATEGY349_MARKET_SOURCE 设置为 binance 或 okx")
