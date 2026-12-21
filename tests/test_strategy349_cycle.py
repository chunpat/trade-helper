from dataclasses import replace

import pytest

from app.services.strategy349 import PERIODS, Signal, follow
from app.services.strategy349_entry import (
    EntryContext,
    atr_levels,
    day_sensitivity,
    entry_study,
    matches_regime,
)
from app.services.strategy349_market import FOUR_HOURS, HOUR, STEP, Candle
from app.services.strategy349_trend import Alignment


def bar(i, o=100, h=101, l=99, c=100):
    return Candle(i * STEP, o, h, l, c, 5)


def signal(d=1):
    return Signal("BTCUSDT", "A", "long" if d > 0 else "short", 0, 100, 100 - d, 100 + 4 * d, "测试")


def mirrored(bars, d):
    if d == 1:
        return bars
    return [Candle(b.time, 200 - b.open, 200 - b.low, 200 - b.high, 200 - b.close, b.volume) for b in bars]


@pytest.mark.parametrize("d", [1, -1])
@pytest.mark.parametrize("key,stop,target", [("15", 2.4, 6), ("60", 3.2, 8), ("240", 4.4, 12)])
def test_levels_use_only_prior_atr_and_preserve_structure(d, key, stop, target):
    bars = [bar(i) for i in range(15)] + [bar(15, 100, 180, 20, 101)]
    original = signal(d)
    changed = atr_levels(bars, PERIODS[key], 15, original)
    assert changed.stop == pytest.approx(100 - d * stop)
    assert changed.target == 100 + d * target
    reversal = replace(original, kind="B", stop=100 - 10 * d)
    revised = atr_levels(bars, PERIODS[key], 15, reversal)
    assert revised.target == reversal.target and revised.stop == reversal.stop
    assert original.stop == 100 - d and original.target == 100 + 4 * d


def test_regime_uses_only_closed_frames_and_changes_direction_pair():
    bars = [bar(i, i + 100, i + 101, i + 99, i + 100) for i in range(602)]
    # 未来一根会剧烈反转，不应影响此前 5m、15m 方向。
    bars[-1] = bar(601, 701, 702, 1, 1)
    context = EntryContext(bars)
    t = 601 * STEP
    s = replace(signal(), formed_at=t)
    trend = Alignment({})
    trend.directions = {step: {t // step * step: -1} for step in (HOUR, FOUR_HOURS)}
    assert matches_regime(context, trend, PERIODS["15"], 600, s)
    assert not matches_regime(context, trend, PERIODS["60"], 600, s)
    assert matches_regime(context, trend, PERIODS["240"], 600, replace(s, side="short"))
    assert not matches_regime(context, trend, PERIODS["240"], 600, replace(s, kind="B"))


def test_range_requires_reclaim_and_omits_transition(monkeypatch):
    bars = [bar(i) for i in range(601)]
    ctx = EntryContext(bars)
    s = replace(signal(), formed_at=601 * STEP, kind="C")
    assert matches_regime(ctx, Alignment({}), PERIODS["60"], 600, s)
    bars[-1] = bar(600, 100, 101, 98, 98)
    assert not matches_regime(ctx, Alignment({}), PERIODS["60"], 600, s)
    bars[-1] = bar(600)
    monkeypatch.setattr(ctx, "adx_at", lambda t: 20)
    assert not matches_regime(ctx, Alignment({}), PERIODS["60"], 600, s)


@pytest.mark.parametrize("d", [1, -1])
def test_net_space_is_checked_at_all_three_prices(d):
    s = replace(signal(d), target=100 + 0.4 * d, stop=100 - 0.05 * d)
    assert follow(s, [], mode="space").blocked == "space"
    cross = bar(0, 100, 102, 99.5, 101.7)
    failed = follow(signal(d), mirrored([cross], d), mode="space")
    assert failed.blocked == "ratio" and failed.checked_stage == "close"
    bars = [bar(0, 100, 101, 99.5, 100.1), bar(1, 102, 103, 101, 102)]
    gap = follow(signal(d), mirrored(bars, d), mode="space")
    assert gap.blocked == "ratio" and gap.checked_stage == "open" and gap.entry is None


@pytest.mark.parametrize("d", [1, -1])
def test_managed_early_exit_waits_for_open(d):
    bars = [bar(0, 100, 101, 99.5, 100.1), bar(1, 100, 101, 99.2, 99.3), bar(2, 99.3, 100, 99.2, 99.3)]

    def play(xs):
        return follow(signal(d), mirrored(xs, d), exit_rule="managed", period=PERIODS["15"])

    assert play(bars).status == "tracking"
    result = play(bars + [bar(3, 99.2, 105, 98, 103)])
    assert result.status == "early" and result.exit_price == pytest.approx(100 - 0.8 * d)
    assert result.held == 2 and result.exit_at == 3 * STEP


@pytest.mark.parametrize("d", [1, -1])
def test_extension_is_capped_and_stop_only_active_next_bar(d):
    bars = [bar(0, 100, 101, 99.5, 100.1), bar(1, 100, 101, 99.2, 100.5), bar(2, 100.5, 101, 99.5, 100.8)]

    def play(xs):
        return follow(signal(d), mirrored(xs, d), exit_rule="managed", period=PERIODS["15"])

    assert play(bars).status == "tracking" and play(bars).trailing_stop is not None
    gap = play(bars + [bar(3, 99.7, 102, 99.5, 100)])
    assert gap.status == "trailing" and gap.net_pct < 0
    carried = play(bars + [bar(i, 101, 102, 100.8, 101) for i in range(3, 8)])
    assert carried.status == "timeout" and carried.held == 6
    assert (
        follow(signal(d), mirrored(bars + [bar(3, 101, 102, 100.8, 101)], d), period=PERIODS["15"]).held == 3
    )


def test_research_contains_original_and_all_variants():
    bars = [bar(i) for i in range(620)]
    for p in PERIODS.values():
        data = entry_study("BTCUSDT", bars, {}, period=p)["ABC"]
        assert {"control", "strict", "regime", "atr", "space", "combined", "managed"} <= data.keys()
        assert data["managed"]["total"]["count"] == 0


def test_sensitivity_groups_by_entry_day_and_removes_whole_day():
    day = 288 * STEP
    first = replace(signal(), confirmed_at=day - STEP, exit_at=day + STEP, net_pct=1.5)
    trades = [first, replace(first, confirmed_at=day - 2 * STEP, net_pct=1)]
    assert day_sensitivity(trades) is None
    trades.extend(
        [replace(first, confirmed_at=day, net_pct=2), replace(first, confirmed_at=2 * day, net_pct=-3)]
    )
    assert day_sensitivity(trades) == dict(day=0, dropped=2, count=2, mean_pct=-0.5)
