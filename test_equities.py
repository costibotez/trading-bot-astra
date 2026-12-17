import csv
import json
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from equities import (ALLOCATIONS, BARS, HISTORY, OPENS, STEP, EquityStudy, market_open,
                      modeled_book, restore)
from live import iso
from trend_run import export


def chart_fixture():
    # 12 prior full sessions and the start of the test session. The final
    # timestamp is the live bar, which must never be used for execution.
    sessions = []
    opening = OPENS[0]
    while len(sessions) < 13:
        if opening.weekday() < 5:
            sessions.insert(0, int(opening.timestamp()))
        opening -= timedelta(days=1)
    periods = [[dict(start=t, end=t+78*300)] for t in sessions]
    stamps = [t+i*300 for t in sessions for i in range(78)]
    values = [100] * len(stamps)
    values[-78] = 101
    values[-77] = 999
    return dict(timestamp=stamps, meta=dict(tradingPeriods=periods, regularMarketTime=stamps[-1]),
                indicators=dict(quote=[dict(close=values)]))


def sample(study, slot, gap=False):
    book = dict(bids=[["99.95", "100", 123]], asks=[["100.05", "100", 123]],
                ordermin="0.000001", costmin="1", lot_decimals=6)
    if study.needs_review(slot):
        if gap:
            book["history_error"] = "Incomplete half-hour history"
        else:
            book.update(closes=list(map(str, range(1, HISTORY+1))), close_at=iso(BARS[slot]-STEP))
    return dict(at=iso(BARS[slot]), books={sym: book for sym in study.allocation})


class EquitiesTests(unittest.TestCase):
    def test_only_regular_sessions_and_no_weekend(self):
        self.assertEqual(len(BARS), 390)
        self.assertTrue(market_open(OPENS[0]))
        self.assertFalse(market_open(BARS[77]))
        self.assertFalse(market_open(OPENS[1] + timedelta(days=1)))
        self.assertEqual(iso(BARS[155]), "2026-12-18T21:00:00Z")
        self.assertEqual(iso(BARS[156]), "2026-12-21T14:35:00Z")
        self.assertEqual(iso(BARS[-1]), "2026-12-23T21:00:00Z")
        for opening in OPENS:
            self.assertEqual(sum(opening < t <= opening+78*STEP for t in BARS), 78)

    def test_completed_bars_strictly_prior_signal_and_modeled_spread(self):
        q = chart_fixture()
        first = modeled_book(q, BARS[0], True)
        self.assertEqual(first["close_at"], "2026-12-16T21:00:00Z")
        self.assertEqual(first["closes"], ["100.0000"] * HISTORY)
        self.assertEqual(Decimal(first["asks"][0][0]), Decimal("101.0505"))
        self.assertEqual(Decimal(first["bids"][0][0]), Decimal("100.9495"))
        self.assertEqual(modeled_book(q, BARS[11], True)["close_at"], iso(BARS[5]))
        self.assertEqual(modeled_book(q, BARS[12], True)["close_at"], iso(BARS[11]))
        with self.assertRaises(ValueError):
            modeled_book(q, OPENS[0], False)
        with self.assertRaises(ValueError):
            modeled_book(q, BARS[77], False)  # 15:55 candle still in progress

    def test_missing_price_blocks_fill_and_history_gap_blocks_only_signal(self):
        q = chart_fixture()
        closes = q["indicators"]["quote"][0]["close"]
        closes[-79] = None
        book = modeled_book(q, BARS[0], True)
        self.assertIn("history_error", book)
        self.assertNotIn("closes", book)
        study = EquityStudy("gold", {"GLD": "100"})
        study.apply(0, dict(at=iso(BARS[0]), books={"GLD": book}))
        self.assertEqual(study.report()["missing_signals"], 1)
        self.assertEqual(study.report()["trend"]["open"], 0)
        self.assertEqual(study.report()["hold"]["open"], 1)
        closes[-78] = None
        with self.assertRaises(ValueError):
            modeled_book(q, BARS[0], False)

    def test_hold_during_gap_but_enforce_time_and_final_exits(self):
        study = EquityStudy("gold", {"GLD": "100"})
        for slot in (0, 48, 288, 336, 384, 389):
            study.apply(slot, sample(study, slot, gap=slot not in (0, 336)))
        exits = [e["reason"] for e in study.events if e["account"] == "trend" and e["action"] == "Exit"]
        self.assertEqual(exits, ["24-hour limit", "Final session close"])
        report = study.report()
        self.assertEqual(report["hold"]["open"], 0)
        self.assertEqual(report["trend"]["open"], 0)
        self.assertEqual(report["hold"]["fees"], 0)
        self.assertEqual(report["hold"]["pnl"], Decimal("-0.10"))
        self.assertEqual(report["trend"]["pnl"], Decimal("-0.20"))
        self.assertEqual(report["missed"], 384)
        self.assertTrue(report["complete"])

    @patch("equities.previous_close", return_value="100")
    def test_isolated_accounts_full_calendar_restart_and_downloads(self, previous):
        with tempfile.TemporaryDirectory() as tmp, patch("trend_run.OUT", Path(tmp)):
            for name, allocation in ALLOCATIONS.items():
                with sqlite3.connect(":memory:") as db:
                    study = restore(db, name)
                    state = study.report()
                    self.assertFalse(state["history"])
                    self.assertEqual(state["next_review"], iso(BARS[0]))
                    self.assertEqual(state["trend"]["cash"], 100)
                    for i in range(len(BARS)):
                        record = sample(study, i)
                        study.apply(i, record)
                        db.execute("INSERT INTO samples VALUES (?,?)", (i, json.dumps(record)))
                    self.assertEqual(restore(db, name).report(), study.report())
                    with self.assertRaises(ValueError):
                        restore(db, "gold" if name == "stocks" else "stocks")
                    self.assertEqual(study.report()["missed"], 0)
                    self.assertEqual(study.report()["hold"]["trades"], len(allocation))
                    self.assertEqual(study.report()["trend"]["trades"], 2 * len(allocation))
                    self.assertEqual(study.report()["trend"]["open"], 0)
                    self.assertIsNone(study.report()["next_sample"])
                    export(study, name)
            for name, allocation in ALLOCATIONS.items():
                with (Path(tmp) / f"{name}-ledger.csv").open() as stream:
                    self.assertEqual({row["symbol"] for row in csv.DictReader(stream)}, set(allocation))
                with (Path(tmp) / f"{name}-equity.csv").open() as stream:
                    self.assertEqual(len(list(csv.DictReader(stream))), 391)
