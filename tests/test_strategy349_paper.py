from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.services.strategy349_paper_runner as worker
from app.api.v1.strategy349 import router
from app.core.deps import get_current_user
from app.models.strategy349_paper import Paper349Order, Paper349Point, Paper349Run, Paper349State, Paper349Trade
from app.schemas.strategy349_paper import Paper349Config
from app.services.strategy349 import Signal
from app.services.strategy349_market import Candle, STEP, SourceConfigError
from app.services.strategy349_minutes import MINUTE
from app.services.strategy349_paper import SIZE, accept, active, advance, new_book, ticket
from app.services.strategy349_universe import THRESHOLD, liquid_contracts

T = STEP * 10000
AMOUNT = 200_000_000


def test_exact_threshold_active_perpetual_quote_volume_no_top_limit():
    contracts = [
        dict(symbol=f"NEW{i}USDT", status="TRADING", contractType="PERPETUAL", quoteAsset="USDT")
        for i in range(120)
    ]
    tickers = [
        dict(symbol=c["symbol"], closeTime=T, quoteVolume=str(THRESHOLD + i), volume="0")
        for i, c in enumerate(contracts)
    ]
    contracts[1]["status"] = "BREAK"
    contracts[2]["contractType"] = "CURRENT_QUARTER"
    contracts[3]["quoteAsset"] = "USDC"
    tickers[4]["quoteVolume"] = "NaN"
    tickers[5]["closeTime"] = T - 2 * STEP
    tickers[0]["volume"] = "900000000"
    data = liquid_contracts(dict(symbols=contracts), tickers, T)
    assert list(data) == [f"NEW{i}USDT" for i in range(119, 5, -1)]
    with pytest.raises(ValueError):
        liquid_contracts(dict(symbols=contracts), tickers, T + 10 * STEP)


def signal(d=1):
    return Signal(
        "NEWUSDT",
        "D",
        "long" if d == 1 else "short",
        T - STEP,
        100,
        100 - 2 * d,
        100 + 6 * d,
        "测试",
        status="confirmed",
        confirmed_at=T,
    )


def bars(rows, d=1):
    for i, (op, h, l, c) in enumerate(rows, 1):
        if d == -1:
            op, h, l, c = 200 - op, 200 - l, 200 - h, 200 - c
        yield Candle(T + MINUTE * i, op, h, l, c, 10)


RETEST = (101, 102, 99.5, 101)
TARGET = (101, 107, 100.1, 106)
WAIT = (101, 102, 100.1, 101)


@pytest.mark.parametrize("d", [1, -1])
def test_comparison_uses_next_minute_and_never_fills_confirmation_itself(d):
    start = ticket(signal(d), AMOUNT, T + 12000)
    assert start["start"] == T + MINUTE
    candles = list(bars([RETEST, RETEST, TARGET], d))
    first = advance(start, candles[:1])
    assert first["direct"]["fill"] == T + MINUTE and first["retest"]["status"] == "pending"
    last = advance(first, candles[1:])
    assert last["retest"]["fill"] == T + 2 * MINUTE
    assert last["direct"]["pnl"] == pytest.approx(SIZE * (0.06 - 0.0002 - 0.0007 * (1 + d * 0.06)))
    assert not active(last)
    with pytest.raises(ValueError):
        advance(start, candles[1:])


def test_common_expiration_and_post_only_rejection():
    item = ticket(signal(), AMOUNT, T + 10)
    result = advance(item, list(bars([WAIT] * 14 + [RETEST])))
    assert result["retest"]["status"] == "unfilled" and result["direct"]["status"] == "tracking"
    result = advance(item, list(bars([(100, 102, 99, 101), TARGET])))
    assert result["direct"]["status"] == "rejected" and result["retest"]["status"] == "cancelled"
    assert not active(result)


def test_deduplicate_and_reserve_cash_for_both_arms():
    book = new_book(T)
    signals = [replace(signal(), symbol=f"COIN{i}USDT") for i in range(12)]
    book["pool"] = {s.symbol: AMOUNT for s in signals}
    accepted = accept(book, [], [signals[0], *signals], T + 5000)
    assert len(accepted) == 10 and book["skipped"] == 3
    assert not accept(book, accepted, [signals[0]], T + 6000)


def test_paper_authentication():
    api = FastAPI()
    api.include_router(router)
    client = TestClient(api)
    assert client.get("/strategy-349/paper").status_code == 401
    api.dependency_overrides[get_current_user] = lambda: object()
    assert client.get("/strategy-349/paper?page=0").status_code == 422


