"""Compare the two paper strategies on the same recorded minute boundaries."""
import argparse
import fcntl
import json
import sqlite3
import time
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median

from app import ledger_csv
from engine import COSTS, replay
from live import DATABASE, MINUTES, MINTS, iso, session_state, settle, timestamp, utc_now
from research import astra, grok, validate

PLAN = json.loads(DATABASE.with_name("selective-plan.json").read_text())
OUT = Path(__file__).parent / "exports"
FIRST = PLAN["first_slot"]
STEP = PLAN["interval"]
REVISION = PLAN["revision"]
WINDOW = REVISION["volume_window_minutes"]
START = timestamp(PLAN["session"])


def boundary(slot):
    return iso(START + timedelta(minutes=slot))


def screen(quote, past):
    data, age, issues = validate(quote, require_exit=False)
    if issues:
        return None, ", ".join(issues)
    if not past or past["mint"] != quote["mint"] or validate(past, require_exit=False)[2]:
        return None, "Missing or invalid lookback price"
    gain = (data["price_usd"] / Decimal(past["price_usd"]) - 1) * 100
    reasons = []
    if age > PLAN["maximum_age"]:
        reasons.append("Quote too old")
    if abs(data["reference_usd"] / data["price_usd"] - 1) * 100 > PLAN["maximum_spread_pct"]:
        reasons.append("Price spread too wide")
    if data["liquidity_usd"] < PLAN["minimum_liquidity"]:
        reasons.append("Low liquidity")
    if data["volume_1h_usd"] < PLAN["minimum_volume"]:
        reasons.append("Low hourly volume")
    if not PLAN["minimum_hour_pct"] <= data["momentum_pct"] <= PLAN["maximum_hour_pct"]:
        reasons.append("Hourly momentum outside range")
    if gain < Decimal(str(PLAN["minimum_gain_pct"])):
        reasons.append("Insufficient 15-minute gain")
    if min(astra(data, [])["score"], grok(data, [], live=True)["score"]) < PLAN["minimum_score"]:
        reasons.append("Score below selection threshold")
    return gain, ", ".join(reasons)


def volume_filter(slot, batches, index):
    history = []
    for minute in range(slot - WINDOW, slot):
        if not batches.get(minute):
            continue
        quote = batches[minute][index]
        data, _, issues = validate(quote, require_exit=False)
        if not issues and quote["mint"] == batches[slot][index]["mint"]:
            history.append(data["volume_1h_usd"])
    if len(history) < REVISION["minimum_volume_samples"]:
        return None, "Insufficient volume history"
    typical = median(history)
    volume = batches[slot][index]["volume_1h_usd"]
    if not volume or Decimal(volume) <= typical:
        return typical, "Hourly volume below or equal to recent median"
    return typical, ""


def evaluate(slot, batches, revised):
    previous = batches.get(slot - PLAN["lookback"])
    candidates = []
    for i, quote in enumerate(batches[slot]):
        past = previous[i] if previous else None
        gain, reason = screen(quote, past)
        typical = None
        if revised and not reason:
            typical, reason = volume_filter(slot, batches, i)
        candidates.append(dict(quote, slot=slot, gain_15m_pct=gain,
                               past_price_usd=past["price_usd"] if past else "",
                               past_at=past["decision_at"] if past else "",
                               rule_version=2 if revised else 1, median_volume=typical,
                               exit_trigger="", exit_slot=None, invalid_exit_samples=0,
                               skip_reason=reason, selected=False,
                               pending_reason="Awaiting a valid exit observation"))
    eligible = [row for row in candidates if not row["skip_reason"]]
    if eligible:
        winner = max(eligible, key=lambda row: row["gain_15m_pct"])
        winner["selected"] = True
        for row in eligible:
            if row is not winner:
                row["skip_reason"] = "Another token ranked first"
    for row in candidates:
        row["pending"] = row["selected"]
    return candidates


def exit_signal(entry, quote, high, elapsed):
    price = Decimal(quote["price_usd"])
    initial = Decimal(entry["price_usd"])
    if price <= initial * (1 - Decimal(str(REVISION["stop_pct"])) / 100):
        return "Loss threshold"
    activated = high >= initial * (1 + Decimal(REVISION["trail_activation_pct"]) / 100)
    if activated and price <= high * (1 - Decimal(REVISION["trail_distance_pct"]) / 100):
        return "Trailing threshold"
    if elapsed >= REVISION["hold_minutes"]:
        return "Time limit"
    return ""


