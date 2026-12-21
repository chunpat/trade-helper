"""349 模拟盘的只读行情采集、分钟调度与原子记账。"""

import asyncio
import logging
import time

import httpx

from app.core.database import SessionLocal
from app.models.strategy349_paper import Paper349Order, Paper349State, Paper349Run, Paper349Trade
from app.services.strategy349_breadth import MarketBreadth
from app.services.strategy349_market import STEP, binance_candles
from app.services.strategy349_minutes import MINUTE
from app.services.strategy349_paper import (
    CAPITAL,
    LIFETIME,
    SIZE,
    accept,
    account_tick,
    active,
    advance,
    fresh_signals,
    new_book,
)
from app.services.strategy349_performance import performance, record_performance
from app.services.strategy349_screening import account_decision, account_screen
from app.services.strategy349_trend import Alignment
from app.services.strategy349_universe import THRESHOLD, binance_pool, select_contracts

logger = logging.getLogger(__name__)


def now_ms():
    return int(time.time() * 1000)


def describe(state):
    if isinstance(state, Paper349State):
        return dict(
            id=0,
            status="legacy",
            config=dict(name="原共享盘 · 只读", capital=CAPITAL, modes=["direct", "retest"]),
        )
    config = {"min_quote_volume": THRESHOLD, "excluded_symbols": [], **state.config}
    return dict(id=state.id, status=state.status, config=config)


def running_ms(row, now):
    """统计接收信号的启用时长，扣除暂停时间，不按交易次数推算。"""
    if "portfolio" not in row.snapshot:
        return None
    end = now if row.status == "running" else row.changed_at
    return max(0, end - row.snapshot["since"] - row.snapshot.get("paused_ms", 0))


def list_runs(user_id):
    now = now_ms()
    with SessionLocal() as db:
        available = db.query(Paper349Run).filter_by(user_id=user_id).order_by(Paper349Run.id.desc()).all()
        old = db.get(Paper349State, 1)
        if old:
            available.append(old)
        return [
            dict(
                describe(row),
                minute=row.minute,
                since=row.snapshot["since"],
                running_ms=running_ms(row, now),
                positions=row.snapshot.get("portfolio", {}).get("positions"),
                closed=row.snapshot.get("portfolio", {}).get("closed"),
                drawdown=row.snapshot.get("portfolio", {}).get("drawdown"),
                attempts=row.snapshot["attempts"],
                equity={a: row.snapshot[a]["equity"] for a in describe(row)["config"]["modes"]},
            )
            for row in available
        ]


def create_run(user_id, payload):
    config = payload.model_dump()
    started = now_ms()
    with SessionLocal() as db:
        state = Paper349Run(
            user_id=user_id,
            status="running",
            config=config,
            changed_at=started,
            minute=0,
            snapshot=new_book(started, config),
        )
        db.add(state)
        db.commit()
        return describe(state)


def control_run(user_id, run_id, status):
    with SessionLocal() as db:
        state = db.query(Paper349Run).filter_by(id=run_id, user_id=user_id).with_for_update().first()
        if not state:
            return None
        if state.status != status:
            changed = now_ms()
            if status == "running" and "portfolio" in state.snapshot:
                paused = state.snapshot.get("paused_ms", 0) + max(0, changed - state.changed_at)
                state.snapshot = dict(state.snapshot, paused_ms=paused)
            state.status = status
            state.changed_at = changed
            db.commit()
        return describe(state)


def order_query(db, run_id):
    if not run_id:
        return db.query(Paper349Order)
    return db.query(Paper349Trade).filter_by(run_id=run_id)


def load_states(minute):
    """只有启动过的盘才参与。暂停盘和旧版共享盘只处理存量订单。"""
    with SessionLocal() as db:
        unfinished = db.query(Paper349Trade.run_id).filter_by(status="open")
        states = (
            db.query(Paper349Run)
            .filter(
                Paper349Run.minute < minute,
                (Paper349Run.status == "running") | Paper349Run.id.in_(unfinished),
            )
            .all()
        )
        old = db.get(Paper349State, 1)
        if old and old.minute < minute and db.query(Paper349Order.id).filter_by(status="open").first():
            states.append(old)
        result = []
        for row in states:
            key = row.id if isinstance(row, Paper349Run) else 0
            orders = {o.id: o.detail for o in order_query(db, key).filter_by(status="open").all()}
            ready = bool(key and row.status == "running" and row.changed_at < minute)
            result.append((key, row.minute, row.snapshot, orders, ready))
        return result


