"""Local replay dashboard. Run with python3 app.py."""
import argparse
import csv
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine import COSTS, replay
from research import read_snapshots
from live import read_session

ROOT = Path(__file__).resolve().parent
EXPORT_FILES = {
    f"/{strategy}-{scenario}.csv" for strategy in ("matched", "selective") for scenario in COSTS
} | {f"/selective-run-{scenario}.csv" for scenario in COSTS} | {
    f"/{market}{suffix}" for market in ("trend", "stocks", "gold")
    for suffix in (".json", "-ledger.csv", "-equity.csv")
} | {"/comparison.json", "/selective.json", "/challenger.json", "/challenger-ledger.csv", "/trials.json"}


def ledger_csv(run):
    stream = io.StringIO(newline="")
    writer = None
    for event in run["events"]:
        row = {k: v for k, v in event.items() if k not in ("snapshot", "astra", "grok", "flags")}
        row.update(event["snapshot"])
        for model in ("astra", "grok"):
            for key, value in event[model].items():
                row[f"{model}_{key}"] = " | ".join(value) if isinstance(value, list) else value
        for key in ("fee_bps", "impact_bps", "start"):
            row[key] = run["summary"][key]
        if writer is None:
            writer = csv.DictWriter(stream, fieldnames=row)
            writer.writeheader()
        writer.writerow(row)
    return stream.getvalue().encode("utf-8")


def simulations():
    rows = read_snapshots()
    return {name: replay(rows, name) for name in COSTS}


class Dashboard(BaseHTTPRequestHandler):
    assets = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
              "/report": ("report.html", "text/html"),
              "/report.js": ("report.js", "text/javascript"),
              "/selective": ("selective.html", "text/html"),
              "/selective.js": ("selective.js", "text/javascript"),
              "/desk.js": ("desk.js", "text/javascript"), "/mark.svg": ("mark.svg", "image/svg+xml")}

    def do_GET(self):
        path = self.path.partition("?")[0]
        download = None
        if path in ("/live", "/trend", "/stocks", "/gold"):
            path = "/"
        if path in self.assets:
            filename, mime = self.assets[path]
            body = (ROOT / "static" / filename).read_bytes()
        elif path == "/report.json":
            from cloud_report import build
            try:
                reports = {n: json.loads((ROOT / "exports" / f"{n}.json").read_text())
                           for n in ("trend","selective","gold","stocks")}
            except FileNotFoundError:
                self.send_error(404)
                return
            mime = "application/json"
            body = json.dumps(build(reports), allow_nan=False).encode()
        elif path in EXPORT_FILES:
            try:
                body = (ROOT / "exports" / path[1:]).read_bytes()
            except FileNotFoundError:
                self.send_error(404)
                return
            mime = "application/json"
            if path.endswith(".csv"):
                mime = "text/csv"
                download = path[1:]
        elif path == "/live.json":
            mime = "application/json"
            body = json.dumps(read_session(), default=float, allow_nan=False).encode()
        elif path == "/simulation.json":
            mime = "application/json"
            body = json.dumps(self.server.runs, default=float, allow_nan=False).encode()
        elif path in (f"/live-{name}.csv" for name in COSTS):
            runs = read_session()["runs"]
            if not runs:
                self.send_error(503)
                return
            mime = "text/csv"
            download = path[1:]
            body = ledger_csv(runs[path.removeprefix("/live-").removesuffix(".csv")])
        elif path in ("/simulation-" + name + ".csv" for name in COSTS):
            mime = "text/csv"
            download = path[1:]
            body = ledger_csv(self.server.runs[path.removeprefix("/simulation-").removesuffix(".csv")])
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--export", action="store_true", help="Write both simulation ledgers and exit")
    args = parser.parse_args()
    runs = simulations()
    if args.export:
        directory = ROOT / "exports"
        directory.mkdir(exist_ok=True)
        for name, run in runs.items():
            (directory / f"simulation-{name}.csv").write_bytes(ledger_csv(run))
            print("Simulation", name, run["summary"])
        return
    with ThreadingHTTPServer(("127.0.0.1", args.port), Dashboard) as server:
        server.runs = runs
        print(f"Paper dashboard at http://127.0.0.1:{server.server_port}/trend", flush=True)
        print(f"Simulation dashboard at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
