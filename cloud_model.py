"""Advance an existing Astra SQLite study, one scheduled sample at a time.

The caller owns the connection, durable checkpoints and scheduling. Each collector
is single-threaded. No new study windows or on-disk exports are created here.
"""
import csv
import io
import json
import sqlite3
from datetime import datetime, timedelta
from http.client import HTTPException

import equities
import selective_run
import trend_run
from app import ledger_csv
from live import iso
from research import timestamp
from selective_run import MINUTE
from trend import STEP, Study


FEED_ERRORS = (OSError, HTTPException, ValueError, ArithmeticError, KeyError,
               IndexError, TypeError, AttributeError)
EMPTY_LEDGER = b"simulation,scenario,token,decision_at,status,reason,fill,fees,impact,pnl,balance\r\n"


class Collector:
    def __init__(self, name: str, db: sqlite3.Connection):
        if name not in ("trend", "selective", "stocks", "gold"):
            raise ValueError("Unknown paper study")
        self.name = name
        self.db = db
        self._restore()

    def _restore(self):
        # Never call the local runners' initializers, which start new sessions
        # when the database is empty.
        rows = self.db.execute("SELECT * FROM session LIMIT 2").fetchall()
        if len(rows) != 1:
            raise ValueError("Expected exactly one saved session")
        self.retry_at = None
        if self.name == "selective":
            start, self.final_slot = rows[0]
            self.start = timestamp(start)
            self.batches = {slot: json.loads(quotes) for slot, quotes in
                            self.db.execute("SELECT slot,quotes FROM samples ORDER BY slot")}
            self._through = max(self.batches, default=-1)
            if (self.final_slot < 0 or min(self.batches, default=0) < 0
                    or self._through > self.final_slot):
                raise ValueError("Selective samples outside recorded study")
            self._selective_report = None
            return
        if self.name == "trend":
            start, = rows[0]
            self.study = Study(timestamp(start))
        else:
            market, previous, schedule = rows[0]
            if market != self.name or json.loads(schedule) != list(map(iso, equities.BARS)):
                raise ValueError("Recorded market or schedule differs")
            self.study = equities.EquityStudy(market, json.loads(previous))
        self.final_slot = self.study.final_slot
        self.start = self.study.start
        for slot, data in self.db.execute("SELECT slot,data FROM samples ORDER BY slot"):
            self.study.apply(slot, json.loads(data))

    @property
    def last_slot(self) -> int:
        return self._through if self.name == "selective" else self.study.last_slot

    def due(self) -> datetime | None:
        if self.last_slot >= self.final_slot:
            return None
        slot = self.last_slot + 1
        if self.name == "selective":
            return self.start + slot * MINUTE
        if self.name == "trend":
            return self.study.time_at(slot)
        return self.retry_at or equities.BARS[slot] + timedelta(seconds=45)

    def tick(self, now: datetime) -> bool:
        """Return True only when a sample (including a recorded gap) commits."""
        due = self.due()
        if due is None or now < due:
            return False
        if self.name == "selective":
            self._selective_tick(now)
            return True
        if self.name == "trend":
            elapsed = now - self.start
            slot = min(self.final_slot, elapsed // STEP)
            if elapsed - slot * STEP > timedelta(seconds=90):
                sample = dict(at=iso(now), error="Missed scheduled observation")
                self.study.apply(slot, sample)
            else:
                sample = trend_run.sample_slot(self.study, slot)
        else:
            slot = self.last_slot + 1
            if now - equities.BARS[slot] > equities.MAX_DELAY:
                sample = dict(at=iso(equities.BARS[slot]), error="Missing completed bar after 25 minutes")
                self.study.apply(slot, sample)
            else:
                try:
                    sample = equities.observe(self.study, slot)
                    self.study.apply(slot, sample)
                except FEED_ERRORS as exc:
                    print(iso(now), self.name, slot, type(exc).__name__, str(exc)[:120], flush=True)
                    self.study.error = "Awaiting complete price data"
                    self.retry_at = now + MINUTE
                    return False
            self.retry_at = None
        try:
            with self.db:
                self.db.execute("INSERT INTO samples(slot,data) VALUES (?,?)",
                                (slot, json.dumps(sample, default=str, allow_nan=False)))
        except (sqlite3.Error, TypeError, ValueError):
            # Study.apply stages accounts in memory before the database insert.
            # Never publish a position that failed to commit.
            self._restore()
            raise
        return True

    def _selective_tick(self, now):
        elapsed = now - self.start
        slot = min(self.final_slot, elapsed // MINUTE)
        batch, error = [], ""
        if elapsed - slot * MINUTE > timedelta(seconds=15):
            error = "Missed minute"
        else:
            try:
                batch = selective_run.sample()
            except FEED_ERRORS as exc:
                error = type(exc).__name__
        with self.db:
            self.db.execute("INSERT INTO samples(slot,quotes,error) VALUES (?,?,?)",
                            (slot, json.dumps(batch, allow_nan=False), error))
        self.batches[slot] = batch
        self._through = slot
        self._selective_report = None

    def _state(self):
        if self.name != "selective":
            return self.study.report()
        if self._selective_report is None:
            self._selective_report = selective_run.report(
                self.start, self.final_slot, self.batches, self.last_slot)
        return self._selective_report

    def report(self) -> dict:
        return json.loads(json.dumps(self._state(), default=float, allow_nan=False))

    def exports(self) -> dict[str, bytes]:
        # Write CSV from the original Decimal values, preserving the local
        # precision, field order and line endings even after a restart.
        state = self._state()
        payload = json.dumps(state, default=float, allow_nan=False).encode()
        if self.name == "selective":
            files = {"selective.json": payload}
            for scenario, run in state["runs"].items():
                files[f"selective-run-{scenario}.csv"] = ledger_csv(run) or EMPTY_LEDGER
            return files
        files = {f"{self.name}.json": payload + b"\n"}
        for suffix, rows in (("ledger", state["events"]), ("equity", state["history"])):
            if rows:
                stream = io.StringIO(newline="")
                writer = csv.DictWriter(stream, fieldnames=rows[0])
                writer.writeheader()
                writer.writerows(rows)
                files[f"{self.name}-{suffix}.csv"] = stream.getvalue().encode()
        return files
