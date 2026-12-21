from types import SimpleNamespace

import pytest

from app.services import strategy349 as engine
from app.services import strategy349_service as service
from app.services.strategy349_breadth import Breadth, MarketBreadth, market_variants
from app.services.strategy349_market import BASES, FOUR_HOURS, HOUR, STEP, WARMUP, Candle


def bar(i, c=100, r=1):
    return Candle(i * STEP, 100, 100 + r, 100 - r, c, 10)


def test_directions_separate_before_conflicts(monkeypatch):
    bars = [bar(i) for i in range(WARMUP + 55)]
    bars[WARMUP + 1] = bar(WARMUP + 1, 101)
    bars[WARMUP + 2] = bar(WARMUP + 2, 99)
    first = engine.Signal("BTC", "C", "long", (WARMUP + 1) * STEP, 100.5, 95, 105, "多")
    second = engine.Signal("BTC", "C", "short", (WARMUP + 2) * STEP, 99.5, 105, 95, "空")
    monkeypatch.setattr(engine, "setups", lambda *args: [(WARMUP, first), (WARMUP + 1, second)])
    for side, expected in [("both", "long"), ("long", "long"), ("short", "short")]:
        live = service.snapshot("BTC", bars, {}, side)
        report = engine.backtest("BTC", bars, {}, side)
        for key in engine.PERIODS:
            market = live if key == "60" else live["periods"][key]
            result = report if key == "60" else report["periods"][key]
            assert [r["side"] for r in market["signals"]] == [expected]
            assert [r["side"] for r in result["trades"]] == [expected]
        for data in report["exits"].values():
            assert [r["side"] for r in data["trades"]] == [expected]
    assert first.status == second.status == "waiting"
    with pytest.raises(ValueError):
        engine.side_groups({}, "typo")


@pytest.mark.parametrize("d", [1, -1])
def test_breadth_counts_only_completed_hours_and_requires_all_contracts(d):
    class Vote:
        def __init__(self, i):
            self.i = i

        def at(self, t):
            if t == 0:
                return None
            return d if self.i < ({1: 7, 2: 10, 3: 9, 4: 7}[t // HOUR]) else 0

    market = MarketBreadth(Vote(i) for i in range(16))
    assert market.at(STEP) is None
    assert market.at(2 * HOUR - STEP).direction == 0
    assert market.at(2 * HOUR).direction == d
    assert market.at(2 * HOUR).phase(market.at(HOUR)) == "启动"
    assert market.at(3 * HOUR).phase(market.at(2 * HOUR)) == "延续"
    assert market.at(4 * HOUR).phase(market.at(3 * HOUR)) == "震荡"
    assert Breadth(8, 5, 16).direction == 0
    assert Breadth(8, 4, 16).phase(Breadth(10, 4, 16)) == "减弱"
    assert Breadth(4, 8, 16).phase(Breadth(4, 10, 16)) == "减弱"


@pytest.mark.parametrize("side", ["long", "short"])
def test_market_filter_rejects_fading_quiet_and_reversal_entries(side):
    bars = [bar(i) for i in range(60)]
    signal = engine.Signal("BTC", "D", side, 4 * HOUR, 100, 99, 102, "测试")

    def run(now, prior):
        market = SimpleNamespace(at=lambda t: now if t == 4 * HOUR else prior)
        return market_variants(bars, [(47, signal)], market)

    votes = lambda n: Breadth(n, 2, 16) if side == "long" else Breadth(2, n, 16)
    assert run(votes(8), None) == {}
    assert run(votes(8), votes(7))["selective"]
    assert not run(votes(8), votes(10))["selective"]
    assert not run(votes(7), votes(8))["breadth"]
    bars[:47] = [bar(i, r=0.01) for i in range(47)]
    assert run(votes(9), votes(8))["breadth"]
    assert not run(votes(9), votes(8))["selective"]
    signal.kind = "C"
    assert not run(votes(9), votes(8))["breadth"]


@pytest.mark.asyncio
async def test_shared_prices_independent_results_and_incomplete_market(monkeypatch):
    end = 888 * STEP
    symbols = [s + "USDT" for s in BASES]
    calls = []
    fail = True

    async def load(client, symbol, at, days):
        calls.append((symbol, days))
        return [bar(i) for i in range(888)]

    async def context(client, symbol, at, days):
        if fail and symbol == symbols[-1]:
            return {}
        return {
            step: [
                Candle((end // step - 150 + i) * step, 100 + i, 101 + i, 99 + i, 100 + i, 10)
                for i in range(150)
            ]
            for step in [HOUR, FOUR_HOURS]
        }

    feed = SimpleNamespace(source="binance", symbols=symbols, load=load, context=context)
    monkeypatch.setattr(service, "configured_feed", lambda: feed)
    monkeypatch.setattr(service, "closed_at", lambda: end)
    instance = service.Strategy349Service()
    partial = await instance.history(symbols[0], 7, "long")
    assert "selective" not in partial["entry_study"]["ABC"]
    fail = False
    full = await instance.history(symbols[0], 7, "long")
    assert "selective" in full["entry_study"]["ABC"]
    assert (await instance.history(symbols[0], 7, "short"))["side"] == "short"
    assert await instance.history(symbols[0], 7, "long") is full
    long = await instance.scan("long")
    short = await instance.scan("short")
    assert long["side"] == "long" and short["side"] == "short"
    assert long["breadth"]["up"] == 16 and short["breadth"] == long["breadth"]
    assert sum(1 for s, days in calls if days == 1) == len(symbols)