@pytest.fixture
def database(tmp_path, monkeypatch):
    db = create_engine("sqlite:///" + str(tmp_path / "paper.db"))
    Paper349State.__table__.create(db)
    Paper349Order.__table__.create(db)
    monkeypatch.setattr(worker, "SessionLocal", sessionmaker(bind=db))
    Paper349Run.__table__.create(db)
    Paper349Trade.__table__.create(db)
    Paper349Point.__table__.create(db)
    monkeypatch.setattr(worker, "now_ms", lambda: T - 1)
    yield db
    db.dispose()


@pytest.mark.asyncio
async def test_restart_duplicate_tick_pool_outage_and_settlement(database, monkeypatch):
    run_id = worker.create_run(1, Paper349Config(name="测试", modes=["direct", "retest"]))["id"]
    monkeypatch.setattr(worker, "now_ms", lambda: T + 10000)
    series = list(bars([RETEST, WAIT, WAIT, TARGET]))

    async def scan(client, minute, book, configs):
        if minute != T:
            raise SourceConfigError("异常")
        book.update(pool={"NEWUSDT": AMOUNT}, scan_at=T)
        return [signal()]

    async def minutes(client, symbol, start, end):
        assert symbol == "NEWUSDT"
        return [b for b in series if start <= b.time < end]

    monkeypatch.setattr(worker, "scan_candidates", scan)
    monkeypatch.setattr(worker.binance_candles, "minutes", minutes)
    runner = worker.Paper349Runner()
    await runner.tick(T)
    await runner.tick(T)
    await runner.tick(T + 2 * MINUTE)
    first = worker.paper_report(1, user_id=1, run_id=run_id)
    assert len(first["orders"]) == 1 and "candles" not in first["orders"][0]
    assert first["book"]["direct"]["positions"] == 1
    await worker.Paper349Runner().tick(T + STEP)
    await runner.tick(T + STEP + MINUTE)
    finished = worker.paper_report(1, user_id=1, run_id=run_id)
    assert finished["total"] == 1 and not finished["orders"] and finished["book"]["scan_error"]
    assert finished["history"][0]["volume"] == AMOUNT
    account = finished["book"]["direct"]
    assert account["closed"] == 1 and account["wins"] == 1
    assert account["realized"] == pytest.approx(finished["history"][0]["direct"]["pnl"])
    assert finished["book"]["retest"]["unfilled"] == 1


