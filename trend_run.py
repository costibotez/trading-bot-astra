"""Record and replay a single week of public Kraken spot data on a five-minute grid."""
import csv
import fcntl
import io
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from http.client import HTTPException
from pathlib import Path

from live import fetch_json, iso, utc_now
from research import timestamp
from trend import LAST, PAIRS, STEP, Study

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "data" / "trend.sqlite3"
OUT = ROOT / "exports"
PUBLIC = "https://api.kraken.com/0/public/"


def request(path):
    data, received = fetch_json(PUBLIC + path)
    if data["error"] or not -5 <= (utc_now() - received).total_seconds() <= 60:
        raise ValueError("Unavailable or stale Kraken response")
    return data["result"], received


def markets():
    info, _ = request("AssetPairs?pair=" + ",".join(PAIRS.values()))
    result = {}
    for key, row in info.items():
        if row["status"] != "online":
            raise ValueError("Market offline")
        result[row["altname"]] = dict(key=key, ordermin=row["ordermin"],
                                      costmin=row["costmin"], lot_decimals=row["lot_decimals"])
    return result


def hourly(rows, received):
    # Kraken includes an unfinished final candle. Only use consecutive completed hours.
    boundary = int(received.timestamp()) // 3600 * 3600
    closed = rows[:-1][-240:]
    if len(closed) != 240 or any(row[0] != boundary - (240-i)*3600 for i, row in enumerate(closed)):
        raise ValueError("Missing or outdated hourly candles")
    closes = [row[4] for row in closed]
    if any(not Decimal(p).is_finite() or Decimal(p) <= 0 for p in closes):
        raise ValueError("Invalid candle close")
    return dict(closes=closes, close_at=iso(datetime.fromtimestamp(boundary, timezone.utc)))


def market_sample(pair, meta, review):
    book = meta.copy()
    if review:
        data, received = request(f"OHLC?pair={pair}&interval=60")
        book.update(hourly(data[meta["key"]], received))
    data, received = request(f"Depth?pair={pair}&count=10")
    depth = data[meta["key"]]
    for side in ("bids", "asks"):
        levels = depth[side]
        if not levels or any(not Decimal(v).is_finite() or Decimal(v) <= 0
                             for level in levels for v in level[:2]):
            raise ValueError("Invalid book")
        prices = [Decimal(level[0]) for level in levels]
        if prices != sorted(prices, reverse=side == "bids"):
            raise ValueError("Unsorted book")
        book[side] = levels
    if Decimal(book["bids"][0][0]) >= Decimal(book["asks"][0][0]):
        raise ValueError("Crossed book")
    book["book_at"] = iso(received)
    return book


def snapshot(review, previous):
    metadata = markets() if review else {
        PAIRS[symbol]: {field: row[field] for field in ("key", "ordermin", "costmin", "lot_decimals")}
        for symbol, row in previous.items()
    }
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {symbol: pool.submit(market_sample, pair, metadata[pair], review)
                for symbol, pair in PAIRS.items()}
        books = {symbol: job.result() for symbol, job in jobs.items()}
    now = utc_now()
    if any((now - timestamp(book["book_at"])).total_seconds() > 60 for book in books.values()):
        raise ValueError("Stale order book")
    if review and len({book["close_at"] for book in books.values()}) != 1:
        raise ValueError("Candle hours differ")
    return dict(at=iso(now), books=books)


def write_file(path, text):
    temp = path.with_suffix(".tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(path)


def export(study, prefix="trend"):
    report = study.report()
    OUT.mkdir(exist_ok=True)
    for name, rows in (("ledger", report["events"]), ("equity", report["history"])):
        if rows:
            stream = io.StringIO(newline="")
            writer = csv.DictWriter(stream, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
            write_file(OUT / f"{prefix}-{name}.csv", stream.getvalue())
    write_file(OUT / f"{prefix}.json", json.dumps(report, default=float, allow_nan=False) + "\n")


def restore(db):
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS session (start TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS samples (slot INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("INSERT INTO session SELECT ? WHERE NOT EXISTS (SELECT 1 FROM session)", (iso(utc_now()),))
    study = Study(timestamp(db.execute("SELECT start FROM session").fetchone()[0]))
    for slot, data in db.execute("SELECT slot, data FROM samples ORDER BY slot"):
        study.apply(slot, json.loads(data))
    return study


def sample_slot(study, slot):
    review = study.needs_review(slot)
    for attempt in range(3):
        try:
            result = snapshot(review, study.books)
            study.apply(slot, result)
            return result
        except (OSError, HTTPException, ValueError, ArithmeticError, KeyError, IndexError, TypeError) as exc:
            print(iso(utc_now()), "slot", slot, type(exc).__name__, str(exc)[:160], flush=True)
            if attempt < 2:
                time.sleep(5)
    error = dict(at=iso(utc_now()), error="Market sample unavailable after three attempts")
    study.apply(slot, error)
    return error


def run(db):
    study = restore(db)
    if study.last_slot >= 0:
        export(study)
    while study.last_slot < LAST:
        slot = study.last_slot + 1
        delay = (study.start + slot * STEP - utc_now()).total_seconds()
        if delay > 0:
            time.sleep(min(delay, 60))
            continue
        # Skip missed grid points on restart. Never fill old gaps with today's prices.
        elapsed = utc_now() - study.start
        slot = min(LAST, int(elapsed // STEP))
        if (elapsed - slot * STEP).total_seconds() > 90:
            sample = dict(at=iso(utc_now()), error="Missed scheduled observation")
            study.apply(slot, sample)
        else:
            sample = sample_slot(study, slot)
        with db:
            db.execute("INSERT INTO samples VALUES (?,?)", (slot, json.dumps(sample, default=str)))
        export(study)


if __name__ == "__main__":
    with DATABASE.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect(DATABASE) as connection:
            run(connection)
