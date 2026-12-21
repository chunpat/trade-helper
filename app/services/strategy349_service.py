"""公开行情按收盘时间共享，失败不沿用上个周期的机会。"""

import asyncio
import logging
import time
from dataclasses import asdict
from math import fsum

import httpx

from app.services.strategy349 import ORIGINAL, PERIODS, entry_metrics, run_profiles
from app.services.strategy349_breadth import MarketBreadth
from app.services.strategy349_entry import EntryContext, history_with_study
from app.services.strategy349_market import BASES, HOUR, STEP, binance_candles, closed_at, configured_feed
from app.services.strategy349_trend import Alignment, overview
from app.services.strategy349_universe import binance_pool

logger = logging.getLogger(__name__)


def signal_rows(strategies, context):
    rows = []
    for group in strategies.values():
        for signal in group:
            price = signal.checked_price or signal.entry or signal.confirmation_price or signal.trigger
            index = (signal.formed_at - context.bars[0].time) // STEP - 1
            evidence = context.evidence(index, signal.side)
            rows.append(dict(asdict(signal), **entry_metrics(signal, price), evidence=evidence))
    return rows


def snapshot(symbol, bars, frames, side="both"):
    trend = Alignment(frames)
    context = EntryContext(bars)

    def replay(period):
        profiles = run_profiles(symbol, bars, trend, period=period, side=side)
        return dict(
            signals=signal_rows(profiles.pop("base"), context),
            profiles={mode: signal_rows(groups, context) for mode, groups in profiles.items()},
        )

    end = bars[-1].time + STEP
    # 图表只需最近一天；均线用完整预热数据计算。
    closes = [b.close for b in bars]
    chart = [
        [b.time, b.open, b.close, b.low, b.high, *[fsum(closes[i - n + 1 : i + 1]) / n for n in (99, 20, 60)]]
        for i, b in enumerate(bars[-312:], len(bars) - 312)
    ]
    market = dict(
        symbol=symbol,
        close=bars[-1].close,
        chart=chart,
        **replay(ORIGINAL),
        periods={key: replay(period) for key, period in PERIODS.items() if period != ORIGINAL},
        trend=overview(bars, frames),
        alignment=trend.at(end),
    )
    if symbol in ("BTCUSDT", "BTC-USDT-SWAP"):
        # 1H、4H 同向状态只在整点变化，合约复用同批 BTC 的历史方向。
        market["hourly_alignment"] = {
            t: trend.at(t) for t in range(end // HOUR * HOUR - 24 * HOUR, end + 1, HOUR)
        }
    return market


class InvalidBacktest(ValueError):
    """请求合约与当前行情源不匹配或区间不受支持。"""


class Strategy349Service:
    def __init__(self):
        self._scan_lock = asyncio.Lock()
        self._history_lock = asyncio.Lock()
        self._latest = {}
        self._inputs = {}
        self._scan_key = None
        self._hourly = {}
        self._history = {}

    async def scan(self, side="both"):
        async with self._scan_lock:
            feed = configured_feed()
            end = closed_at()
            amounts = await binance_pool.at(end) if feed is binance_candles else None
            symbols = tuple(amounts) if amounts is not None else feed.symbols
            key = (feed.source, tuple(symbols), end)
            if self._scan_key != key:
                self._scan_key = key
                self._latest.clear()
                self._inputs.clear()
            latest = self._latest.get(side)
            if latest and (
                not (latest["failed"] or latest["incomplete"]) or time.time() - latest["updated"] / 1000 < 30
            ):
                return latest
            cached = {row["symbol"]: row for row in latest["markets"]} if latest else {}
            async with httpx.AsyncClient(timeout=7) as client:

                async def inspect(symbol):
                    if symbol in cached and cached[symbol]["trend"] is not None:
                        return cached[symbol]
                    try:
                        if symbol in self._inputs and symbol not in cached:
                            bars, frames = self._inputs[symbol]
                        else:
                            bars = await feed.load(client, symbol, end, 1)
                            frames = await feed.context(client, symbol, end, 1)
                            self._inputs[symbol] = bars, frames
                        row = await asyncio.to_thread(snapshot, symbol, bars, frames, side)
                        if amounts is not None:
                            row["quote_volume"] = amounts[symbol]
                        return row
                    except Exception:
                        logger.warning("349 行情不可用 %s", symbol, exc_info=True)
                        return None

                rows = await asyncio.gather(*(inspect(s) for s in symbols))
            if closed_at() != end:
                raise ValueError("正在切换收盘周期，请稍后刷新")
            breadth = None
            if rows and all(rows):
                market = MarketBreadth(Alignment(frames) for _, frames in self._inputs.values())
                now, previous = market.at(end), market.at(end - HOUR)
                if now and previous:
                    breadth = dict(asdict(now), direction=now.direction, phase=now.phase(previous))
            self._latest[side] = dict(
                source=feed.source,
                side=side,
                breadth=breadth,
                end=end,
                timings={key: period.timing() for key, period in PERIODS.items()},
                updated=int(time.time() * 1000),
                symbols=symbols,
                markets=[r for r in rows if r],
                incomplete=[r["symbol"] for r in rows if r and r["trend"] is None],
                failed=[s for s, r in zip(symbols, rows) if not r],
            )
            return self._latest[side]

    async def _market_frames(self, feed, client, symbol, end, days):
        # 同一小时、同一数据源下的多空回测共用高周期数据。缺失时仅停用相关实验。
        key = (feed.source, tuple(feed.symbols), days)
        hour = end // HOUR
        if self._hourly.get(key, (None,))[0] != hour:
            self._hourly[key] = (hour, {})
        frames = self._hourly[key][1]

        async def read(name):
            if name in frames:
                return
            try:
                data = await feed.context(client, name, end, days)
                if len(data) == 2:
                    frames[name] = data
            except (asyncio.TimeoutError, httpx.HTTPError, ValueError):
                logger.warning("349 %s 高周期数据缺失", name, exc_info=True)

        await read(symbol)
        if symbol not in frames:
            raise ValueError("回测缺少 1H 或 4H 数据")
        try:
            await asyncio.wait_for(asyncio.gather(*(read(s) for s in feed.symbols if s != symbol)), 15)
        except asyncio.TimeoutError:
            logger.warning("349 部分市场方向数据超时")
        if not set(feed.symbols).issubset(frames):
            self._hourly.pop(key, None)
        return frames

    async def history(self, symbol: str, days: int, side="both"):
        async with self._history_lock:
            feed = configured_feed()
            end = closed_at()
            if days not in (7, 30) or (feed is binance_candles and not symbol.endswith("USDT")):
                raise InvalidBacktest("请选择当前行情源支持的合约和 7 天或 30 天区间")
            available = await binance_pool.at(end) if feed is binance_candles else feed.symbols
            if symbol not in available:
                raise InvalidBacktest("请选择当前行情源支持的合约和 7 天或 30 天区间")
            key = (feed.source, tuple(feed.symbols), symbol, days, side)
            self._history = {k: v for k, v in self._history.items() if v["end"] == end}
            if key in self._history:
                return self._history[key]
            async with httpx.AsyncClient(timeout=9) as client:
                bars = await feed.load(client, symbol, end, days)
                frames = await self._market_frames(feed, client, symbol, end, days)
            btc = next((s for s in feed.symbols if s.startswith("BTC")), None)
            market = None
            if len(feed.symbols) == len(BASES) and set(feed.symbols).issubset(frames):
                market = MarketBreadth(Alignment(frames[name]) for name in feed.symbols)
            result = await asyncio.to_thread(
                history_with_study, symbol, bars, frames[symbol], frames.get(btc), side, market
            )
            result["source"] = feed.source
            if set(feed.symbols).issubset(frames) and (symbol == btc or "btc" in result["entry_study"]["ABC"]):
                self._history[key] = result
            return result


strategy349_service = Strategy349Service()
