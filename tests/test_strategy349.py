import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.strategy349 import router
from app.core.deps import get_current_user
from app.services import strategy349 as engine
from app.services import strategy349_market as market
from app.services import strategy349_service as service
from app.services.strategy349 import Signal, analyze, backtest, follow, setups
from app.services.strategy349_market import Candle, STEP, WARMUP, parse_rows


def bar(i, o=100, h=101, l=99, c=100, v=10):
    return Candle(i * STEP, o, h, l, c, v)


def signal(side="long"):
    return Signal(
        "BTC-USDT-SWAP",
        "A",
        side,
        0,
        101 if side == "long" else 99,
        96 if side == "long" else 104,
        108 if side == "long" else 92,
        "测试",
    )


@pytest.mark.parametrize("side,d", [("long", 1), ("short", -1)])
def test_confirmation_next_open_and_costs(side, d):
    trigger = bar(0, 100, 103, 97, 100 + 2 * d)
    assert follow(signal(side), [trigger]).status == "confirmed"
    entry = 100 + 2.5 * d
    trade = follow(signal(side), [trigger, bar(1, entry, 109 if d == 1 else 103, 97 if d == 1 else 91)])
    assert trade.entry == entry and trade.confirmed_at == STEP
    assert trade.status == "target" and trade.exit_at == 2 * STEP
    assert trade.net_pct == pytest.approx(100 * (5.5 - (entry + trade.target) * 0.0007) / entry)


def test_no_revival_and_no_unfilled_trades():
    cross = bar(1, 100, 103, 99, 102)
    assert follow(signal(), [bar(0, 100, 102, 99, 101)]).status == "waiting"
    assert follow(signal(), [bar(0, 100, 109, 99), cross]).status == "missed"
    assert follow(signal(), [bar(0, 100, 101, 95), cross]).status == "invalid"
    assert follow(signal(), [bar(i) for i in range(3)] + [cross]).status == "expired"
    gap = follow(signal(), [cross, bar(2, 109, 110, 105, 107)])
    assert gap.status == "gap" and gap.entry is None and gap.net_pct is None


def test_dual_hit_gap_and_timeout():
    cross = bar(0, 100, 103, 99, 102)
    stop = follow(signal(), [cross, bar(1, 102, 109, 95)])
    assert stop.status == "stop" and stop.exit_price == 96
    gap = follow(signal(), [cross, bar(1), bar(2, 90, 95, 89, 91)])
    assert gap.exit_price == 90
    hold = [cross] + [bar(i) for i in range(1, 13)]
    assert follow(signal(), hold[:-1]).status == "tracking"
    timeout = follow(signal(), hold)
    assert timeout.status == "timeout" and timeout.net_pct == pytest.approx(-0.14)


def test_structure_is_known_before_future_confirmation():
    bars = [bar(i, 99.5, 101, 99, 100.5) for i in range(WARMUP)]
    bars[-10] = bar(WARMUP - 10, 99, 102, 95, 100, 30)
    bars.append(bar(WARMUP, 97, 98, 95.3, 97.2, 12))
    original = analyze("BTC", bars)[-1]
    assert original.kind == "C" and original.side == "long" and original.status == "waiting"
    bars.append(bar(WARMUP + 1, 97, 100, 96, 99))
    assert analyze("BTC", bars)[-1].status == "confirmed"
    assert backtest("BTC", bars)["total"]["count"] == 0
    bars.append(bar(WARMUP + 2, 99, 103, 98, 102))
    result = backtest("BTC", bars)
    assert result["total"]["count"] == 1
    assert result["trades"][0]["target"] == original.target == 102
    assert result["trades"][0]["stop"] == original.stop


def test_ma_and_sideways_filter():
    bars = [bar(i, 100 + 0.02 * i, 101 + 0.02 * i, 99 + 0.02 * i, 100.4 + 0.02 * i) for i in range(WARMUP)]
    bars.append(bar(WARMUP, 112.2, 112.5, 111.3, 112.3))
    assert list(setups("BTC", bars))[-1][1].kind == "A"
    assert engine.choppy([100] * 100 + [101, 99] * 6, 111)
    assert not engine.choppy(list(range(112)), 111)
    assert engine.closed_index(bars, 600, 3) == 599
    assert engine.closed_index(bars, 600, 48) == 575


