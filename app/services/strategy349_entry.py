"""349 入场实验。每个条件单独筛选原始候选，再用相同的 5 分钟确认和退出规则回放。"""

from bisect import bisect_right
from math import fsum

from app.services.strategy349 import HOLD, WAIT, backtest, metrics, setup_groups, simulate
from app.services.strategy349_market import FOUR_HOURS, HOUR, STEP, WARMUP
from app.services.strategy349_trend import Alignment, TREND_WINDOW, adx14, aggregate, prior_atr

M15 = STEP * 3


class EntryContext:
    """按形态形成时刻取数。ADX 与实时趋势表共用相同长度的已收盘 15 分钟线。"""

    def __init__(self, bars):
        self.bars = bars
        self.quarters = aggregate(bars, 3)
        self.ends = [b.time + M15 for b in self.quarters]
        self._adx = {}

    def evidence(self, i, side):
        bars = self.bars
        b = bars[i]
        j = bisect_right(self.ends, b.time + STEP)
        if j not in self._adx:
            self._adx[j] = adx14(self.quarters[j - TREND_WINDOW : j]) if j >= TREND_WINDOW else None
        prior = bars[i - 48 : i]
        is_long = side == "long"
        level = min(x.low for x in prior) if is_long else max(x.high for x in prior)
        extreme = b.low if is_long else b.high
        atr = prior_atr(bars, i)
        volume = fsum(x.volume for x in bars[i - 20 : i]) / 20
        distance = abs(extreme - level) / atr if atr > 0 else None
        ratio = b.volume / volume if volume > 0 else None
        reclaimed = b.close > level if is_long else b.close < level
        return dict(
            adx=self._adx[j],
            level=level,
            distance=distance,
            volume_ratio=ratio,
            level_match=bool(
                reclaimed and distance is not None and distance <= 0.5 and ratio is not None and ratio < 1
            ),
        )

    def quarter_groups(self, symbol, trend):
        # 主周期只负责识别形态。回到该 15 分钟收盘对应的最后一根 5 分钟线，
        # simulate 从下一根开始等待突破，避免用形态内部的波动确认自己。
        earliest = self.bars[WARMUP - WAIT - HOLD - 1].time
        start = bisect_right(self.ends, earliest)
        groups = setup_groups(symbol, self.quarters, trend, HOLD, step=M15, start=start)
        return {
            k: [
                ((s.formed_at - self.bars[0].time) // STEP - 1, s) for _, s in items if s.formed_at > earliest
            ]
            for k, items in groups.items()
        }


def entry_summary(bars, entries, trend):
    signals = simulate(bars, entries, trend, mode="cost")
    trades = [s for s in signals if s.net_pct is not None]
    return dict(
        total=metrics(trades),
        candidates=sum(s.formed_at > bars[WARMUP].time for _, s in entries),
        trades=[
            dict(
                kind=s.kind,
                side=s.side,
                formed_at=s.formed_at,
                confirmed_at=s.confirmed_at,
                entry=s.entry,
                stop=s.stop,
                target=s.target,
                exit_at=s.exit_at,
                exit_price=s.exit_price,
                status=s.status,
                net_pct=s.net_pct,
                reason=s.reason,
            )
            for s in reversed(trades)
        ],
    )


def entry_study(symbol, bars, frames, btc_frames=None):
    trend = Alignment(frames)
    btc = None
    if not symbol.startswith("BTC") and btc_frames and {HOUR, FOUR_HOURS} <= btc_frames.keys():
        reference = Alignment(btc_frames)
        if all(
            reference.at(t) is not None
            for t in (bars[WARMUP - WAIT - HOLD - 1].time + STEP, bars[-1].time + STEP)
        ):
            btc = reference
    context = EntryContext(bars)
    groups = setup_groups(symbol, bars, trend, HOLD)
    quarters = context.quarter_groups(symbol, trend)
    result = {}
    for group, entries in groups.items():
        variants = dict(control=entries, trend=[], range=[], level=[], quarter=quarters[group])
        if btc:
            variants["btc"] = []
        for i, s in entries:
            direction = 1 if s.side == "long" else -1
            evidence = context.evidence(i, s.side)
            adx = evidence["adx"]
            if adx is not None and adx >= 25 and trend.at(s.formed_at) == direction:
                variants["trend"].append((i, s))
            if adx is not None and adx < 20:
                variants["range"].append((i, s))
            if evidence["level_match"]:
                variants["level"].append((i, s))
            if btc and btc.at(s.formed_at) == direction:
                variants["btc"].append((i, s))
        result[group] = {key: entry_summary(bars, candidates, trend) for key, candidates in variants.items()}
    return result


def history_with_study(symbol, bars, frames, btc_frames):
    result = backtest(symbol, bars, frames)
    result["entry_study"] = entry_study(symbol, bars, frames, btc_frames)
    return result
