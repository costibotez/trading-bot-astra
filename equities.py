"""Collect regular-session US bars for separate stock and gold paper portfolios."""
import argparse
import fcntl
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.client import HTTPException
from pathlib import Path
from zoneinfo import ZoneInfo

from live import fetch_json, iso, utc_now
from trend import STEP, Study, indicators
from trend_run import export

ROOT = Path(__file__).resolve().parent
NY = ZoneInfo("America/New_York")
ALLOCATIONS = {
    "stocks": {"AAPL": Decimal("33.34"), "JPM": Decimal("33.33"), "XOM": Decimal("33.33")},
    "gold": {"GLD": Decimal("100.00")},
}
# Five full regular sessions in the Dec 17–23 US study window, before the Dec 24 early close.
DATES = [date(2026, 12, day) for day in (17, 18, 21, 22, 23)]
OPENS = [datetime(day.year, day.month, day.day, 9, 30, tzinfo=NY).astimezone(timezone.utc)
         for day in DATES]
BARS = [opening + n*STEP for opening in OPENS for n in range(1, 79)]
HISTORY = 156  # 12 full sessions of 30-minute closes
HALF_SPREAD = Decimal("0.0005")
MAX_DELAY = timedelta(minutes=25)


def market_open(now):
    return any(opening <= now < opening + 78*STEP for opening in OPENS)


def chart(symbol, history):
    period = "1mo" if history else "5d"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={period}&interval=5m&includePrePost=false"
    payload, received = fetch_json(url)
    result = payload["chart"]["result"][0]
    meta = result["meta"]
    kind = "ETF" if symbol == "GLD" else "EQUITY"
    if (meta["symbol"], meta["currency"], meta["instrumentType"], meta["dataGranularity"],
            meta["exchangeTimezoneName"]) != (symbol, "USD", kind, "5m", "America/New_York"):
        raise ValueError(f"Unexpected metadata for {symbol}")
    if not -5 <= (utc_now()-received).total_seconds() <= 600:
        raise ValueError(f"Outdated response for {symbol}")
    return result


def prices(result):
    # Yahoo stamps each bar at the beginning of its five-minute interval.
    closes = result["indicators"]["quote"][0]["close"]
    values = {}
    for stamp, close in zip(result["timestamp"], closes, strict=True):
        if close is not None:
            price = Decimal(str(close))
            if price.is_finite() and price > 0:
                values[stamp] = price.quantize(Decimal("0.0001"))
    return values


def history_before(result, cutoff):
    # Strictly earlier bars only. At a 10:30 fill the 10:30 close cannot be a signal.
    values = prices(result)
    ends = [end for day in result["meta"]["tradingPeriods"] for p in day
            for end in range(p["start"]+1800, p["end"]+1, 1800) if end < cutoff]
    ends = sorted(set(ends))[-HISTORY:]
    if len(ends) != HISTORY or any(t-300 not in values for t in ends):
        raise ValueError("Incomplete half-hour history")
    return dict(closes=[str(values[t-300]) for t in ends],
                close_at=iso(datetime.fromtimestamp(ends[-1], timezone.utc)))


def previous_close(symbol):
    result = chart(symbol, True)
    opening = int(OPENS[0].timestamp())
    meta = result["meta"]
    if meta["regularMarketTime"] < opening:
        value = Decimal(str(meta["regularMarketPrice"]))
        if value.is_finite() and value > 0:
            return str(value)
    return history_before(result, opening)["closes"][-1]


def modeled_book(result, at, review):
    end = int(at.timestamp())
    meta = result["meta"]
    session = next((p for day in meta["tradingPeriods"] for p in day
                    if p["start"] < end <= p["end"]), None)
    if (session is None or (end-session["start"]) % 300 or result["timestamp"][-1] < end):
        raise ValueError("Waiting for completed regular-session bar")
    price = prices(result).get(end - 300)
    if not price:
        raise ValueError("Missing five-minute price")
    # A modeled half-spread around the close, with fractional shares and a $1 minimum.
    book = dict(bids=[[str(price*(1-HALF_SPREAD)), "100", end]],
                asks=[[str(price*(1+HALF_SPREAD)), "100", end]],
                ordermin="0.000001", costmin="1", lot_decimals=6, reference=str(price))
    if review:
        try:
            history = history_before(result, end)
            expected = end - ((end - session["start"] - 1) % 1800 + 1)
            if expected == session["start"]:
                expected = max(p["end"] for day in meta["tradingPeriods"] for p in day if p["end"] < end)
            if history["close_at"] != iso(datetime.fromtimestamp(expected, timezone.utc)):
                raise ValueError("Outdated signal")
            book.update(history)
        except ValueError as exc:
            book["history_error"] = str(exc)
    return book


