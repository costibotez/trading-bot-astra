# Astra Research Desk

A paper-trading dashboard with a synthetic replay, a completed token study, and forward tests of crypto, US stocks, and gold. All positions are virtual. No wallet or broker account is connected.

## Cloud deployment

The deployed dashboard is protected by Vercel Authentication. A Vercel daemon collects new prices independently of any browser or laptop. Neon Postgres stores private SQLite snapshots, new observation rows, simulation ledgers, and the consolidated report at `/report`. Each study holds a database lock during collection so rolling deployments can resume from the last committed row. The read-only HTTP handler serves compressed published reports and CSVs. It has no order or administration endpoints.

The public repository contains the application, reproducible rules, synthetic fixture and tests. It excludes account credentials, real observation history, local schedules, database backups and generated exports. A fresh clone can replay the synthetic example immediately. The remaining views require private study inputs. Dates and calendars describe this specific experiment.

### Running and verifying the cloud edition

1. Install Python 3.12, the dependencies in `requirements.txt`, and a Vercel CLI version with Daemons support. Link a dedicated project, enable authentication on all deployments and connect a production Neon database with `DATABASE_URL` and `DATABASE_URL_UNPOOLED`.
2. For a new migration from an existing Astra session only, run `vercel env run -e production -- python3 cloud_admin.py seed`. This copies the five databases from `data/` and the archive files from `exports/` and checks the original records. Keep local collection active during this step. The command rejects an already active deployment.
3. Run `python3 cloud_package.py` to prepare the worker build context from an explicit list of source files, then `vercel deploy --prod`. Repeat these two commands after code changes. The generated worker copies are deliberately excluded from Git.
4. For the initial handoff, inspect the production feed checks with `vercel env run -e production -- python3 cloud_admin.py status`. Use `activate` in place of `status` for the final sync. Confirm a new cloud sample per study and run `verify` before stopping local jobs. Never activate a second time to recover a stopped worker.
5. Use `backup` in place of `status` to verify and download a timestamped copy to the ignored `backups/` folder. `vercel daemons inspect collector` reports deployment health. `vercel daemons scale collector iad1=0` stops compute when the studies finish. The dashboard and database remain available. A running daemon can incur costs even as it waits.

### Cost-aware forward comparison

The experimental crypto portfolio starts at the first scheduled hourly review after migration. Its two controls start at the same time and use the same recorded order books. All three start with $100. The experimental account keeps the original trend exits. It enters only if the last four hours' gain exceeds the estimated round-trip break-even move including visible depth and both trading fees. It waits 12 hours after each exit. Historical momentum does not predict the next move.

A qualifying window must finish with settled balances, at least one closed experimental trade and positive experimental P&L after costs. The cloud worker independently pairs entry and exit fills and checks their sum against the final balance. An open gain or a profitable control cannot qualify. Gaps remain visible. If the experiment does not qualify, a new seven-day test uses separate accounts and a policy fixed before the first new observation. When costs erase a gross gain the hurdle increases by 0.25 times break-even, up to 2 times. A gross loss extends the wait by four hours, up to 24 hours. No trades ease the rule toward the original floor. Incomplete data in an unsuccessful trial leads to a repeat of the same policy. All weekly results remain in `/trials.json` with per-trial ledgers. A single profitable trial after repeated testing can occur by chance.

At the first qualifying result, the worker records a single verified notification in the private database and stops creating new trials. Email delivery and scaling down use a separately authenticated reporting task. This repository includes no mail credentials or recipient addresses.

## Local replay and historical collectors

Run `python3 app.py` in this folder with Python 3.10 or later. Open http://127.0.0.1:8765 and stop the server with Ctrl+C. Use `python3 app.py --port 8766` to choose a different port. The local replay only needs the Python standard library.

The dashboard runs on the loopback interface. Collectors run separately, and all orders, balances and fills are simulated. There is no wallet, broker connection or live order path. Only locally hosted collectors need an awake, connected machine. The commands below are for a local installation. Leave them stopped once the cloud takes over. Each collector locks its own database and keeps the original end time.

