"""模拟盘按每次五分钟收盘记录筛选结果，直接使用战法的实际判定和成交约束。"""

from app.services.strategy349 import ORIGINAL, confirmed_open, entry_metrics
from app.services.strategy349_breadth import market_variants
from app.services.strategy349_entry import atr_levels, regime_rejection
from app.services.strategy349_market import STEP
from app.services.strategy349_trend import prior_atr


def price_filter(signal):
    levels = entry_metrics(signal, signal.checked_price)
    label = {"trigger": "突破位", "close": "确认收盘", "open": "开盘"}[signal.checked_stage]
    if signal.blocked == "ratio":
        reason = f"扣费后盈亏比 {levels['net_rr']:.3f}，要求 ≥ 1"
    elif signal.blocked == "cost":
        reason = f"扣费后目标收益 {levels['reward_pct']:.4f}%，未覆盖成本"
    else:
        reason = f"扣费后目标收益 {levels['reward_pct']:.4f}%，要求 ≥ 0.28%"
    return f"{label} {signal.checked_price:.8g}，{reason}"


def confirmation_result(row, signal, end):
    if signal.confirmed_at and signal.confirmed_at < end:
        row.update(status="previous", stage="确认", reason="此前已突破确认，本轮不重复入场")
        row["confirmed_at"] = signal.confirmed_at
    elif signal.status == "confirmed" and signal.confirmed_at == end:
        row.update(status="confirmed", stage="确认", reason="已突破，待账户检查")
    elif signal.status == "waiting":
        direction = "高于" if signal.side == "long" else "低于"
        row.update(status="waiting", stage="确认", reason=f"等待 5 分钟收盘价{direction} {signal.trigger:.8g}")
    elif signal.status == "filtered":
        row.update(stage="成本与空间", reason=price_filter(signal))
    elif signal.status == "invalid":
        row.update(stage="确认", reason=f"突破前先触及止损位 {signal.stop:.8g}")
    elif signal.status == "missed":
        row.update(stage="确认", reason=f"突破前已触及目标位 {signal.target:.8g}")
    else:
        row.update(stage="确认", reason=f"{ORIGINAL.wait_bars} 根 5 分钟线内未收盘突破，形态到期")


def screen(context, trend, market, groups, rows):
    """D、E 会多回看六根来寻找突破，面板只统计仍在本轮确认窗口内的形态。"""
    bars = context.bars
    end = bars[-1].time + STEP
    combined = []
    by_key = {}
    for entries in groups.values():
        for i, signal in entries:
            expires = signal.formed_at + ORIGINAL.wait_bars * STEP
            if not signal.formed_at < end <= expires:
                continue
            row = dict(
                symbol=signal.symbol, kind=signal.kind, side=signal.side, formed_at=signal.formed_at,
                expires=expires, trigger=signal.trigger, close=bars[-1].close, pattern=signal.reason,
                stop=signal.stop, target=signal.target, status="filtered",
            )
            rows.append(row)
            reason = regime_rejection(context, trend, ORIGINAL, i, signal)
            if reason:
                row.update(stage="趋势与区间", reason=reason)
                continue
            adjusted = atr_levels(bars, ORIGINAL, i, signal)
            if adjusted is None:
                row.update(stage="波动空间", reason=f"ATR {prior_atr(bars, i):.8g}，无法生成有效的止损或止盈价")
                continue
            row.update(stop=adjusted.stop, target=adjusted.target)
            by_key[i, signal.kind, signal.side] = row
            combined.append((i, adjusted))

    rejected = {}
    market_results = market_variants(bars, combined, market, rejected)
    candidates = market_results.get("selective", [])
    candidates.extend((i, s) for i, s in combined if s.kind in ("B", "C"))
    confirmed = []
    for i, signal in candidates:
        row = by_key.pop((i, signal.kind, signal.side))
        confirmed_open(signal, bars[i + 1 :], "space", ORIGINAL)
        confirmation_result(row, signal, end)
        if row["status"] == "confirmed":
            confirmed.append(signal)
    for key, row in by_key.items():
        row.update(stage="市场环境", reason=rejected.get(key, "市场方向基准数据不完整"))
    return confirmed


def account_screen(book, scan, selected):
    """每个盘复制自己的诊断，隔离多盘合并扫描时的合约、方向和同币优先级。"""
    config = book["config"]
    rows = []
    for symbol in book["pool"]:
        for source in scan.get("screen_rows", {}).get(symbol, []):
            row = source.copy()
            rows.append(row)
            if row["status"] not in ("waiting", "confirmed"):
                continue
            winner = selected.get(symbol)
            reason = None
            if "portfolio" not in book and row["kind"] in ("B", "C"):
                reason = "旧版对照盘只接收 A、D、E 三种顺势战法"
            elif config.get("side", "both") not in ("both", row["side"]):
                reason = "本盘仅做多" if config["side"] == "long" else "本盘仅做空"
            elif row["status"] == "confirmed" and winner and (
                winner.kind, winner.side, winner.formed_at
            ) != (row["kind"], row["side"], row["formed_at"]):
                reason = f"同币本轮优先选择 {winner.kind} 战法，不重复开仓"
            if reason:
                row.update(status="filtered", stage="账户规则", reason=reason)
    return rows


def account_decision(book, symbol, status, reason):
    for row in book.get("screening", []):
        if row["symbol"] == symbol and row["status"] == "confirmed":
            row.update(status=status, stage="账户规则", reason=reason)
