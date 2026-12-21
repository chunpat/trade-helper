"""349 多空独立参数实验。输入为已通过市场方向和阶段过滤的顺势形态。"""

from dataclasses import dataclass, replace
from math import fsum

from app.services.strategy349_market import HOUR
from app.services.strategy349_trend import prior_atr


@dataclass(frozen=True)
class DirectionRule:
    votes: int
    vote_change: int
    volume_ratio: float
    atr_ratio: float
    # 多头看包含形态在内的近期高点，空头看反弹受阻后的收盘位置。
    breakout_bars: int
    close_fraction: float
    # 各持仓档的最小止损、目标距离，单位为形态前的 5 分钟 ATR。
    levels: dict


def with_levels(bar, signal, trigger, atr, levels):
    d = 1 if signal.side == "long" else -1
    structure = (bar.low if d > 0 else bar.high) - d * 0.1 * atr
    stop_atr, target_atr = levels
    stop = trigger - d * max(d * (trigger - structure), stop_atr * atr)
    target = trigger + d * target_atr * atr
    if min(stop, target) <= 0:
        return None
    reason = f"{signal.reason} · 最小止损 {stop_atr:g} ATR · 目标 {target_atr:g} ATR"
    return replace(signal, trigger=trigger, stop=stop, target=target, reason=reason)


def directional_entries(bars, candidates, market, btc, period, rules):
    """只使用形态收盘时可见的数据，确认、跳空和持仓冲突由原引擎处理。"""
    if market is None or btc is None:
        return None
    accepted = []
    for i, signal in candidates:
        t = signal.formed_at
        current, previous = market.at(t), market.at(t - HOUR)
        reference = btc.at(t)
        if current is None or previous is None or reference is None:
            return None
        long = signal.side == "long"
        d = 1 if long else -1
        rule = rules[signal.side]
        votes = current.up if long else current.down
        change = votes - (previous.up if long else previous.down)
        if reference != d or votes < rule.votes or change < rule.vote_change:
            continue
        bar = bars[i]
        volume = fsum(b.volume for b in bars[i - 20 : i]) / 20
        atr, before = prior_atr(bars, i), prior_atr(bars, i - 14)
        if min(volume, before, atr) <= 0 or bar.high <= bar.low:
            continue
        if bar.volume / volume < rule.volume_ratio or atr / before < rule.atr_ratio:
            continue
        if long:
            trigger = max(b.high for b in bars[i + 1 - rule.breakout_bars : i + 1])
            pattern = f"突破近 {rule.breakout_bars} 根最高价"
        else:
            fraction = (bar.close - bar.low) / (bar.high - bar.low)
            if bar.close >= bar.open or fraction > rule.close_fraction:
                continue
            trigger = bar.low
            pattern = f"反弹受阻，阴线收在振幅底部 {fraction:.1%}"
        reason = (
            f"{signal.reason} · BTC 同向 · 同向数变化 {change:+d} · 量比 {bar.volume / volume:.2f}"
            f" · 波幅比 {atr / before:.2f} · {pattern} {trigger:.8g}"
        )
        adjusted = with_levels(bar, replace(signal, reason=reason), trigger, atr, rule.levels[period.hold_bars])
        if adjusted is not None:
            accepted.append((i, adjusted))
    return accepted


# 2024 年 60 分钟档按方向选出的研究参数，后续年份与其他周期均不再择优。
DIRECTION_RULES = {
    "long": DirectionRule(9, 0, 0.85, 0.9, 3, 0, {3: (1.6, 4), 12: (2.1, 5.5), 48: (2.8, 8)}),
    "short": DirectionRule(9, 0, 0.7, 0.95, 0, 0.35, {3: (1, 3), 12: (1.3, 3.5), 48: (1.8, 5)}),
}


def directional_variants(bars, candidates, market, btc, period, base_levels):
    """分别替换入场、止损目标和两者，三个实验共用动态退出及成本检查。"""
    levels = []
    for i, signal in candidates:
        distances = DIRECTION_RULES[signal.side].levels[period.hold_bars]
        adjusted = with_levels(bars[i], signal, signal.trigger, prior_atr(bars, i), distances)
        if adjusted is not None:
            levels.append((i, adjusted))
    variants = {"direction_levels": levels}
    combined = directional_entries(bars, candidates, market, btc, period, DIRECTION_RULES)
    if combined is not None:
        original = {
            side: replace(rule, levels={period.hold_bars: base_levels})
            for side, rule in DIRECTION_RULES.items()
        }
        variants["direction_entry"] = directional_entries(bars, candidates, market, btc, period, original)
        variants["directional"] = combined
    return variants