class EquityStudy(Study):
    source = "Yahoo Finance"
    final_slot = len(BARS)-1

    def __init__(self, name, previous):
        self.name = name
        self.previous = previous
        self.allocation = ALLOCATIONS[name]
        super().__init__(OPENS[0])

    @staticmethod
    def rate_for_volume(volume):
        return Decimal(0)

    @staticmethod
    def signal(closes):
        return indicators(closes, bars_per_hour=2, history_size=HISTORY)

    def time_at(self, slot):
        return BARS[slot]

    def report(self):
        report = super().report()
        report.update(market_open=market_open(utc_now()),
                      next_sample=iso(BARS[self.last_slot+1]) if not report["complete"] else None,
                      missing_signals=sum(e["account"] == "trend" and e["trending"] is None
                                          for e in self.events),
                      modeled_half_spread_pct=HALF_SPREAD*100, universe=self.name)
        if not self.observed:
            report["assets"] = [dict(symbol=s, previous_close=Decimal(self.previous[s]))
                                for s in self.allocation]
        return report


def fetch_all(symbols, fetch_one):
    with ThreadPoolExecutor(max_workers=len(symbols)) as pool:
        return dict(zip(symbols, pool.map(fetch_one, symbols)))


def restore(db, name):
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS session (name TEXT PRIMARY KEY, previous TEXT, schedule TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS samples (slot INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        schedule = json.dumps([iso(t) for t in BARS])
        row = db.execute("SELECT name, previous, schedule FROM session").fetchone()
        if row:
            if row[0] != name or row[2] != schedule:
                raise ValueError("Recorded stock study calendar or symbols differ")
            previous = json.loads(row[1])
        else:
            previous = fetch_all(ALLOCATIONS[name], previous_close)
            db.execute("INSERT INTO session VALUES (?,?,?)", (name, json.dumps(previous), schedule))
    study = EquityStudy(name, previous)
    for slot, data in db.execute("SELECT slot,data FROM samples ORDER BY slot"):
        study.apply(slot, json.loads(data))
    return study


def observe(study, slot):
    target = BARS[slot]
    review = study.needs_review(slot)

    def load(symbol):
        return modeled_book(chart(symbol, review), target, review)

    books = fetch_all(study.allocation, load)
    if review and len({b["close_at"] for b in books.values() if "close_at" in b}) > 1:
        for book in books.values():
            book["history_error"] = "Inconsistent candle times"
    return dict(at=iso(target), retrieved_at=iso(utc_now()), books=books)


def run(db, name):
    study = restore(db, name)
    export(study, name)
    was_open = market_open(utc_now())
    while study.last_slot < study.final_slot:
        slot = study.last_slot + 1
        now = utc_now()
        if market_open(now) != was_open:
            was_open = market_open(now)
            export(study, name)
        delay = (BARS[slot] + timedelta(seconds=45) - now).total_seconds()
        if delay > 0:
            time.sleep(min(delay, 60))
            continue
        if now - BARS[slot] > MAX_DELAY:
            record = dict(at=iso(BARS[slot]), error="Missing completed bar after 25 minutes")
            study.apply(slot, record)
        else:
            try:
                record = observe(study, slot)
                study.apply(slot, record)
            except (OSError, HTTPException, ValueError, ArithmeticError, IndexError, KeyError, TypeError) as exc:
                print(iso(now), name, slot, type(exc).__name__, str(exc)[:120], flush=True)
                study.error = "Awaiting complete price data"
                export(study, name)
                time.sleep(60)
                continue
        with db:
            db.execute("INSERT INTO samples VALUES (?,?)", (slot, json.dumps(record)))
        export(study, name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=ALLOCATIONS)
    args = parser.parse_args()
    database = ROOT / "data" / f"{args.market}.sqlite3"
    with database.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect(database) as connection:
            run(connection, args.market)