@pytest.mark.asyncio
async def test_new_contract_in_both_scans_and_rollover(monkeypatch):
    from app.services import strategy349_service as service
    from app.services.strategy349_market import FOUR_HOURS, HOUR

    first = "ALTUSDT"
    second = "OTHERUSDT"
    now = T

    async def pool(end):
        return {first if end == T else second: AMOUNT}

    async def load(client, symbol, end, days):
        assert symbol in (first, second)
        return [Candle(end - i * STEP, 100, 101, 99, 100, 10) for i in range(888, 0, -1)]

    async def frames(client, symbol, end, days):
        return {
            k: [Candle(end // k * k - i * k, 100, 101, 99, 100, 10) for i in range(150, 0, -1)]
            for k in (HOUR, FOUR_HOURS)
        }

    checked = []

    def observe(symbol, *args):
        checked.append(symbol)

    monkeypatch.setenv("STRATEGY349_MARKET_SOURCE", "binance")
    monkeypatch.setattr(service, "closed_at", lambda: now)
    monkeypatch.setattr(worker.binance_pool, "all_at", pool)
    monkeypatch.setattr(worker.binance_candles, "load", load)
    monkeypatch.setattr(worker.binance_candles, "context", frames)
    monkeypatch.setattr(worker, "fresh_signals", observe)
    api = service.Strategy349Service()
    for symbol in (first, second):
        response = await api.scan()
        assert response["symbols"] == (symbol,) and response["markets"][0]["quote_volume"] == AMOUNT
        book = new_book(now)
        await worker.scan_candidates(None, now, book)
        assert list(book["pool"]) == [symbol] and checked[-1] == symbol
        now += STEP
    with pytest.raises(service.InvalidBacktest):
        await api.history(first, 7)


def test_create_isolated_runs_and_validation(database):
    app = FastAPI()
    app.include_router(router)
    user = SimpleNamespace(id=10)
    app.dependency_overrides[get_current_user] = lambda: user
    client = TestClient(app)
    path = "/strategy-349/paper/runs"
    assert client.get(path).json() == []
    for values in (
        dict(risk_pct=0),
        dict(capital=-1),
        dict(target=-1),
        dict(modes=[]),
        dict(modes=["market", "market"]),
        dict(name="  "),
        dict(modes=["bad"]),
        dict(user_id=9),
    ):
        assert client.post(path, json={"name": "风险对照", **values}).status_code == 422
    first = client.post(path, json={"name": "低风险", "capital": 1500, "modes": ["direct"]}).json()
    second = client.post(path, json={"name": "组合", "capital": 5000, "modes": ["market", "retest"]}).json()
    assert first["config"]["risk_pct"] == 0.1
    assert first["id"] != second["id"]
    assert client.get(path).json()[0]["equity"] == {"market": 5000, "retest": 5000}
    control = path + "/" + str(first["id"])
    detail = "/strategy-349/paper?run_id=" + str(first["id"])
    assert client.patch(control, json={"status": "paused"}).json()["status"] == "paused"
    assert client.get(detail).json()["book"]["direct"]["equity"] == 1500
    user.id = 11
    assert client.get(path).json() == []
    assert client.get(detail).status_code == 404
    assert client.patch(control, json={"status": "running"}).status_code == 404


@pytest.mark.parametrize("d", [1, -1])
@pytest.mark.parametrize("mode", ["rr", "usdt", "pct"])
@pytest.mark.parametrize("entry", ["market", "direct", "retest"])
def test_size_cost_and_realized_take_profit(d, mode, entry):
    cfg = Paper349Config(name="参数", target_mode=mode, target=2, modes=[entry])
    book = new_book(T, cfg.model_dump())
    book["pool"] = {"NEWUSDT": AMOUNT}
    (item,) = accept(book, [], [signal(d)], T + 2000)
    # 第一根只触碰突破位，第二根穿价；第三根穿越各组目标。
    rows = [(100.1, 100.2, 100, 100.1), (100.1, 100.2, 99.9, 100.1), (100.1, 120, 100, 110)]
    result = advance(item, list(bars(rows, d)))[entry]
    assert result["risk"] == pytest.approx(10.0)
    assert 0 < result["size"] < 1000
    assert result["status"] == "target"
    goal = {"rr": 20, "usdt": 2, "pct": result["size"] * 0.02}[mode]
    assert result["pnl"] == pytest.approx(goal)


@pytest.mark.asyncio
async def test_multiple_runs_share_data_pause_keeps_existing_orders(database, monkeypatch):
    a = worker.create_run(1, Paper349Config(name="多", capital=1000, modes=["direct"]))["id"]
    b = worker.create_run(1, Paper349Config(name="双向", capital=3000, modes=["market"]))["id"]
    scans = []
    requests = []

    async def scan(client, minute, book, configs):
        scans.append(minute)
        book.update(pool={"NEWUSDT": AMOUNT}, scan_at=minute)
        return [replace(signal(), formed_at=minute - STEP, confirmed_at=minute)]

    async def minutes(client, symbol, start, end):
        requests.append((symbol, start, end))
        return list(bars([RETEST, TARGET, WAIT, WAIT]))

    monkeypatch.setattr(worker, "scan_candidates", scan)
    monkeypatch.setattr(worker.binance_candles, "minutes", minutes)
    runner = worker.Paper349Runner()
    monkeypatch.setattr(worker, "now_ms", lambda: T + 5000)
    await runner.tick(T)
    worker.control_run(1, a, "paused")
    monkeypatch.setattr(worker, "now_ms", lambda: T + STEP + 5000)
    await runner.tick(T + STEP)
    assert scans == [T, T + STEP] and len(requests) == 1
    left = worker.paper_report(1, user_id=1, run_id=a)
    right = worker.paper_report(1, user_id=1, run_id=b)
    assert left["book"]["attempts"] == 1 and right["book"]["attempts"] == 2
    assert left["book"]["direct"]["closed"] == right["book"]["market"]["closed"] == 1
    assert left["history"][0]["direct"]["risk"] == pytest.approx(1.0)
    assert right["history"][0]["market"]["risk"] == pytest.approx(3.0)
    assert not left["orders"] and len(right["orders"]) == 1
    assert worker.control_run(1, a, "running")["status"] == "running"


def test_custom_target_hit_before_limit_cancels_both_modes():
    cfg = Paper349Config(name="小目标", target_mode="usdt", target=2, modes=["direct", "retest"])
    book = new_book(T, cfg.model_dump())
    book["pool"] = {"NEWUSDT": AMOUNT}
    (item,) = accept(book, [], [signal()], T + 2000)
    result = advance(item, list(bars([(101, 101, 100, 101), RETEST])))
    assert result["direct"]["status"] == result["retest"]["status"] == "cancelled"


def test_size_ceiling_and_side_filter_change_actual_net_target():
    cfg = Paper349Config(
        name="小仓位",
        capital=1200,
        risk_pct=1,
        size_pct=5,
        side="short",
        target_mode="rr",
        target=2,
        modes=["direct"],
    )
    book = new_book(T, cfg.model_dump())
    book["pool"] = {"NEWUSDT": AMOUNT}
    (item,) = accept(book, [], [signal(1), signal(-1)], T + 5000)
    assert item["signal"]["side"] == "short" and book["skipped"] == 0
    row = advance(item, list(bars([RETEST, TARGET], -1)))["direct"]
    assert row["size"] == pytest.approx(60)
    assert 0 < row["risk"] < 12
    assert row["pnl"] == pytest.approx(2 * row["risk"])


def test_pause_during_scan_and_resume_does_not_admit_old_signal(database, monkeypatch):
    run_id = worker.create_run(7, Paper349Config(name="并发暂停"))["id"]
    key, last, book, _, ready = worker.load_states(T)[0]
    assert ready
    book["pool"] = {"NEWUSDT": AMOUNT}
    monkeypatch.setattr(worker, "now_ms", lambda: T + 20000)
    worker.control_run(7, run_id, "paused")
    worker.control_run(7, run_id, "running")
    worker.commit_tick(key, last, T, book, {}, [signal()])
    assert not worker.paper_report(1, user_id=7, run_id=run_id)["orders"]


@pytest.mark.asyncio
async def test_empty_system_does_not_launch_or_scan_and_legacy_record_is_retained(database, monkeypatch):
    async def no_scan(*args):
        pytest.fail("未创建模拟盘时不应扫描")

    monkeypatch.setattr(worker, "scan_candidates", no_scan)
    await worker.Paper349Runner().tick(T)
    assert worker.list_runs(1) == []
    old_book = new_book(T - STEP)
    old_book.pop("config")
    old_item = ticket(signal(), AMOUNT, T + 1)
    old_item.pop("plans")
    with worker.SessionLocal() as db:
        db.add(Paper349State(id=1, minute=T, snapshot=old_book))
        db.add(Paper349Order(symbol="NEWUSDT", confirmed_at=T, status="open", detail=old_item))
        db.commit()

    async def legacy_minutes(*args):
        return list(bars([RETEST, TARGET, WAIT, WAIT]))

    monkeypatch.setattr(worker.binance_candles, "minutes", legacy_minutes)
    await worker.Paper349Runner().tick(T + STEP)
    result = worker.paper_report(1)
    assert result["status"] == "legacy" and result["total"] == 1
    assert result["book"]["direct"]["closed"] == 1
    assert not worker.load_states(T + 2 * STEP)


def test_pool_defaults_and_normalization(database):
    payload = Paper349Config(name="默认盘")
    assert payload.min_quote_volume == THRESHOLD and payload.excluded_symbols == []
    cfg = Paper349Config(
        name="定制盘",
        min_quote_volume=50_000_000,
        excluded_symbols=[" btc ", "BTCUSDT", "Eth/USDT", "1000pepe", "币安人生usdt"],
    )
    expected = ["BTCUSDT", "ETHUSDT", "1000PEPEUSDT", "币安人生USDT"]
    assert cfg.excluded_symbols == expected
    run = worker.create_run(2, cfg)
    report = worker.paper_report(1, user_id=2, run_id=run["id"])
    assert report["threshold"] == 50_000_000
    assert report["config"]["excluded_symbols"] == expected
    for args in (
        dict(min_quote_volume=-1),
        dict(min_quote_volume=1.5),
        dict(excluded_symbols=["USDT"]),
        dict(excluded_symbols=["BTC ETH"]),
        dict(excluded_symbols=["BTC/USDC"]),
    ):
        with pytest.raises(ValueError):
            Paper349Config(name="输入异常", **args)


@pytest.mark.asyncio
async def test_custom_pools_share_scan_but_filter_separately(database, monkeypatch):
    from app.services.strategy349_market import HOUR, FOUR_HOURS

    low = worker.create_run(
        8, Paper349Config(name="低门槛", min_quote_volume=50_000_000, excluded_symbols=["BTC", "ALL"])
    )["id"]
    high = worker.create_run(
        9, Paper349Config(name="高门槛", min_quote_volume=150_000_000, excluded_symbols=["ALL", "FAIL"])
    )["id"]
    amounts = {
        "ALLUSDT": 500_000_000,
        "BTCUSDT": 200_000_000,
        "BOUNDUSDT": 150_000_000,
        "FAILUSDT": 130_000_000,
        "LOWUSDT": 80_000_000,
        "EQUALUSDT": 50_000_000,
    }
    loaded = []

    async def pool(end):
        return amounts

    async def load(client, symbol, end, days):
        loaded.append(symbol)
        if symbol == "FAILUSDT":
            raise ValueError("模拟缺口")
        return []

    async def frames(*args):
        return {HOUR: [], FOUR_HOURS: []}

    monkeypatch.setattr(worker.binance_pool, "all_at", pool)
    monkeypatch.setattr(worker.binance_candles, "load", load)
    monkeypatch.setattr(worker.binance_candles, "context", frames)
    monkeypatch.setattr(worker, "fresh_signals", lambda symbol, *args: [replace(signal(), symbol=symbol)])
    monkeypatch.setattr(worker, "now_ms", lambda: T + 1000)
    await worker.Paper349Runner().tick(T)
    assert sorted(loaded) == sorted(["BTCUSDT", "BOUNDUSDT", "FAILUSDT", "LOWUSDT"])
    left = worker.paper_report(1, user_id=8, run_id=low)
    right = worker.paper_report(1, user_id=9, run_id=high)
    assert list(left["book"]["pool"]) == ["BOUNDUSDT", "FAILUSDT", "LOWUSDT"]
    assert left["book"]["failed"] == ["FAILUSDT"]
    assert list(right["book"]["pool"]) == ["BTCUSDT"] and right["book"]["failed"] == []
    assert {o["signal"]["symbol"] for o in left["orders"]} == {"BOUNDUSDT", "LOWUSDT"}
    assert [o["signal"]["symbol"] for o in right["orders"]] == ["BTCUSDT"]
    assert set(await worker.binance_pool.at(T)) == {"ALLUSDT", "BTCUSDT", "BOUNDUSDT", "FAILUSDT"}


@pytest.mark.asyncio
async def test_raw_volume_cache_not_constrained_by_first_request(monkeypatch):
    import httpx
    from app.services import strategy349_universe as source

    calls = []
    real_client = httpx.AsyncClient

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/exchangeInfo"):
            return httpx.Response(
                200,
                json=dict(
                    symbols=[
                        dict(symbol=s, quoteAsset="USDT", contractType="PERPETUAL", status="TRADING")
                        for s in ("LOWUSDT", "EQUALUSDT", "HIGHUSDT")
                    ]
                ),
            )
        return httpx.Response(
            200,
            json=[
                dict(symbol=s, quoteVolume=v, closeTime=T)
                for s, v in [("LOWUSDT", 50_000_000), ("EQUALUSDT", THRESHOLD), ("HIGHUSDT", AMOUNT)]
            ],
        )

    monkeypatch.setattr(
        source.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler))
    )
    pool = source.BinancePool()
    assert list(await pool.at(T)) == ["HIGHUSDT"]
    assert list(await pool.all_at(T)) == ["HIGHUSDT", "EQUALUSDT", "LOWUSDT"]
    assert len(calls) == 2
    assert source.select_contracts(await pool.all_at(T), {}) == {"HIGHUSDT": AMOUNT}


