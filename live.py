"""Read-only Solana quotes. Every observation uses the same pinned mint on both feeds."""
import json
import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
import sqlite3
from urllib.request import Request, urlopen

from engine import COSTS, replay
from research import timestamp, validate

MINTS = {
    "BONK": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
    "WIF": "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm",
    "POPCAT": "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr",
}
ADDRESSES = ",".join(MINTS.values())
JUPITER = "https://api.jup.ag/tokens/v2/search?query=" + ADDRESSES
DEX = "https://api.dexscreener.com/tokens/v1/solana/" + ADDRESSES
INTERVAL = 60


def utc_now():
    return datetime.now(timezone.utc)


def iso(value):
    return value.isoformat().replace("+00:00", "Z")


def fetch_json(url):
    context = ssl.create_default_context()
    if not ssl.get_default_verify_paths().cafile and Path("/etc/ssl/cert.pem").exists():
        context.load_verify_locations("/etc/ssl/cert.pem")
    request = Request(url, headers={"User-Agent": "AstraDesk/1.0", "Accept": "application/json"})
    with urlopen(request, context=context, timeout=8) as response:
        received = parsedate_to_datetime(response.headers["Date"])
        items = json.loads(response.read(2_000_000), parse_float=Decimal)
    return items, received


def fetch(url):
    items, received = fetch_json(url)
    if not isinstance(items, list):
        raise ValueError("Unexpected market response")
    return items, received


def numeric(value):
    try:
        result = Decimal(str(value))
        if result.is_finite() and abs(result) <= 10**18 and result.as_tuple().exponent >= -40:
            return format(result, "f")
    except InvalidOperation:
        pass
    return ""


def snapshots(tokens, pairs, reference_time, now):
    by_mint = {item["id"]: item for item in tokens}
    refs = {}
    for pair in pairs:
        if pair.get("chainId") != "solana":
            continue
        mint = pair["baseToken"]["address"]
        depth = Decimal(numeric((pair.get("liquidity") or {}).get("usd")) or 0)
        if depth > refs.get(mint, (0, ""))[0]:
            refs[mint] = (depth, numeric(pair.get("priceUsd")))
    rows = []
    for symbol, mint in MINTS.items():
        token = by_mint.get(mint, {})
        stats = token.get("stats1h") or {}
        sides = [numeric(stats.get(key)) for key in ("buyVolume", "sellVolume")]
        volume = sum(map(Decimal, sides)) if all(sides) else None
        try:
            observed = iso(timestamp(token.get("updatedAt") or ""))
        except ValueError:
            observed = ""
        ref = refs.get(mint, (0, ""))[1]
        if not -5 <= (now - reference_time).total_seconds() <= 120:
            ref = ""
        rows.append(dict(source="Jupiter + DEX Screener", token=symbol, mint=mint,
                         observed_at=observed, decision_at=iso(now), reference_at=iso(reference_time),
                         price_usd=numeric(token.get("usdPrice")), reference_usd=ref,
                         liquidity_usd=numeric(token.get("liquidity")), volume_1h_usd=numeric(volume),
                         holders=numeric(token.get("holderCount")), momentum_pct=numeric(stats.get("priceChange")),
                         top10_pct=numeric((token.get("audit") or {}).get("topHoldersPercentage")),
                         surcharge_bps="0", exit_at="", exit_usd="", exit_observed_at="",
                         exit_reference_usd="", exit_issue="", pending=True))
    return rows


def sample():
    with ThreadPoolExecutor(2) as pool:
        primary = pool.submit(fetch, JUPITER)
        secondary = pool.submit(fetch, DEX)
        tokens, _ = primary.result()
        pairs, reference_time = secondary.result()
    return snapshots(tokens, pairs, reference_time, utc_now())


def settle(entry, quote, *, minutes=1):
    issues = validate(quote, require_exit=False)[2]
    decision = timestamp(entry["decision_at"])
    elapsed = (timestamp(quote["decision_at"]) - decision).total_seconds()
    if entry["mint"] != quote["mint"]:
        issues.append("Mismatched mint")
    if not minutes * 60 - 15 <= elapsed <= minutes * 60 + 30:
        issues.append("Missed sampling interval")
    if not issues and timestamp(quote["observed_at"]) <= decision:
        issues.append("No newer price observation")
    return dict(entry, pending=False, exit_at=quote["decision_at"],
                exit_observed_at=quote["observed_at"], exit_reference_usd=quote["reference_usd"],
                exit_usd=quote["price_usd"] if not issues else "", exit_issue=", ".join(issues))


DATABASE = Path(__file__).parent / "data" / "live.sqlite3"
MINUTES = 24 * 60


def session_state(start, samples, complete=False):
    rows = []
    latest = []
    last_slot = None
    for slot, quotes in samples:
        if not quotes:
            continue
        latest = quotes
        if rows:
            previous = rows[-1]
            if slot == last_slot + 1:
                rows[-1] = settle(previous, quotes[last_slot % len(MINTS)])
            else:
                rows[-1] = dict(previous, pending=False, exit_issue="Missed sampling interval")
        if slot < MINUTES:
            rows.append(quotes[slot % len(MINTS)])
        last_slot = slot
    if complete and rows and rows[-1]["pending"]:
        rows[-1] = dict(rows[-1], pending=False, exit_issue="Missing final price")
    runs = {name: replay(rows, name) for name in COSTS} if rows else None
    coverage = sum(bool(batch) for _, batch in samples)
    missing = (MINUTES + 1 if complete else samples[-1][0] + 1 if samples else 0) - coverage
    error = "" if samples and samples[-1][1] else "Market data unavailable for the latest sample."
    return dict(runs=runs, quotes=latest, error=error, complete=complete, start=iso(start),
                end=iso(start + timedelta(days=1)), observed=coverage, missing=missing)


def read_session():
    if not DATABASE.exists():
        return dict(runs=None, error="No recorded session. Start python3 collect.py to begin.")
    with sqlite3.connect(DATABASE) as db:
        start, complete = db.execute("SELECT start, complete FROM session").fetchone()
        samples = [(slot, json.loads(data)) for slot, data in
                   db.execute("SELECT slot, quotes FROM samples ORDER BY slot")]
    return session_state(timestamp(start), samples, bool(complete))
