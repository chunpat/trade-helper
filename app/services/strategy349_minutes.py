"""349 分钟级离线回放。信号、确认只读信号周期，成交按执行周期独立推进。"""

from dataclasses import replace

from app.services.strategy349 import (
    TAKER_COST,
    HoldingPeriod,
    confirmed_open,
    manage_position,
    setup_groups,
)
from app.services.strategy349_breadth import market_variants
from app.services.strategy349_directional import directional_variants
from app.services.strategy349_entry import CYCLE_RULES, EntryContext, atr_levels, matches_regime
from app.services.strategy349_limit import MAKER_FEE, LimitOrder, match_order
from app.services.strategy349_market import STEP, WARMUP
from app.services.strategy349_trend import aggregate, prior_atr

MINUTE = 60_000
MODES = {"5m/5m": (STEP, STEP), "5m/1m": (STEP, MINUTE), "1m/1m": (MINUTE, MINUTE)}
# 基准、回踩或反弹挂单、深挂、分向止损挂单、多空独立参数挂单。
EXPERIMENTS = {
    "open": ("selective", None),
    "limit": ("selective", 0),
    "deep": ("selective", 0.25),
    "levels": ("direction_levels", 0),
    "directional": ("directional", 0),
}


def scaled(period: HoldingPeriod, step: int) -> HoldingPeriod:
    factor = STEP // step
    return HoldingPeriod(period.wait_bars * factor, period.hold_bars * factor)


def replay(bars, execution, entries, start, period, mode, depth):
    """输入从同一时刻开始。按确认时间占位，已挂未成交也不能在同一组合重复挂单。"""
    signal_step, step = MODES[mode]
    if bars[0].time != execution[0].time or len(bars) * signal_step != len(execution) * step:
        raise ValueError("信号与执行行情边界不一致")
    confirmation = scaled(period, signal_step)
    clock = scaled(period, step)
    ready = []
    for i, candidate in entries:
        if candidate.formed_at != bars[i].time + signal_step:
            raise ValueError("形态时间与信号 K 线不符")
        signal = LimitOrder(**vars(candidate))
        next_i = i + 1
        offset = confirmed_open(
            signal,
            bars[next_i : next_i + confirmation.wait_bars + 1],
            "space",
            confirmation,
            step=signal_step,
        )
        if offset is None:
            continue
        j = (next_i + offset) * (signal_step // step)
        if execution[j].time != signal.confirmed_at or execution[j].open != bars[next_i + offset].open:
            raise ValueError("确认后首根执行 K 线与信号行情不符")
        if depth is not None:
            d = 1 if signal.side == "long" else -1
            signal.limit_price = signal.trigger - d * depth * prior_atr(bars, i)
            if d * (signal.limit_price - signal.stop) <= 0:
                continue
        ready.append((signal, j))

    free_at = 0
    result = []
    for signal, j in sorted(ready, key=lambda item: item[1]):
        if signal.confirmed_at < free_at:
            continue
        end = j + clock.max_hold("managed")
        if depth is None:
            signal.entry = execution[j].open
            signal.fill_bar = execution[j].time
            manage_position(signal, execution[j:end], "managed", clock, entry_cost=TAKER_COST, step=step)
            signal.released_at = signal.exit_at
        else:
            match_order(signal, execution[j : end + clock.wait_bars - 1], clock, MAKER_FEE, step=step)
        free_at = signal.released_at or execution[-1].time + step
        if signal.formed_at > start:
            result.append(signal)
    return result


def setups_for_clock(symbol, bars, trend, step, periods):
    # 各档共享最早的形态识别结果。分钟线另留足 15m MA99 和 4H 预热区间。
    warm = WARMUP * STEP // step
    window = max(p.window("managed") + p.wait_bars for p in periods) * STEP // step
    return setup_groups(symbol, bars, trend, window, step=step, start=warm - window - 1)


def variants_for_group(bars, entries, context, trend, market, btc, period, signal_step):
    """形态和 ATR 按信号周期计算。ADX、方向过滤和市场广度始终使用原高周期。"""
    scale = STEP // signal_step
    first = (WARMUP - period.window("managed") - period.wait_bars) * scale - 1
    candidates = []
    for i, signal in entries:
        if i < first or signal.kind not in ("A", "D", "E"):
            continue
        if not matches_regime(context, trend, period, i, signal):
            continue
        adjusted = atr_levels(bars, period, i, signal, step=signal_step)
        if adjusted:
            candidates.append((i, adjusted))
    filtered = market_variants(bars, candidates, market)
    if "selective" not in filtered:
        raise ValueError("市场方向数据缺失")
    variants = {"selective": filtered["selective"]}
    variants.update(
        directional_variants(
            bars, variants["selective"], market, btc, period, CYCLE_RULES[period.hold_bars][-2:]
        )
    )
    return variants


def run_symbol(symbol, minutes, start, periods, trend, market, btc):
    if minutes[0].time != start - WARMUP * STEP or start % STEP or len(minutes) % 5:
        raise ValueError("请按整 5 分钟提供含预热期的连续分钟数据")
    if any(b.time != minutes[0].time + n * MINUTE for n, b in enumerate(minutes)):
        raise ValueError("分钟线不连续")
    five = aggregate(minutes, 5, step=MINUTE)
    context = EntryContext(five)
    series = {STEP: five, MINUTE: minutes}
    for signal_step, bars in series.items():
        groups = setups_for_clock(symbol, bars, trend, signal_step, periods.values())
        if len(groups) != 3:
            raise ValueError("本币趋势数据缺失")
        for label, period in periods.items():
            for group, entries in groups.items():
                variants = variants_for_group(bars, entries, context, trend, market, btc, period, signal_step)
                for mode, (step, execution) in MODES.items():
                    if step != signal_step:
                        continue
                    for method, (source, depth) in EXPERIMENTS.items():
                        pool = variants[source]
                        if depth is None:
                            earliest = start - period.window("managed") * STEP
                            pool = [(i, s) for i, s in pool if s.formed_at >= earliest]
                        for side in ("long", "short"):
                            selected = [(i, s) for i, s in pool if s.side == side]
                            orders = replay(bars, series[execution], selected, start, period, mode, depth)
                            yield label, group, side, mode, method, orders
