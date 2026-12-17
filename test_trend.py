import csv
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from live import iso
from trend import HOUR, LAST, PAIRS, STEP, Study, fee_rate, fill
from trend_run import export, hourly, restore


class TrendTests(unittest.TestCase):
    start = datetime(2026, 12, 17, 3, 37, tzinfo=timezone.utc)

    def sample(self, slot, rising=True):
        at = iso(self.start + slot * STEP)
        closes = [str(100 + i) for i in range(240)]
        if not rising:
            closes.reverse()
        books = {
            symbol: dict(bids=[["99", "2", 123]], asks=[["100", "2", 123]],
                         closes=closes, close_at=at, ordermin="0.001",
                         costmin="0.5", lot_decimals=8)
            for symbol in PAIRS
        }
        return dict(books=books, at=at)

    def test_last_candle_ignored_and_gaps_rejected(self):
        end = int(self.start.timestamp()) // 3600 * 3600
        rows = [[end - (240-i)*3600, 0, 0, 0, str(100+i)] for i in range(241)]
        rows[-1][4] = "99999"
        self.assertEqual(hourly(rows, self.start)["closes"][-1], "339")
        del rows[42]
        with self.assertRaises(ValueError):
            hourly(rows, self.start)

    def test_depth_quantities_fees_and_minimums(self):
        levels = [["100", "0.1", 123], ["101", "1.0", 124]]
        qty, cost = fill(levels, budget=Decimal("20.10"))
        self.assertEqual((qty, cost), (Decimal("0.2"), Decimal("20.1")))
        self.assertEqual(fee_rate(2499), Decimal("0.008"))
        self.assertEqual(fee_rate(2500), Decimal("0.006"))
        bad = self.sample(0)
        bad["books"]["BTC"]["ordermin"] = "1"
        study = Study(self.start)
        study.apply(0, bad)
        self.assertEqual(study.events[0]["action"], "Skipped")
        self.assertEqual(study.accounts[0].positions["BTC"].cash, Decimal("33.34"))

    def test_failed_mark_can_retry_without_partial_positions(self):
        study = Study(self.start)
        bad = self.sample(0)
        bad["books"]["SOL"]["bids"][0][1] = "0.01"
        with self.assertRaises(ValueError):
            study.apply(0, bad)
        self.assertEqual(study.events, [])
        self.assertEqual(study.last_slot, -1)
        self.assertFalse(study.accounts[0].positions["ETH"].units)
        study.apply(0, self.sample(0))
        self.assertEqual(len(study.events), 6)
        with self.assertRaises(ValueError):
            study.apply(0, self.sample(0))

    def test_trend_exit_and_cooldown(self):
        study = Study(self.start)
        for hour in range(9):
            study.apply(hour*HOUR, self.sample(hour*HOUR, rising=hour == 0 or hour >= 5))
        events = [e for e in study.events if e["account"] == "trend" and e["symbol"] == "BTC"]
        self.assertEqual([e["action"] for e in events],
                         ["Entry", "Held", "Held", "Held", "Exit", "Skipped", "Skipped", "Skipped", "Entry"])
        self.assertEqual(study.report()["hold"]["open"], 3)

    def test_gap_and_late_entry_limit(self):
        study = Study(self.start)
        study.apply(0, {"error": "unavailable"})
        study.apply(1, self.sample(1))
        study.apply(24*HOUR, self.sample(24*HOUR))
        study.apply(24*HOUR+1, self.sample(24*HOUR+1))
        self.assertEqual(study.report()["trend"]["trades"], 3)
        self.assertEqual(study.events[-1]["reason"], "24-hour limit")
        study.apply(LAST-2*HOUR, self.sample(LAST-2*HOUR))
        self.assertEqual(study.report()["trend"]["open"], 0)
        study.apply(LAST, {"error": "outage"})
        self.assertIn("Unresolved", study.report()["error"])
        self.assertEqual(study.report()["hold"]["open"], 3)

    def test_restart_and_end_of_session(self):
        with sqlite3.connect(":memory:") as db:
            first = restore(db)
            for slot in [0, HOUR, LAST]:
                sample = self.sample(slot)
                first.apply(slot, sample)
                db.execute("INSERT INTO samples VALUES (?,?)", (slot, json.dumps(sample)))
            second = restore(db)
        summary = second.report()
        self.assertEqual(summary, first.report())
        self.assertEqual(summary["missed"], LAST - 2)
        for key in ("trend", "hold"):
            self.assertEqual(summary[key]["equity"], summary[key]["cash"])
            self.assertEqual(summary[key]["open"], 0)
            self.assertEqual(summary[key]["losses"], 3)
            exits = [e["pnl"] for e in summary["events"] if e["account"] == key and e["action"] == "Exit"]
            self.assertEqual(round(sum(exits), 2), summary[key]["pnl"])
        with tempfile.TemporaryDirectory() as tmp, patch("trend_run.OUT", Path(tmp)):
            export(second)
            with open(Path(tmp) / "trend-ledger.csv") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), len(summary["events"]))
            self.assertTrue(json.loads((Path(tmp) / "trend.json").read_text())["complete"])
