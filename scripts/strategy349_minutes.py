"""用币安 USDT 永续 1 分钟归档复核 349。运行 python -m scripts.strategy349_minutes --help。"""

import argparse
import csv
import hashlib
import io
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from itertools import chain
from pathlib import Path

import httpx

from app.services.strategy349 import PERIODS
from app.services.strategy349_breadth import MarketBreadth
from app.services.strategy349_market import BASES, FOUR_HOURS, HOUR, STEP, WARMUP, parse_rows
from app.services.strategy349_minutes import EXPERIMENTS, MINUTE, MODES, run_symbol
from app.services.strategy349_trend import Alignment, aggregate

DAY = timedelta(days=1)
PREHEAT_DAYS = 6  # 为 4H 趋势和上一小时市场广度预热。


def midnight(d: date) -> int:
    return int(datetime.combine(d, datetime.min.time(), tzinfo=timezone.utc).timestamp() * 1000)


def chunks(start: date, end: date):
    current = start.replace(day=1)
    while current < end:
        following = (current + 32 * DAY).replace(day=1)
        if following <= end:
            yield current.strftime("%Y-%m"), current, following
            current = following
        else:
            current = max(start, current)
            while current < end:
                yield current.isoformat(), current, current + DAY
                current += DAY


def fetch(client, cache, symbol, label):
    name = f"{symbol}-1m-{label}.zip"
    path = cache / name
    check = cache / (name + ".CHECKSUM")
    group = "monthly" if len(label) == 7 else "daily"
    url = f"https://data.binance.vision/data/futures/um/{group}/klines/{symbol}/1m/{name}"
    for attempt in range(4):
        try:
            sha = (
                check.read_text() if check.exists() else client.get(url + ".CHECKSUM").raise_for_status().text
            ).split()[0]
            data = path.read_bytes() if path.exists() else client.get(url).raise_for_status().content
            if hashlib.sha256(data).hexdigest() != sha:
                path.unlink(missing_ok=True)
                check.unlink(missing_ok=True)
                raise ValueError(f"{name} 校验失败")
            if not path.exists():
                path.write_bytes(data)
            if not check.exists():
                check.write_text(f"{sha}  {name}\n")
            return sha + "  " + name
        except (httpx.HTTPError, ValueError, IndexError):
            if attempt == 3:
                raise
            time.sleep(1 + attempt)


def download(cache, symbols, parts):
    cache.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=30, follow_redirects=True) as client, ThreadPoolExecutor(8) as pool:
        tasks = [pool.submit(fetch, client, cache, sym, label) for sym in symbols for label, _, _ in parts]
        hashes = []
        for task in tasks:
            hashes.append(task.result())
            if len(hashes) % len(parts) == 0:
                print(f"已校验 {len(hashes)}/{len(tasks)}", flush=True)
        return hashes


