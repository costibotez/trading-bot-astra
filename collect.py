"""Regenerate the completed 24-hour archive from its original local observations."""
import json
from collections import Counter
from pathlib import Path

from app import ledger_csv
from live import read_session

OUT = Path(__file__).parent / "exports"


def export_results():
    state = read_session()
    if not state.get("complete"):
        raise SystemExit("A completed archive is required.")
    summary = {k: v for k, v in state.items() if k not in ("runs", "quotes")}
    OUT.mkdir(exist_ok=True)
    for name, run in (state["runs"] or {}).items():
        events = run["events"]
        summary[name] = dict(run["summary"], events=len(events),
                             statuses=Counter(e["status"] for e in events),
                             rejections=Counter(e["reason"] for e in events if e["status"] == "Rejected"))
        path = OUT / f"live-{name}.csv"
        path.with_suffix(".tmp").write_bytes(ledger_csv(run))
        path.with_suffix(".tmp").replace(path)
    path = OUT / "live-summary.json"
    path.with_suffix(".tmp").write_text(json.dumps(summary, default=str, indent=2) + "\n")
    path.with_suffix(".tmp").replace(path)
    print(path.read_text(), flush=True)


if __name__ == "__main__":
    export_results()
