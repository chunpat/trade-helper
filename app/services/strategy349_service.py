"""公开行情按收盘时间共享，失败不沿用上个周期的机会。"""

import asyncio
import logging
import time
from dataclasses import asdict
from math import fsum

import httpx

from app.services.strategy349 import FEE, SLIPPAGE, backtest, compare_strategies
from app.services.strategy349_market import STEP, closed_at, configured_feed
from app.services.strategy349_trend import Alignment, overview

logger = logging.getLogger(__name__)


def snapshot(symbol, bars, frames):
    trend = Alignment(frames)
    strategies = compare_strategies(symbol, bars, trend)
    signals = []
    for signal in (s for group in strategies.values() for s in group):
        row = asdict(signal)
        price = signal.entry or (bars[-1].close if signal.status == "confirmed" else signal.trigger)
        reward = abs(signal.target - price) - (FEE + SLIPPAGE) * (price + signal.target)
        risk = abs(signal.stop - price) + (FEE + SLIPPAGE) * (price + signal.stop)
        signals.append(dict(row, reference=price, net_rr=reward / risk))
    # 图表只需最近一天；均线用完整预热数据计算。
    closes = [b.close for b in bars]
    chart = [
        [b.time, b.open, b.close, b.low, b.high, *[fsum(closes[i - n + 1 : i + 1]) / n for n in (99, 20, 60)]]
        for i, b in enumerate(bars[-312:], len(bars) - 312)
    ]
    return dict(
        symbol=symbol,
        close=bars[-1].close,
        chart=chart,
        signals=signals,
        trend=overview(bars, frames),
        alignment=trend.at(bars[-1].time + STEP),
    )


class InvalidBacktest(ValueError):
    """请求合约与当前行情源不匹配或区间不受支持。"""


class Strategy349Service:
    def __init__(self):
        self._scan_lock = asyncio.Lock()
        self._history_lock = asyncio.Lock()
        self._latest = None
        self._history = {}

    async def scan(self):
        async with self._scan_lock:
            feed = configured_feed()
            end = closed_at()
            cached = {}
            if self._latest and self._latest["end"] == end and self._latest["source"] == feed.source:
                if (
                    not (self._latest["failed"] or self._latest["incomplete"])
                    or time.time() - self._latest["updated"] / 1000 < 30
                ):
                    return self._latest
                # 同一收盘周期内仅补拉失败的合约，避免重试加剧上游限流。
                cached = {row["symbol"]: row for row in self._latest["markets"]}
            async with httpx.AsyncClient(timeout=7) as client:

                async def inspect(symbol):
                    if symbol in cached and cached[symbol]["trend"] is not None:
                        return cached[symbol]
                    try:
                        bars = await feed.load(client, symbol, end, 1)
                        frames = await feed.context(client, symbol, end, 1)
                        return snapshot(symbol, bars, frames)
                    except Exception:
                        logger.warning("349 行情不可用 %s", symbol, exc_info=True)
                        return None

                rows = await asyncio.gather(*(inspect(s) for s in feed.symbols))
            if closed_at() != end:
                raise ValueError("正在切换收盘周期，请稍后刷新")
            self._latest = dict(
                source=feed.source,
                end=end,
                updated=int(time.time() * 1000),
                symbols=feed.symbols,
                markets=[r for r in rows if r],
                incomplete=[r["symbol"] for r in rows if r and r["trend"] is None],
                failed=[s for s, r in zip(feed.symbols, rows) if not r],
            )
            return self._latest

    async def history(self, symbol: str, days: int):
        async with self._history_lock:
            feed = configured_feed()
            end = closed_at()
            if symbol not in feed.symbols or days not in (7, 30):
                raise InvalidBacktest("请选择当前行情源支持的合约和 7 天或 30 天区间")
            key = (feed.source, symbol, days)
            if self._history.get(key, {}).get("end") == end:
                return self._history[key]
            async with httpx.AsyncClient(timeout=9) as client:
                bars = await feed.load(client, symbol, end, days)
                frames = await feed.context(client, symbol, end, days)
            if len(frames) != 2:
                raise ValueError("回测缺少 1H 或 4H 数据")
            result = await asyncio.to_thread(backtest, symbol, bars, frames)
            result["source"] = feed.source
            self._history[key] = result
            return result


strategy349_service = Strategy349Service()
