from types import SimpleNamespace

import pytest

from app.services.strategy349 import PERIODS, Signal
from app.services.strategy349_breadth import Breadth
from app.services.strategy349_directional import directional_variants
from app.services.strategy349_entry import CYCLE_RULES
from app.services.strategy349_market import HOUR, STEP, Candle
from app.services.strategy349_trend import prior_atr


def experiment(side, period="60", votes=9, prior=9, btc=1, volume=10, close=99.5, future=100):
    bars = [Candle(i * STEP, 100, 101, 99, 100, 10) for i in range(52)]
    bars[46] = bars[46]._replace(high=101.4)
    bars[47] = bars[47]._replace(volume=volume, close=close)
    bars[48] = bars[48]._replace(high=future + 1, close=future)
    is_long = side == "long"
    price = 101 if is_long else 99
    signal = Signal("ETH", "D", side, 4 * HOUR, price, 98 if is_long else 102, 110 if is_long else 90, "原始")

    def count(t):
        assert t in (3 * HOUR, 4 * HOUR)
        n = votes if t == 4 * HOUR else prior
        return Breadth(n, 1, 16) if is_long else Breadth(1, n, 16)

    def reference(t):
        assert t == 4 * HOUR
        return btc

    p = PERIODS[period]
    result = directional_variants(
        bars, [(47, signal)], SimpleNamespace(at=count), SimpleNamespace(at=reference),
        p, CYCLE_RULES[p.hold_bars][-2:],
    )
    assert signal.trigger == price and signal.reason == "原始"
    return result, prior_atr(bars, 47)


@pytest.mark.parametrize(
    "key,long_levels,short_levels",
    [("15", (1.6, 4), (1, 3)), ("60", (2.1, 5.5), (1.3, 3.5)), ("240", (2.8, 8), (1.8, 5))],
)
def test_direction_levels_and_trigger(key, long_levels, short_levels):
    for side, direction, levels in [("long", 1, long_levels), ("short", -1, short_levels)]:
        result, atr = experiment(side, key, btc=direction)
        signal = result["directional"][0][1]
        trigger = 101.4 if direction > 0 else 99
        assert result["direction_levels"][0][1].trigger == 100 + direction
        assert result["direction_entry"][0][1].trigger == signal.trigger == trigger
        assert signal.target == pytest.approx(trigger + direction * levels[1] * atr)
        assert direction * (trigger - signal.stop) == pytest.approx(
            max(levels[0] * atr, abs(trigger - (100 - direction)) + 0.1 * atr)
        )


def test_formation_only_and_independent_filters():
    normal, _ = experiment("long")
    assert experiment("long", future=150)[0] == normal
    assert not experiment("long", volume=8)[0]["directional"]
    assert experiment("short", btc=-1, volume=8)[0]["directional"]
    assert not experiment("short", btc=-1, close=99.8)[0]["directional"]
    assert not experiment("short", btc=-1, close=100.5)[0]["directional"]


@pytest.mark.parametrize("constraint", [{"votes": 8}, {"prior": 10}, {"btc": -1}, {"btc": 0}])
def test_stronger_entry_does_not_filter_levels_only(constraint):
    result, _ = experiment("long", **constraint)
    assert not result["directional"] and not result["direction_entry"]
    assert result["direction_levels"]


def test_missing_btc_does_not_report_zero_completed_trades():
    result, _ = experiment("long", btc=None)
    assert list(result) == ["direction_levels"]