def read_bars(cache, symbol, parts, start, end):
    result = []
    for label, left, right in parts:
        path = cache / f"{symbol}-1m-{label}.zip"
        with zipfile.ZipFile(path) as archive:
            (member,) = archive.namelist()
            with archive.open(member) as raw:
                rows = csv.reader(io.TextIOWrapper(raw))
                first = next(rows)
                if first[0] != "open_time":
                    rows = chain([first], rows)
                a, b = max(start, midnight(left)), min(end, midnight(right))
                result.extend(parse_rows(rows, b, (b - a) // MINUTE, "binance", MINUTE))
    if len(result) != (end - start) // MINUTE or any(
        c.time != start + i * MINUTE for i, c in enumerate(result)
    ):
        raise ValueError(f"{symbol} 分钟线不连续")
    return result


def prepare(args):
    cache, sym, parts, start, end = args
    bars = read_bars(cache, sym, parts, start, end)
    return Alignment({k: aggregate(bars, k // MINUTE, step=MINUTE) for k in (HOUR, FOUR_HOURS)})


FIELDS = "symbol period group side mode method kind formed confirmed posted_price fill entry exit_time exit_price status net trigger stop target".split()


def replay_one(args):
    spec, trends, output, periods = args
    cache, symbol, parts, start, end = spec
    bars = read_bars(cache, symbol, parts, start, end)
    start += PREHEAT_DAYS * 1440 * MINUTE
    bars = bars[(start - WARMUP * STEP - bars[0].time) // MINUTE :]
    market = MarketBreadth(trends.values())
    with (output / (symbol + ".csv")).open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(FIELDS)
        for label, group, side, mode, method, orders in run_symbol(
            symbol, bars, start, periods, trends[symbol], market, trends["BTCUSDT"]
        ):
            for order in orders:
                writer.writerow(
                    [
                        symbol,
                        label,
                        group,
                        side,
                        mode,
                        method,
                        order.kind,
                        order.formed_at,
                        order.confirmed_at,
                        order.limit_price,
                        order.fill_bar,
                        order.entry,
                        order.exit_at,
                        order.exit_price,
                        order.status,
                        order.net_pct,
                        order.trigger,
                        order.stop,
                        order.target,
                    ]
                )
    return symbol


def summarize(folder, stop, days):
    """较短窗口沿用完整回放的占仓状态，按形态收盘时间截取。"""
    import pandas as pd

    records = pd.concat([pd.read_csv(folder / f"{b}USDT.csv") for b in BASES], ignore_index=True)
    fields = ["period", "side", "mode", "method"]
    grid = pd.MultiIndex.from_product(
        [[int(k) for k in PERIODS], ["long", "short"], MODES, EXPERIMENTS], names=fields
    )
    records["expired"] = records.status == "unfilled"
    records["rejected"] = records.status == "rejected"
    records["cancelled"] = records.status == "cancelled"
    records["pending"] = records.status == "pending"
    records["tracking"] = records.status == "tracking"
    records["minutes"] = (records.exit_time - records.fill) / MINUTE
    records["win"] = (records.net > 0).where(records.net.notna()).astype(float) * 100
    records["gross"] = (records.exit_price / records.entry - 1) * records.side.map(
        {"long": 100, "short": -100}
    )
    records["cost"] = records.gross - records.net
    rows = []
    for span in sorted({days, min(30, days), min(7, days)}, reverse=True):
        data = records[records.formed > midnight(stop - span * DAY)]
        summary = (
            data.groupby(fields)
            .agg(
                attempts=("status", "size"),
                filled=("fill", "count"),
                n=("net", "count"),
                rejected=("rejected", "sum"),
                expired=("expired", "sum"),
                cancelled=("cancelled", "sum"),
                tracking=("tracking", "sum"),
                pending=("pending", "sum"),
                win=("win", "mean"),
                gross=("gross", "mean"),
                cost=("cost", "mean"),
                net=("net", "mean"),
                total=("net", "sum"),
                minutes=("minutes", "mean"),
            )
            .reindex(grid)
        )
        for col in ("attempts", "filled", "n", "rejected", "expired", "cancelled", "pending", "tracking"):
            summary[col] = summary[col].fillna(0).astype(int)
        resolved = summary.attempts - summary.pending - summary.rejected
        ended = summary.attempts - summary.pending - summary.tracking
        summary["fill_pct"] = 100 * summary.filled / resolved.where(resolved > 0)
        summary["per_attempt"] = summary.pop("total") / ended.where(ended > 0)
        summary.insert(0, "days", span)
        rows.append(summary.reset_index())
    result = pd.concat(rows, ignore_index=True)
    result.to_csv(folder / "summary.csv", index=False, float_format="%.8f")
    return result


def main():
    parser = argparse.ArgumentParser(description="349 分钟回放，截止日期包含在内，使用 UTC 整日")
    parser.add_argument(
        "--end", type=date.fromisoformat, required=True, help="最后一个有完整日归档的 UTC 日期"
    )
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--cache", type=Path, default=Path(".cache/349-minute"))
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if options.workers <= 0 or options.days <= 0 or options.end >= datetime.now(timezone.utc).date():
        parser.error("并发数和天数需为正，结束日须已收盘")
    stop = options.end + DAY
    start = stop - (options.days + PREHEAT_DAYS) * DAY
    parts = list(chunks(start, stop))
    symbols = [b + "USDT" for b in BASES]
    hashes = download(options.cache, symbols, parts)
    folder = options.output
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SHA256SUMS.txt").write_text("\n".join(hashes) + "\n")
    specs = [(options.cache, s, parts, midnight(start), midnight(stop)) for s in symbols]
    with ProcessPoolExecutor(options.workers) as pool:
        trends = dict(zip(symbols, pool.map(prepare, specs)))
        print("分钟线通过连续性验证，开始回放", flush=True)
        for symbol in pool.map(replay_one, [(spec, trends, folder, PERIODS) for spec in specs]):
            print(symbol, flush=True)
    summarize(folder, stop, options.days)


if __name__ == "__main__":
    main()
