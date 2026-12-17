"""Forward-only paper trials with a fixed rule for each new week.

Persist next_policy(previous_summary) once with a new, empty trial database.
Pass that saved policy to exports for the entire window, including restarts.
The previous trial's observations never enter the new trial.
"""
import json
import sqlite3
from decimal import Decimal, InvalidOperation

import challenger
from engine import START


DEFAULT_POLICY = {"cost_multiplier": 1.0, "cooldown_hours": challenger.COOLDOWN_HOURS}


def _policy(policy):
    multiplier, hours = policy["cost_multiplier"], policy["cooldown_hours"]
    if (type(multiplier) not in (int, float) or multiplier not in (1, 1.25, 1.5, 1.75, 2)
            or type(hours) is not int or hours not in range(4, 25, 4)):
        raise ValueError("Invalid weekly entry policy")
    return dict(cost_multiplier=float(multiplier), cooldown_hours=hours)


def _number(value):
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Invalid paper result")
    return amount


def _settled(summary):
    """Require a finished, reconciled window. Disclosed gaps can remain."""
    try:
        if (summary["complete"] is not True or summary.get("unresolved") or summary["error"]
                or summary["missed"] < 0 or summary["observed"] + summary["missed"] != summary["expected"]
                or summary["observed"] <= 0):
            return False
        for key in ("challenger", "trend", "hold"):
            ledger = summary[key]
            if ledger["open"] != 0 or _number(ledger["cash"]) != _number(ledger["equity"]):
                return False
        account = summary["challenger"]
        return (_number(account["cash"]) - START == _number(account["pnl"])
                and type(account["trades"]) is int and account["trades"] >= 0)
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return False


def qualifies(summary: dict) -> bool:
    """A single profitable, fully settled paper result, never a profitability guarantee."""
    return (_settled(summary) and summary["challenger"]["trades"] > 0
            and _number(summary["challenger"]["pnl"]) > 0)


def next_policy(summary: dict) -> dict:
    """Choose the next fixed policy from the completed prior window only.

    Gaps in a nonqualifying week or unresolved trades lead to a clean retry. If costs
    erased a positive gross return, require 0.25 more times break-even. For a
    loss even before costs, increase the re-entry wait by four hours. If no
    trades closed, ease one step toward the original four-hour minimum and
    break-even floor. At the limits, keep the rule for another fresh window.
    """
    policy = _policy(summary.get("policy", DEFAULT_POLICY))
    if not _settled(summary) or summary["missed"] or qualifies(summary):
        return policy
    account = summary["challenger"]
    multiple, hours = policy["cost_multiplier"], policy["cooldown_hours"]
    if account["trades"] == 0:
        multiple, hours = max(1.0, multiple - 0.25), max(4, hours - 4)
    elif sum(_number(account[key]) for key in ("pnl", "fees", "spread")) > 0:
        multiple = min(2.0, multiple + 0.25)
    else:
        hours = min(24, hours + 4)
    return dict(cost_multiplier=multiple, cooldown_hours=hours)


def exports(db: sqlite3.Connection, policy: dict) -> dict[str, bytes]:
    """Generate the current trial only. The caller supplies its pinned policy."""
    policy = _policy(policy)
    files = challenger.exports(db, 0, **policy)
    summary = json.loads(files["challenger.json"])
    summary["policy"] = policy
    files["challenger.json"] = json.dumps(summary, allow_nan=False).encode()
    return files
