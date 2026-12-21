"""趋势评分与入场条件分开。高周期用收盘时间索引，禁止把最新方向回填给历史信号。"""

from math import fsum

from app.services.strategy349_market import Candle, FOUR_HOURS, HOUR, STEP, UTC_DAY

TREND_WINDOW = 150
WEIGHTS = {UTC_DAY: 15, FOUR_HOURS: 30, HOUR: 30, 3 * STEP: 15, STEP: 10}
NAMES = {UTC_DAY: "1D", FOUR_HOURS: "4H", HOUR: "1H", 3 * STEP: "15m", STEP: "5m"}


def sign(x):
    return (x > 0) - (x < 0)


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


def aggregate(bars, periods, *, step=STEP):
    """把连续的 K 线按 UTC 聚合，跳过首尾不完整的周期。"""
    start = -(bars[0].time // step) % periods
    result = []
    for i in range(start, len(bars) - periods + 1, periods):
        chunk = bars[i : i + periods]
        result.append(
            Candle(
                chunk[0].time,
                chunk[0].open,
                max(b.high for b in chunk),
                min(b.low for b in chunk),
                chunk[-1].close,
                fsum(b.volume for b in chunk),
            )
        )
    return result


def direction_series(bars, step):
    closes = [b.close for b in bars]
    directions = {}
    for i in range(22, len(bars)):
        ma = fsum(closes[i - 19 : i + 1]) / 20
        old = fsum(closes[i - 22 : i - 2]) / 20
        directions[bars[i].time + step] = 1 if closes[i] > ma > old else -1 if closes[i] < ma < old else 0
    return directions


class Alignment:
    """1H 与 4H 同向才标顺逆势。None 表示缺数据，0 表示未共振。"""

    def __init__(self, frames):
        self.directions = {step: direction_series(frames.get(step, []), step) for step in (HOUR, FOUR_HOURS)}

    def at(self, end):
        a, b = (series.get(end // step * step) for step, series in self.directions.items())
        if a is None or b is None:
            return None
        return a if a == b else 0


def adx14(bars):
    # Wilder 平滑。+DI 和 -DI 的真实波幅分母在 DX 的比值中相消。
    plus = minus = adx = 0.0
    for i, (prev, b) in enumerate(zip(bars, bars[1:]), 1):
        up, down = b.high - prev.high, prev.low - b.low
        if i > 14:
            plus *= 13 / 14
            minus *= 13 / 14
        plus += up if up > max(0, down) else 0
        minus += down if down > max(0, up) else 0
        if i >= 14:
            dx = 100 * abs(plus - minus) / (plus + minus) if plus + minus else 0
            adx += (dx - adx) / min(i - 13, 14)
    return adx


def evaluate(bars):
    bars = bars[-TREND_WINDOW:]
    closes = [b.close for b in bars]
    price = closes[-1]
    ma20, ma60, ma99 = (fsum(closes[-n:]) / n for n in (20, 60, 99))
    slope = ma20 - fsum(closes[-23:-3]) / 20
    before, recent = bars[-12:-6], bars[-6:]
    structure = sign(max(b.high for b in recent) - max(b.high for b in before)) + sign(
        min(b.low for b in recent) - min(b.low for b in before)
    )
    momentum = macd(bars)
    dif, hist = momentum[-1]
    adx = adx14(bars)
    # 共十票，ADX 只调整强度，不提供方向。
    votes = (
        sum(sign(price - ma) for ma in (ma20, ma60, ma99))
        + sign(ma20 - ma60)
        + sign(ma60 - ma99)
        + sign(slope)
        + sign(ma60 - fsum(closes[-63:-3]) / 60)
        + structure
        + sign(dif)
    )
    score = votes * (10 if adx >= 25 else 8 if adx >= 20 else 6)
    return dict(
        score=score,
        close=price,
        ma20=ma20,
        ma60=ma60,
        ma99=ma99,
        slope=slope,
        structure=structure,
        dif=dif,
        adx=round(adx, 1),
        hist=hist,
        prev_hist=momentum[-2][1],
    )


def overview(bars, frames):
    end = bars[-1].time + STEP
    series = {**frames, STEP: bars, 3 * STEP: aggregate(bars, 3)}
    detail = {}
    for step in WEIGHTS:
        data = series.get(step, [])
        if len(data) < TREND_WINDOW or data[-1].time + step != end // step * step:
            return None
        detail[NAMES[step]] = dict(evaluate(data), end=data[-1].time + step)
    score = round(sum(weight * detail[NAMES[k]]["score"] for k, weight in WEIGHTS.items()) / 100, 2)
    d = sign(score) if abs(score) >= 25 else 0
    label = ("强" if abs(score) >= 60 else "弱") + ("上涨" if d > 0 else "下跌") if d else "震荡"
    short = detail["5m"]
    if d and all(0 < d * f["hist"] < d * f["prev_hist"] for f in (detail["15m"], short)):
        label = "上涨衰竭观察" if d > 0 else "下跌衰竭观察"
    atr = prior_atr(bars, len(bars) - 1)
    extreme = bars[-1].high if d < 0 else bars[-1].low
    distance = abs(extreme - short["ma99"]) / atr if atr and d else None
    if not d:
        stage = "等待方向"
    elif d * (short["close"] - short["ma20"]) < 0:
        stage = "回调中" if d > 0 else "反弹中"
    elif distance is not None and distance > 0.5:
        stage = "远离 MA99"
    else:
        stage = "测试 MA99" if atr else "波幅不足"
    return dict(score=score, direction=d, label=label, stage=stage, frames=detail, distance=distance)


def prior_atr(bars, i):
    return (
        fsum(
            max(bars[j].high, bars[j - 1].close) - min(bars[j].low, bars[j - 1].close)
            for j in range(i - 14, i)
        )
        / 14
    )
