"""Compact cross-study results derived from an existing set of paper snapshots."""
from collections import defaultdict
from decimal import Decimal


def percentage(part, total):
    return round(100 * part / total, 2) if total else None


def cash_marks(study, account):
    """Count valid marks at which the entire portfolio was in cash."""
    marks = study["history"][1:]  # omit the synthetic starting balance
    changes = defaultdict(int)
    for event in study["events"]:
        if event["account"] == account:
            changes[event["at"]] += {"Entry": 1, "Exit": -1}.get(event["action"], 0)
    positions = cash = 0
    for mark in marks:
        positions += changes[mark["at"]]
        cash += positions == 0
    return percentage(cash, len(marks))


def account_summary(summary, start=100):
    closed = summary["wins"] + summary["losses"] + summary["flat"]
    return dict(equity=summary.get("equity", summary.get("end")), pnl=summary["pnl"],
                return_pct=percentage(summary["pnl"], start), drawdown=summary["drawdown"],
                fees=summary["fees"], open=summary.get("open", 0), trades=closed,
                wins=summary["wins"], losses=summary["losses"], flat=summary["flat"],
                win_rate_pct=percentage(summary["wins"], closed))


def summarize(key, study):
    info = {k: study[k] for k in ("start", "end", "through", "complete", "observed",
                                  "missed", "expected", "error")}
    info["coverage_pct"] = percentage(study["observed"], study["observed"] + study["missed"])
    accounts = {}
    if key == "selective":
        info.update({k: study[k] for k in ("checks", "selections", "exit_triggers",
                                           "invalid_exit_samples")})
        symbols = {token: {} for token in ("BONK", "WIF", "POPCAT")}
        for name in ("baseline", "conservative"):
            run = study["runs"][name]
            s = run["summary"]
            accounts[name] = dict(account_summary(s, s["start"]), impact=s["impact"],
                                  fee_bps=s["fee_bps"], impact_bps=s["impact_bps"],
                                  open=int(study["holding"]))
            amounts = defaultdict(Decimal)
            for event in run["events"]:
                if event["pnl"] is not None:
                    amounts[event["snapshot"]["token"]] += Decimal(str(event["pnl"]))
            for symbol in symbols:
                symbols[symbol][name] = float(amounts[symbol])
    else:
        info.update({k: study[k] for k in ("source", "fee_pct", "market_open", "next_sample",
                                          "missing_signals", "modeled_half_spread_pct") if k in study})
        for name in ("trend", "hold"):
            s = study[name]
            accounts[name] = dict(account_summary(s), spread=s["spread"], cash=s["cash"],
                                  cash_mark_pct=cash_marks(study, name))
        symbols = {asset["symbol"]: {name: asset.get(name + "_pnl") for name in accounts}
                   for asset in study["assets"]}
    primary, other = accounts.values()
    gap = Decimal(str(primary["equity"])) - Decimal(str(other["equity"]))
    return dict(info, accounts=accounts, contributions=symbols, difference=float(gap),
                unresolved=study["complete"] and any(a["open"] for a in accounts.values()))


def build(reports):
    """Return a JSON report without copying ledgers or blending study periods."""
    studies = {key: summarize(key, reports[key]) for key in ("trend", "selective", "stocks", "gold")}
    return dict(simulation=True, complete=all(s["complete"] for s in studies.values()),
                studies=studies)
