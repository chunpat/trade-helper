from types import SimpleNamespace

import pytest

from app.services import strategy349_entry as study
from app.services import strategy349_service as service
from app.services.strategy349 import Signal, closed_index
from app.services.strategy349_market import Candle, FOUR_HOURS, HOUR, STEP, WARMUP
from app.services.strategy349_trend import Alignment


def bar(i, o=100, h=101, l=99, c=100, v=10):
    return Candle(i * STEP, o, h, l, c, v)


def frames(end, d=1):
    return {
        step: [
            Candle((end // step - 150 + i) * step, p, p + 1, p - 1, p, 10)
            for i in range(150)
            for p in [200 + i * d]
        ]
        for step in (HOUR, FOUR_HOURS)
    }


def test_full_quarter_only_and_map_to_next_five_minutes():
    bars = [bar(i, 99.5, 101, 99, 100.5) for i in range(WARMUP + 3)]
    bars[WARMUP - 30] = bar(WARMUP - 30, 99, 102, 95, 100, 40)
    for j in range(WARMUP, WARMUP + 3):
        bars[j] = bar(j, 97, 98, 95.3, 97.2, 4)
    trend = Alignment(frames(610 * STEP))

    def entries(b):
        return [
            (i, s) for i, s in study.EntryContext(b).quarter_groups("ETHUSDT", trend)["ABC"] if i >= WARMUP
        ]

    assert not entries(bars[:-1])
    i, s = entries(bars)[0]
    assert i == WARMUP + 2 and s.formed_at == (i + 1) * STEP and s.kind == "C"
    assert study.entry_summary(bars, [(i, s)], trend)["total"]["count"] == 0
    bars.extend([bar(i + 1, 97, 100, 96, 99), bar(i + 2, 99, 103, 98, 102)])
    trade = study.entry_summary(bars, entries(bars), trend)["trades"][0]
    assert trade["confirmed_at"] == s.formed_at + STEP and trade["entry"] == 99
    assert trade["status"] == "target"
    shifted = study.EntryContext([bar(j) for j in range(1, 612)]).quarters
    for period in (4, 16):
        j = closed_index(shifted, len(shifted) - 1, period, study.M15)
        assert (shifted[j].time + study.M15) % (period * study.M15) == 0


@pytest.mark.parametrize("side", ["long", "short"])
def test_evidence_uses_prior_levels_volume_and_only_closed_adx(side):
    bars = [bar(i) for i in range(610)]
    bars[600] = bar(600, 100, 101.1, 98.9, 100, 9)
    original = study.EntryContext(bars[:601]).evidence(600, side)
    assert original["level_match"] and original["volume_ratio"] == 0.9
    assert original["level"] == (99 if side == "long" else 101)
    bars[601] = bar(601, 100, 120, 90, 115, 100)
    assert study.EntryContext(bars).evidence(600, side) == original
    bars[600] = bars[600]._replace(volume=10)
    assert not study.EntryContext(bars).evidence(600, side)["level_match"]


def test_btc_direction_at_formation_and_unavailable_reference(monkeypatch):
    bars = [bar(i) for i in range(622)]
    end = 622 * STEP
    own, btc = frames(end), frames(end)
    # 最后一个 1H 收盘转向，不得改变前一个小时内的形态。
    btc[HOUR][-1] = btc[HOUR][-1]._replace(close=100)
    assert Alignment(btc).at(601 * STEP) == 1 and Alignment(btc).at(end) == 0
    s = Signal("ETHUSDT", "C", "long", 601 * STEP, 101, 97, 108, "测试")
    bars[601] = bar(601, 100, 103, 99, 102)
    bars[602] = bar(602, 102, 109, 101, 108)
    monkeypatch.setattr(
        study, "setup_groups", lambda *args, **kwargs: {"ABC": [(600, s)] if not kwargs else []}
    )
    run = lambda symbol, reference: study.entry_study(symbol, bars, own, reference)["ABC"]
    result = run("ETHUSDT", btc)
    assert result["btc"]["total"]["count"] == result["control"]["total"]["count"] == 1
    assert result["range"]["total"]["count"] == 1 and result["trend"]["total"]["count"] == 0
    assert "btc" not in run("BTCUSDT", btc)
    assert "btc" not in run("ETHUSDT", {HOUR: btc[HOUR]})
    assert "btc" not in run("ETHUSDT", frames(end - FOUR_HOURS))
    assert run("ETHUSDT", frames(end, -1))["btc"]["total"]["count"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", [False, True])
async def test_btc_failure_does_not_drop_other_variants_or_poison_cache(monkeypatch, timeout):
    end = 888 * STEP
    calls = []

    async def load(client, symbol, at, days):
        return [bar(i) for i in range(888)]

    async def context(client, symbol, at, days):
        calls.append(symbol)
        if symbol == "BTCUSDT" and calls.count(symbol) == 1:
            if timeout:
                raise TimeoutError
            return {}
        return frames(at)

    feed = SimpleNamespace(source="binance", symbols=["BTCUSDT", "ETHUSDT"], load=load, context=context)
    monkeypatch.setattr(service, "configured_feed", lambda: feed)
    monkeypatch.setattr(service, "closed_at", lambda: end)
    instance = service.Strategy349Service()
    first = await instance.history("ETHUSDT", 7)
    assert "btc" not in first["entry_study"]["ABC"]
    second = await instance.history("ETHUSDT", 7)
    assert "btc" in second["entry_study"]["ABC"]
    assert second["profiles"]["cost"]["total"] == second["entry_study"]["ABC"]["control"]["total"]
    assert await instance.history("ETHUSDT", 7) is second
    assert calls == ["ETHUSDT", "BTCUSDT"] * 2


def test_study_matches_fixed_holding_period_for_same_setup():
    bars = [bar(i, 99.5, 101, 99, 100.5) for i in range(WARMUP)]
    bars[-10] = bar(WARMUP - 10, 99, 102, 95, 100, 30)
    bars.append(bar(WARMUP, 97, 98, 95.3, 97.2, 12))
    bars.append(bar(WARMUP + 1, 97, 100, 96, 99))
    bars.extend(bar(i, 99, 100, 98, 99) for i in range(WARMUP + 2, WARMUP + 52))
    result = study.history_with_study("BTCUSDT", bars, frames(len(bars) * STEP), None)
    for key in ("15", "60", "240"):
        report = result if key == "60" else result["periods"][key]
        control = report["entry_study"]["ABC"]["control"]
        assert control["total"] == report["profiles"]["cost"]["total"]
        assert control["total"]["avg_minutes"] == int(key)
