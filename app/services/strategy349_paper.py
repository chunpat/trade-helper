"""349 独立模拟盘及多模式前向实验。只消费已收盘的公开行情，无任何交易所账户依赖。"""

from dataclasses import asdict
from typing import List, Optional

from app.services.strategy349 import (
    ORIGINAL,
    TAKER_COST,
    HoldingPeriod,
    Signal,
    blocked,
    confirmed_open,
    manage_position,
    net_return,
    setup_groups,
)
from app.services.strategy349_breadth import market_variants
from app.services.strategy349_entry import EntryContext, cycle_variants
from app.services.strategy349_limit import MAKER_FEE, LimitOrder, match_order
from app.services.strategy349_market import STEP, Candle
from app.services.strategy349_minutes import MINUTE, scaled

CAPITAL = 10_000
SIZE = 1_000
CLOCK = scaled(ORIGINAL, MINUTE)
LIFETIME = CLOCK.wait_bars + CLOCK.max_hold("managed") - 1
ARMS = ("direct", "retest")
ACTIVE = ("waiting", "pending", "tracking")


def fresh_signal(symbol: str, bars: List[Candle], trend, market) -> Optional[Signal]:
    """只接收最新一根刚确认的形态，不把历史交易补录为模拟成交。"""
    end = bars[-1].time + STEP
    groups = setup_groups(symbol, bars, trend, ORIGINAL.window(), start=len(bars) - 1 - ORIGINAL.wait_bars)
    context = EntryContext(bars)
    for entries in groups.values():
        eligible = [(i, s) for i, s in entries if s.kind in ("A", "D", "E") and s.formed_at < end]
        candidates = cycle_variants(context, trend, ORIGINAL, eligible)["combined"]
        for i, signal in market_variants(bars, candidates, market)["selective"]:
            confirmed_open(signal, bars[i + 1 :], "space", ORIGINAL)
            if signal.status == "confirmed" and signal.confirmed_at == end:
                return signal
    return None


