const $ = id => document.getElementById(id);
const markets = {trend:"Crypto", selective:"Selective", stocks:"Stocks", gold:"Gold ETF"};
const labels = {trend:"Trend", hold:"Buy & hold", baseline:"Baseline", conservative:"Conservative"};
const clean = text => String(text).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const dates = new Intl.DateTimeFormat("en-GB", {
  timeZone:"Asia/Bangkok", day:"numeric", month:"short", hour:"2-digit", minute:"2-digit"
});
const stamp = date => date ? dates.format(new Date(date)) : "—";
const number = n => n == null ? "—" : Number(n).toLocaleString("en-US");
const money = n => n == null ? "—" : "$" + Number(n).toFixed(2);
const pct = n => n == null ? "—" : Number(n).toFixed(2) + "%";
const tint = n => n > 0 ? "positive" : n < 0 ? "negative" : "";
const sign = n => n > 0 ? "+" : n < 0 ? "−" : "";
const net = n => n == null ? "—" : `<b class="${tint(n)}">${sign(n)}${money(Math.abs(n))}</b>`;
const rate = n => sign(n) + pct(Math.abs(n));

function status(key, s) {
  if (s.unresolved) return ["Unresolved", "Partial"];
  if (s.complete) return s.error ? ["Ended with errors", "Partial"] : ["Completed", "Filled"];
  if (s.error) return ["Data issue", "Partial"];
  if (s.market_open === false && (!s.next_sample || Date.parse(s.next_sample) > Date.now())) {
    return ["Market closed", ""];
  }
  const late = s.next_sample ? Date.now() > Date.parse(s.next_sample) + 25*60000 :
    s.through && Date.now() - Date.parse(s.through) > (key === "selective" ? 2 : 10)*60000;
  if (late) return ["Delayed", "Partial"];
  return s.observed ? ["Recording", "Filled"] : ["Waiting", ""];
}

function metric(key, s) {
  const primary = key === "selective" ? "baseline" : "trend";
  const a = s.accounts[primary];
  const comparator = key === "selective" ? "conservative" : "buy & hold";
  const [state, style] = status(key,s);
  return `<a class="card metric" href="#${key}">
    <div class="metric-head"><b>${markets[key]}</b><span>${labels[primary]}</span></div>
    <div class="value">${money(a.equity)}</div>
    <div class="meta"><span class="delta ${tint(a.pnl)}">${rate(a.return_pct)}</span> vs. cash</div>
    <small>${net(s.difference)} vs. ${comparator}</small>
    <small class="coverage"><span class="${style === "Partial" ? "warning" : ""}">${state}</span> · ${number(s.missed)} missed</small>
  </a>`;
}

function comparison(key, s) {
  const selective = key === "selective";
  const names = selective ? ["baseline","conservative"] : ["trend","hold"];
  const row = (title, value) => `<tr><th scope="row">${title}</th>` +
    names.map(name => `<td>${value(s.accounts[name], name)}</td>`).join("") + "</tr>";
  const rows = [
    row(selective ? "Settled balance" : "Equity", a => money(a.equity)),
    row("Net P&L", a => net(a.pnl)),
    row("Net return", a => rate(a.return_pct)),
    row("Max drawdown", a => pct(a.drawdown)),
    row("Closed trades", a => number(a.trades)),
    row("Wins / losses / flat", a => [a.wins,a.losses,a.flat].map(number).join(" / ")),
    row("Win rate", a => pct(a.win_rate_pct)),
    row(s.complete && s.unresolved ? "Unresolved" : "Open positions", a => number(a.open)),
    row("Fees", a => money(a.fees)),
    selective ? row("Price impact", a => money(a.impact)) :
      row("Spread cost", a => "$"+Number(a.spread).toFixed(4)),
  ];
  if (!selective) {
    rows.push(row("Cash balance", a => money(a.cash)), row("Fully in cash¹", a => pct(a.cash_mark_pct)));
  }
  const assets = Object.entries(s.contributions).map(([symbol, values]) =>
    row(clean(symbol), (_, name) => net(values[name])));
  return `<div class="tablewrap"><table aria-label="${markets[key]} portfolios">
    <thead><tr><th scope="col">Portfolio</th>${names.map(n => `<th scope="col">${labels[n]}</th>`).join("")}</tr></thead>
    <tbody>${rows.join("")}</tbody>
    <tbody><tr><th colspan="3" scope="rowgroup"><b>Net P&L by asset</b></th></tr>${assets.join("")}</tbody>
  </table></div>`;
}

