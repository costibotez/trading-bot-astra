from datetime import datetime, timedelta, timezone
import unittest

from live import session_state, MINTS, iso, snapshots


class LiveTests(unittest.TestCase):
    now = datetime(2026, 6, 10, 0, 1, 0, 750000, tzinfo=timezone.utc)

    def quotes(self, offset, price=1, *, delay=1, reference=None):
        now = self.now + timedelta(seconds=offset)
        tokens = [dict(id=mint, updatedAt=iso(now-timedelta(seconds=delay)), usdPrice=price,
                       liquidity=6500, holderCount=1200, audit={"topHoldersPercentage": 20},
                       stats1h=dict(buyVolume=1300, sellVolume=1200, priceChange=2))
                  for mint in MINTS.values()]
        refs = [dict(chainId="solana", baseToken={"address": mint}, liquidity={"usd": 10000},
                     priceUsd=reference if reference is not None else price)
                for mint in reversed(list(MINTS.values()))]
        return snapshots(tokens, refs, now, now)

    def test_live_settlement(self):
        data = [(0, self.quotes(0, delay=0.1))]
        first = session_state(self.now, data)["runs"]["baseline"]["events"][0]
        self.assertEqual(first["status"], "Pending")
        self.assertIsNone(first["pnl"])
        self.assertEqual(first["balance"], 100)
        data.extend([(1, self.quotes(60, 1.1)), (2, self.quotes(120, 1))])
        for run in session_state(self.now, data)["runs"].values():
            events = run["events"]
            self.assertEqual([e["snapshot"]["token"] for e in events], list(MINTS))
            self.assertEqual(first["astra"], events[0]["astra"])
            self.assertGreater(events[0]["pnl"], 0)
            self.assertLess(events[1]["pnl"], 0)
            self.assertEqual(events[2]["status"], "Pending")
            self.assertEqual(run["summary"]["end"], events[1]["balance"])

    def test_unusable_exits(self):
        for quotes in (self.quotes(60, delay=70), self.quotes(60, delay=130),
                       self.quotes(60, reference=1.1), self.quotes(120), self.quotes(60)[::-1]):
            event = session_state(self.now, [(0, self.quotes(0)), (1, quotes)])["runs"]["baseline"]["events"][0]
            self.assertEqual(event["status"], "Rejected")
            self.assertTrue(event["reason"].startswith("Exit unavailable"))
            self.assertEqual(event["balance"], 100)
            self.assertIsNone(event["pnl"])

    def test_missing_data(self):
        event = session_state(self.now, [(0, snapshots([], [], self.now, self.now))])["runs"]["baseline"]["events"][0]
        self.assertIsNone(event["agree"])
        self.assertEqual(event["status"], "Rejected")
        self.assertIn("Missing price_usd", event["reason"])

    def test_missed_interval_and_end(self):
        data = [(0,self.quotes(0)), (1,[]), (2,self.quotes(120)), (1439,self.quotes(86340)), (1440,self.quotes(86400))]
        state = session_state(self.now, data, complete=True)
        self.assertEqual(state["observed"], 4)
        self.assertEqual(state["missing"], 1437)
        events = state["runs"]["baseline"]["events"]
        self.assertEqual([e["status"] for e in events], ["Rejected", "Rejected", "Filled"])
        self.assertEqual(events[0]["reason"], "Exit unavailable — Missed sampling interval")
