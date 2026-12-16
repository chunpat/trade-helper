"""349 课件的可复算版本。每个形态的价位只取形成当时已收盘的数据。"""

from dataclasses import asdict, dataclass
from math import fsum
from typing import List, Optional

from app.services.strategy349_market import Candle, STEP, WARMUP

LABELS = {"A": "均线回踩", "B": "背离反转", "C": "二次回踩"}
WAIT = 3
HOLD = 12
FEE = 0.0005
SLIPPAGE = 0.0002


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


def macd(bars):
    fast = slow = bars[0].close
    dea = 0.0
    result = []
    for b in bars:
        fast += (b.close - fast) * 2 / 13
        slow += (b.close - slow) * 2 / 27
        dif = fast - slow
        dea += (dif - dea) * 2 / 10
        result.append((dif, dif - dea))
    return result


def closed_index(bars, i, periods):
    # UTC 整点对齐，忽略尚未走完的高周期。
    return i - (bars[i].time // STEP + 1) % periods


def choppy(closes, i):
    # 在均线两侧频繁切换时，不把这条均线当作趋势支撑或压力。
    sides = [closes[j] > fsum(closes[j - 98 : j + 1]) / 99 for j in range(i - 11, i + 1)]
    return sum(a != b for a, b in zip(sides, sides[1:])) >= 3


def setups(symbol: str, bars: List[Candle]):
    closes = [b.close for b in bars]
    momentum = macd(bars)
    # 额外回看窗口使跨日未结束的形态也能参与去重。
    for i in range(WARMUP - WAIT - HOLD - 1, len(bars)):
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
        atr = (
            fsum(max(bars[j].high, closes[j - 1]) - min(bars[j].low, closes[j - 1]) for j in range(i - 14, i))
            / 14
        )
        if atr <= 0 or span < atr * 0.35:
            continue
        ma = fsum(closes[i - 98 : i + 1]) / 99
        old_ma = fsum(closes[i - 104 : i - 5]) / 99
        m15 = closed_index(bars, i, 3)
        ma15 = fsum(closes[m15 - 294 : m15 + 1 : 3]) / 99
        hour, four = (closed_index(bars, i, k) for k in (12, 48))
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
                d * (closes[hour] - closes[hour - 12]) > 0 or d * (closes[four] - closes[four - 48]) > 0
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
                    symbol, kind, "long" if d == 1 else "short", b.time + STEP, trigger, stop, goal, reason
                )


def follow(signal: Signal, future: List[Candle]) -> Signal:
    """先确认再在下一根开盘模拟成交。单根同时触及止盈止损时，按止损计算。"""
    s = signal
    d = 1 if s.side == "long" else -1
    held = 0
    for n, bar in enumerate(future, 1):
        adverse, favorable = (bar.low, bar.high) if d == 1 else (bar.high, bar.low)
        stop_hit = d * (adverse - s.stop) <= 0
        target_hit = d * (favorable - s.target) >= 0
        if s.confirmed_at is None:
            if stop_hit or target_hit:
                s.status = "invalid" if stop_hit else "missed"
                break
            if d * (bar.close - s.trigger) > 0:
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
            s.entry = bar.open
            s.status = "tracking"
        held += 1
        if stop_hit:
            s.status = "stop"
            s.exit_price = min(bar.open, s.stop) if d == 1 else max(bar.open, s.stop)
        elif target_hit:
            s.status, s.exit_price = "target", s.target
        elif held == HOLD:
            s.status, s.exit_price = "timeout", bar.close
        else:
            continue
        s.exit_at = bar.time + STEP
        s.net_pct = (
            100 * (d * (s.exit_price - s.entry) - (FEE + SLIPPAGE) * (s.entry + s.exit_price)) / s.entry
        )
        break
    return s


def analyze(symbol: str, bars: List[Candle]) -> List[Signal]:
    signals = []
    for i, s in setups(symbol, bars):
        signals.append(follow(s, bars[i + 1 : i + 1 + WAIT + HOLD]))
    # 同币种先确认者优先，持有期内不叠加。排序只依赖确认时刻，不依赖未来收益。
    free_at = 0
    result = []
    for s in sorted(signals, key=lambda x: x.confirmed_at or x.formed_at):
        if s.confirmed_at and s.status != "gap":
            if s.confirmed_at < free_at:
                continue
            free_at = s.exit_at or bars[-1].time + STEP + 1
        if s.formed_at >= bars[WARMUP].time + STEP:
            result.append(s)
    return result


def metrics(trades):
    values = [s.net_pct for s in trades]
    equity = peak = 1.0
    drawdown = 0.0
    for v in values:
        equity *= 1 + v / 100
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
    n = len(values)
    return dict(
        count=n,
        win_pct=100 * sum(v > 0 for v in values) / n if n else None,
        mean_pct=fsum(values) / n if n else None,
        return_pct=100 * (equity - 1) if n else None,
        drawdown_pct=100 * drawdown if n else None,
    )


def backtest(symbol, bars):
    signals = analyze(symbol, bars)
    trades = [s for s in signals if s.net_pct is not None]
    return dict(
        symbol=symbol,
        start=bars[WARMUP].time,
        end=bars[-1].time + STEP,
        fee_pct=100 * FEE,
        slippage_pct=100 * SLIPPAGE,
        total=metrics(trades),
        pending=sum(s.status in ("confirmed", "tracking", "waiting") for s in signals),
        groups={k: metrics([s for s in trades if s.kind == k]) for k in LABELS},
        trades=[asdict(s) for s in reversed(trades)],
    )