def selective_rows(batches, through, *, first=FIRST, last=MINUTES, revised_at=REVISION["first_slot"]):
    # Process each observation once, in order. No future prices enter the screen.
    rows = []
    position = None
    next_allowed = first
    for slot in range(first, through + 1):
        batch = batches.get(slot)
        if position is not None:
            elapsed = slot - position["slot"]
            revised = position["rule_version"] == 2
            if not revised and elapsed < STEP:
                continue
            if not batch:
                position["invalid_exit_samples"] += 1
                continue
            quote = batch[position_index]
            settled = settle(position, quote, minutes=elapsed)
            if settled["exit_issue"] or timestamp(quote["observed_at"]) <= last_observed:
                position["invalid_exit_samples"] += 1
                continue
            last_observed = timestamp(quote["observed_at"])
            high = max(high, Decimal(quote["price_usd"]))
            trigger = exit_signal(position, quote, high, elapsed) if revised else "Time limit"
            if not trigger:
                continue
            position.update(settled, exit_trigger=trigger, exit_slot=slot)
            next_allowed = slot + REVISION["cooldown_minutes"]
            position = None
        if not batch or slot < next_allowed or (slot - first) % STEP:
            continue
        hold = REVISION["hold_minutes"] if slot >= revised_at else STEP
        if slot + hold > last:
            continue
        candidates = evaluate(slot, batches, slot >= revised_at)
        rows.extend(candidates)
        for i, row in enumerate(candidates):
            if row["selected"]:
                position = row
                position_index = i
                high = Decimal(row["price_usd"])
                last_observed = timestamp(row["decision_at"])
                break
    if position is not None and through == last:
        position["pending_reason"] = "Unresolved at session end — no valid exit"
    return rows


def summarize(run):
    events = run["events"]
    statuses = Counter(e["status"] for e in events)
    trades = statuses["Filled"] + statuses["Partial"]
    return dict(run["summary"], trades=trades, statuses=statuses,
                reasons=Counter(e["reason"] for e in events if e["status"] in ("Skipped", "Rejected", "Failed")),
                win_rate_pct=round(100 * run["summary"]["wins"] / trades, 2) if trades else None)


def write_atomic(path, contents):
    temp = path.with_suffix(".tmp")
    temp.write_bytes(contents)
    temp.replace(path)


def update(samples, complete):
    through = MINUTES if complete else samples[-1][0]
    shared = [(slot, rows) for slot, rows in samples if slot >= FIRST]
    original = session_state(START, shared, complete)["runs"]
    if original is None:
        original = {name: replay([], name) for name in COSTS}
    selected = selective_rows(dict(samples), through)
    selective = {name: replay(selected, name) for name in COSTS}
    observed = sum(bool(batch) for _, batch in shared)
    next_slot = FIRST + ((through-FIRST)//STEP + 1)*STEP
    picks = [row for row in selected if row["selected"]]
    holding = bool(picks and picks[-1]["pending"])
    if picks and not holding:
        next_slot = max(next_slot, picks[-1]["exit_slot"] + REVISION["cooldown_minutes"])
        next_slot += (FIRST-next_slot) % STEP
    report = dict(start=boundary(FIRST), end=boundary(MINUTES), through=boundary(through),
                  complete=complete, observed=observed, missed=through-FIRST+1-observed,
                  next_check=boundary(next_slot) if not holding and next_slot+REVISION["hold_minutes"] <= MINUTES else None,
                  checks=len(selected)//len(MINTS), selections=len(picks), holding=holding,
                  exit_triggers=Counter(row["exit_trigger"] for row in picks if not row["pending"]),
                  invalid_exit_samples=sum(row["invalid_exit_samples"] for row in picks),
                  rules=PLAN)
    OUT.mkdir(exist_ok=True)
    for label, runs in (("matched", original), ("selective", selective)):
        report[label] = {}
        for scenario, run in runs.items():
            report[label][scenario] = summarize(run)
            write_atomic(OUT / f"{label}-{scenario}.csv", ledger_csv(run))
    write_atomic(OUT / "comparison.json", (json.dumps(report, default=str, indent=2)+"\n").encode())


def monitor(once):
    last = None
    with sqlite3.connect(f"file:{DATABASE}?mode=ro", uri=True) as db:
        while True:
            start, finished = db.execute("SELECT start, complete FROM session").fetchone()
            if start != PLAN["session"]:
                raise ValueError("Comparison requires the original recorded session")
            complete = bool(finished) or utc_now() > START + timedelta(minutes=MINUTES+1)
            slot = db.execute("SELECT max(slot) FROM samples").fetchone()[0]
            if (slot, complete) != last and (slot >= FIRST or complete):
                samples = [(i, json.loads(batch)) for i, batch in db.execute(
                    "SELECT slot, quotes FROM samples WHERE slot >= ? ORDER BY slot",
                    (FIRST - max(WINDOW, PLAN["lookback"]),))]
                update(samples, complete)
                last = slot, complete
            if complete or once:
                return
            time.sleep(8)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Refresh the comparison once and exit")
    args = parser.parse_args()
    with DATABASE.with_name("comparison.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        monitor(args.once)
