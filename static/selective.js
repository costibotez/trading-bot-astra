const $ = id => document.getElementById(id);
const paths = {
  book: "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  moon: "M21 14a9 9 0 0 1-11-11 9.2 9.2 0 1 0 11 11Z",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5M18.5 18.5 20 20M4 20l1.5-1.5M18.5 5.5 20 4",
  down: "m6 9 6 6 6-6", right: "m9 6 6 6-6 6", left: "m15 6-6 6 6 6",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4",
  close: "M6 6l12 12M6 18 18 6",
  layers: "m2 7 10-5 10 5-10 5ZM2 12l10 5 10-5M2 17l10 5 10-5",
  shield: "M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11ZM9 11l2 2 4-4",
  filter: "M3 6h18M6 12h12M9 18h6",
  check: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6"
};
function icon(name) {
  return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
}
document.querySelectorAll("[data-icon]").forEach(node => node.outerHTML = icon(node.dataset.icon));

const clean = value => String(value).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
const hasValue = value => value != null && value !== "" && Number.isFinite(Number(value));
const dollars = new Intl.NumberFormat("en-US", {style:"currency",currency:"USD"});
const money = value => hasValue(value) ? dollars.format(value) : "—";
const quote = value => hasValue(value) ? "$" + Number(value).toLocaleString("en-US",{maximumSignificantDigits:7}) : "Missing";
const reasonText = value => clean(value).replace(/[\d,]+\.\d{3,}/g, n => Number(n.replaceAll(",","")).toLocaleString("en-US",{maximumFractionDigits:2}));
const sign = value => value < 0 ? "−" : value > 0 ? "+" : "";
const pnl = value => hasValue(value) ? sign(value) + money(Math.abs(value)) : "—";
const percent = value => hasValue(value) ? sign(value) + Math.abs(value).toFixed(2) + "%" : "—";
const tint = value => value > 0 ? "positive" : value < 0 ? "negative" : "";
const stamp = value => value ? new Date(value).toLocaleString("en-GB", {
  day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", timeZone:"UTC"
}) : "—";
const field = (label,value) => `<div class="row"><span>${label}</span><b>${clean(value)}</b></div>`;
const dot = ' <span class="dot">·</span> ';
const pageSize = 12;
let page = 0;
let session;

function metric(label, symbol, value, context) {
  return `<article class="card metric"><div class="metric-head">${icon(symbol)}${label}</div>
    <div class="value">${value}</div><div class="meta">${context}</div></article>`;
}
function balance(label, symbol, summary) {
  const delta = `<span class="delta ${tint(summary.pnl)}">${pnl(summary.pnl)}</span> vs. cash`;
  return metric(`<span>${label}<span class="suffix"> balance</span></span>`, symbol, money(summary.end), delta);
}
function costs(label, s) {
  const gross = Number(s.pnl) + Number(s.fees) + Number(s.impact);
  return `<tr><td><b>${label}</b></td><td>${pnl(Math.round(gross*100)/100)}</td><td>${money(s.fees)}</td>
    <td>${money(s.impact)}</td><td class="${tint(s.pnl)}"><b>${pnl(s.pnl)}</b></td><td>${Number(s.drawdown).toFixed(2)}%</td></tr>`;
}
function render() {
  const {baseline,conservative} = session.runs;
  const base = baseline.summary;
  const high = conservative.summary;
  const delayed = session.error || Date.now()-Date.parse(session.through) > 120000;
  let status = session.complete ? "Completed" : delayed ? "Delayed" : "Recording";
  if (!session.through) status = "Awaiting first sample";
  if (session.complete && session.holding) status = "Unresolved exit";
  const caution = session.complete ? session.holding : delayed;
  $("range").innerHTML = `<b class="${caution ? "warning":"positive"}">${status}</b>${dot}${stamp(session.start)} – ${stamp(session.end)} UTC${dot}${session.observed} / ${session.expected} samples` +
    (session.missed ? dot + session.missed + " missed" : "") +
    (session.error ? ` <span class="warning">${clean(session.error)}</span>` : "");
  const closed = base.wins + base.losses + base.flat;
  const pending = session.holding ? baseline.events.find(e => e.snapshot.pending) : null;
  const checks = session.checks === 1 ? "check" : "checks";
  $("metrics").innerHTML = [
    balance("Baseline", "layers", base),
    balance("Conservative", "shield", high),
    metric("Selections", "filter", session.selections, `${session.checks} market ${checks}`),
    metric("Closed trades", "check", closed, pending ? clean(pending.snapshot.token) + " open" : "In cash")
  ].join("");
  $("scenarios").innerHTML = costs("Baseline",base) + costs("Conservative",high);
  $("outcomes").textContent = closed
    ? `Wins / losses / flat · Baseline ${base.wins} / ${base.losses} / ${base.flat} · Conservative ${high.wins} / ${high.losses} / ${high.flat}`
    : "Balances include settled trades only. Each position is capped at $15.";
  const next = pending ? field("Position since",stamp(pending.snapshot.decision_at)+" UTC")
    : field(session.checks ? "Next check" : "First check",session.next_check ? stamp(session.next_check)+" UTC" : "—");
  $("monitor").innerHTML = field("Last update",session.through ? stamp(session.through)+" UTC" : "—") +
    (session.complete ? field("Invalid exit samples",session.invalid_exit_samples) : next) +
    field("Candidates reviewed",baseline.events.length) +
    field("Skipped / rejected",`${baseline.events.filter(e => e.status === "Skipped").length} / ${base.rejected}`);
  $("dashboard").hidden = false;
  $("downloads").hidden = false;
  records();
}