function notes(key, s) {
  if (key === "selective") {
    const costs = Object.values(s.accounts).map(a => pct(a.fee_bps/100) + " + " + pct(a.impact_bps/100));
    const exits = Object.entries(s.exit_triggers).map(([label,count]) => clean(label)+" "+number(count));
    return `<p>${number(s.checks)} checks · ${number(s.selections)} selected · ${number(s.invalid_exit_samples)} invalid exit observations</p>
      ${exits.length ? `<small>Exits · ${exits.join(" · ")}</small>` : ""}
      <small>Baseline and conservative costs per side (fee + impact) are ${costs[0]} and ${costs[1]}, respectively.</small>
      <small>Jupiter and DEX Screener · Returns and drawdown use settled trades only.</small>`;
  }
  const source = key === "trend" ? "Kraken USD order books · Starting fee of "+pct(s.fee_pct)+" per side. Equity includes estimated exit fees." :
    `Yahoo Finance · Regular US sessions · Modeled spread cost of ${pct(s.modeled_half_spread_pct)} per side. Prices can be delayed. Returns exclude dividends.`;
  return `<small>${key === "gold" ? "GLD tracks gold through SPDR Gold Shares. " : ""}${source}</small>
    <small>¹ Share of valid five-minute observations with no open positions. Spread costs are included in fills.</small>`;
}

function study(key, s) {
  const [state, style] = status(key,s);
  const files = key === "selective" ?
    [["selective-run-baseline","Baseline"], ["selective-run-conservative","Conservative"]] :
    [[key+"-ledger","Ledger"], [key+"-equity","Equity"]];
  const downloads = s.observed ? files.map(([file,name]) =>
    `<a href="/${file}.csv" download>${name} CSV</a>`).join("") : "";
  const warning = s.error || (s.unresolved ? "Unresolved positions at the end of the study." : "");
  return `<section class="card study" id="${key}">
    <div class="toolbar">
      <div class="row"><h2>${markets[key]}</h2><span class="status ${style}">${state}</span></div>
      <p>${stamp(s.start)} – ${stamp(s.end)}</p>
      <small>Through ${stamp(s.through)} · ${number(s.observed)} of ${number(s.expected)} scheduled samples</small>
      <small>${pct(s.coverage_pct)} coverage to date · <span class="${s.missed ? "warning" : ""}">${number(s.missed)} missed</span>
        ${s.missing_signals == null ? "" : " · " + number(s.missing_signals) + " missing signals"}</small>
      ${warning ? `<small class="warning">${clean(warning)}</small>` : ""}
    </div>
    ${comparison(key,s)}
    <div class="toolbar notes">${notes(key,s)}</div>
    <div class="toolbar links row"><a href="/${key}">View study ↗</a><div class="row">${downloads}</div></div>
  </section>`;
}

function cryptoComparison(s) {
  const accounts = [["Cost-aware", s.challenger], ["Original trend", s.trend], ["Buy & hold", s.hold]];
  const winRate = a => a.trades ? pct(100*a.wins/a.trades) : "—";
  const results = accounts.map(([name,a]) => `<tr><th scope="row">${name}</th>
    <td>${money(a.equity)}</td><td>${net(a.pnl)}</td><td>${pct(a.drawdown)}</td>
    <td>${number(a.open)}</td><td>${number(a.trades)}</td><td>${winRate(a)}</td>
    <td>${money(a.fees)}</td><td>$${Number(a.spread).toFixed(4)}</td></tr>`).join("");
  return `<div class="tablewrap"><table aria-label="Crypto portfolios with matching starts">
    <thead><tr><th>Strategy</th><th>Equity</th><th>Net P&L</th><th>Drawdown</th><th>Open</th>
      <th>Closed</th><th>Win rate</th><th>Fees</th><th>Spread</th></tr></thead>
    <tbody>${results}</tbody></table></div>`;
}

function renderChallenger(s) {
  const [state, style] = status("trend",s);
  $("challenger").innerHTML = `
    <div class="toolbar">
      <div class="row"><h2>Crypto · Cost-aware entry test</h2><span class="status ${style}">${state}</span></div>
      <p>This separate test begins later than the original crypto study. All three portfolios below start with $100 at the same time.</p>
      <small>${stamp(s.start)} – ${stamp(s.end)} · Through ${stamp(s.through)} · ${number(s.observed)} of ${number(s.expected)} scheduled samples · ${number(s.missed)} missed</small>
      ${s.error ? `<small class="warning">${clean(s.error)}</small>` : ""}
    </div>
    ${s.observed ? cryptoComparison(s) : ""}
    <div class="toolbar notes">
      <small>The cost-aware strategy requires the last four hours’ gain to exceed the estimated round-trip cost. After each exit, it waits 12 hours before re-entry. Original trend waits four hours.</small>
      <small>All three use the same BTC, ETH and SOL order books and taker fee schedule.</small>
    </div>
    <div class="toolbar links row">
      <span>Skipped entries · Cost ${number(s.cost_skips)} · Cooldown ${number(s.cooldown_skips)}</span>
      <div class="row"><a href="/challenger.json" download>Test JSON</a>${s.observed ? '<a href="/challenger-ledger.csv" download>Ledger CSV</a>' : ""}</div>
    </div>`;
  $("challenger").hidden = false;
}

const trialDates = new Intl.DateTimeFormat("en-GB", {
  timeZone:"Asia/Bangkok", day:"numeric", month:"short", year:"numeric", hour:"2-digit", minute:"2-digit"
});

