"""Paper-only execution. All monetary calculations use USD rounded to cents."""
from decimal import Decimal, ROUND_HALF_UP

from research import astra, grok, timestamp, validate

START = Decimal("100.00")
SIZE = Decimal("15.00")
COSTS = {"baseline": (30, 15), "conservative": (100, 60)}


def cents(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def execute(balance, data, scenario):
    depth = data["liquidity_usd"]
    if depth < 500:
        return {"status": "Failed", "reason": "Liquidity below $500"}
    fee_bps, impact_bps = COSTS[scenario]
    fee_rate = (fee_bps + data["surcharge_bps"]) / 10000
    impact = Decimal(impact_bps) / 10000
    # Reserve entry fees and cap the virtual notional at 1% of pool depth.
    size = min(SIZE, depth / 100, balance / (1 + fee_rate)).quantize(
        Decimal("0.01"), rounding="ROUND_DOWN")
    if size < 1:
        return {"status": "Failed", "reason": "Less than $1 available"}
    entry = data["price_usd"] * (1 + impact)
    exit_price = data["exit_usd"] * (1 - impact)
    proceeds = cents(size * exit_price / entry)
    fees = cents(size * fee_rate) + cents(proceeds * fee_rate)
    quoted = cents(size * data["exit_usd"] / data["price_usd"])
    partial = size < SIZE
    return dict(status="Partial" if partial else "Filled",
                reason="Limited by available cash or pool depth" if partial else "",
                fill=size, entry_price=entry, exit_price=exit_price,
                proceeds=proceeds, fees=fees, impact=quoted - proceeds,
                pnl=proceeds - size - fees)


def replay(rows, scenario="baseline"):
    fee_bps, impact_bps = COSTS[scenario]
    balance = peak = START
    drawdown = fees = impact = Decimal(0)
    events = []
    last_time = None
    for index, row in enumerate(rows, 1):
        live = "pending" in row
        data, age, issues = validate(row, require_exit=not live)
        # Forward prices and times are available only during settlement.
        evidence = {k: v for k, v in data.items() if k != "exit_usd"}
        analyst = astra(evidence, issues)
        reviewer = grok(evidence, issues, live=live)
        agree = None if issues else analyst["passes"] == reviewer["passes"]
        result = dict(status="Rejected", reason="", fill=0,
                      fees=0, impact=0, pnl=None, entry_price=None,
                      exit_price=None, proceeds=None)
        if issues:
            result['reason'] = ', '.join(issues)
        elif not agree:
            result["reason"] = "Models disagree"
        elif not analyst["passes"]:
            result["reason"] = "Both scores below 65"
        elif row.get("skip_reason"):
            result.update(status="Skipped", reason=row["skip_reason"])
        elif live and row["pending"]:
            result.update(status="Pending", reason=row.get("pending_reason", "Awaiting next observation"))
        elif live and row["exit_issue"]:
            result["reason"] = "Exit unavailable — " + row["exit_issue"]
        else:
            try:
                decision = timestamp(row["decision_at"])
                end = timestamp(row.get("exit_at") or "")
                if end <= decision or (last_time and last_time > decision):
                    raise ValueError
                if live:
                    data["exit_usd"] = Decimal(row["exit_usd"])
                last_time = end
                result.update(execute(balance, data, scenario))
            except ValueError:
                result["reason"] = "Missing, invalid or overlapping replay time"
        balance += result["pnl"] or 0
        fees += result["fees"]
        impact += result["impact"]
        peak = max(peak, balance)
        drawdown = max(drawdown, (peak - balance) / peak * 100)
        events.append(dict(id=index, simulation=True, scenario=scenario, snapshot=row,
                           age=age, astra=analyst, grok=reviewer, agree=agree,
                           flags=sorted(set(analyst["flags"] + reviewer["flags"])),
                           balance=balance, **result))
    rated = [e for e in events if e["agree"] is not None]
    fills = [e for e in events if e["pnl"] is not None]
    summary = dict(start=START, end=balance, pnl=balance-START, drawdown=cents(drawdown),
                   fees=fees, impact=impact, fee_bps=fee_bps, impact_bps=impact_bps,
                   wins=sum(e["pnl"] > 0 for e in fills), losses=sum(e["pnl"] < 0 for e in fills),
                   flat=sum(e["pnl"] == 0 for e in fills),
                   agreed=sum(e["agree"] for e in rated), rated=len(rated),
                   flagged=sum(bool(e["flags"]) for e in events),
                   rejected=sum(e["status"] == "Rejected" for e in events),
                   failed=sum(e["status"] == "Failed" for e in events))
    return dict(simulation=True, scenario=scenario, summary=summary, events=events)