function row(e, other) {
  const s = e.snapshot;
  const symbol = clean(s.token);
  const reason = s.exit_trigger || e.reason || "—";
  return `<tr data-id="${e.id}">
    <td><button class="asset" aria-label="Inspect ${symbol} at ${stamp(s.decision_at)} UTC"><span class="coin ${symbol.toLowerCase()}">${symbol[0]}</span>${symbol}</button></td>
    <td>${stamp(s.decision_at)}</td><td>${percent(s.gain_15m_pct)}</td><td>${percent(s.momentum_pct)}</td>
    <td><span class="status ${e.status}">${e.status}</span></td><td class="explanation">${clean(reason)}</td>
    <td class="${tint(e.pnl)}"><b>${pnl(e.pnl)}</b></td><td><b class="${tint(other.pnl)}">${pnl(other.pnl)}</b></td>
  </tr>`;
}
function records() {
  const {baseline,conservative} = session.runs;
  const decision = $("filter").value;
  const token = $("token").value;
  const filtered = baseline.events.filter(e => {
    if (token && e.snapshot.token !== token) return false;
    if (decision === "Selected") return e.snapshot.selected;
    return !decision || e.status === decision;
  }).reverse();
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
  page = Math.min(page,pages-1);
  const start = page * pageSize;
  const waiting = !session.checks && !session.complete;
  $("empty").textContent = waiting ? "Collecting one hour of BONK, WIF and POPCAT data before the first check." : "No matching decisions.";
  $("empty").hidden = filtered.length > 0;
  $("ledgerTable").hidden = !filtered.length;
  $("records").innerHTML = filtered.slice(start,start+pageSize)
    .map(e => row(e,conservative.events[e.id-1])).join("");
  $("count").textContent = filtered.length;
  $("showing").textContent = filtered.length ? `${start+1}–${Math.min(start+pageSize,filtered.length)} of ${filtered.length} decisions` : "0 decisions";
  $("page").textContent = `${page+1} / ${pages}`;
  $("prev").disabled = !page;
  $("next").disabled = page+1 === pages;
}