def commit_tick(run_id, previous, minute, book, updates, signals):
    # 网络请求期间不持锁。落账前复核进度、暂停和恢复时间，避免迟到信号。
    with SessionLocal() as db:
        model = Paper349Run if run_id else Paper349State
        state = db.query(model).filter_by(id=run_id or 1).with_for_update().first()
        if state is None or state.minute != previous or minute <= previous:
            return
        # 网络请求期间可能发生暂停再恢复，以持锁后读到的累计暂停时间为准。
        if "portfolio" in book:
            book["paused_ms"] = state.snapshot.get("paused_ms", 0)
        record_performance(db, run_id, state, book, minute, order_query(db, run_id))
        current = []
        for key, item in updates.items():
            opened = active(item)
            if opened:
                current.append(item)
            order_query(db, run_id).filter_by(id=key).update(
                {"status": "open" if opened else "done", "detail": item}, synchronize_session=False
            )
        observed = now_ms()
        if signals and observed >= minute + STEP:
            book["scan_error"] = "扫描跨过下一根 5 分钟收盘，未追补开仓"
            for signal in signals:
                account_decision(book, signal.symbol, "filtered", book["scan_error"])
            signals = []
        if signals and run_id and (state.status != "running" or state.changed_at >= minute):
            for signal in signals:
                account_decision(book, signal.symbol, "filtered", "扫描期间暂停或重启，本轮不接收新信号")
            signals = []
        if signals and run_id:
            for item in accept(book, current, signals, observed):
                sig = item["signal"]
                db.add(
                    Paper349Trade(
                        run_id=run_id,
                        symbol=sig["symbol"],
                        confirmed_at=sig["confirmed_at"],
                        status="open",
                        detail=item,
                    )
                )
        state.minute, state.snapshot = minute, book
        db.commit()


def paper_report(page: int, size: int = 30, *, user_id=None, run_id=0, days=1):
    with SessionLocal() as db:
        if run_id:
            state = db.query(Paper349Run).filter_by(id=run_id, user_id=user_id).first()
            if state is None:
                return None
        else:
            state = db.get(Paper349State, 1)
        result = dict(
            capital=CAPITAL, size=SIZE, threshold=THRESHOLD, minute=None, book=None, orders=[], history=[]
        )
        if not state:
            return result

        def rows(query):
            return [{k: v for k, v in o.detail.items() if k != "candles"} for o in query.all()]

        model = Paper349Trade if run_id else Paper349Order
        query = order_query(db, run_id).order_by(model.id.desc())
        done = query.filter_by(status="done")
        meta = describe(state)
        return dict(
            result,
            **meta,
            capital=meta["config"]["capital"],
            size=None if run_id else SIZE,
            threshold=meta["config"].get("min_quote_volume", THRESHOLD),
            minute=state.minute,
            book=state.snapshot,
            performance=performance(db, run_id, state, order_query(db, run_id), days),
            orders=rows(query.filter_by(status="open")),
            history=rows(done.offset((page - 1) * size).limit(size)),
            total=done.count(),
            page_size=size
        )


async def scan_candidates(client, end, book, configs=None):
    # 16 币只用于市场方向基准，所有达标永续均独立识别五种战法。
    # 多盘取并集只扫描一次，不能用高门槛盘缩小其他盘的候选范围。
    all_amounts = await binance_pool.all_at(end)
    wanted = set()
    for config in configs or [book.get("config", {})]:
        wanted.update(select_contracts(all_amounts, config))
    amounts = {s: v for s, v in all_amounts.items() if s in wanted}
    book.update(pool=amounts, scan_at=end, failed=[], scan_error=None, screen_rows={}, failure_reasons={})
    feed = binance_candles
    if not amounts:
        return []

    async def alignment(symbol):
        frames = await feed.context(client, symbol, end, 0)
        if len(frames) != 2:
            raise ValueError("缺少 1H / 4H 数据")
        return Alignment(frames)

    benchmarks = await asyncio.gather(*(alignment(symbol) for symbol in feed.symbols), return_exceptions=True)
    if any(isinstance(t, BaseException) for t in benchmarks):
        book["scan_error"] = "市场方向基准缺失，已暂停本轮新增信号"
        return []
    references = dict(zip(feed.symbols, benchmarks))
    market = MarketBreadth(benchmarks)

    async def inspect(symbol):
        stage = "5 分钟 K 线"
        try:
            bars = await feed.load(client, symbol, end, 1)
            stage = "1H / 4H 趋势行情"
            trend = references.get(symbol) or await alignment(symbol)
            stage = "形态计算"
            rows = []
            signals = fresh_signals(symbol, bars, trend, market, rows)
            book["screen_rows"][symbol] = rows
            return signals
        except Exception as exc:
            book["failed"].append(symbol)
            if isinstance(exc, httpx.HTTPStatusError):
                reason = f"币安返回 HTTP {exc.response.status_code}"
            elif isinstance(exc, httpx.TimeoutException):
                reason = "行情请求超时"
            else:
                reason = "数据缺失或不连续" if stage != "形态计算" else "指标计算异常"
            book["failure_reasons"][symbol] = f"{stage} · {reason}"
            logger.warning("349 模拟盘跳过数据不足的合约 %s", symbol, exc_info=True)
            return None

    # 低门槛的冷启动可能需要大量 K 线。先完成高成交额合约，超时只剔除未完成部分。
    slots = asyncio.Semaphore(12)

    async def bounded(symbol):
        async with slots:
            return await inspect(symbol)

    tasks = {s: asyncio.create_task(bounded(s)) for s in amounts}
    try:
        done, pending = await asyncio.wait(tasks.values(), timeout=200)
        for symbol, task in tasks.items():
            if task in pending:
                book["failed"].append(symbol)
                book["failure_reasons"][symbol] = "本轮扫描超过 200 秒，未完成检查"
        return [s for t in tasks.values() if t in done for s in (t.result() or [])]
    finally:
        for task in tasks.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)


