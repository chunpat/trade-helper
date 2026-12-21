"""349 课件的可复算版本。每个形态的价位只取形成当时已收盘的数据。"""

from collections import Counter
from dataclasses import asdict, dataclass, replace
from math import fsum
from typing import List, Optional

from app.services.strategy349_market import Candle, STEP, WARMUP
from app.services.strategy349_trend import Alignment, macd, prior_atr

LABELS = {"A": "均线回踩", "B": "背离反转", "C": "二次回踩"}
WAIT = 3
HOLD = 12
EXTENDED_HOLD = 36
EXIT_RULES = ("fixed", "extend", "protect", "runner")
FEE = 0.0005
SLIPPAGE = 0.0002
TAKER_COST = FEE + SLIPPAGE
MODES = ("base", "cost", "strict")


@dataclass(frozen=True)
class HoldingPeriod:
    wait_bars: int
    hold_bars: int

    def max_hold(self, exit_rule):
        if exit_rule == "managed":
            return 2 * self.hold_bars
        if exit_rule != "fixed" and self != ORIGINAL:
            raise ValueError("退出实验仅适用于原版 60 分钟持仓")
        return EXTENDED_HOLD if exit_rule in ("extend", "runner") else self.hold_bars

    def window(self, exit_rule="fixed"):
        # 预热和回放都要覆盖等待确认及持仓两段时间。
        return self.wait_bars + self.max_hold(exit_rule)

    def timing(self):
        return dict(step_ms=STEP, wait_bars=self.wait_bars, hold_bars=self.hold_bars)


ORIGINAL = HoldingPeriod(WAIT, HOLD)
# 实验档仍用 5 分钟形态，只改变等待确认和最多持有的根数。
PERIODS = {"15": HoldingPeriod(1, 3), "60": ORIGINAL, "240": HoldingPeriod(6, 48)}


@dataclass
class Signal:
    symbol: str
    kind: str
    side: str
    formed_at: int
    trigger: float
    stop: float
    target: float
    reason: str
    status: str = "waiting"
    confirmed_at: Optional[int] = None
    entry: Optional[float] = None
    exit_at: Optional[int] = None
    exit_price: Optional[float] = None
    net_pct: Optional[float] = None
    alignment: Optional[int] = None
    confirmation_price: Optional[float] = None
    blocked: Optional[str] = None
    checked_price: Optional[float] = None
    checked_stage: Optional[str] = None
    held: int = 0
    trailing_stop: Optional[float] = None
    close_net_pct: Optional[float] = None
    best_close_pct: Optional[float] = None