function show(title, html) {
  $("dialogTitle").textContent = title;
  $("details").innerHTML = html;
  $("modal").showModal();
  $("modal").scrollTop = 0;
}
function inspect(index) {
  const entry = session.runs.baseline.events[index];
  const s = entry.snapshot;
  const costSection = (label, e) => `<h3>${label}</h3>` +
    field("Status", e.status) + field("Virtual fill",s.pending ? "Pending" : money(e.fill)) +
    field("Fees / price impact",s.pending ? "Pending" : money(e.fees)+" / "+money(e.impact)) +
    field("Settled P&L",pnl(e.pnl)) + field("Balance",money(e.balance));
  show(s.token+" · "+stamp(s.decision_at)+" UTC",
    `<p>${clean(s.exit_trigger || entry.reason || entry.status)}</p><h3>Screening evidence</h3>` +
    field("Observed",s.observed_at ? stamp(s.observed_at)+" UTC" : "Missing") + field("Source",s.source) +
    field("Price / reference",quote(s.price_usd)+" / "+quote(s.reference_usd)) +
    field("15-minute / hourly change",percent(s.gain_15m_pct)+" / "+percent(s.momentum_pct)) +
    field("Liquidity",money(s.liquidity_usd)) + field("Hourly volume",money(s.volume_1h_usd)) +
    field("Median volume",money(s.median_volume)) +
    [entry.astra,entry.grok].map(model =>
      `<h3>${clean(model.model)} · Mock score ${model.score ?? "—"}</h3>
       <p>${model.reasons.map(reasonText).join(" · ")}</p><p>${model.flags.map(clean).join(" · ")}</p>`).join("") +
    (s.selected ? "<h3>Paper position</h3>" + field("Exit",s.exit_at ? stamp(s.exit_at)+" UTC" : "Pending") +
      field("Exit price",s.exit_at ? quote(s.exit_usd) : "—") +
      field("Invalid exit samples",s.invalid_exit_samples) +
      costSection("Baseline",entry) + costSection("Conservative",session.runs.conservative.events[index]) : "")
  );
}

$("help").onclick = () => show("Selective methodology", `
  <p>Every 30 minutes while eligible, the simulation compares BONK, WIF and POPCAT using public Jupiter data and a DEX Screener price check. The first hour builds the price and volume history.</p>
  <h3>Selection</h3>
  <p>Both mock scores must reach 70. Liquidity must reach $1 million. Hourly volume must reach $10,000 and exceed the median of at least 45 valid readings from the previous hour. Quotes must be at most 60 seconds old and agree within 1%.</p>
  <p>Among tokens gaining 1–8% over an hour and at least 0.25% over 15 minutes, the strongest qualifying 15-minute gain gets a single virtual position of up to $15.</p>
  <h3>Exits</h3>
  <p>The simulation monitors each minute for a 1.5% drop from entry, a 1% decline from a peak at least 2% above entry, or a 90-minute time limit. Unavailable or repeated quotes can delay an exit. After closing, the strategy waits at least 30 minutes.</p>
  <h3>Accounting</h3>
  <p>Each $100 portfolio follows the same decisions. Baseline fees and price impact are 0.30% and 0.15% per side. Conservative rates are 1% and 0.60%. Drawdown uses settled balances. Each CSV includes every reviewed candidate.</p>
`);
$("close").onclick = () => $("modal").close();
$("theme").onclick = () => {
  $("theme").innerHTML = icon(document.documentElement.classList.toggle("dark") ? "sun" : "moon");
};
$("token").onchange = $("filter").onchange = () => { page = 0; records(); };
$("prev").onclick = () => { page--; records(); };
$("next").onclick = () => { page++; records(); };
$("records").onclick = event => {
  const selected = event.target.closest("tr[data-id]");
  if (selected) inspect(Number(selected.dataset.id)-1);
};

async function load() {
  try {
    const response = await fetch("/selective.json");
    if (!response.ok) throw new Error("Session unavailable");
    const data = await response.json();
    if (!data.runs) {
      $("range").textContent = data.error || "Waiting for the first observation…";
      return;
    }
    session = data;
    render();
  } catch {
    $("range").textContent = "Unable to refresh recorded results. Retrying in one minute.";
  } finally {
    if (!session?.complete) setTimeout(load,60000);
  }
}
load();
