import csv
import io
import unittest
from decimal import Decimal

from app import ledger_csv, simulations
from engine import START, replay
from research import read_snapshots


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = read_snapshots()
        cls.runs = simulations()
        cls.events = cls.runs["baseline"]["events"]

    def test_accounting(self):
        for run in self.runs.values():
            summary = run["summary"]
            balance = peak = START
            worst = 0
            for event in run["events"]:
                if event["pnl"] is not None:
                    balance += event["proceeds"] - event["fill"] - event["fees"]
                    self.assertGreaterEqual(balance, 0)
                self.assertEqual(event["balance"], balance)
                peak = max(peak, balance)
                worst = max(worst, (peak - balance) / peak * 100)
            self.assertEqual(summary["end"], balance)
            self.assertEqual(summary["drawdown"], round(worst, 2))
            self.assertEqual(summary["fees"], sum(e["fees"] for e in run["events"]))

    def test_costs_and_identical_research(self):
        base, higher = self.runs["baseline"], self.runs["conservative"]
        self.assertLess(higher["summary"]["end"], base["summary"]["end"])
        for left, right in zip(base["events"], higher["events"]):
            for field in ("snapshot", "astra", "grok", "agree", "fill"):
                self.assertEqual(left[field], right[field])

    def test_no_lookahead(self):
        row = self.rows[0]
        changed = replay([dict(row, exit_usd="0.000001")])["events"][0]
        for model in ("astra", "grok"):
            self.assertEqual(self.events[0][model], changed[model])
        self.assertLess(changed["pnl"], 0)

    def test_invalid_evidence(self):
        for change in (dict(holders=""), dict(volume_1h_usd="NaN"), dict(price_usd="0"),
                       dict(reference_usd="1"), dict(exit_usd=""), dict(exit_at=""),
                       dict(observed_at="2026-05-12T19:57:59Z")):
            with self.subTest(change=change):
                event = replay([dict(self.rows[0], **change)])["events"][0]
                self.assertEqual(event["status"], "Rejected")
                self.assertTrue(event["reason"])
                self.assertEqual(event["balance"], START)

    def test_partial_and_failed(self):
        partial = [e for e in self.events if e["status"] == "Partial"]
        failed = [e for e in self.events if e["status"] == "Failed"]
        self.assertTrue(partial and failed)
        for event in partial:
            self.assertTrue(0 < event["fill"] < 15)
        for event in failed:
            self.assertIsNone(event["pnl"])
            self.assertEqual(event["fees"], 0)

    def test_gap_and_fee_reversal(self):
        self.assertTrue(any(e["pnl"] and e["pnl"] < -Decimal("0.9") * e["fill"]
                            for e in self.events))
        self.assertTrue(any(e["fees"] > 1 and e["proceeds"] > e["fill"] and e["pnl"] < 0
                            for e in self.events))
        self.assertTrue(any(e["pnl"] and e["pnl"] > 0 for e in self.events))

    def test_review_gate(self):
        self.assertTrue(any(e["agree"] is False for e in self.events))
        for e in self.events:
            if e["status"] != "Rejected":
                self.assertTrue(e["astra"]["passes"] and e["grok"]["passes"])
            if e["age"] > 120:
                self.assertIsNone(e["agree"])
                self.assertIsNone(e["astra"]["score"])

    def test_full_export(self):
        for run in self.runs.values():
            records = list(csv.DictReader(io.StringIO(ledger_csv(run).decode())))
            self.assertEqual(len(records), 48)
            self.assertEqual([r["decision_at"] for r in records], [r["decision_at"] for r in self.rows])
            self.assertTrue(all(r["simulation"] == "True" and r["astra_adapter"] == "Mock"
                                and r["grok_adapter"] == "Mock" for r in records))
            self.assertEqual(Decimal(records[-1]["balance"]), run["summary"]["end"])