def test_curve_records_net_profit_atomic_gaps_and_run_isolation(database):
    run_id = worker.create_run(1, Paper349Config(name="收益", modes=["market"]))["id"]
    other = worker.create_run(2, Paper349Config(name="另一个盘", modes=["market"]))["id"]

    def report(days=1):
        return worker.paper_report(1, user_id=1, run_id=run_id, days=days)

    def tick(n, realized, floating, delayed=False):
        data = report()
        book = data["book"]
        book["market"].update(realized=realized, floating=floating)
        book["delayed"] = ["ETHUSDT"] if delayed else []
        worker.commit_tick(run_id, data["minute"], T + n * MINUTE, book, {}, [])

    assert report()["performance"]["points"] == [(T - 1, {"market": [0, 0]})]
    tick(0, 0, 0)
    tick(1, 0, 4)
    tick(1, 10, 10)
    tick(2, 3, 0)
    tick(3, 3, 0, delayed=True)
    tick(4, 3, -2)
    tick(7, 3, 0)
    values = dict(report()["performance"]["points"])
    assert values[T + MINUTE]["market"] == [0, 4]
    assert values[T + MINUTE * 2]["market"] == [3, 3]
    assert values[T + MINUTE * 3]["market"] == [3, None]
    assert values[T + MINUTE * 4]["market"] == [3, 1]
    assert values[T + MINUTE * 5]["market"] == [None, None]
    assert values[T + MINUTE * 7]["market"] == [3, 3]
    assert worker.paper_report(1, user_id=2, run_id=run_id) is None
    assert worker.paper_report(1, user_id=2, run_id=other)["performance"]["points"] == [(T - 1, {"market": [0, 0]})]
    tick(1447, 5, 1)
    assert report()["performance"]["points"][0] == (T + MINUTE * 7, {"market": [3, 3]})
    full = report(0)["performance"]
    assert full["step"] == 2 * MINUTE
    assert dict(full["points"])[T + MINUTE * 3]["market"] == [3, None]
    assert full["points"][-1] == (T + MINUTE * 1447, {"market": [5, 6]})


