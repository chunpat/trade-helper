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
EXIT_WINDOWS = {"fixed": HOLD, "extend": EXTENDED_HOLD, "protect": HOLD, "runner": EXTENDED_HOLD}
FEE = 0.0005
SLIPPAGE = 0.0002
MODES = ("base", "cost", "strict")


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


def setups(symbol: str, bars: List[Candle], window=HOLD, *, step=STEP, start=None):
    closes = [b.close for b in bars]
    momentum = macd(bars)
    # 额外回看窗口使跨日未结束的形态也能参与去重。
    first = WARMUP - WAIT - window - 1 if start is None else start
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


def continuation_setups(symbol, bars, trend, window=HOLD, *, step=STEP, start=None):
    """D、E 是独立研究形态，多空镜像。记录突破，最多等六根，只检查首次回测边界。"""
    closes = [b.close for b in bars]
    breakout = None
    first = WARMUP - WAIT - window - 1 if start is None else start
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


def entry_metrics(s: Signal, price: float):
    """按同一套双边成本计算目标净空间、止损风险和保本退出价。"""
    d = 1 if s.side == "long" else -1
    cost = FEE + SLIPPAGE
    reward = d * (s.target - price) - cost * (price + s.target)
    risk = d * (price - s.stop) + cost * (price + s.stop)
    return dict(
        reference=price,
        net_rr=reward / risk,
        reward_pct=100 * reward / price,
        risk_pct=100 * risk / price,
        breakeven=price * (d + cost) / (d - cost),
    )


def blocked(s, mode, price, stage):
    # 突破确认只能让入场价更差。若突破位已不合格，形成时就可以排除。
    if mode == "base":
        return False
    levels = entry_metrics(s, price)
    if levels["reward_pct"] <= 1e-12:
        reason = "cost"
    elif mode == "strict" and s.alignment != (1 if s.side == "long" else -1):
        reason = "missing" if s.alignment is None else "trend"
    elif mode == "strict" and levels["net_rr"] < 1:
        reason = "ratio"
    else:
        return False
    s.status, s.blocked = "filtered", reason
    s.checked_price, s.checked_stage = price, stage
    return True


def net_return(d, entry, price):
    return 100 * (d * (price - entry) - (FEE + SLIPPAGE) * (entry + price)) / entry


def follow(signal: Signal, future: List[Candle], mode="base", exit_rule="fixed") -> Signal:
    """先确认再在下一根开盘模拟成交。单根同时触及止盈止损时，按止损计算。"""
    s = signal
    d = 1 if s.side == "long" else -1
    if blocked(s, mode, s.trigger, "trigger"):
        return s
    limit = HOLD
    for n, bar in enumerate(future, 1):
        adverse, favorable = (bar.low, bar.high) if d == 1 else (bar.high, bar.low)
        # 优先检查上一根收盘后已生效的止损，不能用本根收盘价回填盘中止损。
        stop = s.trailing_stop if s.trailing_stop is not None else s.stop
        stop_hit = d * (adverse - stop) <= 0
        target_hit = d * (favorable - s.target) >= 0
        if s.confirmed_at is None:
            if stop_hit or target_hit:
                s.status = "invalid" if stop_hit else "missed"
                break
            if d * (bar.close - s.trigger) > 0:
                if blocked(s, mode, bar.close, "close"):
                    return s
                s.confirmation_price = bar.close
                s.confirmed_at = bar.time + STEP
                s.status = "confirmed"
            elif n == WAIT:
                s.status = "expired"
                break
            continue
        if s.entry is None:
            if d * (bar.open - s.stop) <= 0 or d * (s.target - bar.open) <= 0:
                s.status = "gap"
                break
            if blocked(s, mode, bar.open, "open"):
                return s
            s.entry = bar.open
            s.status = "tracking"
            levels = entry_metrics(s, s.entry)
        s.held += 1
        if stop_hit:
            s.status = "trailing" if s.trailing_stop is not None else "stop"
            s.exit_price = min(bar.open, stop) if d == 1 else max(bar.open, stop)
        elif target_hit and exit_rule != "runner":
            s.status, s.exit_price = "target", s.target
        elif s.held == limit:
            s.status, s.exit_price = "timeout", bar.close
        else:
            net = net_return(d, s.entry, bar.close)
            s.close_net_pct = net
            s.best_close_pct = net if s.best_close_pct is None else max(s.best_close_pct, net)
            # 在第 11 根收盘时决定是否取消第 12 根的定时退出。
            if exit_rule in ("extend", "runner") and s.held == HOLD - 1 and net > 0:
                limit = EXTENDED_HOLD
            if exit_rule in ("protect", "runner") and net >= levels["risk_pct"]:
                # 收盘净浮盈足以覆盖初始止损风险后，跟随一个初始价差，只收紧、不放宽。
                proposed = bar.close - d * abs(s.entry - s.stop)
                s.trailing_stop = d * max(d * stop, d * levels["breakeven"], d * proposed)
            continue
        s.exit_at = bar.time + STEP
        s.net_pct = net_return(d, s.entry, s.exit_price)
        if s.status == "trailing" and abs(s.net_pct) < 1e-12:
            s.net_pct = 0.0
        break
    return s


