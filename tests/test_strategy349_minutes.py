from datetime import date

import pytest

from app.services.strategy349 import PERIODS, Signal
from app.services.strategy349_market import STEP, Candle
from app.services.strategy349_minutes import MINUTE, MODES, replay, scaled
from app.services.strategy349_trend import aggregate
from scripts.strategy349_minutes import chunks


def test_utc_aggregation_skips_partial_edges():
    bars = [Candle(i * MINUTE, i, i + 1, i - 1, i, 2) for i in range(1, 12)]
    assert aggregate(bars, 5, step=MINUTE) == [Candle(STEP, 5, 10, 4, 9, 10)]


def test_archive_selection_does_not_change_with_download_date():
    parts = list(chunks(date(2024, 2, 25), date(2024, 3, 3)))
    assert [p[0] for p in parts] == ["2024-02", "2024-03-01", "2024-03-02"]


@pytest.mark.parametrize("name,wait", [("15", 5), ("60", 15), ("240", 30)])
def test_holding_clock(name, wait):
    minutes = scaled(PERIODS[name], MINUTE)
    assert (minutes.wait_bars, minutes.hold_bars, minutes.max_hold("managed")) == (
        wait,
        int(name),
        2 * int(name),
    )


WAIT = (101, 102, 100, 101)
FLAT = (100, 100.5, 99.5, 100)


def sample(mode, rows, depth=None, direction=1):
    signal_step, execution_step = MODES[mode]
    size = signal_step // MINUTE
    formed = 100 * MINUTE
    raw = [FLAT] * 100 + [WAIT] * size + rows
    minutes = []
    for i, (op, high, low, close) in enumerate(raw):
        if direction < 0:
            op, high, low, close = 200 - op, 200 - low, 200 - high, 200 - close
        minutes.append(Candle(i * MINUTE, op, high, low, close, 10))
    bars = aggregate(minutes, size, step=MINUTE)
    execution = minutes if execution_step == MINUTE else bars
    side = "long" if direction > 0 else "short"
    signal = Signal("BTC", "D", side, formed, 100, 100 - 2 * direction, 100 + 6 * direction, "测试")
    entries = [(100 // size - 1, signal)]
    (order,) = replay(bars, execution, entries, 0, PERIODS["15"], mode, depth)
    return order


@pytest.mark.parametrize("d", [1, -1])
def test_two_minutes_resolve_ambiguous_five_minute_bar(d):
    rows = [(101, 107, 100, 106), (106, 106, 97, 99)] + [FLAT] * 3
    coarse = sample("5m/5m", rows, direction=d)
    fine = sample("5m/1m", rows, direction=d)
    assert coarse.status == "stop" and fine.status == "target"
    assert coarse.fill_bar == fine.fill_bar == fine.confirmed_at == 105 * MINUTE
    assert fine.exit_at == 106 * MINUTE
    assert sample("1m/1m", rows, direction=d).fill_bar == 101 * MINUTE
    assert sample("5m/1m", [(101, 107, 97, 99)] + [FLAT] * 4, direction=d).status == "stop"


@pytest.mark.parametrize("d", [1, -1])
def test_minute_limit_counts_holding_from_fill_and_ignores_pre_fill_high(d):
    order = sample("5m/1m", [WAIT, (101, 107, 99, 100)] + [FLAT] * 18, 0, d)
    assert order.fill_bar == 106 * MINUTE
    assert order.status == "timeout" and order.exit_at == 121 * MINUTE
    assert order.net_pct == pytest.approx(-0.09)


def test_unfilled_limit_expiry_and_rejection_have_no_cost():
    order = sample("5m/1m", [WAIT] * 5 + [FLAT] * 5, 0)
    assert order.status == "unfilled" and order.released_at == 110 * MINUTE
    assert order.fill_bar is None and order.net_pct is None
    rejected = sample("5m/1m", [FLAT] * 5, 0)
    assert rejected.status == "rejected" and rejected.net_pct is None
    pending = sample("1m/1m", [WAIT] * 4, 0)
    assert pending.status == "pending" and pending.net_pct is None


def test_managed_extension_retains_five_minute_decision_cadence():
    gain = (102, 103, 101.5, 102)
    order = sample("5m/1m", [WAIT] * 9 + [gain] * 21)
    assert order.status == "timeout" and order.exit_at == 135 * MINUTE
    assert order.trailing_stop > order.entry