def test_upgrade_curve_uses_all_exits_including_open_siblings(database):
    run_id = worker.create_run(1, Paper349Config(name="旧盘", modes=["direct", "retest"]))["id"]
    with worker.SessionLocal() as db:
        state = db.get(Paper349Run, run_id)
        book = new_book(T, state.config)
        book["direct"].update(closed=3, realized=6)
        book["retest"].update(floating=-1)
        state.snapshot, state.minute = book, T + STEP
        for i, pnl in enumerate([2, -3, 7]):
            detail = dict(
                direct=dict(status="target", fill=T, released_at=T + (i + 1) * MINUTE, pnl=pnl),
                retest=dict(status="tracking" if i == 2 else "unfilled", fill=None, released_at=T + MINUTE),
            )
            db.add(Paper349Trade(run_id=run_id, symbol=str(i), confirmed_at=T,
                                 status="open" if i == 2 else "done", detail=detail))
        db.commit()
    result = worker.paper_report(2, size=1, user_id=1, run_id=run_id)
    assert len(result["history"]) == 1
    points = result["performance"]["points"]
    assert [v["direct"] for _, v in points] == [[0, None], [2, None], [-1, None], [6, None], [6, 6]]
    assert points[-1][1]["retest"] == [0, -1]
    worker.commit_tick(run_id, T + STEP, T + STEP + MINUTE, result["book"], {}, [])
    saved = worker.paper_report(1, user_id=1, run_id=run_id)["performance"]
    assert saved["points"][:-1] == points
    assert saved["since"] == T + STEP