function trial(s, index) {
  if (!Number.isSafeInteger(s.number) || s.number < 1) throw new Error("Invalid trial number");
  const id = "trial-" + s.number;
  const open = $(id)?.open ?? index === 0;
  const [state, style] = s.complete
    ? s.qualified ? ["Completed · Qualified", "Filled"] : ["Completed · Did not qualify", "Partial"]
    : status("trend",s);
  const window = [s.start, s.end].map(t => trialDates.format(new Date(t))).join(" – ");
  return `<details id="${id}" ${open ? "open" : ""}>
    <summary class="row">
      <span><b>Trial ${s.number}</b><small>${window}</small></span>
      <span class="status ${style}">${state}</span>
      <span class="outcome">Net P&L ${s.observed ? net(s.challenger.pnl) : "—"}</span>
    </summary>
    <div class="toolbar notes">
      <p>${clean(s.rules.description)}</p>
      <small>Kraken order books · Starting taker fee of ${pct(s.fee_pct ?? 0.8)} per side · Fills include the observed spread.</small>
      <small>Through ${stamp(s.through)} · ${number(s.observed)} of ${number(s.expected)} scheduled samples · ${number(s.missed)} missed</small>
      ${s.error ? `<small class="warning">${clean(s.error)}</small>` : ""}
    </div>
    ${s.observed ? cryptoComparison(s) : ""}
    <div class="toolbar links row">
      <span>Skipped entries · Cost ${number(s.cost_skips)} · Cooldown ${number(s.cooldown_skips)}</span>
      ${s.observed ? `<a href="/${id}-ledger.csv" download>Trial ${s.number} ledger CSV</a>` : ""}
    </div>
  </details>`;
}

function renderTrials(trials) {
  const finished = trials.filter(s => s.complete);
  const qualified = finished.filter(s => s.qualified).length;
  const rows = trials.sort((a,b) => b.number - a.number).map(trial);
  $("trials").innerHTML = `<div class="toolbar">
    <div class="row"><h2 id="trialsTitle">Weekly crypto trials</h2><a href="/trials.json" download>Trials JSON</a></div>
    <p>${finished.length} completed · ${qualified} qualified · ${finished.length-qualified} did not qualify</p>
    <small>Each follow-on trial starts three new $100 portfolios together. Net P&L in each heading refers to the cost-aware strategy. Times in Bangkok (UTC+7).</small>
    <small>Qualification requires a completed window, settled positions, at least one closed cost-aware trade and positive net P&L. A profitable week after repeated tests can occur by chance.</small>
  </div>${rows.join("")}`;
  $("trials").hidden = rows.length === 0;
  $("trialsNotice").hidden = true;
}

async function loadTrials() {
  try {
    const response = await fetch("/trials.json", {cache:"no-store"});
    if (response.ok) {
      const {trials} = await response.json();
      renderTrials(trials);
    } else if (response.status !== 404 || !$("trials").hidden) {
      throw new Error("Unavailable");
    }
  } catch {
    $("trialsNotice").textContent = "Couldn’t refresh the weekly trial results. Retrying in one minute.";
    $("trialsNotice").hidden = false;
  }
  // Follow-on weeks can begin after all original studies have ended.
  setTimeout(loadTrials,60000);
}

async function loadChallenger() {
  try {
    const response = await fetch("/challenger.json", {cache:"no-store"});
    if (response.status === 404 && $("challenger").hidden) return;
    if (!response.ok) throw new Error("Unavailable");
    const data = await response.json();
    renderChallenger(data);
    $("challengeNotice").hidden = true;
    if (data.complete) return;
  } catch {
    $("challengeNotice").textContent = "Couldn’t refresh the separate crypto test. Retrying in one minute.";
    $("challengeNotice").hidden = false;
  }
  setTimeout(loadChallenger,60000);
}

function render(report) {
  const entries = Object.keys(markets).map(key => [key,report.studies[key]]);
  const finished = entries.filter(([,s]) => s.complete).length;
  const unresolved = entries.some(([,s]) => s.unresolved);
  const title = report.complete ? (unresolved ? "Ended with unresolved positions" : "Final results") : "In progress";
  const metrics = entries.map(([key,s]) => metric(key,s)).join("");
  const studies = entries.map(([key,s]) => study(key,s)).join("");
  $("range").textContent = `${title} · ${finished} of ${entries.length} studies complete · Bangkok time (UTC+7)`;
  $("metrics").innerHTML = metrics;
  $("studies").innerHTML = studies;
  $("actions").hidden = false;
  $("notice").hidden = true;
}

$("theme").onclick = () => $("theme").setAttribute("aria-pressed", document.documentElement.classList.toggle("dark"));
$("print").onclick = () => window.print();

async function load() {
  try {
    const response = await fetch("/report.json", {cache:"no-store"});
    if (!response.ok) throw new Error("Unavailable");
    const report = await response.json();
    render(report);
    if (report.complete) return;
  } catch {
    $("notice").textContent = "Couldn’t refresh the report. Results may be out of date. Retrying in one minute.";
    $("notice").hidden = false;
  }
  setTimeout(load, 60000);
}
load();
loadChallenger();
loadTrials();
