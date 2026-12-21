"""349 回踩买入、反弹卖出的被动限价回放，仅用于入场研究。"""

from collections import Counter
from dataclasses import dataclass
from math import fsum
from typing import Optional

from app.services.strategy349 import FEE, SLIPPAGE, Signal, confirmed_open, manage_position
from app.services.strategy349_market import STEP, WARMUP
from app.services.strategy349_trend import prior_atr

MAKER_FEE = 0.0002
# 基准实验与挂单相对突破位的回撤深度（ATR）。
LIMIT_RULES = {
    "limit_stage": ("selective", 0),
    "limit_deep": ("selective", 0.25),
    "limit_levels": ("direction_levels", 0),
    "limit_directional": ("directional", 0),
}


@dataclass
class LimitOrder(Signal):
    limit_price: Optional[float] = None
    fill_bar: Optional[int] = None
    released_at: Optional[int] = None
    reference_open: Optional[float] = None


def match_order(order, bars, period, maker_fee, *, step=STEP):
    """首根开盘已可立即成交时拒绝 Post Only。后续跳空穿价按原限价成交。"""
    price = order.limit_price
    d = 1 if order.side == "long" else -1
    order.reference_open = bars[0].open
    if d * (order.reference_open - price) <= 0:
        order.status = "rejected"
        order.released_at = bars[0].time
        return
    order.status = "pending"
    for n, bar in enumerate(bars[:period.wait_bars]):
        if d * (bar.open - order.target) >= 0:
            order.status, order.released_at = "cancelled", bar.time
            return
        adverse, favorable = (bar.low, bar.high) if d == 1 else (bar.high, bar.low)
        if d * (adverse - price) < 0:
            order.entry, order.fill_bar = price, bar.time
            manage_position(
                order, bars[n:], "managed", period,
                entry_cost=maker_fee, step=step, intrabar_fill=d * (bar.open - price) >= 0,
            )
            order.released_at = order.exit_at
            return
        if d * (favorable - order.target) >= 0:
            order.status, order.released_at = "cancelled", bar.time + step
            return
        if n + 1 == period.wait_bars:
            order.status, order.released_at = "unfilled", bar.time + step


def simulate_limits(bars, candidates, period, depth, maker_fee=MAKER_FEE):
    """按确认时间排队，挂单开始即占用名额，失效、撤单或平仓后才能再挂。"""
    ready = []
    for i, signal in candidates:
        order = LimitOrder(**vars(signal))
        start = i + 1
        offset = confirmed_open(order, bars[start : start + period.wait_bars + 1], "space", period)
        if offset is None:
            continue
        d = 1 if order.side == "long" else -1
        order.limit_price = order.trigger - d * depth * prior_atr(bars, i)
        if d * (order.limit_price - order.stop) > 0:
            ready.append((order, start + offset))
    orders = []
    free_at = 0
    for order, start in sorted(ready, key=lambda item: item[0].confirmed_at):
        if order.confirmed_at < free_at:
            continue
        end = start + period.wait_bars - 1 + period.max_hold("managed")
        match_order(order, bars[start:end], period, maker_fee)
        free_at = order.released_at or bars[-1].time + STEP
        if order.formed_at > bars[WARMUP].time:
            orders.append(order)
    return orders


def order_stats(orders, period, maker_fee):
    statuses = Counter(o.status for o in orders)
    filled = sum(o.fill_bar is not None for o in orders)
    posted = len(orders) - statuses["rejected"]
    resolved = posted - statuses["pending"]
    closed_attempts = len(orders) - statuses["pending"] - statuses["tracking"]
    return dict(
        attempts=len(orders),
        posted=posted,
        filled=filled,
        fill_pct=100 * filled / resolved if resolved else None,
        expired=statuses["unfilled"],
        cancelled=statuses["cancelled"],
        rejected=statuses["rejected"],
        pending=statuses["pending"],
        tracking=statuses["tracking"],
        mean_attempt_pct=(
            fsum(o.net_pct or 0 for o in orders) / closed_attempts if closed_attempts else None
        ),
        wait_minutes=period.wait_bars * 5,
        maker_pct=maker_fee * 100,
        taker_pct=FEE * 100,
        slippage_pct=SLIPPAGE * 100,
    )