def test_all_strategies_reserve_one_balance_and_one_slot_per_symbol():
    cfg = Paper349Config(name="五战法", capital=1000, size_pct=40, max_positions=5)
    assert cfg.modes == ["portfolio"]
    book = new_book(T, cfg.model_dump())
    signals = [replace(signal(), symbol=f"{kind}USDT", kind=kind) for kind in "ABCDE"]
    book["pool"] = {s.symbol: AMOUNT for s in signals}
    account = book["portfolio"]
    assert list(account["strategies"]) == list("ABCDE")
    rows = accept(book, [], [signals[0], replace(signals[0], kind="B"), *signals[1:]], T)
    assert [r["plans"]["portfolio"]["cap"] for r in rows] == [400, 400, 200]
    assert account["available"] == 0 and account["reserved"] == cfg.capital
    assert account["pending"] == 3 and book["skipped"] == 3
    assert not accept(book, rows, [signals[-1]], T)
    assert "direct" not in book and "retest" not in book
    assert set(rows[0]["plans"]) == {"portfolio"}
    with pytest.raises(ValueError):
        Paper349Config(name="混用", modes=["portfolio", "direct"])


def test_portfolio_entries_share_results_and_contributions():
    cfg = Paper349Config(name="五战法", max_positions=5)
    book = new_book(T, cfg.model_dump())
    signals = [replace(signal(), symbol=f"{kind}USDT", kind=kind) for kind in "ABCDE"]
    book["pool"] = {s.symbol: AMOUNT for s in signals}
    account = book["portfolio"]
    tickets = accept(book, [], signals, T)
    assert [o["plans"]["portfolio"]["entry_mode"] for o in tickets] == [
        "direct", "retest", "retest", "direct", "market"
    ]
    assert tickets[1]["portfolio"]["status"] == "waiting"
    first = [advance(item, list(bars([RETEST]))) for item in tickets]
    worker.account_tick(book, list(zip(tickets, first)), first)
    assert account["positions"] == 3 and account["pending"] == 2
    assert account["reserved"] < 5000
    assert account["equity"] == pytest.approx(cfg.capital + sum(v["floating"] for v in account["strategies"].values()))
    finished = [advance(item, list(bars([RETEST, RETEST, TARGET]))[1:]) for item in first]
    worker.account_tick(book, list(zip(first, finished)), finished)
    assert account["closed"] == 5
    assert all(v["closed"] == 1 and not v["positions"] for v in account["strategies"].values())
    assert account["equity"] == pytest.approx(cfg.capital + sum(v["realized"] for v in account["strategies"].values()))
    assert account["available"] == account["equity"] and account["reserved"] == 0


