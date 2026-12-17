"""Matched forward comparison on the original Kraken paper observations.

The caller pins first_slot once, before the next hourly review. A restart can
then reconstruct all three new $100 portfolios without changing the live study.
"""
import csv
import io
import json
import sqlite3
from decimal import Decimal

from live import iso
from research import timestamp
from trend import Account, HOUR, LAST, Study, fill


COOLDOWN_HOURS = 12
COST_SKIP = "Four-hour gain does not exceed round-trip cost"
WAIT_SKIP = "12-hour cooldown"
RULES = dict(
    cooldown_hours=COOLDOWN_HOURS,
    description=(
        "Use the original trend and exit rules. Enter only when the trailing four-hour gain "
        "exceeds the price rise needed to break even at current book depth, including both "
        "taker fees. Wait 12 hours after each exit before re-entering that asset."
    ),
)
FIELDS = ("simulation", "at", "slot", "account", "symbol", "action", "reason", "price",
          "units", "fee", "pnl", "bid", "ask", "fee_pct", "spread", "close", "ema12",
          "ema48", "change_4h_pct", "trending", "close_at", "break_even_pct")


def break_even_pct(account, symbol, book):
    """Uniform bid-price increase needed to recover this proposed entry cost."""
    rate = account.rate_for_volume(account.volume)
    budget = account.positions[symbol].cash / (1 + rate)
    units, spent = fill(book["asks"], budget=budget, decimals=book["lot_decimals"])
    if units < Decimal(book["ordermin"]) or spent < Decimal(book["costmin"]):
        return None
    _, gross = fill(book["bids"], quantity=units)
    exit_rate = account.rate_for_volume(account.volume + spent)
    return (spent * (1 + rate) / (gross * (1 - exit_rate)) - 1) * 100


class CostAware:
    """Add entry gates to the original trend account, preserving its exit logic."""
    name = "challenger"

    def __init__(self, trend, cost_multiplier=1, cooldown_hours=COOLDOWN_HOURS):
        self.trend = trend
        self.positions = trend.positions
        self.multiplier = Decimal(str(cost_multiplier))
        self.cooldown_hours = cooldown_hours
        self.wait_skip = f"{cooldown_hours}-hour cooldown"
        self.cost_skip = (COST_SKIP if self.multiplier == 1 else
                          f"Four-hour gain does not exceed {self.multiplier} times round-trip cost")

    def snapshot(self):
        return CostAware(self.trend.snapshot(), self.multiplier, self.cooldown_hours)

    def mark(self, books):
        return self.trend.mark(books)

    def summary(self):
        return self.trend.summary()

    def review(self, symbol, book, signal, slot, at, final_slot):
        position = self.positions[symbol]
        threshold = None
        skip = ""
        if not position.units and signal["trending"] and slot + 4 * HOUR <= final_slot:
            if slot - position.exit_slot < self.cooldown_hours * HOUR:
                skip = self.wait_skip
            else:
                threshold = break_even_pct(self.trend, symbol, book)
                if threshold is not None and signal["change_4h_pct"] <= threshold * self.multiplier:
                    skip = self.cost_skip
        # Gate only new entries. Preserve the unmodified signal in the ledger.
        allowed = dict(signal, trending=False) if skip else signal
        event = self.trend.review(symbol, book, allowed, slot, at, final_slot)
        event.update(account=self.name, trending=signal["trending"], break_even_pct=threshold)
        if skip:
            event["reason"] = skip
        return event


def exports(db: sqlite3.Connection, first_slot: int, *,
            cost_multiplier=1, cooldown_hours=COOLDOWN_HOURS) -> dict[str, bytes]:
    """Replay only rows at or after the pinned start. Never mutate the database."""
    if (type(first_slot) is not int or first_slot % HOUR or
            not 0 <= first_slot <= LAST - 4 * HOUR):
        raise ValueError("Expected an hourly start slot with four or more hours left")
    start, = db.execute("SELECT start FROM session").fetchone()
    study = Study(timestamp(start))
    gate = CostAware(Account("trend"), cost_multiplier, cooldown_hours)
    study.accounts.append(gate)
    for slot, data in db.execute(
            "SELECT slot,data FROM samples WHERE slot >= ? ORDER BY slot", (first_slot,)):
        record = json.loads(data)
        if (study.needs_review(slot) and not record.get("error")
                and any("closes" not in b for b in record["books"].values())):
            # A skipped review can leave the next depth-only mark without a signal.
            record = dict(error="Awaiting completed hourly history")
        try:
            study.apply(slot, record)
        except ValueError as exc:
            if str(exc) != "Insufficient visible book depth":
                raise
            # Study.apply stages all accounts before committing the matched mark.
            study.apply(slot, dict(error=str(exc)))

    complete = study.last_slot == LAST
    accounts = {account.name: account.summary() for account in study.accounts}
    error = study.error
    if complete and any(a["open"] for a in accounts.values()):
        error = "Unresolved final positions. Values use the latest valid book."
    summary = dict(
        simulation=True, first_slot=first_slot, start=iso(study.time_at(first_slot)),
        end=iso(study.time_at(LAST)), through=study.history[-1]["at"] if study.observed else None,
        started=study.observed > 0, complete=complete, observed=study.observed,
        expected=LAST - first_slot + 1, missed=max(0, study.last_slot - first_slot + 1) - study.observed,
        rules=RULES, error=error, **accounts,
        cost_skips=sum(e["reason"] == gate.cost_skip for e in study.events),
        cooldown_skips=sum(e["reason"] == gate.wait_skip for e in study.events),
    )
    if gate.multiplier != 1 or cooldown_hours != COOLDOWN_HOURS:
        summary["rules"] = dict(
            cost_multiplier=gate.multiplier, cooldown_hours=cooldown_hours,
            description=(
                "Use the original trend and exit rules. The four-hour gain must exceed "
                f"{gate.multiplier} times the break-even price rise at current book depth, "
                f"including both taker fees. Wait {cooldown_hours} hours after each exit "
                "before re-entering that asset."
            ),
        )
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(study.events)
    return {
        "challenger.json": json.dumps(summary, default=float, allow_nan=False).encode(),
        "challenger-ledger.csv": stream.getvalue().encode(),
    }
