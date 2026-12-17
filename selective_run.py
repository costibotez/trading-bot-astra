"""Forward-only selective benchmark alongside the existing seven-day crypto run."""
import fcntl
import json
import sqlite3
import time
from collections import Counter
from datetime import timedelta
from http.client import HTTPException
from pathlib import Path

from app import ledger_csv
from compare import PLAN, REVISION, STEP, WINDOW, selective_rows, write_atomic
from engine import COSTS, replay
from live import INTERVAL, MINTS, iso, sample, timestamp, utc_now

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "data" / "selective.sqlite3"
OUT = ROOT / "exports"
MINUTE = timedelta(seconds=INTERVAL)


def report(start, last, batches, through):
    rows = selective_rows(batches, through, first=WINDOW, last=last, revised_at=WINDOW)
    picks = [row for row in rows if row["selected"]]
    holding = bool(picks and picks[-1]["pending"])
    earliest = max(through + 1, WINDOW)
    if picks and not holding:
        earliest = max(earliest, picks[-1]["exit_slot"] + REVISION["cooldown_minutes"])
    next_slot = earliest + (WINDOW-earliest) % STEP
    ready = not holding and next_slot + REVISION["hold_minutes"] <= last
    observed = sum(bool(batch) for batch in batches.values())
    complete = through == last
    error = ""
    if through >= 0 and not batches.get(through):
        error = "Latest observation unavailable"
    if complete and holding:
        error = "Unresolved position at session end"
    rules = dict(PLAN, session=iso(start), first_slot=WINDOW, revision=dict(REVISION, first_slot=WINDOW))
    return dict(simulation=True, start=iso(start), end=iso(start+last*MINUTE),
                through=iso(start+through*MINUTE) if through >= 0 else None,
                complete=complete, observed=observed, expected=last+1, missed=through+1-observed,
                next_check=iso(start+next_slot*MINUTE) if ready else None,
                checks=len(rows)//len(MINTS), selections=len(picks), holding=holding,
                exit_triggers=Counter(row["exit_trigger"] for row in picks if not row["pending"]),
                invalid_exit_samples=sum(row["invalid_exit_samples"] for row in picks),
                rules=rules, error=error, runs={name: replay(rows, name) for name in COSTS})


def export(state):
    for scenario, run in state["runs"].items():
        content = ledger_csv(run) or b"simulation,scenario,token,decision_at,status,reason,fill,fees,impact,pnl,balance\r\n"
        write_atomic(OUT / f"selective-run-{scenario}.csv", content)
    write_atomic(OUT / "selective.json", json.dumps(state, default=float, allow_nan=False).encode())


def run(db):
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS session (start TEXT, last_slot INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS samples (slot INTEGER PRIMARY KEY, quotes TEXT, error TEXT)")
        window = db.execute("SELECT start, last_slot FROM session").fetchone()
        if not window:
            end = timestamp(json.loads((OUT / "trend.json").read_text())["end"])
            last = (end-utc_now()) // MINUTE
            if last < WINDOW + REVISION["hold_minutes"]:
                raise SystemExit("The scheduled study has insufficient time left.")
            window = (iso(end - last*MINUTE), last)
            db.execute("INSERT INTO session VALUES (?,?)", window)
    start, last = timestamp(window[0]), window[1]
    batches = {slot: json.loads(data) for slot, data in db.execute("SELECT slot,quotes FROM samples")}
    through = max(batches, default=-1)
    export(report(start, last, batches, through))
    while through < last:
        elapsed = utc_now()-start
        wait = ((through+1)*MINUTE-elapsed).total_seconds()
        if wait > 0:
            time.sleep(min(INTERVAL, wait))
            continue
        through = min(last, elapsed // MINUTE)
        batch = []
        error = ""
        if (elapsed-through*MINUTE).total_seconds() > 15:
            error = "Missed minute"
        else:
            try:
                batch = sample()
            except (OSError, HTTPException, ValueError, ArithmeticError, KeyError, TypeError, AttributeError) as exc:
                error = type(exc).__name__
        with db:
            db.execute("INSERT INTO samples VALUES (?,?,?)", (through, json.dumps(batch), error))
        batches[through] = batch
        export(report(start, last, batches, through))


if __name__ == "__main__":
    with DATABASE.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect(DATABASE) as connection:
            run(connection)
