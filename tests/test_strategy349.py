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
    first = await instance.scan()
    assert first["failed"] == ["BAD"] and len(first["markets"]) == 1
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

    for feed in (market.binance_candles, market.okx_candles):
        monkeypatch.setattr(feed, "symbols", feed.symbols[:1])
        monkeypatch.setattr(feed, "load", fake_load)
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
