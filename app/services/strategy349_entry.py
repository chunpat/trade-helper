"""349 入场实验。先按形成时已知信息筛选，再逐组独立回放。"""

from bisect import bisect_right
from dataclasses import asdict, replace
from functools import cached_property
from math import fsum

from app.services.strategy349 import ORIGINAL, PERIODS, TAKER_COST, backtest, metrics, setup_groups, side_groups, simulate
from app.services.strategy349_breadth import market_variants
from app.services.strategy349_directional import DIRECTION_RULES, directional_variants
from app.services.strategy349_limit import LIMIT_RULES, MAKER_FEE, order_stats, simulate_limits
from app.services.strategy349_market import FOUR_HOURS, HOUR, STEP, UTC_DAY, WARMUP
from app.services.strategy349_trend import (
    Alignment,
    TREND_WINDOW,
    adx14,
    aggregate,
    direction_series,
    prior_atr,
)

M15 = STEP * 3
# 持有根数对应的方向周期、区间回看根数、最小止损间距和目标间距（5 分钟 ATR）。
CYCLE_RULES = {
    3: ((STEP, M15), 12, 1.2, 3),
    12: ((M15, HOUR), 24, 1.6, 4),
    48: ((HOUR, FOUR_HOURS), 48, 2.2, 6),
}