def test_divergence_requires_volume_and_macd(monkeypatch):
    bars = [bar(i, 99.5, 101, 99, 100.5) for i in range(WARMUP)]
    bars[-10] = bar(WARMUP - 10, 99, 102, 95, 100, 30)
    bars.append(bar(WARMUP, 97, 98, 94.8, 97.2, 12))
    oscillator = [(-2, -1)] * len(bars)
    monkeypatch.setattr(engine, "macd", lambda _: oscillator)
    assert not list(setups("BTC", bars))
    oscillator[-1] = (-1, -0.5)
    assert list(setups("BTC", bars))[-1][1].kind == "B"
    bars[-1] = bars[-1]._replace(volume=35)
    assert not list(setups("BTC", bars))


def test_validation_ignores_live_and_rejects_gaps_or_bad_prices():
    rows = [[i * STEP, 10, 11, 9, 10, 0, 50, 0, "1"] for i in (2, 1, 0)]
    rows[0][-1] = "0"
    assert [b.time for b in parse_rows(rows, 2 * STEP, 2)] == [0, STEP]
    with pytest.raises(ValueError):
        parse_rows(rows, 3 * STEP, 2)
    rows[1][1] = "nan"
    with pytest.raises(ValueError):
        parse_rows(rows, 2 * STEP, 2)


@pytest.mark.asyncio
async def test_partial_failure_and_rollover(monkeypatch):
    instance = service.Strategy349Service()
    calls = []
    end = 888 * STEP

    async def fake_load(client, symbol, at, days):
        calls.append(symbol)
        if symbol == "BAD" or at > 888 * STEP:
            raise ValueError("过期")
        return [bar(i) for i in range(888)]

    monkeypatch.setenv("STRATEGY349_MARKET_SOURCE", "okx")
    monkeypatch.setattr(market.okx_candles, "symbols", ["BTC", "BAD"])
    monkeypatch.setattr(service, "closed_at", lambda: end)
    monkeypatch.setattr(market.okx_candles, "load", fake_load)
    monkeypatch.setattr(market.okx_candles, "context", fake_context)
    first = await instance.scan()
    assert first["failed"] == ["BAD"] and len(first["markets"]) == 1
    assert first["timings"]["60"] == {"step_ms": STEP, "wait_bars": engine.WAIT, "hold_bars": engine.HOLD}
    assert await instance.scan() == first and len(calls) == 2
    first["updated"] -= 31_000
    assert (await instance.scan())["failed"] == ["BAD"]
    assert calls == ["BTC", "BAD", "BAD"]
    end += STEP
    second = await instance.scan()
    assert not second["markets"] and second["end"] == end


def test_api_requires_auth_and_limits_requests():
    api = FastAPI()
    api.include_router(router)
    client = TestClient(api)
    assert client.get("/strategy-349/scan").status_code == 401
    assert client.get("/strategy-349/backtest?symbol=BTC-USDT-SWAP").status_code == 401
    api.dependency_overrides[get_current_user] = lambda: object()
    for args in ("symbol=BTC-USDT-SWAP&days=100", "symbol=UNKNOWN"):
        assert client.get("/strategy-349/backtest?" + args).status_code == 422


@pytest.mark.asyncio
async def test_default_binance_pagination_and_close_time(monkeypatch):
    monkeypatch.delenv("STRATEGY349_MARKET_SOURCE", raising=False)
    assert market.configured_feed() is market.binance_candles
    assert market.configured_feed().symbols[0] == "BTCUSDT"
    end = 5000 * STEP
    calls = []

    def handler(request):
        p = request.url.params
        assert request.url.host == "fapi.binance.com"
        assert request.url.path == "/fapi/v1/klines"
        assert p["symbol"] == "BTCUSDT" and p["interval"] == "5m"
        first = int(p["startTime"])
        last = int(p["endTime"])
        size = int(p["limit"])
        assert size <= 1000 and last - first + 1 == size * STEP
        calls.append(size)
        return httpx.Response(
            200,
            json=[
                [t, "100", "101", "99", "100", "2.5", t + STEP - 1, "250", 23]
                for t in range(first, last + 1, STEP)
            ],
        )

    feed = market.CandleFeed("binance", "USDT", 1000)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        bars = await feed.load(client, "BTCUSDT", end, 7)
    assert sorted(calls) == [616, 1000, 1000]
    assert [b.time for b in bars] == list(range(end - 2616 * STEP, end, STEP))
    assert all(b.volume == 2.5 for b in bars)
    with pytest.raises(ValueError, match="结束时间"):
        parse_rows([[0, 100, 101, 99, 100, 2.5, STEP]], STEP, 1, "binance")


