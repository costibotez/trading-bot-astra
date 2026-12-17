import csv
import io
import json
import sqlite3
import unittest
from copy import deepcopy

import challenger
import test_trend
import trials
from live import iso
from trend import HOUR, LAST


def final(pnl=1, trades=1, **changes):
    account = dict(equity=100+pnl, cash=100+pnl, pnl=pnl, trades=trades, open=0,
                   fees=0.5, spread=0.1)
    result = dict(complete=True, observed=2017, expected=2017, missed=0, error="",
                  challenger=account, trend=dict(open=0, cash=99, equity=99),
                  hold=dict(open=0, cash=102, equity=102))
    result.update(changes)
    return result


class TrialsTests(unittest.TestCase):
    fixture = test_trend.TrendTests()

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE session (start TEXT)")
        self.db.execute("CREATE TABLE samples (slot INTEGER PRIMARY KEY, data TEXT)")
        self.db.execute("INSERT INTO session VALUES (?)", (iso(self.fixture.start),))

    def append(self, slot, close="360", price=None):
        sample = self.fixture.sample(slot, rising=close is not None)
        for book in sample["books"].values():
            if slot % HOUR:
                del book["closes"], book["close_at"]
            elif close is not None:
                book["closes"][-1] = close
            if price:
                book["asks"][0][0] = str(price)
                book["bids"][0][0] = str(price-1)
        self.db.execute("INSERT INTO samples VALUES (?,?)", (slot, json.dumps(sample)))

    def read(self, policy):
        self.db.execute("PRAGMA query_only=ON")
        try:
            files = trials.exports(self.db, policy)
        finally:
            self.db.execute("PRAGMA query_only=OFF")
        rows = csv.DictReader(io.StringIO(files["challenger-ledger.csv"].decode()))
        return json.loads(files["challenger.json"]), list(rows)

    def test_qualifying_week_needs_profit_trades_reconciled_counts_and_final_cash(self):
        self.assertTrue(trials.qualifies(final(0.01)))
        self.assertTrue(trials.qualifies(final(0.01, observed=2016, missed=1)))
        for item in [final(-1), final(0), final(trades=0), final(complete=False),
                     final(error="Missing quote"), final(unresolved=True), final(observed=2016),
                     final(missed=1), final(hold={"open": 1}),
                     final(trend=dict(open=0, cash=100, equity=105)), {}]:
            self.assertFalse(trials.qualifies(item))
        for field, value in (("open", 1), ("cash", 100), ("pnl", float("nan")), ("equity", 0)):
            result = final()
            result["challenger"][field] = value
            self.assertFalse(trials.qualifies(result))

    def test_policy_decisions_are_bounded_deterministic_and_do_not_mutate(self):
        rules = dict(cost_multiplier=1.25, cooldown_hours=12)
        for result, expected in (
            (final(-0.55), rules),  # costs erased a small gross gain
            (final(-1), dict(cost_multiplier=1, cooldown_hours=16)),
            (final(-0.5, observed=2016, missed=1, policy=rules), rules),
            (final(-1, complete=False, policy=rules), rules),
            (final(0, 0, policy=rules), dict(cost_multiplier=1, cooldown_hours=8)),
            (final(0.01, policy=rules), rules),
        ):
            before = deepcopy(result)
            self.assertEqual(trials.next_policy(result), expected)
            self.assertEqual(result, before)
        current = rules
        for _ in range(10):
            current = trials.next_policy(final(-0.1, policy=current))
            current = trials.next_policy(final(-1, policy=current))
        self.assertEqual(current, dict(cost_multiplier=2, cooldown_hours=24))
        for _ in range(10):
            current = trials.next_policy(final(0, 0, policy=current))
        self.assertEqual(current, dict(cost_multiplier=1, cooldown_hours=4))

    def test_policy_only_changes_the_new_challenger(self):
        policy = dict(cost_multiplier=1.25, cooldown_hours=16)
        self.append(0, close="345")
        self.append(HOUR)
        self.append(5*HOUR, close=None)
        self.append(17*HOUR)
        result, rows = self.read(policy)
        self.assertEqual(result["policy"], policy)
        self.assertEqual(result["rules"]["cooldown_hours"], 16)
        self.assertEqual(result["cost_skips"], 3)
        self.assertEqual(result["cooldown_skips"], 3)
        self.assertEqual(result["trend"]["open"], 3)
        self.assertEqual(result["hold"]["open"], 3)
        for event in rows:
            if event["account"] == "challenger" and event["slot"] == "0":
                self.assertEqual(event["action"], "Skipped")
                self.assertIn("1.25 times", event["reason"])
        self.append(21*HOUR)
        later, all_rows = self.read(policy)
        self.assertEqual(all_rows[:len(rows)], rows)
        self.assertEqual(later["challenger"]["open"], 3)
        self.assertEqual(self.read(policy), (later, all_rows))

    def test_original_byte_compatible_and_bounds_checked(self):
        self.append(0)
        old = challenger.exports(self.db, 0)
        new = trials.exports(self.db, trials.DEFAULT_POLICY)
        original = json.loads(old["challenger.json"])
        self.assertNotIn("policy", original)
        self.assertEqual(json.loads(new["challenger.json"]), dict(original, policy=trials.DEFAULT_POLICY))
        self.assertEqual(old["challenger-ledger.csv"], new["challenger-ledger.csv"])
        for multiple, hours in ((0.75, 8), (2.25, 24), (1.25, 0), (1.25, 28), (1.4, 12)):
            with self.assertRaises(ValueError):
                self.read(dict(cost_multiplier=multiple, cooldown_hours=hours))

    def test_full_synthetic_week_qualifies_only_at_settlement(self):
        for slot in range(LAST):
            self.append(slot, price=100+slot//HOUR)
        ongoing, _ = self.read(trials.DEFAULT_POLICY)
        self.assertGreater(ongoing["challenger"]["pnl"], 0)
        self.assertFalse(trials.qualifies(ongoing))
        self.append(LAST, price=100+LAST//HOUR)
        result, _ = self.read(trials.DEFAULT_POLICY)
        self.assertEqual(result["observed"], 2017)
        self.assertTrue(trials.qualifies(result))
        self.db.execute("DELETE FROM samples WHERE slot = 1")
        with_gap, _ = self.read(trials.DEFAULT_POLICY)
        self.assertEqual(with_gap["missed"], 1)
        self.assertTrue(trials.qualifies(with_gap))
