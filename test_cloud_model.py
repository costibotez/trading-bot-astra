"""Exercise cloud scheduling on in-memory databases without external requests."""
import csv
import io
import json
import sqlite3
import unittest
from datetime import timedelta
from unittest.mock import patch

import equities
import test_equities
import test_live
import test_trend
from cloud_model import Collector
from live import iso
from selective_run import MINUTE
from trend import LAST, STEP


class CloudModelTests(unittest.TestCase):
    def database(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        return db

    def crypto(self):
        db = self.database()
        db.execute("CREATE TABLE session (start TEXT NOT NULL)")
        db.execute("CREATE TABLE samples (slot INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("INSERT INTO session VALUES (?)", (iso(test_trend.TrendTests.start),))
        db.commit()
        return Collector("trend", db)

    def selective(self, last=240):
        db = self.database()
        db.execute("CREATE TABLE session (start TEXT, last_slot INTEGER)")
        db.execute("CREATE TABLE samples (slot INTEGER PRIMARY KEY, quotes TEXT, error TEXT)")
        db.execute("INSERT INTO session VALUES (?,?)", (iso(test_live.LiveTests.now), last))
        db.commit()
        return Collector("selective", db)

    def equity(self, name):
        db = self.database()
        with patch("equities.previous_close", return_value="100"):
            equities.restore(db, name)
        return Collector(name, db)

    def assert_restart(self, collector):
        restored = Collector(collector.name, collector.db)
        self.assertEqual(collector.last_slot, restored.last_slot)
        self.assertEqual(collector.due(), restored.due())
        self.assertEqual(collector.exports(), restored.exports())
        self.assertEqual(json.loads(restored.exports()[collector.name+".json"]), collector.report())

    def test_missing_or_mismatched_sessions_are_not_replaced(self):
        db = self.database()
        db.execute("CREATE TABLE session (start TEXT NOT NULL)")
        with self.assertRaises(ValueError):
            Collector("trend", db)
        self.assertEqual(db.total_changes, 0)
        gold = self.equity("gold")
        with self.assertRaises(ValueError):
            Collector("stocks", gold.db)
        self.assertIsNone(gold.report()["through"])
        self.assertEqual(gold.report()["trend"]["cash"], 100)

    def test_crypto_schedule_gaps_failed_insert_and_end(self):
        c = self.crypto()
        fixture = test_trend.TrendTests()
        self.assertFalse(c.tick(fixture.start - MINUTE))
        c.db.execute("PRAGMA query_only=ON")
        with patch("trend_run.snapshot", return_value=fixture.sample(0)):
            with self.assertRaises(sqlite3.OperationalError):
                c.tick(c.due())
            self.assertEqual(c.last_slot, -1)
            self.assertFalse(c.report()["events"])
            c.db.execute("PRAGMA query_only=OFF")
            self.assertTrue(c.tick(c.due()))
            self.assertFalse(c.tick(fixture.start))
        with patch("trend_run.snapshot") as fetch:
            self.assertTrue(c.tick(fixture.start + 3*STEP + timedelta(seconds=91)))
            self.assertEqual(c.report()["missed"], 3)
            fetch.assert_not_called()
        self.assert_restart(c)
        with patch("trend_run.snapshot", return_value=fixture.sample(LAST)):
            self.assertTrue(c.tick(fixture.start + LAST*STEP))
        self.assertIsNone(c.due())
        self.assertFalse(c.tick(fixture.start + LAST*STEP + MINUTE))
        self.assertEqual(c.report()["hold"]["open"], 0)
        self.assert_restart(c)

    def test_selective_skip_old_minutes_and_keep_session_end(self):
        c = self.selective(last=4)
        start = test_live.LiveTests.now
        with patch("selective_run.sample") as fetch:
            fetch.return_value = test_live.LiveTests().quotes(0)
            self.assertTrue(c.tick(start))
            self.assertFalse(c.tick(start))
            self.assertTrue(c.tick(start + 2*MINUTE + timedelta(seconds=16)))
            fetch.assert_called_once()
            self.assertEqual(c.due(), start+3*MINUTE)
            self.assertEqual(c.report()["missed"], 2)
            fetch.side_effect = OSError
            self.assertTrue(c.tick(start+3*MINUTE))
            self.assertTrue(c.tick(start+7*MINUTE))
        self.assertTrue(c.report()["complete"])
        self.assertEqual(c.report()["missed"], 4)
        self.assertEqual(c.last_slot, 4)
        self.assertIsNone(c.due())
        self.assertEqual(c.db.execute("SELECT slot,error FROM samples ORDER BY slot").fetchall(),
                         [(0, ""), (2, "Missed minute"), (3, "OSError"), (4, "Missed minute")])
        self.assert_restart(c)

    def test_selective_exports_do_not_overwrite_archive(self):
        c = self.selective()
        source = test_live.LiveTests()
        with patch("selective_run.sample") as fetch:
            for i in range(61):
                fetch.return_value = source.quotes(i*60)
                c.tick(c.due())
        self.assertEqual(c.report()["checks"], 1)
        files = c.exports()
        self.assertEqual(set(files), {"selective.json", "selective-run-baseline.csv",
                                     "selective-run-conservative.csv"})
        for name, content in files.items():
            if name.endswith(".csv"):
                rows = csv.DictReader(io.StringIO(content.decode()))
                self.assertEqual(len(list(rows)), 3)
        self.assert_restart(c)

    def test_equities_retry_valid_close_then_expire_without_fetch(self):
        for name in ("gold", "stocks"):
            with self.subTest(market=name), patch("equities.observe") as observe:
                c = self.equity(name)
                first = equities.BARS[0] + timedelta(seconds=45)
                self.assertEqual(c.due(), first)
                observe.side_effect = [ValueError("not ready"), test_equities.sample(c.study, 0)]
                with patch("builtins.print"):
                    self.assertFalse(c.tick(first))
                self.assertEqual(c.due(), first + MINUTE)
                self.assertFalse(c.tick(first + timedelta(seconds=59)))
                self.assertTrue(c.tick(first + MINUTE))
                self.assertEqual(c.report()["error"], "")
                self.assertTrue(c.tick(equities.BARS[1] + equities.MAX_DELAY + MINUTE))
                self.assertEqual(observe.call_count, 2)
                self.assertEqual(c.last_slot, 1)
                self.assertEqual(c.report()["missed"], 1)
                self.assert_restart(c)