def test_collision_scoped_to_portfolio_and_legacy():
    scan = dict(pool={"NEWUSDT": AMOUNT})
    candidates = [signal(), replace(signal(), kind="B"), replace(signal(-1), kind="C")]
    for cfg, kind in [
        (Paper349Config(name="默认"), "B"),
        (Paper349Config(name="只空", side="short"), "C"),
        (Paper349Config(name="旧盘", modes=["direct"]), "D"),
    ]:
        book = new_book(T, cfg.model_dump())
        assert [s.kind for s in worker.apply_scan(book, scan, candidates)] == [kind]


def test_multiple_portfolios_pause_clock_and_curve_isolation(database, monkeypatch):
    a = worker.create_run(3, Paper349Config(name="早盘"))["id"]
    monkeypatch.setattr(worker, "now_ms", lambda: T + MINUTE)
    b = worker.create_run(3, Paper349Config(name="晚盘", capital=3000, entry_mode="market"))["id"]
    old = worker.paper_report(1, user_id=3, run_id=a)["book"]
    old["pool"] = {"NEWUSDT": AMOUNT}
    worker.control_run(3, a, "paused")
    monkeypatch.setattr(worker, "now_ms", lambda: T + 3 * MINUTE)
    assert worker.list_runs(3)[1]["running_ms"] == MINUTE + 1
    worker.control_run(3, a, "running")
    worker.commit_tick(a, 0, T + 2 * MINUTE, old, {}, [signal()])
    monkeypatch.setattr(worker, "now_ms", lambda: T + 4 * MINUTE)
    runs = worker.list_runs(3)
    assert [r["running_ms"] for r in runs] == [3 * MINUTE, 2 * MINUTE + 1]
    assert [r["equity"] for r in runs] == [{"portfolio": 3000}, {"portfolio": 10000}]
    assert not worker.paper_report(1, user_id=3, run_id=a)["orders"]
    late = worker.paper_report(1, user_id=3, run_id=b)
    assert late["performance"]["points"] == [(T + MINUTE, {"portfolio": [0, 0]})]
    assert all(s["entry_mode"] == "market" for s in late["book"]["portfolio"]["strategies"].values())


@pytest.mark.parametrize("kind", ["B", "C"])
def test_range_signals_can_confirm_without_a_trending_market(monkeypatch, kind):
    from app.services import strategy349_paper as paper

    series = [Candle(T - i * STEP, 100, 101, 99, 100, 10) for i in range(60, 1, -1)]
    series.append(Candle(T - STEP, 100, 100.5, 99.5, 100.25, 10))
    candidate = replace(signal(), kind=kind, status="waiting", confirmed_at=None)
    monkeypatch.setattr(paper, "setup_groups", lambda *a, **kw: {"ABC": [(len(series) - 2, candidate)]})
    monkeypatch.setattr(paper.EntryContext, "adx_at", lambda *a: 15)
    confirmed = paper.fresh_signals("NEWUSDT", series, None, None)
    assert [(s.kind, s.confirmed_at) for s in confirmed] == [(kind, T)]
    monkeypatch.setattr(paper.EntryContext, "adx_at", lambda *a: 30)
    assert not paper.fresh_signals("NEWUSDT", series, None, None)


def test_uncapped_risk_reserves_only_expected_cash_and_keeps_old_limits():
    cfg = Paper349Config(name="默认", capital=10000, entry_mode="direct")
    assert cfg.risk_pct == 0.1 and cfg.size_pct is None
    a, b = signal(), replace(signal(), symbol="BUSDT")
    book = new_book(T, cfg.model_dump())
    book["pool"] = {s.symbol: AMOUNT for s in [a, b]}
    first, second = accept(book, [], [a, b], T)
    row = advance(first, list(bars([RETEST])))["portfolio"]
    assert row["risk"] == pytest.approx(10)
    assert first["plans"]["portfolio"]["cap"] == pytest.approx(row["size"])
    assert second["plans"]["portfolio"]["cap"] == pytest.approx(row["size"])
    assert book["portfolio"]["reserved"] == pytest.approx(2 * row["size"])
    assert book["portfolio"]["available"] == pytest.approx(10000 - 2 * row["size"])

    for size_pct, expected in [(None, 10000), (10, 1000)]:
        cfg = Paper349Config(name="大预算", risk_pct=12.5, size_pct=size_pct, entry_mode="direct")
        book = new_book(T, cfg.model_dump())
        book["pool"] = {"NEWUSDT": AMOUNT}
        item, = accept(book, [], [a], T)
        assert item["plans"]["portfolio"]["budget"] == 1250
        assert advance(item, list(bars([RETEST])))["portfolio"]["size"] == pytest.approx(expected)
        assert book["portfolio"]["available"] == pytest.approx(10000 - expected)
    for invalid in [None, 0, -1, float("nan"), float("inf")]:
        with pytest.raises(ValueError):
            Paper349Config(name="无效", risk_pct=invalid)