| Dashboard | Markets | Resume command |
| --- | --- | --- |
| [Crypto](http://127.0.0.1:8765/trend) | BTC, ETH, SOL | `python3 -B trend_run.py` |
| [Selective](http://127.0.0.1:8765/selective) | BONK, WIF, POPCAT | `python3 -B selective_run.py` |
| [Stocks](http://127.0.0.1:8765/stocks) | AAPL, JPM, XOM | `python3 -B equities.py stocks` |
| [Gold](http://127.0.0.1:8765/gold) | SPDR Gold Shares (GLD) | `python3 -B equities.py gold` |

## Synthetic replay

The local server reads `data/overnight.csv` on startup. This is a fictional overnight simulation with 48 synthetic snapshots, one every 15 minutes. All timestamps use UTC. Two deterministic mock models independently score the same evidence. Their point breakdowns, uncertainty flags, observation age and the paper settlement are available by selecting a ledger row. There is one $100 virtual account per cost scenario. Neither model owns a separate position.

The Methodology panel documents the scoring rules, missing-data checks, fill caps, estimated costs and limitations. Every position closes 14 minutes after its decision. The chart shows settled balances at 15-minute boundaries. Maximum drawdown uses those balances, so it cannot measure intra-position fluctuations. The synthetic prices and simplified liquidity assumptions cannot establish profitability or reproduce live execution.

Run `python3 -m unittest -v` for automated checks. Run `python3 app.py --export` to regenerate both complete simulation CSVs in `exports/`. Export ledger in the browser downloads all events for the selected scenario, regardless of filters. Each CSV row includes both mock reviews, fixture values, per-side fee and impact assumptions in basis points, and dollar amounts after settlement.

## Archived 24-hour paper session

The [archive](http://127.0.0.1:8765/live) preserves the completed December 16–17 experiment. The one-minute trading strategy has been retired. `python3 collect.py` regenerates its original summary and ledgers from `data/live.sqlite3`. `python3 compare.py --once` rebuilds the matched-window comparison, including the historical selective benchmark. Both use the saved data. The full run started before the shared comparison window.

## Selective benchmark

A fresh $100 paper account per cost scenario uses the revised selection rules from its first check. The study started December 17 at 21:01 Bangkok time and ends with the crypto comparison on December 24 at 10:37. It records Jupiter and DEX Screener observations each minute for the same Solana mints. One hour of observations warms up the volume filter. It checks for a single candidate every 30 minutes while eligible. The selection rules and thresholds are in `data/selective-plan.json`.

An open position is monitored each minute. It targets a 90-minute limit, a 1.5% loss threshold or a 1% pullback after a gain of at least 2%. The next entry requires a 30-minute wait. Missing or delayed quotes can postpone settlement. Balances and drawdowns use settled trades. The two simulations share their choices and differ in fee and impact assumptions. Inputs are saved in `data/selective.sqlite3`. The summary and ledgers are `exports/selective.json`, `exports/selective-run-baseline.csv` and `exports/selective-run-conservative.csv`.

## Seven-day trend comparison

Open http://127.0.0.1:8765/trend to follow the separate BTC, ETH and SOL paper portfolios. The background collector samples Kraken USD order books every five minutes for seven days. The 2,017 scheduled observations include both endpoints. The hourly review uses 240 consecutive completed hourly closes per market. The open candle is excluded.

The trend and buy-and-hold portfolios each start with $100, split into $33.34 for BTC and $33.33 each for ETH and SOL. A flat $100 cash reference earns no interest. The trend portfolio checks for a close above the 12-hour exponential moving average, the 12-hour average above the 48-hour average, and a positive four-hour return. After a minimum four-hour hold, a failed check closes the position. The time limit is 24 hours, with a four-hour wait before re-entry. The benchmark enters at the start and holds to the end. All positions target settlement at the final observation.

The simulator consumes visible asks for entries and bids for exits, respecting lot precision and minimums. Fees use [Kraken Pro spot taker tiers](https://support.kraken.com/articles/cross-platform-fee-tier-changes) based on each portfolio's virtual volume, starting at 0.80% per side. The spread cost in the ledger is already in the fill price. Portfolio equity includes estimated exit fees and drawdown uses five-minute valuations. Missing samples can delay a decision or leave an exit unresolved. Displayed depth can change before a real fill.

The project stores inputs in `data/trend.sqlite3` and publishes `exports/trend.json`, `exports/trend-ledger.csv` and `exports/trend-equity.csv`. If the background collector has stopped, `python3 trend_run.py` resumes the original window and rebuilds the exports. A file lock prevents duplicate collectors. Replaying after the end preserves missing samples and the original end time.

## US stocks and gold

The two studies cover the five [US regular sessions](https://www.nyse.com/markets/hours-calendars) on December 17, 18, 21, 22 and 23, 2026. Each session has 78 five-minute bars from 09:30 to 16:00 New York time, for a total of 390 observations. The final bar ends December 24 at 04:00 Bangkok time. Public Yahoo Finance data may be delayed. The dashboard shows previous closes while waiting for the first completed bar.

Each study has a $100 trend portfolio, a separate $100 buy-and-hold portfolio and a $100 cash reference. Stocks split $33.34 to Apple and $33.33 each to JPMorgan Chase and Exxon Mobil. The gold study uses [SPDR Gold Shares](https://www.ssga.com/us/en/intermediary/etfs/spdr-gold-shares-gld), a gold-backed ETF. Prices are per share. The results reflect price changes and simulated spread costs. They exclude dividends, taxes and interest.

The strategy checks once every 12 scheduled bars. It uses 156 completed half-hour closes ending strictly before the fill bar closes. The 12-hour and 48-hour exponential averages use 24 and 96 half-hour periods respectively. The same four-hour change, holding and cooldown rules as crypto apply in trading hours only. Positions may remain open overnight or over the weekend. The last five-minute bar triggers settlement even between regular reviews. If an indicator is unavailable, the current price can still value a position or settle a scheduled exit.

The simulator buys 0.05% above and sells 0.05% below each five-minute closing price with zero commission, up to six fractional digits and a $1 minimum. These modeled prices do not measure actual bid and ask quotes. The collector retries incomplete bars for up to 25 minutes, records gaps and keeps the actual retrieval times. Missing prices can delay trades or leave open positions unresolved.

Each study stores its own SQLite file under `data/` and publishes `stocks.json` or `gold.json` under `exports/`. The corresponding `-ledger.csv` and `-equity.csv` downloads appear after the first valid observation. Comparisons across markets have different start times, market hours and cost assumptions. Evaluate each strategy against its own benchmarks.