class EntryContext:
    """按形态形成时刻取数。ADX 与实时趋势表共用相同长度的已收盘 15 分钟线。"""

    def __init__(self, bars):
        self.bars = bars
        self.quarters = aggregate(bars, 3)
        self.ends = [b.time + M15 for b in self.quarters]
        self._adx = {}

    @cached_property
    def short_directions(self):
        return {STEP: direction_series(self.bars, STEP), M15: direction_series(self.quarters, M15)}

    def adx_at(self, end):
        j = bisect_right(self.ends, end)
        if j not in self._adx:
            self._adx[j] = adx14(self.quarters[j - TREND_WINDOW : j]) if j >= TREND_WINDOW else None
        return self._adx[j]

    def evidence(self, i, side):
        bars = self.bars
        b = bars[i]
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
            adx=self.adx_at(b.time + STEP),
            level=level,
            distance=distance,
            volume_ratio=ratio,
            level_match=bool(
                reclaimed and distance is not None and distance <= 0.5 and ratio is not None and ratio < 1
            ),
        )

    def quarter_groups(self, symbol, trend, period=ORIGINAL):
        # 主周期只负责识别形态。回到该 15 分钟收盘对应的最后一根 5 分钟线，
        # simulate 从下一根开始等待突破，避免用形态内部的波动确认自己。
        earliest = self.bars[WARMUP - period.window() - 1].time
        start = bisect_right(self.ends, earliest)
        groups = setup_groups(symbol, self.quarters, trend, period.window(), step=M15, start=start)
        return {
            k: [
                ((s.formed_at - self.bars[0].time) // STEP - 1, s) for _, s in items if s.formed_at > earliest
            ]
            for k, items in groups.items()
        }


def regime_rejection(context, trend, period, i, signal):
    """返回首个不满足的条件，研究回放与模拟盘使用相同的判定。"""
    periods, lookback, _, _ = CYCLE_RULES[period.hold_bars]
    end = signal.formed_at
    adx = context.adx_at(end)
    if adx is None:
        return "15 分钟行情不足，无法计算 ADX"
    d = 1 if signal.side == "long" else -1
    if signal.kind in ("A", "D", "E"):
        if adx < 25:
            return f"15m ADX {adx:.2f}，顺势要求 ≥ 25"
        for step in periods:
            series = context.short_directions if step < HOUR else trend.directions
            actual = series.get(step, {}).get(end // step * step)
            if actual != d:
                label = f"{step // HOUR}H" if step >= HOUR else f"{step // 60000}m"
                directions = {1: "上涨", -1: "下跌", 0: "震荡", None: "数据不足"}
                return f"{label} 方向为{directions[actual]}，要求{directions[d]}"
        return None
    if adx >= 20:
        return f"15m ADX {adx:.2f}，震荡反转要求 < 20"
    prior = context.bars[i - lookback : i]
    low, high = min(b.low for b in prior), max(b.high for b in prior)
    edge = (high - low) / 4
    b = context.bars[i]
    if not low < b.close < high:
        return f"形态收盘 {b.close:.8g} 未回到前 {lookback} 根区间 ({low:.8g}, {high:.8g})"
    if d > 0 and b.low > low + edge:
        return f"最低价 {b.low:.8g} 未进入区间下 25%，要求 ≤ {low + edge:.8g}"
    if d < 0 and b.high < high - edge:
        return f"最高价 {b.high:.8g} 未进入区间上 25%，要求 ≥ {high - edge:.8g}"
    return None


def matches_regime(context, trend, period, i, signal):
    return regime_rejection(context, trend, period, i, signal) is None


def atr_levels(bars, period, i, signal, *, step=STEP):
    _, _, stop_multiple, target_multiple = CYCLE_RULES[period.hold_bars]
    d = 1 if signal.side == "long" else -1
    atr = prior_atr(bars, i)
    # 保留结构止损，反转形态的目标不越过原回归位。
    risk = max(d * (signal.trigger - signal.stop), atr * stop_multiple)
    reward = target_multiple * atr
    if signal.kind in ("B", "C"):
        reward = min(reward, d * (signal.target - signal.trigger))
    stop, target = signal.trigger - d * risk, signal.trigger + d * reward
    if atr <= 0 or min(stop, target) <= 0 or reward <= 0:
        return None
    return replace(signal, stop=stop, target=target, reason=f"{signal.reason} · {step // 60_000}m ATR {atr:.6g}")


def cycle_variants(context, trend, period, entries):
    variants = dict(regime=[], atr=[], space=entries, combined=[])
    for i, signal in entries:
        matched = matches_regime(context, trend, period, i, signal)
        if matched:
            variants["regime"].append((i, signal))
        adjusted = atr_levels(context.bars, period, i, signal)
        if adjusted:
            variants["atr"].append((i, adjusted))
            if matched:
                variants["combined"].append((i, adjusted))
    return variants


def day_sensitivity(trades):
    """按入场 UTC 日分组，剔除净收益合计最高的一天，仅评估结果集中程度。"""
    days = {}
    for trade in trades:
        day = (getattr(trade, "fill_bar", None) or trade.confirmed_at) // UTC_DAY * UTC_DAY
        days.setdefault(day, []).append(trade.net_pct)
    if len(days) < 2:
        return None
    best = max(days, key=lambda day: fsum(days[day]))
    rest = [v for day, values in days.items() if day != best for v in values]
    return dict(day=best, dropped=len(days[best]), count=len(rest), mean_pct=fsum(rest) / len(rest))


def entry_summary(bars, entries, trend, period=ORIGINAL, variant="control", *, maker_fee=MAKER_FEE):
    if variant in LIMIT_RULES:
        base, depth = LIMIT_RULES[variant]
        orders = simulate_limits(bars, entries, period, depth, maker_fee)
        result = study_report(bars, entries, orders, period, maker_fee)
        result["orders"] = dict(order_stats(orders, period, maker_fee), baseline=base, depth=depth)
        result["unclosed"] = [
            dict(
                side=o.side, formed_at=o.formed_at, confirmed_at=o.confirmed_at, price=o.limit_price,
                status=o.status, released_at=o.released_at,
            )
            for o in reversed(orders) if o.net_pct is None
        ]
        return result
    mode = "strict" if variant == "strict" else "cost"
    dynamic = variant in (
        "managed", "breadth", "selective", "direction_entry", "direction_levels", "directional"
    )
    if dynamic or variant in ("space", "combined"):
        mode = "space"
    exit_rule = "managed" if dynamic else "fixed"
    signals = simulate(bars, entries, trend, mode=mode, exit_rule=exit_rule, period=period)
    return study_report(bars, entries, signals, period, TAKER_COST)


def study_report(bars, entries, signals, period, entry_cost):
    trades = [s for s in signals if s.net_pct is not None]
    return dict(
        total=metrics(trades, period, entry_cost=entry_cost),
        sensitivity=day_sensitivity(trades),
        early_count=sum(s.status == "early" for s in trades),
        candidates=sum(s.formed_at > bars[WARMUP].time for _, s in entries),
        trades=[
            dict(
                kind=s.kind,
                side=s.side,
                formed_at=s.formed_at,
                confirmed_at=s.confirmed_at,
                fill_bar=getattr(s, "fill_bar", None),
                reference_open=getattr(s, "reference_open", None),
                entry=s.entry,
                stop=s.stop,
                trailing_stop=s.trailing_stop,
                held=s.held,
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


def entry_study(
    symbol, bars, frames, btc_frames=None, period=ORIGINAL, context=None, side="both", market=None
):
    trend = Alignment(frames)
    btc = None
    if symbol not in ("BTC", "BTCUSDT", "BTC-USDT-SWAP") and btc_frames and {HOUR, FOUR_HOURS} <= btc_frames.keys():
        reference = Alignment(btc_frames)
        if all(
            reference.at(t) is not None
            for t in (bars[WARMUP - period.window() - 1].time + STEP, bars[-1].time + STEP)
        ):
            btc = reference
    context = context or EntryContext(bars)
    groups = side_groups(setup_groups(symbol, bars, trend, period.window()), side)
    window = period.window("managed")
    extended = side_groups(setup_groups(symbol, bars, trend, window + period.wait_bars), side)
    quarters = side_groups(context.quarter_groups(symbol, trend, period), side)
    result = {}
    for group, entries in groups.items():
        variants = dict(
            control=entries, strict=entries, trend=[], range=[], level=[], quarter=quarters[group]
        )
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
        variants.update(cycle_variants(context, trend, period, entries))
        # 延时实验单独预热，避免区间开始前的持仓占用被忽略。
        variants["managed"] = cycle_variants(context, trend, period, extended[group])["combined"]
        variants.update(market_variants(bars, variants["managed"], market))
        if "selective" in variants:
            reference = trend if symbol in ("BTC", "BTCUSDT", "BTC-USDT-SWAP") else btc
            variants.update(
                directional_variants(
                    bars, variants["selective"], market, reference, period, CYCLE_RULES[period.hold_bars][-2:]
                )
            )
        # 挂单需要额外预热等待期，原有动态退出实验仍按原窗口去重。
        for key, (source, _) in LIMIT_RULES.items():
            if source in variants:
                variants[key] = variants[source]
        for key in ("managed", "breadth", "selective", "direction_entry", "direction_levels", "directional"):
            if key in variants:
                variants[key] = [(i, s) for i, s in variants[key] if i >= WARMUP - window - 1]
        result[group] = {
            key: entry_summary(bars, candidates, trend, period, key) for key, candidates in variants.items()
        }
    return result


def history_with_study(symbol, bars, frames, btc_frames, side="both", market=None):
    result = backtest(symbol, bars, frames, side)
    context = EntryContext(bars)
    for key, period in PERIODS.items():
        report = result if period == ORIGINAL else result["periods"][key]
        report["direction_rules"] = {
            direction: {**asdict(rule), "levels": rule.levels[period.hold_bars]}
            for direction, rule in DIRECTION_RULES.items()
        }
        report["entry_study"] = entry_study(symbol, bars, frames, btc_frames, period, context, side, market)
    return result