@pytest.mark.asyncio
async def test_okx_format_and_no_cross_exchange_fallback():
    def okx_response(request):
        assert request.url.host == "www.okx.com"
        assert request.url.params["instId"] == "BTC-USDT-SWAP"
        assert request.url.params["after"] == str(STEP)
        return httpx.Response(200, json={"code": "0", "data": [[0, 100, 101, 99, 100, 999, "2.5", 250, "1"]]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(okx_response)) as client:
        feed = market.CandleFeed("okx", "-USDT-SWAP", 300)
        bars = await feed._page(client, "BTC-USDT-SWAP", STEP, 1)
        assert bars[0].volume == 2.5

    def restricted(request):
        assert request.url.host == "fapi.binance.com"
        return httpx.Response(451)

    async with httpx.AsyncClient(transport=httpx.MockTransport(restricted)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await market.binance_candles._page(client, "BTCUSDT", STEP, 1)


@pytest.mark.asyncio
async def test_scan_and_backtest_share_source_and_never_reuse_other_market(monkeypatch):
    instance = service.Strategy349Service()
    monkeypatch.setattr(service, "closed_at", lambda: 888 * STEP)
    calls = []

    async def fake_load(client, symbol, end, days):
        calls.append((symbol, days))
        return [bar(i) for i in range(888)]

    async def pool(end):
        return {"BTCUSDT": 200_000_000}

    monkeypatch.setattr(service.binance_pool, "at", pool)
    for feed in (market.binance_candles, market.okx_candles):
        monkeypatch.setattr(feed, "symbols", feed.symbols[:1])
        monkeypatch.setattr(feed, "load", fake_load)
        monkeypatch.setattr(feed, "context", fake_context)
    for source, symbol in [("binance", "BTCUSDT"), ("okx", "BTC-USDT-SWAP")]:
        monkeypatch.setenv("STRATEGY349_MARKET_SOURCE", source.upper())
        scan = await instance.scan()
        history = await instance.history(symbol, 7)
        assert scan["source"] == history["source"] == source
        assert history["symbol"] == scan["markets"][0]["symbol"] == symbol
        assert await instance.history(symbol, 7) is history
    assert calls == [("BTCUSDT", 1), ("BTCUSDT", 7), ("BTC-USDT-SWAP", 1), ("BTC-USDT-SWAP", 7)]
    with pytest.raises(service.InvalidBacktest):
        await instance.history("BTCUSDT", 7)


def test_invalid_market_source_does_not_guess(monkeypatch):
    monkeypatch.setenv("STRATEGY349_MARKET_SOURCE", "unknown")
    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[get_current_user] = lambda: object()
    client = TestClient(api)
    for path in ("scan", "backtest?symbol=BTCUSDT"):
        response = client.get("/strategy-349/" + path)
        assert response.status_code == 503
        assert "STRATEGY349_MARKET_SOURCE" in response.json()["detail"]


def frame_bars(step, end, d=1):
    return [
        Candle(end // step * step + (i - 150) * step, p, p + 1, p - 1, p, 1)
        for i in range(150)
        for p in [200 + i * d]
    ]


async def fake_context(client, symbol, end, days):
    steps = (
        (market.HOUR, market.FOUR_HOURS, market.UTC_DAY) if days == 1 else (market.HOUR, market.FOUR_HOURS)
    )
    return {k: frame_bars(k, end) for k in steps}


@pytest.mark.parametrize("d", [-1, 0, 1])
def test_trend_without_new_setup_and_missing_frame(d):
    from app.services.strategy349_trend import overview

    bars = [bar(i, p, p + 1, p - 1, p) for i in range(888) for p in [1000 + i * d]]
    frames = {k: frame_bars(k, 888 * STEP, d) for k in (market.HOUR, market.FOUR_HOURS, market.UTC_DAY)}
    snapshot = service.snapshot("BTC", bars, frames)
    assert not snapshot["signals"]
    assert snapshot["alignment"] == snapshot["trend"]["direction"] == d
    assert snapshot["trend"]["score"] == 100 * d
    assert snapshot["trend"]["frames"]["4H"]["end"] == 864 * STEP
    frames.pop(market.UTC_DAY)
    assert overview(bars, frames) is None
    frames.pop(market.HOUR)
    partial = service.snapshot("BTC", bars, frames)
    assert partial["alignment"] is None and partial["trend"] is None


def test_no_future_4h_close_changes_history():
    from app.services.strategy349_trend import Alignment, aggregate

    end = market.FOUR_HOURS * 200
    frames = {k: frame_bars(k, end, -1) for k in (market.HOUR, market.FOUR_HOURS)}
    assert Alignment(frames).at(end) == -1
    frames[market.FOUR_HOURS][-1] = frames[market.FOUR_HOURS][-1]._replace(close=400)
    assert Alignment(frames).at(end - STEP) == -1
    assert Alignment(frames).at(end) == 0
    assert aggregate([bar(i) for i in range(1, 8)], 3) == [bar(3, v=30)]


def mirror(bars, d):
    return (
        bars
        if d == 1
        else [Candle(b.time, 200 - b.open, 200 - b.low, 200 - b.high, 200 - b.close, b.volume) for b in bars]
    )


@pytest.mark.parametrize("d", [-1, 1])
def test_d_pullback_volume_and_independent_backtest(d):
    from app.services.strategy349_trend import Alignment

    bars = [bar(i) for i in range(WARMUP + 1)]
    bars[-16] = bar(WARMUP - 15, 100, 109, 99, 100)
    bars[-5] = bar(WARMUP - 4, 100, 104, 99, 103)
    for j in range(3):
        bars[-4 + j] = bar(WARMUP - 3 + j, 102, 103, 100, 102 - j * 0.4, 5)
    bars[-1] = bar(WARMUP, 100.4, 102, 100, 101.9)
    end = (WARMUP + 3) * STEP
    frames = {k: frame_bars(k, end, d) for k in (market.HOUR, market.FOUR_HOURS)}

    def candidates():
        return [
            s for i, s in engine.continuation_setups("BTC", mirror(bars, d), Alignment(frames)) if i == WARMUP
        ]

    assert [s.kind for s in candidates()] == ["D"]
    bars[-2] = bars[-2]._replace(volume=20)
    assert not candidates()
    bars[-2] = bars[-2]._replace(volume=5)
    bars.extend([bar(WARMUP + 1, 102, 104, 101, 103), bar(WARMUP + 2, 103, 110, 102, 109)])
    result = backtest("BTC", mirror(bars, d), frames)
    assert result["experiments"]["D"]["trades"][0]["status"] == "target"
    assert result["experiments"]["E"]["total"]["count"] == 0
    assert result["total"] == backtest("BTC", mirror(bars, d))["total"]


@pytest.mark.parametrize("d", [-1, 1])
def test_e_only_first_retest_after_volume_break(d):
    from app.services.strategy349_trend import Alignment

    bars = [bar(i) for i in range(WARMUP - 1)]
    bars += [bar(WARMUP - 1, 100, 102, 100, 101.8, 15), bar(WARMUP, 101.2, 102, 101, 101.9)]
    frames = {k: frame_bars(k, (WARMUP + 2) * STEP, d) for k in (market.HOUR, market.FOUR_HOURS)}

    def candidates():
        return [
            s
            for i, s in engine.continuation_setups("BTC", mirror(bars, d), Alignment(frames))
            if s.kind == "E"
        ]

    assert candidates()[0].target == 100 + 3 * d
    bars[-2] = bars[-2]._replace(volume=14)
    assert not candidates()
    bars[-2] = bars[-2]._replace(volume=15)
    bars[-1] = bar(WARMUP, 101.8, 102, 100, 100.8)
    bars.append(bar(WARMUP + 1, 101.2, 102, 101, 101.9))
    assert not candidates()


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["okx", "binance"])
async def test_high_timeframes_align_and_cache(source):
    end = 5001 * STEP
    calls = []

    def handler(request):
        p = request.url.params
        interval = p.get("bar") or p.get("interval")
        calls.append(interval)
        step = next(k for k, v in market.INTERVALS.items() if interval in v)
        cutoff = end // step * step
        rows = [
            [i, 100, 101, 99, 100, 1, i + step - 1 if source == "binance" else 1, 0, "1"]
            for i in range(cutoff - 150 * step, cutoff, step)
        ]
        if source == "binance":
            assert int(p["endTime"]) == cutoff - 1 and int(p["startTime"]) == rows[0][0]
            return httpx.Response(200, json=rows)
        assert int(p["after"]) == cutoff
        return httpx.Response(200, json=dict(code="0", data=rows[::-1]))

    feed = market.CandleFeed(source, "", 300)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        frames = await feed.context(client, "BTC", end, 1)
        assert len(frames) == 3
        assert await feed.context(client, "BTC", end + STEP, 1) == frames
        assert sorted(calls) == sorted(["1H", "4H", "1Dutc"] if source == "okx" else ["1h", "4h", "1d"])


@pytest.mark.parametrize("side,d", [("long", 1), ("short", -1)])
def test_cost_gate_at_trigger_confirmation_and_open(side, d):
    s = signal(side)
    exact = engine.entry_metrics(s, s.trigger)["breakeven"]
    s.target = exact
    assert engine.entry_metrics(s, s.trigger)["reward_pct"] == pytest.approx(0, abs=1e-12)
    assert follow(s, [], "cost").checked_stage == "trigger"

    def point(i, px):
        return bar(i, px, px, px, px)

    near = signal(side).target - 0.05 * d
    failed = follow(signal(side), [point(1, near)], "cost")
    assert failed.status == "filtered" and failed.blocked == "cost" and failed.checked_stage == "close"
    assert failed.confirmed_at is None and failed.checked_price == near
    first = point(1, 100 + 2 * d)
    assert follow(signal(side), [first], "cost").status == "confirmed"
    future = [first, point(2, near), point(3, signal(side).target)]
    skipped = follow(signal(side), future, "cost")
    assert skipped.checked_stage == "open" and skipped.entry is None and skipped.net_pct is None
    base = follow(signal(side), future)
    summary = engine.summarize([base])
    assert base.status == "target" and base.net_pct < 0
    assert summary["total"]["target_nonpositive"] == summary["total"]["target_count"] == 1
    row = summary["trades"][0]
    assert row["gross_pct"] - row["cost_pct"] == pytest.approx(row["net_pct"])


@pytest.mark.parametrize("alignment,reason", [(None, "missing"), (-1, "trend"), (0, "trend"), (1, "ratio")])
def test_strict_gate_uses_only_known_direction_and_prices(alignment, reason):
    s = signal()
    s.alignment = alignment
    assert follow(s, [bar(1, 101, 104, 100, 103)], "strict").blocked == reason
    assert s.checked_stage == ("close" if alignment == 1 else "trigger")
    s = signal()
    s.alignment = 1
    assert follow(s, [bar(1, 101, 102, 100, 101.5)], "strict").status == "confirmed"


def test_filtered_candidate_frees_slot_without_mutating_original(monkeypatch):
    bars = [bar(i) for i in range(WARMUP + 5)]
    bars[WARMUP + 1] = bar(WARMUP + 1, 100, 102, 100, 101.9)
    bars[WARMUP + 2] = bar(WARMUP + 2, 101.9, 101.99, 100, 101.95)
    bars[WARMUP + 3] = bar(WARMUP + 3, 101.95, 109, 100, 108)
    first, second = signal(), signal()
    first.target = 102.01
    first.formed_at = (WARMUP + 1) * STEP
    second.formed_at = (WARMUP + 2) * STEP
    monkeypatch.setattr(engine, "setups", lambda *args: [(WARMUP, first), (WARMUP + 1, second)])
    out = backtest("BTC", bars)
    guarded = out["profiles"]["cost"]
    assert guarded["rejected"] == {"cost": 1}
    assert out["trades"][0]["formed_at"] == first.formed_at
    assert guarded["trades"][0]["formed_at"] == second.formed_at
    assert guarded["trades"][0]["net_pct"] > 0
    assert first.status == second.status == "waiting"
    snap = service.snapshot("BTC", bars, {})
    rows = snap["profiles"]["cost"]
    assert [x["status"] for x in rows] == ["filtered", "target"]
    assert rows[0]["reference"] == 101.9 and rows[0]["reward_pct"] < 0
    assert rows[1]["entry"] == guarded["trades"][0]["entry"]


@pytest.mark.parametrize("d", [1, -1])
def test_trailing_tightens_on_close_never_retroactively(d):
    # 第一根持仓 K 线最低价已穿过新止损。新止损不能回溯成交。
    future = [
        bar(0, 100, 103, 99, 102),
        bar(1, 102, 110, 98, 109),
        bar(2, 109, 113, 108, 112),
        bar(3, 112, 113, 107, 108),
        bar(4, 104, 108, 102, 107),
    ]

    def run(n):
        s = signal("long" if d == 1 else "short")
        s.target = 100 + d * 20
        return follow(s, mirror(future[:n], d), exit_rule="protect")

    assert run(2).status == "tracking" and run(2).trailing_stop == 100 + 3 * d
    assert run(3).trailing_stop == run(4).trailing_stop == 100 + 6 * d
    done = run(5)
    assert done.status == "trailing" and done.held == 4
    assert done.exit_price == 100 + 4 * d and done.stop == 100 - d * 4


@pytest.mark.parametrize("d", [1, -1])
def test_extension_is_known_before_time_exit_and_expires_at_three_hours(d):
    side = "long" if d == 1 else "short"
    bars = [bar(0, 100, 103, 99, 102)] + [bar(i, 102, 105, 101, 104) for i in range(1, 37)]
    bars[12] = bar(12, 104, 105, 100, 101)
    assert follow(signal(side), mirror(bars, d)).held == 12
    extended = follow(signal(side), mirror(bars, d), exit_rule="extend")
    assert extended.status == "timeout" and extended.held == 36
    assert extended.exit_at == 37 * STEP
    bars[11] = bar(11, 104, 105, 101, 102.05)
    bars[12] = bar(12, 102, 105, 101, 104)
    # 第 11 根毛浮盈很小，扣费为负。第 12 根即使大幅反弹，也不再取消退出。
    assert follow(signal(side), mirror(bars, d), exit_rule="extend").held == 12


def test_runner_keeps_entry_gate_and_removes_target_only_after_entry():
    cross = bar(0, 100, 103, 99, 102)
    assert follow(signal(), [bar(0, 100, 109, 99, 102)], exit_rule="runner").status == "missed"
    assert follow(signal(), [cross, bar(1, 109, 110, 108, 109)], exit_rule="runner").status == "gap"
    bars = [cross, bar(1, 102, 111, 101, 110), bar(2, 110, 111, 103, 104)]
    assert follow(signal(), bars, exit_rule="protect").status == "target"
    runner = follow(signal(), bars, exit_rule="runner")
    assert runner.status == "trailing" and runner.exit_price == 104 and runner.target == 108
    assert engine.metrics([runner])["trailing_count"] == 1
    assert engine.metrics([runner])["avg_minutes"] == 10


def test_live_only_uses_fixed_exit_and_backtest_is_independent(monkeypatch):
    bars = [bar(i) for i in range(WARMUP + 1)]
    bars.append(bar(WARMUP + 1, 100, 103, 99, 102))
    bars.extend(bar(i, 102, 105, 101, 104) for i in range(WARMUP + 2, WARMUP + 15))
    s = signal()
    s.formed_at = (WARMUP + 1) * STEP
    monkeypatch.setattr(engine, "setups", lambda *args: [(WARMUP, s)])
    result = backtest("BTC", bars)
    assert result["trades"][0]["held"] == 12
    assert result["exits"]["extend"]["pending"] == 1
    assert result["exits"]["runner"]["total"]["count"] == 0
    snap = service.snapshot("BTC", bars[: WARMUP + 4], {})
    row = snap["profiles"]["cost"][0]
    assert row["held"] == 2 and row["status"] == "tracking"
    assert row["close_net_pct"] == row["best_close_pct"] == engine.net_return(1, 102, 104)
    assert service.snapshot("BTC", bars, {})["signals"][0]["status"] == "timeout"
    assert s.status == "waiting"


@pytest.mark.parametrize("key,wait,hold", [("15", 1, 3), ("60", 3, 12), ("240", 6, 48)])
@pytest.mark.parametrize("side,d", [("long", 1), ("short", -1)])
def test_period_confirmation_and_exit_boundaries(key, wait, hold, side, d):
    period = engine.PERIODS[key]
    quiet = [bar(i) for i in range(wait)]
    cross = bar(wait - 1, 100, 103, 97, 100 + 2 * d)
    confirmed = quiet[:-1] + [cross]
    assert follow(signal(side), quiet + [cross], period=period).status == "expired"
    assert follow(signal(side), confirmed, period=period).confirmed_at == wait * STEP
    future = confirmed + [bar(i) for i in range(wait, wait + hold)]
    assert follow(signal(side), future[:-1], period=period).status == "tracking"
    closed = follow(signal(side), future, period=period)
    assert closed.status == "timeout" and closed.held == hold
    assert closed.exit_at == (wait + hold) * STEP
    # 到期同根先看止损，再看到时退出。
    assert (
        follow(signal(side), future[:-1] + [bar(wait + hold - 1, 100, 109, 91)], period=period).status
        == "stop"
    )


def test_period_profiles_replay_entries_and_conflicts_independently(monkeypatch):
    bars = [bar(i) for i in range(WARMUP + 62)]
    entries = []
    for i in (WARMUP, WARMUP + 5):
        candidate = signal()
        candidate.formed_at = (i + 1) * STEP
        entries.append((i, candidate))
        bars[i + 1] = bar(i + 1, 100, 103, 99, 102)
    monkeypatch.setattr(engine, "setups", lambda *args: entries)
    history = backtest("BTC", bars)
    live = service.snapshot("BTC", bars, {})
    for key, count, held in [("15", 2, 3), ("60", 1, 12), ("240", 1, 48)]:
        report = history if key == "60" else history["periods"][key]
        market_row = live if key == "60" else live["periods"][key]
        trades = report["profiles"]["cost"]["trades"]
        assert len(trades) == len(market_row["profiles"]["cost"]) == count
        assert all(t["held"] == held and t["status"] == "timeout" for t in trades)
        assert report["total"]["extended_count"] == 0
        assert [r["exit_at"] for r in market_row["profiles"]["cost"]] == [
            t["exit_at"] for t in reversed(trades)
        ]
    assert all(s.status == "waiting" for _, s in entries)


def test_period_late_breakout_only_confirms_longest_window(monkeypatch):
    bars = [bar(i) for i in range(WARMUP + 6)]
    bars[-1] = bar(WARMUP + 5, 100, 103, 99, 102)
    candidate = signal()
    candidate.formed_at = (WARMUP + 1) * STEP
    monkeypatch.setattr(engine, "setups", lambda *args: [(WARMUP, candidate)])
    live = service.snapshot("BTC", bars, {})
    assert live["signals"][0]["status"] == live["periods"]["15"]["signals"][0]["status"] == "expired"
    assert live["periods"]["240"]["signals"][0]["status"] == "confirmed"
    bars.append(bar(WARMUP + 6, 102, 109, 100, 108))
    history = backtest("BTC", bars)
    assert history["total"]["count"] == history["periods"]["15"]["total"]["count"] == 0
    assert history["periods"]["240"]["total"]["count"] == 1


def test_period_experiments_do_not_inherit_original_exit_extensions():
    for key in ("15", "240"):
        with pytest.raises(ValueError, match="60 分钟"):
            follow(signal(), [], exit_rule="runner", period=engine.PERIODS[key])
