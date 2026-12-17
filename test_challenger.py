import csv
import io
import json
import sqlite3
import unittest
from decimal import Decimal

import test_trend
from challenger import COST_SKIP, WAIT_SKIP, break_even_pct, exports
from live import iso
from trend import Account, HOUR, LAST, STEP


class ChallengerTests(unittest.TestCase):
    first = 10 * HOUR
    fixture = test_trend.TrendTests()

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE session (start TEXT)")
        self.db.execute("CREATE TABLE samples (slot INTEGER PRIMARY KEY, data TEXT)")
        self.db.execute("INSERT INTO session VALUES (?)", (iso(self.fixture.start),))

    def add(self, slot, mode="strong"):
        record = self.fixture.sample(slot, rising=mode != "falling")
        if mode == "strong":
            for book in record["books"].values():
                book["closes"][-1] = "360"
        if mode == "outage":
            record = {"error": "No observation"}
        self.db.execute("INSERT INTO samples VALUES (?,?)", (slot, json.dumps(record)))

    def read(self):
        self.db.execute("PRAGMA query_only=ON")
        try:
            files = exports(self.db, self.first)
        finally:
            self.db.execute("PRAGMA query_only=OFF")
        data = json.loads(files["challenger.json"])
        rows = list(csv.DictReader(io.StringIO(files["challenger-ledger.csv"].decode())))
        return data, rows

    def test_forward_boundary_and_warmup(self):
        for slot in (self.first - 1, LAST, -HOUR):
            with self.assertRaises(ValueError):
                exports(self.db, slot)
        self.add(0)
        data, rows = self.read()
        self.assertFalse(data["started"])
        self.assertEqual(rows, [])
        self.assertEqual(data["expected"], LAST - self.first + 1)
        self.assertEqual(data["start"], iso(self.fixture.start + self.first*STEP))
        self.assertEqual(data["missed"], 0)
        for account in ("trend", "hold", "challenger"):
            self.assertEqual(data[account]["equity"], 100)
        self.add(self.first, "outage")
        self.add(self.first + 1)
        data, rows = self.read()
        self.assertEqual(data["observed"], 1)
        self.assertEqual(data["missed"], 1)
        self.assertEqual({int(row["slot"]) for row in rows}, {self.first+1})
        self.assertEqual(data["trend"], data["challenger"])
        self.assertEqual(data["hold"], data["challenger"])

    def test_break_even_includes_both_fees_depth_and_next_volume_tier(self):
        acct = Account("trend")
        acct.volume = Decimal("2490")
        book = self.fixture.sample(0)["books"]["BTC"]
        expected = (Decimal("100.8") / (99 * Decimal("0.994")) - 1) * 100
        self.assertEqual(break_even_pct(acct, "BTC", book), expected)
        book["asks"] = [["100", "0.01", 0], ["102", "2", 0]]
        book["bids"] = [["99", "0.01", 0], ["98", "2", 0]]
        self.assertGreater(break_even_pct(acct, "BTC", book), expected)
        self.assertEqual(acct.volume, 2490)

    def test_cost_gate_is_entry_only_and_cannot_see_later_rows(self):
        self.add(self.first, "weak")
        data, initial = self.read()
        self.assertEqual(data["cost_skips"], 3)
        self.assertEqual(data["challenger"]["open"], 0)
        self.assertEqual(data["trend"]["open"], 3)
        for event in initial:
            if event["account"] == "challenger":
                self.assertEqual(event["reason"], COST_SKIP)
                self.assertEqual(event["trending"], "True")
                self.assertGreater(Decimal(event["break_even_pct"]), Decimal(event["change_4h_pct"]))
        self.add(self.first+HOUR)
        self.add(self.first+5*HOUR, "weak")
        data, rows = self.read()
        self.assertEqual(rows[:len(initial)], initial)
        self.assertEqual(data["challenger"]["open"], 3)
        self.assertEqual(data["challenger"]["trades"], 0)
        self.assertEqual(data["cost_skips"], 3)

    def test_cooldown_and_end_of_run_settlement(self):
        self.add(self.first)
        self.add(self.first+4*HOUR, "falling")
        self.add(self.first+8*HOUR)
        self.add(self.first+16*HOUR)
        self.add(LAST)
        data, rows = self.read()
        self.assertTrue(data["complete"])
        self.assertEqual(data["cooldown_skips"], 3)
        self.assertEqual(data["hold"]["trades"], 3)
        self.assertEqual(data["challenger"]["trades"], 6)
        self.assertEqual(data["challenger"]["open"], 0)
        self.assertEqual(data["trend"]["open"], 0)
        actions = [e["reason"] for e in rows if e["symbol"] == "BTC"
                   and e["account"] == "challenger"]
        self.assertEqual(actions, ["Uptrend confirmed", "Trend conditions ended",
                                   WAIT_SKIP, "Uptrend confirmed", "End of seven-day session"])
        self.assertEqual((data, rows), self.read())

    def test_unavailable_last_quote_keeps_open_positions_visible(self):
        self.add(self.first)
        self.add(LAST, "outage")
        data, _ = self.read()
        self.assertTrue(data["complete"])
        self.assertIn("Unresolved", data["error"])
        self.assertEqual(data["challenger"]["open"], 3)
