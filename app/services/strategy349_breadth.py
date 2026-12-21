"""349 市场方向实验，以形态形成时最后一个完整小时为准。"""

from dataclasses import dataclass, replace

from app.services.strategy349 import FEE, SLIPPAGE
from app.services.strategy349_market import HOUR
from app.services.strategy349_trend import prior_atr


@dataclass(frozen=True)
class Breadth:
    up: int
    down: int
    total: int

    @property
    def direction(self):
        if self.up * 2 >= self.total and self.down * 4 <= self.total:
            return 1
        if self.down * 2 >= self.total and self.up * 4 <= self.total:
            return -1
        return 0

    def phase(self, previous):
        if not self.direction:
            return "震荡"
        if self.direction != previous.direction:
            return "启动"
        current, prior = (self.up, previous.up) if self.direction > 0 else (self.down, previous.down)
        return "减弱" if prior - current >= 2 else "延续"


class MarketBreadth:
    def __init__(self, trends):
        self.trends = tuple(trends)
        self._hours = {}

    def at(self, t):
        hour = t // HOUR * HOUR
        if hour not in self._hours:
            votes = [trend.at(hour) for trend in self.trends]
            self._hours[hour] = (
                Breadth(votes.count(1), votes.count(-1), len(votes)) if votes and None not in votes else None
            )
        return self._hours[hour]


def market_variants(bars, candidates, market, rejected=None):
    """仅处理组合实验的候选。市场缺失时不把缺失样本当作空仓收益。"""
    if market is None:
        return {}
    aligned, selective = [], []
    for i, signal in candidates:
        if signal.kind not in ("A", "D", "E"):
            continue
        t = signal.formed_at
        now, previous = market.at(t), market.at(t - HOUR)
        if now is None or previous is None:
            return {}
        if now.direction != (1 if signal.side == "long" else -1):
            if rejected is not None:
                direction = "上涨" if signal.side == "long" else "下跌"
                rejected[i, signal.kind, signal.side] = (
                    f"{now.total} 个基准中上涨 {now.up}、下跌 {now.down}，"
                    f"要求{direction}占比 ≥ 50% 且反向 ≤ 25%"
                )
            continue
        phase = now.phase(previous)
        volatility = prior_atr(bars, i) / bars[i].close
        reason = f"{signal.reason} · 市场同涨 {now.up}、同跌 {now.down} · {phase} · ATR 占比 {volatility:.3%}"
        item = (i, replace(signal, reason=reason))
        aligned.append(item)
        if phase != "减弱" and volatility >= 2 * (FEE + SLIPPAGE):
            selective.append(item)
        elif rejected is not None:
            if phase == "减弱":
                counts = (previous.up, now.up) if now.direction > 0 else (previous.down, now.down)
                reason = f"市场趋势减弱，同向基准从 {counts[0]} 个降至 {counts[1]} 个，减少 ≥ 2 个"
            else:
                reason = f"ATR 占比 {volatility:.4%}，要求 ≥ {2 * (FEE + SLIPPAGE):.2%}"
            rejected[i, signal.kind, signal.side] = reason
    return dict(breadth=aligned, selective=selective)