def closed_index(bars, i, periods, step=STEP):
    # UTC 整点对齐，忽略尚未走完的高周期。
    return i - (bars[i].time // step + 1) % periods


def choppy(closes, i):
    # 在均线两侧频繁切换时，不把这条均线当作趋势支撑或压力。
    sides = [closes[j] > fsum(closes[j - 98 : j + 1]) / 99 for j in range(i - 11, i + 1)]
    return sum(a != b for a, b in zip(sides, sides[1:])) >= 3


def setups(symbol: str, bars: List[Candle], window=ORIGINAL.window(), *, step=STEP, start=None):
    closes = [b.close for b in bars]
    momentum = macd(bars)
    # 额外回看窗口使跨日未结束的形态也能参与去重。
    first = WARMUP - window - 1 if start is None else start
    m15_periods = 3 * STEP // step
    hour_size = 12 * STEP // step
    for i in range(first, len(bars)):
        b = bars[i]
        span = b.high - b.low
        if span <= 0 or b.volume <= 0:
            continue
        body = abs(b.close - b.open)
        lower = min(b.close, b.open) - b.low
        upper = b.high - max(b.close, b.open)
        doji = body <= span * 0.15 and min(lower, upper) >= span * 0.25
        if not doji and max(lower, upper) < span * 0.45:
            continue
        prior = bars[i - 24 : i]
        atr = prior_atr(bars, i)
        if atr <= 0 or span < atr * 0.35:
            continue
        ma = fsum(closes[i - 98 : i + 1]) / 99
        old_ma = fsum(closes[i - 104 : i - 5]) / 99
        m15 = closed_index(bars, i, m15_periods, step)
        ma15 = fsum(closes[m15 - 98 * m15_periods : m15 + 1 : m15_periods]) / 99
        hour, four = (closed_index(bars, i, k, step) for k in (hour_size, 4 * hour_size))
        high, low = max(p.high for p in prior), min(p.low for p in prior)
        for d in (1, -1):
            wick = lower if d == 1 else upper
            if not doji and (wick < span * 0.45 or wick < 1.5 * body):
                continue
            extreme, trigger, goal = (b.low, b.high, high) if d == 1 else (b.high, b.low, low)
            shape = "十字星" if doji else ("下影线" if d == 1 else "上影线")
            stop = extreme - d * 0.1 * atr
            # 多空镜像。A 优先，B 与 C 分别要求刷新和守住前极值。
            aligned = d * (closes[m15] - ma15) > 0 and (
                d * (closes[hour] - closes[hour - hour_size]) > 0
                or d * (closes[four] - closes[four - 4 * hour_size]) > 0
            )
            if (
                aligned
                and d * (ma - old_ma) > 0
                and abs(extreme - ma) <= 0.5 * atr
                and d * (b.close - ma) > 0
                and d * (closes[i - 1] - ma) > 0
                and not choppy(closes, i)
            ):
                kind = "A"
                reason = f"15 分钟同向，1H 或 4H 支持，测试 MA99 {ma:.8g} 后收回 · {shape}"
            else:
                pivot = min(range(i - 24, i - 3), key=lambda j: bars[j].low if d == 1 else -bars[j].high)
                ref = bars[pivot]
                prev = ref.low if d == 1 else ref.high
                between = bars[pivot + 1 : i]
                bounce = max(x.high - prev if d == 1 else prev - x.low for x in between)
                if (
                    b.volume >= ref.volume
                    or bounce < atr
                    or any((x.low < prev if d == 1 else x.high > prev) for x in between)
                ):
                    continue
                if (
                    d * (extreme - prev) < 0
                    and d * (ma - b.close) > 0
                    and d * momentum[pivot][0] < 0
                    and all(d * (a - z) > 0 for a, z in zip(momentum[i], momentum[pivot]))
                ):
                    kind, goal = "B", ma
                    reason = f"突破前极值 {prev:.8g}，MACD 的 DIF 和柱体与价格背离，缩量 · {shape}"
                elif 0 <= d * (extreme - prev) <= 0.65 * atr:
                    kind = "C"
                    reason = f"二次测试 {prev:.8g} 未破，成交量较前次减少 {(1-b.volume/ref.volume)*100:.0f}% · {shape}"
                else:
                    continue
            if min(stop, goal) > 0 and d * (goal - trigger) > 0:
                yield i, Signal(
                    symbol, kind, "long" if d == 1 else "short", b.time + step, trigger, stop, goal, reason
                )


def continuation_setups(symbol, bars, trend, window=ORIGINAL.window(), *, step=STEP, start=None):
    """D、E 是独立研究形态，多空镜像。记录突破，最多等六根，只检查首次回测边界。"""
    closes = [b.close for b in bars]
    breakout = None
    first = WARMUP - window - 1 if start is None else start
    for i in range(first - 6, len(bars)):
        b = bars[i]
        end = b.time + step
        d = trend.at(end)
        if not d or b.volume <= 0:
            breakout = None
            continue
        atr = prior_atr(bars, i)
        if atr <= 0:
            breakout = None
            continue
        side = "long" if d > 0 else "short"
        extreme, trigger = (b.low, b.high) if d > 0 else (b.high, b.low)
        stop = extreme - d * 0.1 * atr
        reject = d * (b.close - b.open) > 0 and d * (b.close - extreme) >= 0.6 * (b.high - b.low)
        if breakout:
            j, direction, edge, height, tolerance = breakout
            if direction != d or i - j > 6:
                breakout = None
            elif d * (extreme - edge) <= tolerance:
                breakout = None
                goal = edge + d * height
                if (
                    reject
                    and abs(extreme - edge) <= tolerance
                    and d * (b.close - edge) > 0
                    and min(stop, goal) > 0
                    and d * (goal - trigger) > 0
                ):
                    reason = f"放量突破 12 根区间，首次回测 {edge:.8g} 守住，区间高度 {height:.8g}"
                    yield i, Signal(symbol, "E", side, end, trigger, stop, goal, reason)

        box = bars[i - 12 : i]
        high, low = max(x.high for x in box), min(x.low for x in box)
        edge = high if d > 0 else low
        if (
            0 < high - low <= 3.5 * atr
            and d * (b.close - edge) > 0
            and b.volume >= 1.5 * fsum(x.volume for x in box) / 12
        ):
            breakout = (i, d, edge, high - low, 0.35 * atr)

        # 回撤三根均量低于之前十二根，且有净逆向移动，再收回顺势一侧。
        if (
            not reject
            or d * (closes[i - 1] - closes[i - 4]) >= 0
            or 4 * fsum(x.volume for x in bars[i - 3 : i]) >= fsum(x.volume for x in bars[i - 15 : i - 3])
        ):
            continue
        prior = bars[i - 24 : i]
        goal = max(x.high for x in prior) if d > 0 else min(x.low for x in prior)
        if min(stop, goal) <= 0 or d * (goal - trigger) <= 0:
            continue
        for n in (20, 60):
            ma = fsum(closes[i - n + 1 : i + 1]) / n
            old = fsum(closes[i - n - 2 : i - 2]) / n
            if (
                d * (ma - old) > 0
                and abs(extreme - ma) <= 0.5 * atr
                and d * (b.close - ma) > 0
                and d * (closes[i - 4] - ma) > 0
            ):
                reason = f"1H、4H 同向，缩量{'回调' if d>0 else '反弹'}测试 MA{n} {ma:.8g} 后收回"
                yield i, Signal(symbol, "D", side, end, trigger, stop, goal, reason)
                break


def entry_metrics(s: Signal, price: float, entry_cost=TAKER_COST):
    """按同一套双边成本计算目标净空间、止损风险和保本退出价。"""
    d = 1 if s.side == "long" else -1
    cost = TAKER_COST
    adjustment = (entry_cost - cost) * price
    reward = d * (s.target - price) - cost * (price + s.target) - adjustment
    risk = d * (price - s.stop) + cost * (price + s.stop) + adjustment
    return dict(
        reference=price,
        net_rr=reward / risk,
        reward_pct=100 * reward / price,
        risk_pct=100 * risk / price,
        breakeven=price * (d + entry_cost) / (d - cost),
    )


def blocked(s, mode, price, stage):
    # 突破确认只能让入场价更差。若突破位已不合格，形成时就可以排除。
    if mode == "base":
        return False
    levels = entry_metrics(s, price)
    if levels["reward_pct"] <= 1e-12:
        reason = "cost"
    elif mode == "space" and levels["reward_pct"] < 0.28:
        reason = "space"
    elif mode == "strict" and s.alignment != (1 if s.side == "long" else -1):
        reason = "missing" if s.alignment is None else "trend"
    elif mode in ("strict", "space") and levels["net_rr"] < 1:
        reason = "ratio"
    else:
        return False
    s.status, s.blocked = "filtered", reason
    s.checked_price, s.checked_stage = price, stage
    return True


def net_return(d, entry, price, entry_cost=TAKER_COST):
    costs = TAKER_COST * (entry + price) + (entry_cost - TAKER_COST) * entry
    return 100 * (d * (price - entry) - costs) / entry


def confirmed_open(s, future, mode, period, *, step=STEP):
    """两种成交方式共用相同的信号门槛。返回确认后的首根索引，只读该根开盘价。"""
    d = 1 if s.side == "long" else -1
    if blocked(s, mode, s.trigger, "trigger"):
        return None
    for n, bar in enumerate(future[:period.wait_bars], 1):
        adverse, favorable = (bar.low, bar.high) if d == 1 else (bar.high, bar.low)
        if d * (adverse - s.stop) <= 0:
            s.status = "invalid"
            return None
        if d * (favorable - s.target) >= 0:
            s.status = "missed"
            return None
        if d * (bar.close - s.trigger) > 0:
            if blocked(s, mode, bar.close, "close"):
                return None
            s.confirmation_price = bar.close
            s.confirmed_at = bar.time + step
            s.status = "confirmed"
            if n == len(future):
                return None
            price = future[n].open
            if d * (price - s.stop) <= 0 or d * (s.target - price) <= 0:
                s.status = "gap"
                return None
            if blocked(s, mode, price, "open"):
                return None
            return n
    if len(future) >= period.wait_bars:
        s.status = "expired"
    return None


def follow(signal: Signal, future: List[Candle], mode="base", exit_rule="fixed", period=ORIGINAL) -> Signal:
    """确认后下一根开盘模拟成交。"""
    period.max_hold(exit_rule)
    first = confirmed_open(signal, future, mode, period)
    if first is None:
        return signal
    signal.entry = future[first].open
    return manage_position(signal, future[first:], exit_rule, period)


def manage_position(
    s, bars, exit_rule, period, *, entry_cost=TAKER_COST, intrabar_fill=False, step=STEP
):
    """从实际成交所在 K 线开始计时，同根触及止盈止损按止损处理。"""
    # period 按执行 K 线根数计。止盈止损逐根检查，主动减仓和延时仍每持满 5 分钟判断。
    if step <= 0 or STEP % step:
        raise ValueError("执行周期必须能整除 5 分钟")
    cadence = STEP // step
    s.status = "tracking"
    max_hold = period.max_hold(exit_rule)
    d = 1 if s.side == "long" else -1
    levels = entry_metrics(s, s.entry, entry_cost)
    limit = period.hold_bars
    early_exit = False
    for bar in bars:
        if early_exit:
            # 上一根收盘决定减损，下一根开盘退出，不计入该根盘中波动。
            s.status, s.exit_at, s.exit_price = "early", bar.time, bar.open
            s.net_pct = net_return(d, s.entry, s.exit_price, entry_cost)
            break
        adverse, favorable = (bar.low, bar.high) if d == 1 else (bar.high, bar.low)
        # 优先检查上一根收盘后已生效的止损，不能用本根收盘价回填盘中止损。
        stop = s.trailing_stop if s.trailing_stop is not None else s.stop
        stop_hit = d * (adverse - stop) <= 0
        target_hit = d * (favorable - s.target) >= 0
        if intrabar_fill and s.held == 0:
            # 无法判断本根高低点先后，收盘越过目标才可确认成交后触达止盈。
            target_hit = d * (bar.close - s.target) >= 0
        s.held += 1
        if stop_hit:
            s.status = "trailing" if s.trailing_stop is not None else "stop"
            s.exit_price = min(bar.open, stop) if d == 1 else max(bar.open, stop)
        elif target_hit and exit_rule != "runner":
            s.status, s.exit_price = "target", s.target
        elif s.held == limit:
            s.status, s.exit_price = "timeout", bar.close
        elif s.held % cadence:
            continue
        else:
            net = net_return(d, s.entry, bar.close, entry_cost)
            s.close_net_pct = net
            s.best_close_pct = net if s.best_close_pct is None else max(s.best_close_pct, net)
            # 管理实验在持有过半后检查亏损，原版退出不受影响。
            if (
                exit_rule == "managed"
                and s.held >= (period.hold_bars + 1) // 2
                and net <= -levels["risk_pct"] / 2
            ):
                early_exit = True
            if max_hold > limit and s.held == period.hold_bars - cadence and net > 0:
                limit = max_hold
                if exit_rule == "managed":
                    s.trailing_stop = levels["breakeven"]
            if exit_rule in ("protect", "runner") and net >= levels["risk_pct"]:
                # 收盘净浮盈足以覆盖初始止损风险后，跟随一个初始价差，只收紧、不放宽。
                proposed = bar.close - d * abs(s.entry - s.stop)
                s.trailing_stop = d * max(d * stop, d * levels["breakeven"], d * proposed)
            continue
        s.exit_at = bar.time + step
        s.net_pct = net_return(d, s.entry, s.exit_price, entry_cost)
        if s.status == "trailing" and abs(s.net_pct) < 1e-12:
            s.net_pct = 0.0
        break
    return s


def simulate(bars, candidates, trend, mode="base", exit_rule="fixed", period=ORIGINAL):
    signals = []
    for i, s in candidates:
        sample = replace(s, alignment=trend.at(s.formed_at))
        end = i + 1 + period.window(exit_rule)
        signals.append(follow(sample, bars[i + 1 : end], mode, exit_rule, period))
    # 同币种先确认者优先，持有期内不叠加。排序只依赖确认时刻，不依赖未来收益。
    free_at = 0
    result = []
    for s in sorted(signals, key=lambda x: x.confirmed_at or x.formed_at):
        if s.confirmed_at and s.status not in ("gap", "filtered"):
            if s.confirmed_at < free_at:
                continue
            free_at = s.exit_at or bars[-1].time + STEP + 1
        if s.formed_at >= bars[WARMUP].time + STEP:
            result.append(s)
    return result


def analyze(symbol: str, bars: List[Candle], frames=None) -> List[Signal]:
    trend = Alignment(frames or {})
    return simulate(bars, setups(symbol, bars), trend)


def setup_groups(symbol, bars, trend, window, **timeframe):
    # 只识别一次形态，各模式从未成交的候选独立回放，过滤后再判断持仓冲突。
    candidates = {"ABC": list(setups(symbol, bars, window, **timeframe))}
    if trend.at(bars[-1].time + timeframe.get("step", STEP)) is not None:
        candidates.update(D=[], E=[])
        for i, signal in continuation_setups(symbol, bars, trend, window, **timeframe):
            candidates[signal.kind].append((i, signal))
    return candidates


def side_groups(groups, side):
    # 在模拟和同合约去重之前分流，不能从双向交易记录中事后筛选。
    if side == "both":
        return groups
    if side not in ("long", "short"):
        raise ValueError("无效的 349 交易方向")
    return {k: [(i, s) for i, s in entries if s.side == side] for k, entries in groups.items()}


def run_profiles(symbol, bars, trend, exit_rule="fixed", candidates=None, period=ORIGINAL, side="both"):
    if candidates is None:
        candidates = setup_groups(symbol, bars, trend, period.window(exit_rule))
    candidates = side_groups(candidates, side)
    return {
        mode: {
            k: simulate(bars, entries, trend, mode, exit_rule, period) for k, entries in candidates.items()
        }
        for mode in MODES
    }


def trade_details(s):
    gross = 100 * (1 if s.side == "long" else -1) * (s.exit_price - s.entry) / s.entry
    return dict(asdict(s), gross_pct=gross, cost_pct=gross - s.net_pct)


def metrics(trades, period=ORIGINAL, *, entry_cost=TAKER_COST):
    values = [s.net_pct for s in trades]
    equity = peak = 1.0
    drawdown = 0.0
    for v in values:
        equity *= 1 + v / 100
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
    wins = [v for v in values if v > 0]
    losses = [v for v in values if v < 0]
    n = len(values)
    costs = [100 * (entry_cost + TAKER_COST * s.exit_price / s.entry) for s in trades]
    return dict(
        count=n,
        gross_pct=(fsum(values) + fsum(costs)) / n if n else None,
        cost_pct=fsum(costs) / n if n else None,
        target_count=sum(s.status == "target" for s in trades),
        target_nonpositive=sum(s.status == "target" and s.net_pct <= 0 for s in trades),
        win_pct=100 * len(wins) / n if n else None,
        avg_win_pct=fsum(wins) / len(wins) if wins else None,
        avg_loss_pct=fsum(losses) / len(losses) if losses else None,
        avg_minutes=fsum(s.held for s in trades) * STEP / 60000 / n if n else None,
        extended_count=sum(s.held > period.hold_bars for s in trades),
        trailing_count=sum(s.status == "trailing" for s in trades),
        mean_pct=fsum(values) / n if n else None,
        return_pct=100 * (equity - 1) if n else None,
        drawdown_pct=100 * drawdown if n else None,
    )


def summarize(signals, period=ORIGINAL):
    trades = [s for s in signals if s.net_pct is not None]
    return dict(
        total=metrics(trades, period),
        pending=sum(s.status in ("confirmed", "tracking", "waiting") for s in signals),
        rejected=dict(Counter(s.blocked for s in signals if s.blocked)),
        trades=[trade_details(s) for s in reversed(trades)],
    )


def summarize_profile(strategies, period=ORIGINAL):
    signals = strategies["ABC"]
    return dict(
        **summarize(signals, period),
        groups={
            k: metrics([s for s in signals if s.kind == k and s.net_pct is not None], period) for k in LABELS
        },
        experiments={k: summarize(v, period) for k, v in strategies.items() if k != "ABC"},
    )


def period_report(profiles, period):
    return dict(
        timing=period.timing(),
        **summarize_profile(profiles["base"], period),
        profiles={k: summarize_profile(v, period) for k, v in profiles.items() if k != "base"},
    )


def exit_reports(symbol, bars, trend, side="both"):
    # 不同持仓上限需要不同的跨期去重预热，原版保留原有预热窗口。
    candidates = {}
    reports = {}
    for rule in EXIT_RULES:
        window = ORIGINAL.window(rule)
        if window not in candidates:
            candidates[window] = setup_groups(symbol, bars, trend, window)
        profiles = run_profiles(symbol, bars, trend, rule, candidates[window], side=side)
        reports[rule] = period_report(profiles, ORIGINAL)
    return reports


def backtest(symbol, bars, frames=None, side="both"):
    trend = Alignment(frames or {})
    reports = exit_reports(symbol, bars, trend, side)
    return dict(
        symbol=symbol,
        side=side,
        start=bars[WARMUP].time,
        end=bars[-1].time + STEP,
        fee_pct=100 * FEE,
        slippage_pct=100 * SLIPPAGE,
        **reports.pop("fixed"),
        exits=reports,
        periods={
            key: period_report(run_profiles(symbol, bars, trend, period=period, side=side), period)
            for key, period in PERIODS.items()
            if period != ORIGINAL
        },
    )
