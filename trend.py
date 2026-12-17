"""Seven-day spot paper simulation. Inputs are recorded public market snapshots."""
from copy import copy
from datetime import timedelta
from decimal import Decimal, ROUND_DOWN
from dataclasses import dataclass

from engine import START, cents
from live import iso

PAIRS = {"BTC": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD"}
STEP = timedelta(minutes=5)
HOUR = 12
LAST = 7 * 24 * HOUR
ZERO = Decimal(0)
ALLOCATION = {"BTC": Decimal("33.34"), "ETH": Decimal("33.33"), "SOL": Decimal("33.33")}


def fee_rate(volume):
    # Published Kraken Pro spot taker tiers. Each virtual account starts at zero volume.
    if volume >= 10000:
        return Decimal("0.0038")
    if volume >= 2500:
        return Decimal("0.006")
    return Decimal("0.008")


def ema(values, period):
    average = sum(values[:period]) / period
    alpha = Decimal(2) / (period + 1)
    for value in values[period:]:
        average += alpha * (value - average)
    return average


def indicators(closes, *, bars_per_hour=1, history_size=240):
    prices = [Decimal(p) for p in closes]
    if len(prices) != history_size or not all(p.is_finite() and p > 0 for p in prices):
        raise ValueError("Incomplete or invalid price history")
    fast, slow = ema(prices, 12 * bars_per_hour), ema(prices, 48 * bars_per_hour)
    change = (prices[-1] / prices[-1 - 4 * bars_per_hour] - 1) * 100
    return dict(close=prices[-1], ema12=fast, ema48=slow, change_4h_pct=change,
                trending=prices[-1] > fast > slow and change > 0)


def fill(levels, *, budget=None, quantity=None, decimals=8):
    """Spend up to the quote budget, or value a specified quantity at recorded depth."""
    units = amount = ZERO
    step = Decimal(1).scaleb(-decimals)
    for price, depth, _updated_at in levels:
        price, depth = Decimal(price), Decimal(depth)
        if quantity is None:
            needed = ((budget - amount) / price).quantize(step, rounding=ROUND_DOWN)
        else:
            needed = quantity - units
        taken = min(depth, needed)
        units += taken
        amount += taken * price
        if taken == needed:
            return units, amount
    raise ValueError("Insufficient visible book depth")


@dataclass
class Sleeve:
    cash: Decimal
    units: Decimal = ZERO
    basis: Decimal = ZERO
    entry_slot: int = -1
    exit_slot: int = -1000


class Account:
    def __init__(self, name, allocation=ALLOCATION, rate_for_volume=fee_rate):
        self.name = name
        self.rate_for_volume = rate_for_volume
        self.positions = {key: Sleeve(cash) for key, cash in allocation.items()}
        self.peak = START
        self.drawdown = self.volume = self.fees = self.spread = ZERO
        self.profits = []
        self.values = allocation.copy()

    def snapshot(self):
        other = copy(self)
        other.positions = {key: copy(pos) for key, pos in self.positions.items()}
        other.profits = self.profits.copy()
        other.values = self.values.copy()
        return other

    def review(self, symbol, book, signal, slot, at, final_slot=LAST):
        pos = self.positions[symbol]
        rate = self.rate_for_volume(self.volume)
        bid = Decimal(book["bids"][0][0])
        ask = Decimal(book["asks"][0][0])
        mid = (bid + ask) / 2
        event = dict(simulation=True, at=at, slot=slot, account=self.name, symbol=symbol,
                     action="Skipped", reason="", price=None, units=ZERO, fee=ZERO, pnl=None,
                     bid=bid, ask=ask, fee_pct=rate * 100, spread=ZERO, **signal)
        can_enter = signal["trending"] or self.name == "hold"
        if pos.units:
            age = slot - pos.entry_slot
            reason = ""
            if slot == final_slot:
                reason = "End of seven-day session" if final_slot == LAST else "Final session close"
            elif self.name == "trend":
                if age >= 24 * HOUR:
                    reason = "24-hour limit"
                elif signal["trending"] is None:
                    event.update(action="Held", reason="Trend history unavailable")
                    return event
                elif age >= 4 * HOUR and not signal["trending"]:
                    reason = "Trend conditions ended"
            if not reason:
                event.update(action="Held", reason="Minimum holding period" if age < 4 * HOUR else "Trend intact")
                return event
            units, amount = fill(book["bids"], quantity=pos.units)
            if units < Decimal(book["ordermin"]) or amount < Decimal(book["costmin"]):
                event["reason"] = "Exit below venue minimum"
                return event
            fee = amount * rate
            profit = amount - fee - pos.basis
            self.profits.append(profit)
            pos.cash += amount - fee
            pos.units = pos.basis = ZERO
            pos.exit_slot = slot
            event.update(action="Exit", reason=reason, pnl=profit, spread=mid * units - amount)
        elif not can_enter:
            event["reason"] = "Trend history unavailable" if signal["trending"] is None else "Trend conditions unmet"
            return event
        elif slot + 4 * HOUR > final_slot:
            event["reason"] = "Less than four hours left"
            return event
        elif slot - pos.exit_slot < 4 * HOUR:
            event["reason"] = "Four-hour cooldown"
            return event
        else:
            units, amount = fill(book["asks"], budget=pos.cash / (1 + rate), decimals=book["lot_decimals"])
            if units < Decimal(book["ordermin"]) or amount < Decimal(book["costmin"]):
                event["reason"] = "Entry below venue minimum"
                return event
            fee = amount * rate
            pos.basis = amount + fee
            pos.cash -= pos.basis
            pos.units = units
            pos.entry_slot = slot
            reason = "Equal-weight benchmark" if self.name == "hold" else "Uptrend confirmed"
            event.update(action="Entry", reason=reason, spread=amount - mid * units)
        self.volume += amount
        self.fees += fee
        self.spread += event["spread"]
        event.update(price=amount / units, units=units, fee=fee)
        return event

    def mark(self, books):
        # Estimate simultaneous liquidation in the same fixed order as final settlement.
        volume = self.volume
        for symbol, pos in self.positions.items():
            value = pos.cash
            if pos.units:
                _, proceeds = fill(books[symbol]["bids"], quantity=pos.units)
                value += proceeds * (1 - self.rate_for_volume(volume))
                volume += proceeds
            self.values[symbol] = value
        equity = sum(self.values.values())
        self.peak = max(self.peak, equity)
        self.drawdown = max(self.drawdown, (self.peak - equity) * 100 / self.peak)
        return cents(equity)

    def summary(self):
        equity = sum(self.values.values())
        return dict(equity=cents(equity), pnl=cents(equity - START),
                    cash=cents(sum(p.cash for p in self.positions.values())),
                    fees=cents(self.fees), spread=self.spread.quantize(Decimal("0.0001")),
                    volume=cents(self.volume), drawdown=cents(self.drawdown),
                    open=sum(p.units > 0 for p in self.positions.values()),
                    trades=len(self.profits), wins=sum(p > 0 for p in self.profits),
                    losses=sum(p < 0 for p in self.profits), flat=self.profits.count(0))


class Study:
    allocation = ALLOCATION
    final_slot = LAST
    rate_for_volume = staticmethod(fee_rate)
    signal = staticmethod(indicators)
    source = "Kraken Pro spot"

    def __init__(self, start):
        self.start = start
        self.accounts = [Account(name, self.allocation, self.rate_for_volume) for name in ("trend", "hold")]
        self.events = []
        self.history = [dict(at=iso(start), trend=START, hold=START, simulation=True)]
        self.signals = {}
        self.reasons = {}
        self.books = {}
        self.last_slot = -1
        self.last_review = -1
        self.observed = 0
        self.error = ""

    def needs_review(self, slot):
        return slot == self.final_slot or slot // HOUR > self.last_review // HOUR

    def time_at(self, slot):
        return self.start + slot * STEP

    def apply(self, slot, sample):
        if slot <= self.last_slot or slot > self.final_slot:
            raise ValueError("Out-of-order snapshot")
        if sample.get("error"):
            self.last_slot = slot
            self.error = sample["error"]
            return
        # Stage both accounts together. Bad depth on one asset invalidates this entire mark.
        books, at = sample["books"], sample["at"]
        accounts = [account.snapshot() for account in self.accounts]
        signals, reasons = self.signals.copy(), self.reasons.copy()
        events = []
        review = self.needs_review(slot)
        if review:
            for symbol in self.allocation:
                book = books[symbol]
                if book.get("history_error"):
                    # A current price can value holdings and settle time-based exits
                    # even when a prior candle needed for the signal is missing.
                    signal = dict(close=None, ema12=None, ema48=None, change_4h_pct=None,
                                  trending=None, close_at=None)
                else:
                    signal = self.signal(book["closes"])
                    signal["close_at"] = book["close_at"]
                signals[symbol] = signal
        for account in accounts:
            if account.name == "hold" and self.observed and slot != self.final_slot:
                continue
            for symbol, position in account.positions.items():
                overdue = position.units and slot - position.entry_slot >= 24 * HOUR
                if not review and not overdue:
                    continue
                event = account.review(symbol, books[symbol], signals[symbol], slot, at, self.final_slot)
                events.append(event)
                if account.name == "trend":
                    reasons[symbol] = event["reason"]
        values = {a.name: a.mark(books) for a in accounts}
        self.accounts, self.signals, self.reasons = accounts, signals, reasons
        self.events.extend(events)
        self.last_slot = slot
        if review:
            self.last_review = slot
        self.error = ""
        self.observed += 1
        self.books = books
        self.history.append(dict(at=at, simulation=True, **values))

    def report(self):
        complete = self.last_slot == self.final_slot
        next_slot = min(self.final_slot, max(self.last_slot+1, (self.last_review // HOUR + 1) * HOUR))
        trend, hold = self.accounts
        assets = []
        for symbol, book in self.books.items():
            assets.append(dict(symbol=symbol, bid=Decimal(book["bids"][0][0]),
                               ask=Decimal(book["asks"][0][0]), held=bool(trend.positions[symbol].units),
                               reason=self.reasons[symbol], **self.signals[symbol],
                               trend_pnl=cents(trend.values[symbol] - self.allocation[symbol]),
                               hold_pnl=cents(hold.values[symbol] - self.allocation[symbol])))
        through = self.history[-1]["at"] if self.observed else None
        error = self.error
        if complete and any(p.units for a in self.accounts for p in a.positions.values()):
            error = "Unresolved final positions. Values use the latest valid book."
        return dict(simulation=True, source=self.source, fee_pct=self.rate_for_volume(0)*100,
                    start=iso(self.start), end=iso(self.time_at(self.final_slot)), through=through,
                    observed=self.observed, expected=self.final_slot+1, missed=self.last_slot+1-self.observed,
                    complete=complete, error=error, assets=assets,
                    next_review=None if complete else iso(self.time_at(next_slot)),
                    trend=trend.summary(), hold=hold.summary(), events=self.events,
                    history=self.history if self.observed else [])