def ticket(signal: Signal, volume: float, observed: int, plans=None) -> dict:
    # 观察到信号后再从下个完整分钟开始，不用当分钟已经发生的高低点。
    start = (observed // MINUTE + 1) * MINUTE
    plans = plans or {arm: dict(cap=SIZE) for arm in ARMS}
    return dict(
        signal=asdict(signal),
        volume=volume,
        observed=observed,
        start=start,
        expires=start + CLOCK.wait_bars * MINUTE,
        candles=[],
        plans=plans,
        **{arm: dict(status="waiting" if arm == "retest" else "pending") for arm in plans},
    )


def order_terms(order, plan, entry, cost):
    """按开平仓成本计算计划止损金额，按实际仓位反求指定净收益的止盈价。"""
    d = 1 if order.side == "long" else -1
    risk = -net_return(d, entry, order.stop, cost) / 100
    if risk <= 0:
        return None
    size = min(plan["cap"], plan["budget"] / risk) if "budget" in plan else plan["cap"]
    mode = plan.get("target_mode", "strategy")
    if mode != "strategy":
        value = plan["target"]
        reward = {"rr": value * risk, "pct": value / 100, "usdt": value / size}[mode]
        order.target = entry * (d + cost + reward) / (d - TAKER_COST)
    if order.target <= 0 or d * (order.target - entry) <= 0:
        return None
    return dict(
        size=size,
        risk=size * risk,
        target=order.target,
        goal=size * net_return(d, entry, order.target, cost) / 100,
    )


def simulate(signal: dict, bars: List[Candle], arm: str, plan: dict) -> dict:
    order = LimitOrder(**signal, limit_price=signal["trigger"])
    d = 1 if order.side == "long" else -1
    # 限价入场价已知，二次确认期间先触达自定义止盈也应撤销。
    market = arm == "market"
    cost = TAKER_COST if market else MAKER_FEE
    if market and d * (bars[0].open - order.stop) <= 0:
        return dict(status="cancelled", posted=bars[0].time, released_at=bars[0].time)
    entry = bars[0].open if market else order.trigger
    terms = order_terms(order, plan, entry, cost)
    if not terms:
        return dict(status="invalid_target", released_at=bars[0].time)
    delay = 0
    if arm == "retest":
        for i, bar in enumerate(bars[: CLOCK.wait_bars]):
            adverse, favorable = (bar.low, bar.high) if d > 0 else (bar.high, bar.low)
            if d * (adverse - order.stop) <= 0 or d * (favorable - order.target) >= 0:
                return dict(status="cancelled", released_at=bar.time + MINUTE)
            if d * (adverse - order.trigger) <= 0 and d * (bar.close - order.trigger) > 0:
                delay = i + 1
                break
        else:
            if len(bars) < CLOCK.wait_bars:
                return dict(status="waiting")
            delay = CLOCK.wait_bars
    if delay >= CLOCK.wait_bars:
        return dict(status="unfilled", released_at=bars[delay - 1].time + MINUTE)
    posted = bars[0].time + delay * MINUTE
    if delay == len(bars):
        return dict(status="pending", posted=posted)
    price = bars[delay].open
    # 入场空间过滤与原信号保持一致，自定义止盈只改变实际退出。
    if d * (price - order.trigger) > 0 and blocked(Signal(**signal), "space", price, "open"):
        return dict(status="filtered", posted=posted, released_at=posted)
    period = HoldingPeriod(CLOCK.wait_bars - delay, CLOCK.hold_bars)
    if market:
        order.entry, order.fill_bar = price, posted
        manage_position(order, bars, "managed", period, entry_cost=cost, step=MINUTE)
        order.released_at = order.exit_at
    else:
        match_order(order, bars[delay:], period, MAKER_FEE, step=MINUTE)
    pnl = order.net_pct
    if order.status == "tracking":
        pnl = net_return(d, order.entry, bars[-1].close, cost)
    return dict(
        status=order.status,
        posted=posted,
        fill=order.fill_bar,
        entry=order.entry,
        stop=order.trailing_stop or order.stop,
        held=order.held,
        exit_price=order.exit_price,
        released_at=order.released_at,
        net_pct=pnl,
        pnl=terms["size"] * pnl / 100 if pnl is not None else None,
        **terms,
    )


def advance(item: dict, new_bars: List[Candle]) -> dict:
    """保存未结订单的分钟线，重启后只补缺口。各模式共享同一段原始行情。"""
    bars = [Candle(*b) for b in item["candles"]] + new_bars
    if not bars or any(b.time != item["start"] + i * MINUTE for i, b in enumerate(bars)):
        raise ValueError("模拟盘分钟线不连续")
    updated = dict(item, candles=bars, mark=bars[-1].close, mark_at=bars[-1].time + MINUTE)
    for arm, plan in item.get("plans", {a: dict(cap=SIZE) for a in ARMS}).items():
        if item[arm]["status"] in ACTIVE:
            updated[arm] = simulate(item["signal"], bars, arm, plan)
    if not active(updated):
        updated.pop("candles")
    return updated


def active(item):
    return any(item[arm]["status"] in ACTIVE for arm in item.get("plans", ARMS))


def new_book(minute: int, config=None) -> dict:
    config = config or dict(capital=CAPITAL, modes=list(ARMS))
    capital = config["capital"]

    def account():
        return dict(
            closed=0,
            wins=0,
            realized=0.0,
            floating=0.0,
            equity=capital,
            peak=capital,
            drawdown=0.0,
            unfilled=0,
            pending=0,
            positions=0,
            sides={s: dict(closed=0, realized=0.0) for s in ("long", "short")},
        )

    return dict(
        since=minute,
        config=config,
        attempts=0,
        skipped=0,
        pool={},
        scan_at=None,
        failed=[],
        **{arm: account() for arm in config["modes"]},
    )


def account_tick(book, changes, current):
    """每一分支首次进入终态才入账。权益按分钟收盘价估算平仓后的净值。"""
    config = book.get("config", {})
    for arm in config.get("modes", ARMS):
        account = book[arm]
        for old, new in changes:
            result = new[arm]
            if old[arm]["status"] not in ACTIVE or result["status"] in ACTIVE:
                continue
            if result.get("fill") is None:
                account["unfilled"] += 1
                continue
            account["wins"] += int(result["pnl"] > 0)
            for group in (account, account["sides"][new["signal"]["side"]]):
                group["closed"] += 1
                group["realized"] += result["pnl"]
        positions = [x[arm] for x in current if x[arm]["status"] == "tracking"]
        account["positions"] = len(positions)
        account["pending"] = sum(x[arm]["status"] in ("pending", "waiting") for x in current)
        account["floating"] = sum(p["pnl"] for p in positions)
        equity = config.get("capital", CAPITAL) + account["realized"] + account["floating"]
        account["equity"] = equity
        account["peak"] = max(account["peak"], equity)
        account["drawdown"] = max(account["drawdown"], 100 * (1 - equity / account["peak"]))


def accept(book, current, signals, observed):
    """各模式共用样本，独立预留资金；同币的所有模式结束后再接下一笔。"""
    config = book["config"]
    modes = config["modes"]
    occupied = {x["signal"]["symbol"] for x in current}
    balances = {a: config["capital"] + book[a]["realized"] for a in modes}
    free = {
        a: balances[a]
        - sum(x[a].get("size", x["plans"][a]["cap"]) for x in current if x[a]["status"] in ACTIVE)
        for a in modes
    }
    added = []
    for signal in signals:
        if config.get("side", "both") not in ("both", signal.side):
            continue
        if (
            signal.symbol in occupied
            or len(occupied) >= config.get("max_positions", 10)
            or min(free.values()) < 0.01
        ):
            book["skipped"] += 1
            continue
        plans = {}
        for arm in modes:
            balance = balances[arm]
            cap = min(free[arm], balance * config.get("size_pct", 10) / 100)
            plans[arm] = dict(cap=cap)
            if "risk_pct" in config:
                plans[arm].update(
                    budget=balance * config["risk_pct"] / 100,
                    target_mode=config["target_mode"],
                    target=config["target"],
                )
            free[arm] -= cap
            book[arm]["pending"] += 1
        added.append(ticket(signal, book["pool"][signal.symbol], observed, plans))
        occupied.add(signal.symbol)
        book["attempts"] += 1
    return added