def test_market_gap_respects_reservation_and_recalculates_risk():
    cfg = Paper349Config(name="市价", risk_pct=0.1, entry_mode="market")
    book = new_book(T, cfg.model_dump())
    book["pool"] = {"NEWUSDT": AMOUNT}
    item, = accept(book, [], [replace(signal(), confirmation_price=100.4)], T)
    cap = item["plans"]["portfolio"]["cap"]
    for price in (100.1, 101):
        row = advance(item, list(bars([(price, 101.1, 99.9, 100)])))["portfolio"]
        assert row["size"] <= cap
        assert row["risk"] <= 10.00001
        if price > 100.4:
            assert row["size"] < cap
        else:
            assert row["size"] == pytest.approx(cap)


def test_screen_counts_real_confirmation_window_and_reason(monkeypatch):
    from app.services import strategy349_paper as paper

    series = [Candle(T - i * STEP, 100, 101, 99, 100, 10) for i in range(60, 1, -1)]
    series.append(Candle(T - STEP, 100, 100.5, 99.5, 100, 10))
    candidate = replace(signal(), kind="C", status="waiting", confirmed_at=None)
    groups = {
        "ABC": [(len(series) - 2, candidate)],
        "D": [(len(series) - 6, replace(candidate, kind="D", formed_at=T - 5 * STEP))],
    }
    monkeypatch.setattr(paper, "setup_groups", lambda *args, **kwargs: groups)
    for adx in [31.9, 16.4]:
        monkeypatch.setattr(paper.EntryContext, "adx_at", lambda *args: adx)
        rows = []
        assert paper.fresh_signals("NEWUSDT", series, None, None, rows) == []
        row, = rows
        assert row["expires"] == T + 2 * STEP and row["trigger"] == 100
        if adx > 20:
            assert row["status"] == "filtered" and "31.90" in row["reason"] and "< 20" in row["reason"]
        else:
            assert row["status"] == "waiting" and "高于 100" in row["reason"]
    series[-1] = series[-1]._replace(close=100.25)
    rows = []
    confirmed = paper.fresh_signals("NEWUSDT", series, None, None, rows)
    assert len(confirmed) == 1 and rows[0]["status"] == "confirmed"
    assert candidate.confirmed_at is None


def test_screen_scoped_results_and_persisted_decisions(database, monkeypatch):
    run_id = worker.create_run(1, Paper349Config(name="主盘", risk_pct=8))["id"]
    book = worker.paper_report(1, user_id=1, run_id=run_id)["book"]
    other = new_book(T, Paper349Config(name="只空", side="short", excluded_symbols=["B"]).model_dump())
    first, duplicate, second = signal(), replace(signal(), kind="E"), replace(signal(), symbol="BUSDT")
    signals = [first, duplicate, second]
    scan = dict(pool={"NEWUSDT": AMOUNT, "BUSDT": AMOUNT, "FAILUSDT": AMOUNT}, scan_at=T,
                failed=["FAILUSDT"], failure_reasons={"FAILUSDT": "行情超时"}, screen_rows={})
    for s in signals:
        scan["screen_rows"].setdefault(s.symbol, []).append(dict(
            symbol=s.symbol, status="confirmed", side=s.side, kind=s.kind, formed_at=s.formed_at
        ))
    selected = worker.apply_scan(book, scan, signals)
    assert not worker.apply_scan(other, scan, signals)
    assert len(other["screening"]) == 2
    assert all(r["reason"] == "本盘仅做空" for r in other["screening"])
    assert "screen_rows" not in book and "screen_rows" not in other
    monkeypatch.setattr(worker, "now_ms", lambda: T + 1000)
    worker.commit_tick(run_id, 0, T, book, {}, selected)
    saved = worker.paper_report(1, user_id=1, run_id=run_id)
    accepted, conflict, insufficient = saved["book"]["screening"]
    assert accepted["status"] == "accepted" and len(saved["orders"]) == 1
    assert "优先选择 D" in conflict["reason"]
    assert insufficient["status"] == "filtered" and "可用资金" in insufficient["reason"]
    assert scan["screen_rows"]["NEWUSDT"][0]["status"] == "confirmed"
    assert saved["book"]["failure_reasons"] == {"FAILUSDT": "行情超时"}
    worker.apply_scan(book, dict(pool={}, scan_at=T + STEP, scan_error="超时"), [])
    assert book["screening"] == [] and book["failure_reasons"] == {}
