import copy
import json
import unittest

from cloud_report import build


def snapshots():
    common = dict(start="2026-12-17T14:30:00Z", end="2026-12-23T21:00:00Z",
                  through="2026-12-17T14:40:00Z", observed=2, expected=390,
                  missed=1, complete=False, error="")
    account = dict(equity=100, pnl=0, cash=100, spread=0, fees=0, drawdown=0,
                   open=0, wins=0, losses=0, flat=0)
    holdings = dict(common, history=[dict(at=common["start"]), dict(at="2026-12-17T14:35:00Z"),
                                     dict(at=common["through"])],
                    events=[dict(account="trend", action="Entry", at=common["through"])],
                    trend=dict(account, equity=100.29, pnl=0.29, open=1, cash=0),
                    hold=dict(account, equity=100.28, pnl=0.28, wins=2, flat=1),
                    assets=[dict(symbol="GLD", trend_pnl=0.29, hold_pnl=0.28)])
    summary = dict(start=100, end=100.3, pnl=0.3, wins=2, losses=0, flat=0,
                   fees=0.09, impact=0.05, fee_bps=30, impact_bps=15, drawdown=0)
    events = [dict(snapshot=dict(token="WIF"), pnl=n) for n in (0.1, None, 0.2)]
    selective = dict(common, checks=5, selections=2, holding=False, exit_triggers={"Time limit": 2},
                     invalid_exit_samples=1, runs={
                         "baseline": dict(summary=summary, events=events),
                         "conservative": dict(summary=dict(summary, end=99.7, pnl=-0.3, wins=0, losses=2),
                                              events=[dict(snapshot=dict(token="WIF"), pnl=-0.3)])})
    return dict(trend=copy.deepcopy(holdings), stocks=copy.deepcopy(holdings),
                gold=holdings, selective=selective)


class CloudReportTests(unittest.TestCase):
    def test_json_safe_summary_no_source_mutation(self):
        reports = snapshots()
        original = copy.deepcopy(reports)
        result = build(reports)
        self.assertEqual(original, reports)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertFalse(result["complete"])
        self.assertEqual(set(result["studies"]), set(reports))
        gold = result["studies"]["gold"]
        self.assertNotIn("history", gold)
        self.assertEqual(gold["coverage_pct"], 66.67)
        self.assertEqual(gold["difference"], 0.01)
        self.assertEqual(gold["contributions"]["GLD"]["hold"], 0.28)
        self.assertEqual(gold["accounts"]["trend"]["cash_mark_pct"], 50)
        self.assertIsNone(gold["accounts"]["trend"]["win_rate_pct"])
        self.assertEqual(gold["accounts"]["hold"]["win_rate_pct"], 66.67)

    def test_settled_contributions_and_scenarios_keep_costs_separate(self):
        s = build(snapshots())["studies"]["selective"]
        self.assertEqual(s["contributions"]["WIF"], {"baseline": 0.3, "conservative": -0.3})
        self.assertEqual(s["contributions"]["BONK"]["baseline"], 0)
        self.assertEqual(s["accounts"]["baseline"]["trades"], 2)
        self.assertEqual(s["accounts"]["baseline"]["impact"], 0.05)
        self.assertEqual(s["accounts"]["conservative"]["return_pct"], -0.3)
        self.assertEqual(s["difference"], 0.6)
        self.assertEqual(s["invalid_exit_samples"], 1)

    def test_end_and_unresolved_positions(self):
        reports = snapshots()
        reports["selective"]["holding"] = True
        reports["stocks"].update(error="Incomplete", missing_signals=2)
        for report in reports.values():
            report["complete"] = True
        result = build(reports)
        self.assertTrue(result["complete"])
        self.assertTrue(result["studies"]["selective"]["unresolved"])
        self.assertTrue(result["studies"]["gold"]["unresolved"])
        self.assertEqual(result["studies"]["stocks"]["missing_signals"], 2)
        self.assertEqual(result["studies"]["stocks"]["error"], "Incomplete")

    def test_preopen(self):
        reports = snapshots()
        reports["gold"].update(through=None, observed=0, missed=0, history=[], events=[],
                               market_open=False, assets=[{"symbol": "GLD", "previous_close": 345}])
        gold = build(reports)["studies"]["gold"]
        self.assertIsNone(gold["accounts"]["trend"]["cash_mark_pct"])
        self.assertIsNone(gold["coverage_pct"])
        self.assertIsNone(gold["contributions"]["GLD"]["trend"])