def apply_scan(book, scan, signals):
    """只把本盘达标的合约、故障和机会写入快照。已有订单单独推进。"""
    pool = select_contracts(scan["pool"], book["config"])
    book.update(
        scan_at=scan.get("scan_at"), scan_error=scan.get("scan_error"), pool=pool,
        failed=[s for s in scan.get("failed", []) if s in pool],
        failure_reasons={s: v for s, v in scan.get("failure_reasons", {}).items() if s in pool},
    )
    # 同币同一轮只交给一个战法。先过滤方向，再按形成时间、战法代码选取。
    portfolio = "portfolio" in book
    side = book["config"].get("side", "both")
    selected = {}
    for signal in signals:
        if signal.symbol not in pool:
            continue
        if portfolio:
            if side not in ("both", signal.side):
                continue
            prior = selected.get(signal.symbol)
            if prior and (prior.formed_at, prior.kind) <= (signal.formed_at, signal.kind):
                continue
            selected[signal.symbol] = signal
        elif signal.kind in ("A", "D", "E"):
            selected.setdefault(signal.symbol, signal)
    book["screening"] = account_screen(book, scan, selected)
    return [selected[symbol] for symbol in pool if symbol in selected]


async def settle(client, minute, book, orders, cache):
    book["delayed"] = []

    async def read(item):
        start = item["start"] + len(item["candles"]) * MINUTE
        end = min(minute, item["start"] + LIFETIME * MINUTE)
        if start >= end:
            return item
        symbol = item["signal"]["symbol"]
        try:
            key = (symbol, start, end)
            if key not in cache:
                cache[key] = asyncio.create_task(binance_candles.minutes(client, symbol, start, end))
            bars = await cache[key]
            return advance(item, bars)
        except Exception:
            logger.warning("349 模拟盘等待补齐 %s 分钟线", symbol, exc_info=True)
            book["delayed"].append(symbol)
            return item

    updated = dict(zip(orders, await asyncio.gather(*(read(o) for o in orders.values()))))
    account_tick(book, [(old, updated[key]) for key, old in orders.items()], updated.values())
    return updated


class Paper349Runner:
    def __init__(self):
        self.task = None

    def start(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.run())

    def stop(self):
        if self.task:
            self.task.cancel()

    async def tick(self, minute):
        states = await asyncio.to_thread(load_states, minute)
        if not states:
            return
        scan = {}
        signals = []
        async with httpx.AsyncClient(timeout=8) as client:
            # 多个用户、参数和入场模式共享市场扫描和相同区间的原始行情。
            cache = {}
            configs = [book["config"] for _, _, book, _, ready in states if ready]
            if minute % STEP == 0 and configs:
                try:
                    signals = await asyncio.wait_for(scan_candidates(client, minute, scan, configs), 240)
                except Exception:
                    logger.warning("349 模拟盘机会扫描不可用", exc_info=True)
                    scan.update(
                        pool={}, scan_at=minute, failed=[], scan_error="币安行情不可用，暂停本轮新增信号"
                    )
            for key, previous, book, orders, ready in states:
                try:
                    updated = await settle(client, minute, book, orders, cache)
                    eligible = apply_scan(book, scan, signals) if ready and scan else []
                    await asyncio.to_thread(commit_tick, key, previous, minute, book, updated, eligible)
                except Exception:
                    logger.exception("349 模拟盘 %s 本轮记账失败", key)

    async def run(self):
        while True:
            # 收盘后等待五秒。掉线期间仅补已有订单，不回填当时未观察的机会。
            minute = (now_ms() - 5000) // MINUTE * MINUTE
            try:
                await self.tick(minute)
            except Exception:
                logger.exception("349 模拟盘本分钟未完成，下轮重试")
            await asyncio.sleep(max(1, (minute + MINUTE + 5000 - now_ms()) / 1000))


paper349_runner = Paper349Runner()
