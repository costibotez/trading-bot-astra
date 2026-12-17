const $ = id => document.getElementById(id);
const paths = {
  book: "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  moon: "M21 14a9 9 0 0 1-11-11 9.2 9.2 0 1 0 11 11Z",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5M18.5 18.5 20 20M4 20l1.5-1.5M18.5 5.5 20 4",
  sliders: "M3 7h5m5 0h8M3 17h9m5 0h4M13 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M17 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0",
  down: "m6 9 6 6 6-6", right: "m9 6 6 6-6 6", left:"m15 6-6 6 6 6",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4",
  grok: "M4 20 21 3 11 16l-3-1M7 19a8.3 8.3 0 0 0 13-10M17 5A8.3 8.3 0 0 0 4 15",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
  filter: "M3 6h18M6 12h12M9 18h6", arrow:"M12 4v16m-6-6 6 6 6-6",
  close: "M6 6l12 12M6 18 18 6",
  calendar: "M3 6q0-1 2-1h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2ZM7 3v4m10-4v4M3 10h18",
  wallet: "M20 8H5a2 2 0 0 1 0-4h13v4M3 6v12q0 2 2 2h15V8m1 4h-5a2 2 0 0 0 0 4h5Z",
  layers: "m2 7 10-5 10 5-10 5ZM2 12l10 5 10-5M2 17l10 5 10-5",
  trend: "m2 17 7-7 5 5 8-9m-7 0h7v7",
  decline: "m2 7 7 7 5-5 8 9m-7 0h7v-7",
  warning:"M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3ZM12 9v4m0 4v.1",
  block:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M6 6l12 12",
  failed:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9l6 6m0-6-6 6",
  check:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6"
};
function icon(name, cls="") {
  return `<svg class="icon ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
}
document.querySelectorAll("[data-icon]").forEach(el => el.outerHTML = icon(el.dataset.icon));

const live = location.pathname === "/live";
const gold = location.pathname === "/gold";
const usMarket = gold || location.pathname === "/stocks";
const trend = usMarket || location.pathname === "/trend";
const zone = usMarket ? "ET" : "UTC";
const timeZone = usMarket ? "America/New_York" : "UTC";
const stockNames = {AAPL:"Apple", JPM:"JPMorgan Chase", XOM:"Exxon Mobil", GLD:"SPDR Gold Shares"};
const stockColors = {AAPL:"#515c70", JPM:"#306bb4", XOM:"#c73f51", GLD:"#b27a0d"};
document.querySelector(`nav a[href="${location.pathname}"]`).setAttribute("aria-current", "page");
let runs, current, alternate, session, comparison;
if (trend) {
  const title = gold ? "Gold ETF simulation" : usMarket ? "US stock simulation" : "7-day crypto simulation";
  document.title = "Astra · " + title;
  document.querySelector("h1").textContent = title;
  $("range").textContent = "Reading market data…";
  for (const id of ["replayControls", "costSwitch", "modelReview", "replayFilters"]) {
    $(id).hidden = true;
  }
  for (const id of ["trendThrough", "trendAccounts", "trendMarkets", "accountFilter"]) {
    $(id).hidden = false;
  }
  const header = document.querySelector("#ledger thead tr");
  const timeHeader = header.firstElementChild;
  header.replaceChildren(timeHeader);
  for (const label of ["Portfolio", "Market", "Event", "Reason", "Price", "Fee", "Net P&L"]) {
    const th = document.createElement("th");
    th.textContent = label;
    header.append(th);
  }
}
if (usMarket) {
  if (gold) {
    $("goldNote").hidden = false;
    $("allocation").textContent = "Each portfolio can invest its virtual funds in fractional shares of GLD, a gold-backed ETF.";
  }
  $("sort").firstChild.textContent = "Time (ET)";
  $("accountUnits").textContent = "USD";
  $("priceTitle").textContent = "Modeled bid / ask";
  $("equityCsv").href = location.pathname + "-equity.csv";
  $("ledgerCsv").href = location.pathname + "-ledger.csv";
  document.querySelector("footer").textContent = "Yahoo Finance · Prices may be delayed · All balances and fills are simulated";
  $("method").innerHTML = `
    <p>The five-session simulation compares a trend strategy with buy and hold. Each portfolio starts with $100. ${gold
      ? "Both use SPDR Gold Shares (GLD), a gold-backed ETF, as a proxy for gold. Prices refer to one ETF share."
      : "Each splits its funds equally among Apple, JPMorgan Chase and Exxon Mobil."} The cash reference stays at $100.</p>
    <h3>Market hours</h3>
    <p>Regular US sessions run from 09:30 to 16:00 New York time (ET). The simulator uses completed five-minute price bars from Yahoo Finance. Quotes may arrive late. The strategy counts trading hours only, excluding nights and weekends.</p>
    <h3>Trend rules</h3>
    <p>Every 12 five-minute bars, the strategy reviews previously completed 30-minute bars. It requires a close above the 12-hour exponential moving average (EMA), a 12-hour EMA above the 48-hour EMA and a positive four-hour price change. It simulates fills at the next five-minute close. A missing signal prevents trend decisions for that symbol. Valuations and scheduled exits continue when prices are available.</p>
    <p>After four trading hours, loss of trend triggers a simulated exit. Positions also close after 24 trading hours or at the end of the study. Each exit starts a four-trading-hour wait before re-entry.</p>
    <h3>Benchmark and costs</h3>
    <p>The benchmark holds ${gold ? "GLD" : "all three stocks"} from the first valid observation through the last. Both portfolios allow fractional shares to six decimal places with a $1 order minimum. The simulation models a 0.05% spread cost per side and zero commission.</p>
    <p>Equity values open positions at the modeled bid. Returns exclude dividends. Missing quotes can delay fills.</p>`;
} else if (trend) {
  document.querySelector("footer").textContent = "Kraken public spot prices · All balances and fills are simulated";
  $("method").innerHTML = `
    <p>Each virtual portfolio starts with $100 divided equally among BTC, ETH and SOL. Each market uses its own share of the funds. The cash reference stays at $100 for the full week.</p>
    <h3>Hourly review</h3>
    <p>The trend simulation uses completed hourly candles. It requires the closing price to exceed the 12-hour exponential moving average (EMA), the 12-hour EMA to exceed the 48-hour EMA and the four-hour price change to be positive.</p>
    <p>After four hours in a position, a loss of trend triggers a simulated exit. Positions also close after 24 hours or at the end of the session. Re-entry requires a four-hour wait.</p>
    <h3>Benchmark and costs</h3>
    <p>Buy and hold allocates to all three assets at the start and holds them through the end. Both portfolios use observed asks for entries and bids for exits. Each account starts with a 0.80% taker fee per side and qualifies for 0.60% at $2,500 in simulated volume and 0.38% at $10,000.</p>
    <p>Equity includes estimated exit fees on open positions. The fees row counts completed fills. Spread cost measures the difference between those fill prices and the midpoint of the observed bid and ask.</p>
    <p>Quotes are sampled every five minutes. Missing or delayed prices can postpone simulated fills and make performance estimates less reliable. All times are UTC. The equity CSV tracks both portfolios over time. The ledger CSV includes all recorded events for both portfolios.</p>`;
}
if (live) {
  document.title = "Astra · Simulation archive";
  document.querySelector("h1").textContent = "Simulation archive";
  $("export").lastChild.textContent = "Full ledger";
  $("range").textContent = "Reading recorded market observations…";
  $("pending").hidden = false;
  document.querySelector("footer").textContent = "Public Solana data from Jupiter and DEX Screener · Mock models · All execution is simulated";
  const method = $("method").content;
  method.querySelector("#introMethod").textContent = "This archive keeps the completed 24-hour memecoin experiment. The selective benchmark and the retired one-minute strategy each started with $100 for the shared comparison window. The full ledger covers the retired strategy from its earlier start. It rotated among BONK, WIF and POPCAT each minute. The cards show final recorded prices. All times are UTC.";
  method.querySelector("#fillMethod").textContent = "The simulation requests $15, limited by cash and 1% of liquidity. Pools below $500 and sizes below $1 fail. Settlement requires a new, validated observation at the next minute. Gaps, old quotes and conflicting prices result in rejection. Pending observations have no realized P&L.";
  method.querySelector("#caveat").textContent = "Jupiter provides aggregated liquidity, hourly changes, volume, holder counts, top-holder share and an update time. DEX Screener supplies a pool price for comparison. Its response time measures retrieval, not the underlying trade time. Displayed prices may be delayed. These simplified fills cannot reproduce actual execution.";
  method.querySelectorAll("p").forEach(p => {
    p.textContent = p.textContent.replace("One stress case adds 6% fees per side. ", "");
  });
}

function showComparison() {
  if (!comparison) return;
  $("comparison").hidden = false;
  $("original").hidden = false;
  const c = comparison;
  const format = stamp => date(stamp) + " " + time(stamp);
  $("period").textContent = `${format(c.start)} – ${format(c.through)} UTC · $100 each · ${costName(current)} costs · ${c.missed} missed samples`;
  $("strategies").innerHTML = ["selective", "matched"].map(key => {
    const result = c[key][current.scenario];
    const name = key === "matched" ? "Retired · 1 min" : "Selective · 30 min";
    const pnl = Number(result.pnl);
    return `<tr><td><b>${name}</b></td><td>${money(Number(result.end))}</td>
      <td class="${tint(pnl)}">${net(pnl)}</td><td>${result.trades}</td>
      <td>${money(Number(result.fees)+Number(result.impact))}</td><td>${result.drawdown}%</td>
      <td><a href="/${key}-${current.scenario}.csv" download aria-label="Download ${name} ledger">CSV</a></td></tr>`;
  }).join("");
  const next = c.next_check ? " · Next check " + time(c.next_check) + " UTC" : "";
  const position = c.holding ? (c.complete ? " · Unresolved exit" : " · One open position") : "";
  $("selection").textContent = `Selective benchmark · ${c.selections} selected in ${c.checks} checks${position}${next}`;
  const rules = c.rules;
  const revision = rules.revision;
  $("rules").textContent = [
    `Every ${rules.interval} minutes while eligible, the simulation looks for the strongest 15-minute gain above ${rules.minimum_gain_pct}% with an hourly gain of ${rules.minimum_hour_pct}–${rules.maximum_hour_pct}%.`,
    "Liquidity must reach $1 million. Hourly volume must reach $10,000 and exceed its median over the previous hour.",
    `Both mock scores must reach ${rules.minimum_score}. Entry quotes must be at most ${rules.maximum_age} seconds old and agree within ${rules.maximum_spread_pct}%.`,
    `From the second check, the simulation targets a ${revision.hold_minutes}-minute hold, exiting earlier after a ${revision.stop_pct}% drop from entry or a ${revision.trail_distance_pct}% pullback from a peak at least ${revision.trail_activation_pct}% above entry. The first check selected no token.`,
    `It uses the first valid observed price at a trigger and waits ${revision.cooldown_minutes} minutes after exiting. Each strategy caps positions at $15. Balances include settled fills only.`
  ].join(" ");
}

function showFeed() {
  const sampled = session.quotes[0].decision_at;
  const old = !session.complete && Date.now()-Date.parse(sampled) > 120000;
  const status = session.complete ? "Completed" : session.error || old ? "Delayed" : "Recording";
  const missing = session.missing ? dot + session.missing + " missed" : "";
  $("range").innerHTML = `<b class="${old || session.error ? "warning":"muted"}">${status}</b> ${dot} ${stampLabel(session.start)} – ${stampLabel(sampled)} UTC ${dot} ${session.observed} / 1,441 samples ${missing}`;
  $("quotes").hidden = false;
  $("quotes").innerHTML = session.quotes.map((q,i) => {
    const price = q.price_usd ? "$"+Number(q.price_usd).toFixed(Number(q.price_usd)<0.001 ? 9 : 6) : "Unavailable";
    const change = q.momentum_pct ? (q.momentum_pct > 0 ? "+" : "")+Number(q.momentum_pct).toFixed(2)+"% 1h" : "No change data";
    const stale = !q.observed_at || Date.parse(sampled)-Date.parse(q.observed_at)>120000;
    return `<article class="card quote"><span class="coin" style="background:${colors[i]}">${q.token[0]}</span>
       <b>${clean(q.token)}<small>${stale ? "Stale data" : "Final quote"}</small></b>
       <strong>${price}<small class="${tint(q.momentum_pct)}">${change}</small></strong></article>`;
  }).join("");
}
let page = 0, newest = true, cursor = null;
const limit = 10;
const dot = '<span class="dot">·</span>';
const money = value => value == null ? "—" : "$" + value.toFixed(2);
const net = value => value == null ? "—" : (value < 0 ? "−" : value > 0 ? "+" : "") + money(Math.abs(value));
const tint = value => value < 0 ? "negative" : value > 0 ? "positive" : "";
const clock = new Intl.DateTimeFormat("en-GB", {hour:"2-digit",minute:"2-digit",timeZone});
const day = new Intl.DateTimeFormat("en-GB", {day:"numeric",month:"short",timeZone});
const time = stamp => clock.format(new Date(stamp));
const date = stamp => day.format(new Date(stamp));
const pct = value => (value * 100).toFixed(2) + "%";
const clean = value => String(value).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const human = text => clean(text).replaceAll("_"," ").replaceAll("usd","USD");
const costName = run => run.scenario === "baseline" ? "Baseline" : "Conservative";
const portfolioName = {trend:"Trend", hold:"Buy & hold"};
const stampLabel = stamp => stamp ? date(stamp) + " " + time(stamp) : "—";
const quotePrice = value => value == null ? "—" : value.toLocaleString("en-US", {
  style:"currency", currency:"USD", minimumFractionDigits:2, maximumFractionDigits:4
});

function marketStatus() {
  if (session.complete) return ["Completed", "positive"];
  const now = Date.now();
  if (usMarket) {
    if (!session.market_open) return ["Market closed", "muted"];
    if (!session.through || date(session.through) !== date(now)) {
      // Allow the first bar and the usual data delay on each new trading day.
      return time(now) > "09:55" ? ["Delayed", "warning"] : ["Awaiting first quote", "muted"];
    }
  }
  const late = now - Date.parse(session.through) > (usMarket ? 1200000 : 600000);
  return late || (!usMarket && session.error) ? ["Delayed", "warning"] : ["Recording", "positive"];
}

function stockPreview() {
  const {start, end, error, assets, next_sample} = session;
  const [state, statusClass] = marketStatus();
  $("stockPreview").hidden = false;
  $("range").innerHTML = `<b class="${statusClass}">${state}</b> ${dot} ${date(start)} – ${date(end)} ET ${dot} 5 sessions`;
  $("openingTime").textContent = date(start) + " · 09:30–16:00 ET";
  $("firstObservation").textContent = error || (next_sample
    ? "First five-minute close expected at " + time(next_sample) + " ET"
    : "Waiting for the first five-minute close");
  const weekdays = new Intl.DateTimeFormat("en-US", {weekday:"short",timeZone});
  const dates = [];
  for (let stamp=Date.parse(start); stamp<=Date.parse(end); stamp+=86400000) {
    const weekday = weekdays.format(stamp);
    if (weekday !== "Sat" && weekday !== "Sun") {
      dates.push(`<li>${weekday}<strong>${date(stamp)}</strong></li>`);
    }
  }
  $("tradingDays").innerHTML = dates.join("");
  $("trendStart").textContent = money(session.trend.cash);
  $("holdStart").textContent = money(session.hold.cash);
  $("stockPrices").innerHTML = assets.map(asset => {
    const symbol = clean(asset.symbol);
    const price = asset.previous_close == null ? "Unavailable" : money(Number(asset.previous_close));
    return `<article class="card quote">
      <span class="coin" style="background:${stockColors[symbol]}">${symbol[0]}</span>
      <div><b>${symbol}</b><small>${stockNames[symbol]}</small></div>
      <strong>${price}</strong>
    </article>`;
  }).join("");
}

function marketRow(asset) {
  const change = asset.change_4h_pct;
  const coinColor = usMarket ? stockColors : {BTC:"#df8524", ETH:"#6074cd", SOL:"#278b83"};
  const symbol = clean(asset.symbol);
  return `<tr>
    <td><span class="asset"><span class="coin" style="background:${coinColor[symbol]}">${symbol[0]}</span>
      <span>${symbol}${usMarket ? `<small>${stockNames[symbol]}</small>` : "/USD"}</span></span></td>
    <td>${quotePrice(asset.bid)}<small>${quotePrice(asset.ask)}</small></td>
    <td class="${tint(change)}">${change == null ? "—" : (change > 0 ? "+" : "") + change.toFixed(2) + "%"}</td>
    <td>${quotePrice(asset.ema12)}<small>${quotePrice(asset.ema48)}</small></td>
    <td><span class="status ${asset.held ? "Pending" : ""}">${asset.held ? "Held" : "Cash"}</span></td>
    <td class="explanation">${clean(asset.reason || "—")}</td>
    <td class="${tint(asset.trend_pnl)}">${net(asset.trend_pnl)}</td>
    <td class="${tint(asset.hold_pnl)}">${net(asset.hold_pnl)}</td>
  </tr>`;
}

function renderTrend() {
  const {trend:strategy, hold, start, end, through, error} = session;
  const [state, statusClass] = marketStatus();
  $("stockPreview").hidden = true;
  $("range").innerHTML = `<b class="${statusClass}">${state}</b>
    ${dot} ${stampLabel(start)} – ${stampLabel(end)} ${zone} ${dot} ${session.observed} / ${session.expected} samples` +
    (session.missed ? ` ${dot} ${session.missed} missed` : "") +
    (session.missing_signals ? ` ${dot} ${session.missing_signals} missing signals` : "") +
    (error ? ` <span class="warning">${clean(error)}</span>` : "");
  $("trendControls").hidden = false;
  $("dashboard").hidden = false;
  $("trendThrough").textContent = "As of " + stampLabel(through) + " " + zone;
  const difference = Math.round((strategy.equity - hold.equity)*100)/100;
  const vsCash = account => `<span class="delta ${tint(account.pnl)}">${net(account.pnl)}</span> vs. cash`;
  $("metrics").innerHTML = [
    metric("Trend equity","trend",money(strategy.equity),vsCash(strategy)),
    metric("Buy &amp; hold","layers",money(hold.equity),vsCash(hold)),
    metric("Trend vs. hold","wallet",net(difference),"Equity difference",tint(difference)),
    metric("Max drawdown","decline",`${strategy.drawdown.toFixed(2)}%`,"Trend portfolio",strategy.drawdown ? "negative" : "")
  ].join("");
  const rows = [
    ["Cash balance","cash",money],
    ["Open positions","open",String],
    ["Closed trades","trades",String],
    ["Fees","fees",money],
    ["Spread cost","spread",quotePrice],
    ["Max drawdown","drawdown",n => n.toFixed(2) + "%"]
  ];
  $("accountTotals").innerHTML = rows.map(([label,key,format]) =>
    `<tr><th scope="row">${label}</th><td>${format(strategy[key])}</td><td>${format(hold[key])}</td></tr>`).join("");
  $("trendCosts").textContent = usMarket
    ? "0.05% modeled spread cost per side · Zero commission"
    : `${session.fee_pct}% starting fee per side · Equity includes estimated exit fees.`;
  $("assetRows").innerHTML = session.assets.map(marketRow).join("");
  $("trendReview").textContent = session.next_review ? "Next review " + stampLabel(session.next_review) + " " + zone : "";
  $("costs").textContent = usMarket ? "Regular US market hours · Times in New York" : "Hourly reviews and virtual executions";
  chart();
  records();
}

function metric(label, symbol, value, meta, cls="") {
  return `<article class="card metric"><div class="metric-head">${icon(symbol)}${label}</div>
    <div class="value ${cls}">${value}</div><div class="meta">${meta}</div></article>`;
}
function check(filter, symbol, label, value, cls) {
  return `<button class="check" data-filter="${filter}">${icon(symbol,cls)}${label}<span class="spacer"></span><b>${value}</b>${icon("right")}</button>`;
}
function render() {
  current = runs[$("scenario").value];
  alternate = current === runs.baseline ? runs.conservative : runs.baseline;
  const s = current.summary;
  if (live) {
    showFeed();
    showComparison();
  } else {
    const first = current.events[0].snapshot.decision_at;
    const last = current.events.at(-1).snapshot.exit_at;
    const end = new Date(Date.parse(last) + 60000).toISOString();
    $("range").innerHTML = `${icon("calendar")}${date(first)} – ${date(end)} ${end.slice(0,4)} ${dot} ${time(first)}–${time(end)} UTC ${dot} ${current.events.length} snapshots`;
  }
  $("export").href = (live ? "/live-" : "/simulation-") + current.scenario + ".csv";
  const delta = `<span class="delta ${tint(s.pnl)}">${icon(s.pnl < 0 ? "decline":"trend")}${s.pnl > 0 ? "+" : ""}${pct(s.pnl / s.start)}</span>`;
  $("metrics").innerHTML = [
    metric("Starting balance","wallet",money(s.start),"Virtual funds"),
    metric(live && !session.complete ? "Settled balance" : "Ending balance","layers",money(s.end),delta + " vs. start"),
    metric("Realized P&L","trend",net(s.pnl),`${s.wins} wins ${dot} ${s.losses} losses`,tint(s.pnl)),
    metric("Max drawdown","decline",`${s.drawdown ? "−":""}${s.drawdown.toFixed(2)}%`,"Peak to trough","negative")
  ].join("");
  const ratio = s.rated ? (100*s.agreed/s.rated).toFixed(1) : 0;
  $("consensus").innerHTML = `<div class="row">Model agreement<strong>${ratio}%</strong></div>
    <div class="track"><div style="width:${ratio}%"></div></div>
    <small>${s.agreed} of ${s.rated} scored snapshots</small>`;
  $("checks").innerHTML = check("flagged","warning","Uncertainty flags",s.flagged,"warning") +
    check("Rejected","block","Rejected records",s.rejected,"muted") +
    check("Failed","failed","Failed fills",s.failed,"negative");
  $("dashboard").hidden = false;
  chart();
  records();
}

function lastChartIndex() {
  if (trend) return session.history.length - 1;
  return current.events.length - (live && !session.complete && current.events.length > 1 ? 1 : 0);
}

function chart() {
  if (trend ? !session?.history?.length : !current) return;
  const canvas = $("chart");
  const ctx = canvas.getContext("2d");
  const styles = getComputedStyle(document.documentElement);
  const css = key => styles.getPropertyValue("--"+key).trim();
  const last = lastChartIndex();
  const series = trend ? ["trend","hold"] : $("compare").checked ? [current,alternate] : [current];
  const labels = series.map(run => trend ? portfolioName[run] : costName(run));
  const lines = series.map(run => trend
    ? session.history.map(item => item[run])
    : [run.summary.start,...run.events.slice(0,last).map(e => e.balance)]);
  $("legend").innerHTML = labels.map((label,i) =>
    `<span><i class="line ${i ? "other":""}"></i>${label} ${money(lines[i][last])}</span>`).join("") +
    `<span><i class="line start"></i>${trend ? "Cash $100" : "Start"}</span>`;
  const width = canvas.clientWidth, height = canvas.clientHeight;
  const scale = window.devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  ctx.scale(scale,scale);
  const left = live || trend ? 57 : 42, right = width - 22, top = 15, bottom = height - 30;
  const start = Date.parse(trend ? session.start : current.events[0].snapshot.decision_at);
  const stamp = i => {
    if (trend) return session.history[i].at;
    if (!live) return new Date(start + i*900000).toISOString();
    if (!i) return current.events[0].snapshot.decision_at;
    const row = current.events[i-1].snapshot;
    return row.exit_at || row.decision_at;
  };
  const values = [100,...lines.flat()];
  const spread = Math.max(...values) - Math.min(...values);
  const tick = (live || trend) && spread < 4 ? Math.max(0.05,Math.ceil(spread*4)/20) : Math.ceil(spread/5) || 1;
  const min = spread === 0 ? 99.9 : 100 + Math.floor((Math.min(...values)-100)/tick)*tick;
  const max = spread === 0 ? 100.1 : 100 + Math.ceil((Math.max(...values)-100)/tick)*tick;
  const x = i => left + i*(right-left)/Math.max(1,last);
  const y = v => bottom - (v-min)*(bottom-top)/(max-min || 1);
  ctx.font = '12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
  ctx.fillStyle = css("muted");
  ctx.textBaseline = "middle";
  function rule(x1,y1,x2,y2,color,dash=[]) {
    ctx.beginPath();
    ctx.moveTo(x1,y1);
    ctx.lineTo(x2,y2);
    ctx.lineWidth = 1;
    ctx.strokeStyle = color;
    ctx.setLineDash(dash);
    ctx.stroke();
    ctx.setLineDash([]);
  }
  for (let v=min; v<=max+0.00001; v=Number((v+tick).toFixed(2))) {
    ctx.fillText("$"+v.toFixed(tick<1 ? 2:0),0,y(v));
    rule(left,y(v),right,y(v),v===100 ? "#98a1b5" : css("grid"), v===100 ? [5,5] : [3,4]);
  }
  ctx.textAlign = "center";
  const showDates = trend && date(stamp(last)) !== date(start);
  const stride = Math.max(1, Math.ceil(last / (width < 460 ? 3 : 6)));
  for (let i=0; i<=last; i+=stride) {
    if (live && i && stamp(i) === stamp(i-1)) continue;
    const newDay = showDates && (!i || date(stamp(i)) !== date(stamp(i-stride)));
    let label = newDay ? date(stamp(i)) : time(stamp(i));
    if (trend && !i && stride === 1) label = "Start";
    ctx.fillText(label,x(i),height-9);
  }
  function marker(i,value,color) {
    ctx.beginPath();
    ctx.arc(x(i),y(value),4.6,0,Math.PI*2);
    ctx.fillStyle = color;
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = css("surface");
    ctx.stroke();
  }
  lines.forEach((line,index) => {
    const color = index ? "#e89335" : css("blue");
    ctx.beginPath();
    line.forEach((v,i) => ctx.lineTo(x(i),y(v)));
    ctx.lineJoin = "round";
    ctx.strokeStyle = color;
    ctx.lineWidth = index ? 2 : 2.6;
    ctx.stroke();
    if (!index) {
      ctx.lineTo(right,bottom);
      ctx.lineTo(left,bottom);
      const gradient = ctx.createLinearGradient(0,top,0,bottom);
      gradient.addColorStop(0,color+"36");
      gradient.addColorStop(1,color+"02");
      ctx.fillStyle = gradient;
      ctx.fill();
    }
    marker(last,line[last],color);
  });
  canvas.onpointermove = event => {
    cursor = Math.max(0,Math.min(last,Math.round((event.offsetX-left)*last/(right-left))));
    chart();
  };
  const tip = $("tip");
  tip.hidden = cursor === null;
  if (cursor === null) return;
  cursor = Math.min(cursor,last);
  rule(x(cursor),top,x(cursor),bottom,css("muted"),[3,3]);
  lines.forEach((line,i) => marker(cursor,line[cursor],i ? "#e89335" : css("blue")));
  tip.innerHTML = (trend && cursor === 0 ? "Before entry" : date(stamp(cursor)) + " · " + time(stamp(cursor)) + " " + zone) +
    labels.map((label,i) => `<div>${label}<b>${money(lines[i][cursor])}</b></div>`).join("");
  tip.style.left = Math.max(0,Math.min(width-tip.offsetWidth,x(cursor) + (x(cursor)>width/2 ? -tip.offsetWidth-10 : 10)))+"px";
  tip.style.top = Math.max(0,Math.min(height-tip.offsetHeight,y(lines[0][cursor])-40))+"px";
}

const colors = ["#6556dc","#db7541","#ba589e","#338a9a","#387ad1","#ad7330",
                "#23936c","#6954a7","#cc5068","#338dae","#b57245","#4673cd"];
function matches(e) {
  const filter = $("filter").value;
  if (!e.snapshot.token.toLowerCase().includes($("search").value.trim().toLowerCase())) return false;
  if (filter === "flagged") return e.flags.length > 0;
  if (filter === "split") return e.agree === false;
  if (filter === "win") return e.pnl > 0;
  if (filter === "loss") return e.pnl < 0;
  return filter === "all" || filter === e.status;
}
function ledgerRow(e) {
  const token = clean(e.snapshot.token);
  const agreement = e.agree == null ? "—" : e.agree ? icon("check","positive")+"Agree" : icon("failed","warning")+"Disagree";
  return `<tr data-id="${e.id}">
    <td class="muted">${time(e.snapshot.decision_at)}</td>
    <td><button class="asset" aria-label="Inspect ${token} at ${time(e.snapshot.decision_at)} UTC"><span class="coin" style="background:${colors[live ? ["BONK","WIF","POPCAT"].indexOf(token) : (e.id-1)%colors.length]}">${token[0]}</span>${token}</button></td>
    <td>${e.astra.score ?? "—"}</td><td>${e.grok.score ?? "—"}</td>
    <td><span class="agreement">${agreement}</span></td>
    <td title="${human(e.reason)}"><span class="status ${e.status}">${e.status}</span></td>
    <td>${money(e.fill || null)}</td><td>${money(e.fees || null)}</td>
    <td class="${tint(e.pnl)}"><b>${net(e.pnl)}</b></td><td>${money(e.balance)}</td><td>${icon("right")}</td>
  </tr>`;
}
function trendRow(e) {
  return `<tr data-id="${e.eventIndex}">
    <td class="muted">${stampLabel(e.at)}</td>
    <td>${portfolioName[e.account]}</td><td><button aria-label="Inspect ${clean(e.symbol)} at ${stampLabel(e.at)}">${clean(e.symbol)}${icon("right")}</button></td>
    <td><span class="status ${["Entry", "Exit"].includes(e.action) ? "Pending" : ""}">${clean(e.action)}</span></td>
    <td class="explanation">${clean(e.reason || "—")}</td>
    <td>${quotePrice(e.price)}</td><td>${money(e.fee)}</td>
    <td class="${tint(e.pnl)}"><b>${net(e.pnl)}</b></td>
  </tr>`;
}
function records() {
  const portfolio = $("portfolio").value;
  const filtered = trend
    ? session.events.map((event,i) => ({...event, eventIndex:i})).filter(e => portfolio === "all" || e.account === portfolio)
    : current.events.filter(matches);
  if (newest) filtered.reverse();
  const total = filtered.length;
  const pages = Math.max(1,Math.ceil(total/limit));
  page = Math.min(page,pages-1);
  const start = page*limit;
  $("records").innerHTML = filtered.slice(start,start+limit).map(trend ? trendRow : ledgerRow).join("") ||
    `<tr><td colspan="${trend ? 8 : 11}" style="text-align:center">No matching events</td></tr>`;
  $("count").textContent = total;
  $("showing").textContent = total ? `${start+1}–${Math.min(start+limit,total)} of ${total} events` : "0 events";
  $("page").textContent = `${page+1} / ${pages}`;
  $("prev").disabled = page === 0;
  $("next").disabled = page+1 >= pages;
  $("sort").querySelector("svg").style.transform = newest ? "" : "rotate(180deg)";
  if (!trend) $("costs").textContent = `Total estimated fees ${money(current.summary.fees)} · Price impact ${money(current.summary.impact)}`;
}

function showDialog(title, body) {
  $("dialogTitle").textContent = title;
  $("details").innerHTML = body;
  $("modal").showModal();
  $("modal").scrollTop = 0;
}
function field(label,value) {
  return `<div class="row"><span>${label}</span><strong>${clean(value ?? "Missing")}</strong></div>`;
}
function review(model,role) {
  return `<h3>${model.model} · Mock ${role} · ${model.score == null ? "Unscored" : model.score+"/100"}</h3>
    <p>${model.reasons.map(clean).join(" · ")}</p>
    <p>${model.flags.length ? "Flags — " + model.flags.map(human).join(", ") : "No uncertainty flags"}</p>`;
}
function inspectTrend(e) {
  const execution = e.price == null ? "" : `
    <h3>Virtual execution</h3>
    ${field(usMarket ? "Shares" : "Units", usMarket ? Number(e.units).toFixed(6) : e.units)}${field("Fill price", quotePrice(e.price))}
    ${usMarket ? "" : field("Taker rate", e.fee_pct + "%")}${field(usMarket ? "Commission" : "Fee", quotePrice(e.fee))}
    ${field("Spread cost", quotePrice(e.spread))}${field("Net P&L", net(e.pnl))}`;
  showDialog(`${e.symbol}${usMarket ? "" : "/USD"} · ${portfolioName[e.account]} simulation`, `
    <p>${stampLabel(e.at)} ${zone} · ${clean(e.action)} · ${clean(e.reason)}</p>
    ${execution}
    <h3>Market evidence</h3>
    ${field(usMarket ? "Modeled bid / ask" : "Bid / ask", quotePrice(e.bid) + " / " + quotePrice(e.ask))}
    ${field(usMarket ? "30-minute close" : "Hourly close", quotePrice(e.close))}
    ${field("Candle ended", stampLabel(e.close_at) + " " + zone)}
    ${field("12-hour EMA", quotePrice(e.ema12))}${field("48-hour EMA", quotePrice(e.ema48))}
    ${field("Four-hour change", e.change_4h_pct == null ? "—" : e.change_4h_pct.toFixed(2) + "%")}
  `);
}
function inspect(e) {
  const s = e.snapshot;
  const usd = amount => amount ? "$"+amount : "Missing";
  const reason = e.reason ? " · " + human(e.reason) : "";
  const price = value => "$"+Number(value.toPrecision(10));
  showDialog(`${s.token} · ${costName(current)} simulation`, `
    <p>${date(s.decision_at)} ${time(s.decision_at)} UTC · ${e.status}${reason}</p>
    ${review(e.astra,"analyst")}${review(e.grok,"reviewer")}
    <h3>Shared evidence</h3>
    ${live ? field("Mint",s.mint) + field("Reference response",s.reference_at) : ""}
    ${field("Source",s.source)}${field("Observed",s.observed_at)}
    ${field("Decision",s.decision_at)}${field("Age at review",e.age == null ? null : e.age.toFixed(1)+" seconds")}
    ${field("Quoted price",usd(s.price_usd))}${field("Reference",usd(s.reference_usd))}
    ${field("Liquidity",usd(s.liquidity_usd))}${field("Hourly volume",usd(s.volume_1h_usd))}
    ${field("Holders",s.holders || null)}${field(live ? "Top holders" : "Top ten share",s.top10_pct ? Number(s.top10_pct).toFixed(2)+"%" : null)}
    ${field("Momentum",s.momentum_pct ? Number(s.momentum_pct).toFixed(2)+"%" : null)}${field("Extra fee per side",s.surcharge_bps/100+"%")}
    <h3>Paper execution</h3>
    ${field("Exit observation",s.exit_at || "—")}${field("Exit quote",s.exit_usd ? usd(s.exit_usd) : "—")}
    ${field("Price change",s.exit_usd && s.price_usd ? pct(s.exit_usd/s.price_usd-1) : "—")}
    ${e.fill ? field("Virtual fill",money(e.fill)) + field("Adjusted entry",price(e.entry_price)) +
      field("Adjusted exit",price(e.exit_price)) + field("Proceeds",money(e.proceeds)) +
      field("Price impact in proceeds",money(e.impact)) : ""}
    ${field("Estimated fees",money(e.fees))}${field("Net P&L",net(e.pnl))}${field("Simulated balance",money(e.balance))}
  `);
}

$("help").onclick = () => showDialog("Simulation methodology",$("method").innerHTML);
$("close").onclick = () => $("modal").close();
$("theme").onclick = () => {
  const dark = document.documentElement.classList.toggle("dark");
  $("theme").innerHTML = icon(dark ? "sun" : "moon");
  chart();
};
$("scenario").onchange = () => { if (runs) render(); };
$("compare").onchange = chart;
$("plot").onpointerleave = $("plot").onblur = () => { cursor=null; chart(); };
$("plot").onkeydown = event => {
  if (!["ArrowLeft","ArrowRight"].includes(event.key)) return;
  event.preventDefault();
  const last = lastChartIndex();
  cursor = Math.min(last,Math.max(0,(cursor ?? last)+(event.key==="ArrowLeft" ? -1 : 1)));
  chart();
};
new ResizeObserver(chart).observe($("plot"));
$("records").onclick = event => {
  const row = event.target.closest("tr[data-id]");
  if (!row) return;
  if (trend) inspectTrend(session.events[Number(row.dataset.id)]);
  else inspect(current.events[Number(row.dataset.id)-1]);
};
function resetPage() { page=0; records(); }
$("sort").onclick = () => { newest=!newest; resetPage(); };
$("search").oninput = $("filter").onchange = $("portfolio").onchange = resetPage;
$("checks").onclick = event => {
  const button = event.target.closest("button");
  if (!button) return;
  $("filter").value = button.dataset.filter;
  $("search").value = "";
  resetPage();
  $("ledger").scrollIntoView({behavior:"smooth"});
};
$("prev").onclick = () => { page--; records(); };
$("next").onclick = () => { page++; records(); };

async function load() {
  try {
    const response = await fetch(trend || live ? location.pathname + ".json" : "/simulation.json");
    if (trend && response.status === 404) {
      $("range").textContent = "Waiting for the simulation to start…";
      return;
    }
    if (!response.ok) throw new Error("Data unavailable");
    const data = await response.json();
    if (trend) {
      session = data;
      if (usMarket && !session.observed && !session.complete) {
        stockPreview();
        return;
      }
      if (!session.history?.length) {
        $("range").textContent = session.error || "Waiting for the first recorded quote…";
        return;
      }
      renderTrend();
      return;
    }
    if (live) {
      session = data;
      try {
        const comparisonResponse = await fetch("/comparison.json");
        if (comparisonResponse.ok) comparison = await comparisonResponse.json();
      } catch {
        $("selection").textContent = "Comparison refresh unavailable.";
      }
      if (!session.runs) {
        $("range").textContent = session.error || "Waiting for the first observation…";
        return;
      }
    }
    runs = live ? session.runs : data;
    render();
  } catch (error) {
    $("range").textContent = "Local data unavailable. Check the server and refresh.";
    console.error(error);
  } finally {
    if ((live || trend) && !session?.complete) setTimeout(load, trend ? 60000 : 15000);
  }
}
load();