def simulate(bars, candidates, trend, mode="base", exit_rule="fixed"):
    signals = []
    for i, s in candidates:
        sample = replace(s, alignment=trend.at(s.formed_at))
        end = i + 1 + WAIT + EXIT_WINDOWS[exit_rule]
        signals.append(follow(sample, bars[i + 1 : end], mode, exit_rule))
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


def run_profiles(symbol, bars, trend, exit_rule="fixed", candidates=None):
    if candidates is None:
        candidates = setup_groups(symbol, bars, trend, EXIT_WINDOWS[exit_rule])
    return {
        mode: {k: simulate(bars, entries, trend, mode, exit_rule) for k, entries in candidates.items()}
        for mode in MODES
    }


def trade_details(s):
    gross = 100 * (1 if s.side == "long" else -1) * (s.exit_price - s.entry) / s.entry
    return dict(asdict(s), gross_pct=gross, cost_pct=gross - s.net_pct)


def metrics(trades):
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
    costs = [100 * (FEE + SLIPPAGE) * (s.entry + s.exit_price) / s.entry for s in trades]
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
        extended_count=sum(s.held > HOLD for s in trades),
        trailing_count=sum(s.status == "trailing" for s in trades),
        mean_pct=fsum(values) / n if n else None,
        return_pct=100 * (equity - 1) if n else None,
        drawdown_pct=100 * drawdown if n else None,
    )


def summarize(signals):
    trades = [s for s in signals if s.net_pct is not None]
    return dict(
        total=metrics(trades),
        pending=sum(s.status in ("confirmed", "tracking", "waiting") for s in signals),
        rejected=dict(Counter(s.blocked for s in signals if s.blocked)),
        trades=[trade_details(s) for s in reversed(trades)],
    )


def summarize_profile(strategies):
    signals = strategies["ABC"]
    return dict(
        **summarize(signals),
        groups={k: metrics([s for s in signals if s.kind == k and s.net_pct is not None]) for k in LABELS},
        experiments={k: summarize(v) for k, v in strategies.items() if k != "ABC"},
    )


def exit_reports(symbol, bars, trend):
    # 不同持仓上限需要不同的跨期去重预热，原版保留原有预热窗口。
    candidates = {}
    reports = {}
    for rule, window in EXIT_WINDOWS.items():
        if window not in candidates:
            candidates[window] = setup_groups(symbol, bars, trend, window)
        profiles = run_profiles(symbol, bars, trend, rule, candidates[window])
        reports[rule] = dict(
            **summarize_profile(profiles.pop("base")),
            profiles={mode: summarize_profile(groups) for mode, groups in profiles.items()},
        )
    return reports


def backtest(symbol, bars, frames=None):
    reports = exit_reports(symbol, bars, Alignment(frames or {}))
    return dict(
        symbol=symbol,
        start=bars[WARMUP].time,
        end=bars[-1].time + STEP,
        fee_pct=100 * FEE,
        slippage_pct=100 * SLIPPAGE,
        **reports.pop("fixed"),
        exits=reports,
    )
