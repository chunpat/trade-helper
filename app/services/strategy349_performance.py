"""349 模拟盘收益序列。金额顺序为已实现净收益、含浮动净收益。"""

from collections import defaultdict
from math import ceil

from sqlalchemy import func

from app.models.strategy349_paper import Paper349Point
from app.services.strategy349_minutes import MINUTE
from app.services.strategy349_paper import ARMS


def amounts(book):
    result = {}
    for mode in book.get("config", {}).get("modes", ARMS):
        account = book[mode]
        closed = account["realized"]
        result[mode] = [closed, None if book.get("delayed") else closed + account["floating"]]
    return result


def initial_points(state, orders):
    """旧盘按各模式实际退出时间还原已实现收益，包括尚有其他模式未结束的信号。"""
    book = state.snapshot
    since = book["since"]
    modes = book.get("config", {}).get("modes", ARMS)
    if state.minute <= since:
        return {since: amounts(book)}

    events = defaultdict(lambda: defaultdict(float))
    if any(book[m]["closed"] for m in modes):
        for order in orders.yield_per(200):
            for mode in modes:
                leg = order.detail.get(mode, {})
                end = leg.get("released_at")
                if end and since < end < state.minute and leg.get("fill") is not None and leg.get("pnl") is not None:
                    events[end][mode] += leg["pnl"]
    totals = {m: 0.0 for m in modes}
    points = {since: {m: [0.0, None] for m in modes}}
    for end, changes in sorted(events.items()):
        for mode, pnl in changes.items():
            totals[mode] += pnl
        points[end] = {m: [totals[m], None] for m in modes}
    points[state.minute] = amounts(book)
    return points


def record_performance(db, run_id, state, book, minute, orders):
    """与订单在同一事务中记账。连续不变的分钟只写首点，查询时按阶梯线展示。"""
    since = book["since"]
    if minute <= since:
        return
    points = {}
    if "curve_since" not in state.snapshot:
        points = initial_points(state, orders)
        book["curve_since"] = max(since, state.minute)
    previous = max(state.minute, since)
    gap = minute > previous + MINUTE
    boundaries = set()
    current = amounts(book)
    if gap:
        # 断线期间没有逐分钟权益，不能用恢复后的价格回填。
        points[previous + MINUTE] = {m: [None, None] for m in current}
        boundaries.update([previous + MINUTE, minute])
    if bool(book.get("delayed")) != bool(state.snapshot.get("delayed")):
        boundaries.add(minute)
    if gap or current != amounts(state.snapshot):
        points[minute] = current
    db.add_all(
        Paper349Point(run_id=run_id, minute=t, amounts=v, boundary=t in boundaries)
        for t, v in points.items()
    )


def performance(db, run_id, state, orders, days):
    book = state.snapshot
    end = max(book["since"], state.minute)
    start = max(book["since"], end - days * 1440 * MINUTE) if days else book["since"]
    step = max(1, ceil((end - start) / (1440 * MINUTE))) * MINUTE
    if "curve_since" not in book:
        points = initial_points(state, orders)
        first = max(t for t in points if t <= start)
        buckets = {(t - start) // step: (t, v) for t, v in points.items() if t > start}
        points = {start: points[first], **dict(buckets.values())}
    else:
        model = Paper349Point
        query = db.query(model).filter_by(run_id=run_id)
        first = query.filter(model.minute <= start).order_by(model.minute.desc()).first()
        points = {start: first.amounts} if first else {}
        window = query.filter(model.minute > start, model.minute <= end)
        if step > MINUTE:
            # 长区间按时间分桶，读取每桶最后一次变化；无变化的区间沿用上一值。
            times = window.with_entities(func.max(model.minute)).group_by(func.floor((model.minute - start) / step))
            # 即使一次掉线和恢复都在同一桶内，也保留断点。
            window = window.filter(model.minute.in_(times) | model.boundary.is_(True))
        points.update((p.minute, p.amounts) for p in window.order_by(model.minute))
    points[end] = amounts(book)
    return dict(
        points=list(points.items()),
        step=step,
        since=book.get("curve_since", end),
    )
