"""Read-only replay data and deterministic, independent mock research adapters."""
import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

FIXTURE = Path(__file__).parent / "data" / "overnight.csv"
PRICES = ("price_usd", "reference_usd", "exit_usd")
NUMERIC = PRICES + ("liquidity_usd", "volume_1h_usd", "holders", "top10_pct",
                    "momentum_pct", "surcharge_bps")
THRESHOLD = 65


def read_snapshots(path=FIXTURE):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("Expected timestamp with timezone")
    return parsed


def validate(row, *, require_exit=True):
    issues = []
    values = {}
    for key in ("source", "token", "decision_at", "observed_at", *NUMERIC):
        if key == "exit_usd" and not require_exit:
            continue
        if not row.get(key):
            issues.append(f"Missing {key}")
        elif key in NUMERIC:
            try:
                value = Decimal(row[key])
                if not value.is_finite() or (key != "momentum_pct" and value < 0):
                    raise ValueError
                if key in PRICES and value == 0:
                    raise ValueError
                if (key == "top10_pct" and value > 100) or (key == "surcharge_bps" and value > 9000):
                    raise ValueError
                values[key] = value
            except (ValueError, InvalidOperation):
                issues.append(f"Invalid {key}")
    age = None
    if row.get("observed_at") and row.get("decision_at"):
        try:
            age = (timestamp(row["decision_at"]) - timestamp(row["observed_at"])).total_seconds()
            if age < 0:
                issues.append("Future observation")
            elif age > 120:
                issues.append("Stale snapshot")
        except ValueError:
            issues.append("Invalid observation time")
    if "reference_usd" in values and "price_usd" in values:
        if abs(values["reference_usd"] / values["price_usd"] - 1) > Decimal("0.05"):
            issues.append("Conflicting prices")
    return values, age, issues


def assessment(name, issues, factors=None, flags=()):
    if issues:
        return dict(model=name, adapter="Mock", score=None, passes=None,
                    reasons=["Assessment withheld"], flags=list(issues))
    score = sum(points for points, _ in factors)
    return dict(model=name, adapter="Mock", score=score, passes=score >= THRESHOLD,
                reasons=[f"+{points} {explanation}" for points, explanation in factors],
                flags=list(flags))


def astra(data, issues):
    if issues:
        return assessment("Astra", issues)
    momentum = data["momentum_pct"]
    volume = data["volume_1h_usd"]
    depth = data["liquidity_usd"]
    holders = data["holders"]
    flags = []
    if depth < 1500:
        flags.append("Limited liquidity")
    if momentum >= 15:
        flags.append("Sharp recent move")
    if volume < 1000:
        flags.append("Low volume")
    return assessment("Astra", [], [
        (min(30, max(0, 20 + int(momentum))), f"Momentum {momentum}%"),
        (30 if volume >= 2000 else 10, f"Hourly volume ${volume:,}"),
        (min(20, int(depth / 200)), f"Liquidity ${depth:,}"),
        (20 if holders >= 1000 else 5, f"{holders:,} holders"),
    ], flags)


def grok(data, issues, *, live=False):
    if issues:
        return assessment("Grok", issues)
    group = "Top holders" if live else "Top ten"
    concentration = data["top10_pct"]
    holders = data["holders"]
    depth = data["liquidity_usd"]
    turnover = data["volume_1h_usd"] / max(1, depth)
    flags = []
    if concentration > 40:
        flags.append("High concentration")
    if holders < 500:
        flags.append("Small holder base")
    if turnover > 2:
        flags.append("Volume exceeds twice the pool")
    if data["surcharge_bps"]:
        flags.append("Elevated fees")
    return assessment("Grok", [], [
        (max(0, 40 - int(concentration / 2)), f"{group} own {concentration}%"),
        (30 if holders >= 500 else 5, f"{holders:,} holders"),
        (min(20, int(depth / 100)), f"Pool depth ${depth:,}"),
        (10 if turnover >= Decimal("0.25") else 0, f"Hourly turnover {turnover:.2f}×"),
    ], flags)
