import unittest
from decimal import Decimal

from compare import FIRST, REVISION, STEP, WINDOW, selective_rows
from selective_run import report
from engine import replay
from live import MINUTES
import test_live


class ComparisonTests(unittest.TestCase):
    entry = REVISION["first_slot"]

    def history(self):
        source = test_live.LiveTests()
        batches = {}
        for slot in range(self.entry-60, self.entry+121):
            price = 1 if slot < self.entry else 1.01
            batch = source.quotes(slot*60, price)
            for q in batch:
                q["liquidity_usd"] = "2000000"
                q["volume_1h_usd"] = "15000" if slot == self.entry else "12000"
            batches[slot] = batch
        return batches

    def price(self, batch, value, index=0):
        batch[index].update(price_usd=str(value), reference_usd=str(value))

    def test_filter_and_rank_without_lookahead(self):
        batches = self.history()
        self.price(batches[self.entry], 1.02, 1)
        self.price(batches[self.entry], 1.03, 2)
        batches[self.entry][2]["volume_1h_usd"] = "12000"
        rows = selective_rows(batches, self.entry)
        self.assertEqual([r["token"] for r in rows if r["selected"]], ["WIF"])
        self.assertIn("median", rows[-1]["skip_reason"])
        self.assertEqual(rows[0]["rule_version"], 1)
        self.assertEqual(rows[-1]["rule_version"], 2)
        self.assertEqual(replay(rows)["summary"]["end"], Decimal("100"))
        self.price(batches[self.entry+1], 2, 2)
        self.assertEqual(rows, selective_rows(batches, self.entry))

    def test_timeout_cooldown_and_no_overlapping_entries(self):
        batches = self.history()
        rows = selective_rows(batches, self.entry+120)
        self.assertEqual(sorted(set(r["slot"] for r in rows)), [FIRST, self.entry, self.entry+120])
        selected = [r for r in rows if r["selected"]]
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["exit_slot"], self.entry+90)
        self.assertEqual(selected[0]["exit_trigger"], "Time limit")
        self.assertEqual(replay(rows)["summary"]["losses"], 1)

    def test_gap_uses_observed_price_and_honors_cooldown(self):
        batches = self.history()
        del batches[self.entry+1]
        self.price(batches[self.entry+2], 0.8)
        rows = selective_rows(batches, self.entry+STEP)
        chosen = next(r for r in rows if r["selected"])
        self.assertEqual(chosen["exit_trigger"], "Loss threshold")
        self.assertEqual(chosen["exit_usd"], "0.8")
        self.assertEqual(chosen["invalid_exit_samples"], 1)
        self.assertEqual(max(r["slot"] for r in rows), self.entry)
        self.assertLess(replay(rows)["summary"]["pnl"], -3)

    def test_trailing_exit_and_missing_history(self):
        batches = self.history()
        self.price(batches[self.entry+1], 1.05)
        self.price(batches[self.entry+2], 1.035)
        rows = selective_rows(batches, self.entry+2)
        chosen = next(r for r in rows if r["selected"])
        self.assertEqual(chosen["exit_trigger"], "Trailing threshold")
        self.assertGreater(replay(rows)["summary"]["pnl"], 0)
        for slot in range(self.entry-60, self.entry-40):
            del batches[slot]
        self.assertFalse(any(r["selected"] for r in selective_rows(batches, self.entry)))

    def test_unresolved_exit_is_visible(self):
        batches = {i: q for i, q in self.history().items() if i <= self.entry}
        rows = selective_rows(batches, MINUTES)
        pending = [e for e in replay(rows)["events"] if e["status"] == "Pending"]
        self.assertEqual(len(pending), 1)
        self.assertIn("Unresolved", pending[0]["reason"])
        self.assertIsNone(pending[0]["pnl"])

    def test_forward_study_starts_with_new_rules_and_separate_balance(self):
        start = test_live.LiveTests.now
        batches = {i-self.entry+WINDOW: q for i, q in self.history().items()}
        def through(slot):
            return report(start, 300, {i:q for i,q in batches.items() if i <= slot}, slot)
        warmup = through(WINDOW-1)
        self.assertEqual(warmup["checks"], 0)
        self.assertEqual(warmup["runs"]["baseline"]["summary"]["end"], 100)
        opened = through(WINDOW)
        self.assertTrue(opened["holding"])
        self.assertIsNone(opened["next_check"])
        self.assertEqual(opened["runs"]["baseline"]["events"][0]["snapshot"]["rule_version"], 2)
        closed = through(WINDOW+90)
        self.assertEqual(closed["exit_triggers"], {"Time limit": 1})
        self.assertFalse(closed["holding"])
        self.assertEqual(closed["missed"], 0)
        self.assertLess(closed["runs"]["conservative"]["summary"]["end"],
                        closed["runs"]["baseline"]["summary"]["end"])
