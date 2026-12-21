import pytest

from app.services.strategy349 import ORIGINAL, PERIODS, Signal, entry_metrics, net_return
from app.services.strategy349_entry import entry_summary
from app.services.strategy349_limit import MAKER_FEE, simulate_limits
from app.services.strategy349_market import STEP, WARMUP, Candle


def bars_for(rows, d=1):
    def bar(i, o, h, low, c):
        if d < 0:
            o, h, low, c = 200 - o, 200 - low, 200 - h, 200 - c
        return Candle(i * STEP, o, h, low, c, 10)

    bars = [bar(i, 100, 101, 99, 100) for i in range(WARMUP + 1)]
    for row in [(100, 101.2, 99.5, 101), *rows]:
        bars.append(bar(len(bars), *row))
    return bars


def candidate(i=WARMUP, d=1):
    side = "long" if d > 0 else "short"
    return i, Signal("BTC", "D", side, (i + 1) * STEP, 100, 100 - 2*d, 100 + 6*d, "测试")


wait = (101, 102, 100.1, 101)
touch = (101, 102, 100, 101)
fill = (101, 102, 99.9, 101)
target = (101, 107, 100.5, 106)


@pytest.mark.parametrize("d", [1, -1])
def test_limit_counts_from_fill_and_charges_each_side(d):
    bars = bars_for([touch, wait, fill, target], d)
    report = entry_summary(bars, [candidate(d=d)], None, ORIGINAL, "limit_stage")
    trade = report["trades"][0]
    assert trade["fill_bar"] == trade["confirmed_at"] + 2 * STEP
    assert trade["held"] == 2 and trade["entry"] == 100
    assert trade["exit_price"] == 100 + d * 6
    cost = 0.02 + 0.07 * trade["exit_price"] / 100
    assert report["total"]["gross_pct"] == pytest.approx(6)
    assert report["total"]["cost_pct"] == pytest.approx(cost)
    assert trade["net_pct"] == pytest.approx(6 - cost)
    assert report["orders"]["fill_pct"] == 100
    exact = entry_metrics(candidate(d=d)[1], 100, MAKER_FEE)["breakeven"]
    assert net_return(d, 100, exact, MAKER_FEE) == pytest.approx(0)


@pytest.mark.parametrize("d", [1, -1])
@pytest.mark.parametrize(
    "rows,status",
    [
        ([touch, touch, touch, fill], "unfilled"),
        ([target, fill], "cancelled"),
        ([wait, (106, 107, 99, 101)], "cancelled"),
        ([(100, 102, 99, 101)], "rejected"),
        ([touch], "pending"),
        ([fill], "tracking"),
    ],
)
def test_pending_and_unfilled_are_never_closed_trades(d, rows, status):
    result = entry_summary(bars_for(rows, d), [candidate(d=d)], None, ORIGINAL, "limit_stage")
    o = result["orders"]
    assert result["unclosed"][0]["status"] == status
    assert result["total"]["count"] == 0
    assert result["total"]["cost_pct"] is None
    assert o["posted"] == int(status != "rejected")
    assert o["filled"] == int(status == "tracking")
    assert o["mean_attempt_pct"] == (None if status in ("pending", "tracking") else 0)


@pytest.mark.parametrize("d", [1, -1])
def test_fill_bar_uses_stop_first_and_avoids_uncertain_target(d):
    def run(*rows):
        return simulate_limits(bars_for(rows, d), [candidate(d=d)], ORIGINAL, 0)[0]

    assert run((101, 107, 97, 106)).status == "stop"
    assert run((101, 107, 99, 101)).status == "tracking"
    assert run((101, 107, 99, 106)).status == "target"
    gap = run(wait, (96, 99, 95, 98))
    assert gap.entry == 100 and gap.exit_price == 100 - d * 4 and gap.status == "stop"


def test_wait_reserves_slot_and_expiry_releases_it():
    bars = bars_for([wait, wait, wait, fill, target])
    entries = [candidate(WARMUP + k) for k in (0, 1, 2, 3)]
    orders = simulate_limits(bars, entries, ORIGINAL, 0)
    assert [o.status for o in orders] == ["unfilled", "target"]
    assert orders[0].released_at == orders[1].confirmed_at
    assert all(s.status == "waiting" for _, s in entries)


@pytest.mark.parametrize("d", [1, -1])
def test_deeper_limit_and_short_window(d):
    bars = bars_for([fill, (101, 102, 99, 101)], d)
    entries = [candidate(d=d)]
    order = simulate_limits(bars, entries, PERIODS["15"], 0.25)[0]
    assert order.limit_price == 100 - d * 0.5
    assert order.status == "unfilled"
    assert simulate_limits(bars, entries, ORIGINAL, 0.25)[0].entry == order.limit_price
