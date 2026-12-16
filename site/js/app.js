/* Nepal Mutual Fund Dashboard: static single-page app. All heavy maths is precomputed in /data/*.json;
   the SIP simulator recomputes in the browser so any amount, date and step-up can be tried. */
"use strict";
const S = { summary: null, nepse: null, industry: null, details: {}, sort: { key: "r1y", dir: -1 }, filters: { type: "live", q: "", mgr: "" } };
const COLORS = ["#0b3d6b", "#d9822b", "#2a9d8f", "#8e5ea2", "#c0392b", "#6c7a89"];
const $ = (s, el = document) => el.querySelector(s);
const app = $("#app");

// ---------- formatting
const isNum = v => typeof v === "number" && isFinite(v);
const pct = (v, d = 2, sign = true) => isNum(v) ? `${sign && v > 0 ? "+" : ""}${(v * 100).toFixed(d)}%` : "n/a";
const cls = v => isNum(v) ? (v > 0 ? "pos" : v < 0 ? "neg" : "") : "muted";
const pc = (v, d = 2) => `<span class="${cls(v)}">${pct(v, d)}</span>`;
const num = (v, d = 2) => isNum(v) ? v.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d }) : "n/a";
const nrs = v => isNum(v) ? "NRs. " + num(v, 0) : "n/a";
const bn = v => isNum(v) ? (Math.abs(v) >= 1e9 ? `NRs. ${(v / 1e9).toFixed(2)} Bn` : `NRs. ${(v / 1e6).toFixed(1)} Mn`) : "n/a";
const fdate = s => { if (!s) return "n/a"; const d = new Date(s + "T00:00:00"); return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }); };
const typeTag = t => `<span class="tag ${t === "Open End" ? "oe" : t === "Closed End" ? "ce" : "mt"}">${t}</span>`;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function getJSON(u) { const r = await fetch(u, { cache: "no-cache" }); if (!r.ok) throw new Error(u + " " + r.status); return r.json(); }
async function detail(sym) { if (!S.details[sym]) S.details[sym] = await getJSON(`data/funds/${sym}.json`); return S.details[sym]; }

// ---------- charts
const charts = [];
function chart(el, option) {
  const c = echarts.init(el, null, { renderer: "canvas" });
  c.setOption(Object.assign({
    textStyle: { fontFamily: '"Gill Sans MT","Gill Sans",Calibri,sans-serif' },
    grid: { left: 54, right: 22, top: 36, bottom: 54, containLabel: false },
    tooltip: { trigger: "axis", confine: true },
    color: COLORS,
  }, option));
  charts.push(c);
  return c;
}
window.addEventListener("resize", () => charts.forEach(c => c.resize()));
function disposeCharts() { while (charts.length) charts.pop().dispose(); }
const toTime = arr => arr.map(([d, v]) => [d, v]);
function rebase(arr, from) {
  const a = from ? arr.filter(p => p[0] >= from) : arr;
  if (!a.length) return [];
  const b = a[0][1];
  return a.map(([d, v]) => [d, +(v / b * 100).toFixed(3)]);
}
const timeAxis = { type: "time", axisLabel: { hideOverlap: true } };
const zoom = [{ type: "inside" }, { type: "slider", height: 18, bottom: 8 }];

// ---------- routing
const routes = { "": overview, funds: leaderboard, fund: fundPage, compare: comparePage, discount: discountPage, sip: sipPage, method: methodPage };
async function route() {
  const [, page = "", arg = ""] = location.hash.split("/");
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("active", a.getAttribute("href") === `#/${page}` || (page === "fund" && a.getAttribute("href") === "#/funds")));
  disposeCharts();
  app.innerHTML = '<div class="loading">Loading</div>';
  try { await (routes[page] || overview)(decodeURIComponent(arg)); }
  catch (e) { app.innerHTML = `<div class="card">Could not load this view: ${esc(e.message)}</div>`; console.error(e); }
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

// ---------- overview
function liveFunds() { return S.summary.funds.filter(f => f.type !== "Matured"); }
async function overview() {
  const s = S.summary, live = liveFunds();
  const ce = live.filter(f => f.type === "Closed End"), oe = live.filter(f => f.type === "Open End");
  const ranked = live.filter(f => isNum(f.returns["1y"])).sort((a, b) => b.returns["1y"] - a.returns["1y"]);
  const disc = ce.filter(f => isNum(f.discount));
  const avgDisc = disc.reduce((a, f) => a + f.discount, 0) / (disc.length || 1);
  const beat = ranked.filter(f => isNum(f.alpha["1y"]) && f.alpha["1y"] > 0).length;
  app.innerHTML = `
  <h1>Market overview</h1>
  <div class="grid kpis">
    ${kpi("Total AUM", bn(s.aum.total), `${live.length} live funds`)}
    ${kpi("Closed-end AUM", bn(s.aum.by_type["Closed End"]), `${ce.length} funds, ${pct(s.aum.by_type["Closed End"] / s.aum.total, 1, false)}`)}
    ${kpi("Open-end AUM", bn(s.aum.by_type["Open End"]), `${oe.length} funds, ${pct(s.aum.by_type["Open End"] / s.aum.total, 1, false)}`)}
    ${kpi("NEPSE", num(s.nepse.close), `<span class="${cls(s.nepse.change)}">${pct(s.nepse.change)}</span> on ${fdate(s.nepse.date)}`)}
    ${kpi("Average closed-end discount", pct(avgDisc), `${disc.filter(f => f.discount < 0).length} of ${disc.length} trade below NAV`)}
    ${kpi("Beat NEPSE over 1 year", `${beat} of ${ranked.length}`, "NAV total return vs NEPSE")}
  </div>
  <div class="card mt">
    <div class="flex" style="justify-content:space-between"><h2>Mutual fund industry vs NEPSE</h2><div id="iper" class="flex"></div></div>
    <div id="indstats"></div>
    <div class="chart tall" id="ind"></div>
    <div class="small muted" id="indnote"></div>
  </div>
  <div class="grid two mt">
    <div class="card"><h2>Industry returns vs NEPSE</h2><div id="indper"></div></div>
    <div class="card"><h2>Fiscal-year returns (BS): industry vs NEPSE</h2><div id="indfy"></div></div>
  </div>
  <div class="grid two mt">
    <div class="card"><h2>Top 5 by 1-year return</h2>${miniTable(ranked.slice(0, 5))}</div>
    <div class="card"><h2>Bottom 5 by 1-year return</h2>${miniTable(ranked.slice(-5).reverse())}</div>
  </div>
  <div class="grid two mt">
    <div class="card"><h2>1-year return vs NEPSE (NAV, dividends reinvested)</h2><div class="chart" id="c1" style="height:${Math.max(420, ranked.length * 15 + 60)}px"></div></div>
    <div class="card"><h2>Fund AUM by manager</h2><div class="small muted" id="c2note"></div><div class="chart" id="c2" style="height:${Math.max(420, ranked.length * 15 + 60)}px"></div></div>
  </div>
  <div class="card mt"><h2>Data freshness</h2>${healthTable()}</div>`;
  drawIndustry();
  const top = ranked.slice().reverse();
  chart($("#c1"), {
    grid: { left: 70, right: 20, top: 20, bottom: 30 },
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: v => pct(v / 100) },
    xAxis: { type: "value", axisLabel: { formatter: v => v + "%" } },
    yAxis: { type: "category", data: top.map(f => f.symbol), axisLabel: { fontSize: 10, interval: 0 } },
    series: [{ type: "bar", data: top.map(f => ({ value: +(f.returns["1y"] * 100).toFixed(2), itemStyle: { color: f.alpha["1y"] > 0 ? "#2a9d8f" : "#c7cdd4" } })), barMaxWidth: 10 }],
    graphic: [{ type: "text", right: 10, bottom: 34, style: { text: "Green: beat NEPSE", fill: "#5d6b7c", fontSize: 11 } }],
  });
  const byMgr = {};
  live.forEach(f => {
    if (!isNum(f.aum)) return;
    const k = (f.manager || "Other").replace(/ Limited| Limted/, "");
    byMgr[k] = byMgr[k] || { aum: 0, n: 0 };
    byMgr[k].aum += f.aum; byMgr[k].n += 1;
  });
  const mg = Object.entries(byMgr).sort((a, b) => a[1].aum - b[1].aum);
  const mgTotal = mg.reduce((a, m) => a + m[1].aum, 0) || 1;
  const fundsWord = n => `${n} fund${n === 1 ? "" : "s"}`;
  $("#c2note").textContent = `${bn(mgTotal)} across ${mg.length} managers`;
  chart($("#c2"), {
    grid: { left: 185, right: 160, top: 34, bottom: 12 },
    tooltip: { trigger: "item", formatter: p => { const m = mg[p.dataIndex]; return `<b>${esc(m[0])}</b><br>${bn(m[1].aum)}<br>${pct(m[1].aum / mgTotal, 1, false)} of fund AUM, ${fundsWord(m[1].n)}`; } },
    xAxis: { type: "value", position: "top", splitNumber: 4, axisLabel: { formatter: v => v + " Bn", color: "#8a96a3", fontSize: 11, hideOverlap: true },
             axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: "#eef1f4" } } },
    yAxis: { type: "category", data: mg.map(m => m[0]), axisLabel: { fontSize: 12, interval: 0, color: "#33414f" },
             axisLine: { lineStyle: { color: "#c7cdd4" } }, axisTick: { show: false } },
    series: [{
      type: "bar", barMaxWidth: 18, barCategoryGap: "38%",
      data: mg.map((m, i) => ({ value: +(m[1].aum / 1e9).toFixed(2),
        itemStyle: { color: i === mg.length - 1 ? "#0b3a66" : "#13548f", borderRadius: [0, 3, 3, 0] } })),
      label: {
        show: true, position: "right", distance: 6,
        formatter: p => { const m = mg[p.dataIndex]; return `{v|${(m[1].aum / 1e9).toFixed(2)} Bn}{g|}{s|${pct(m[1].aum / mgTotal, 1, false)} · ${fundsWord(m[1].n)}}`; },
        rich: { v: { fontWeight: "bold", fontSize: 12, color: "#1c2b3a" }, g: { width: 7 }, s: { fontSize: 11, color: "#8a96a3" } },
      },
    }],
  });
}
// ---------- industry index
async function drawIndustry() {
  if (!S.industry) { try { S.industry = await getJSON("data/industry.json"); } catch (e) { $("#ind").innerHTML = '<p class="muted">Industry data not built yet.</p>'; return; } }
  const G = S.industry.groups, all = G.all;
  if (!all || !all.index.length) return;
  const lines = [["all", "All funds", 2.6], ["closed", "Closed end", 1.4], ["open", "Open end", 1.4]];
  const periods = [["1y", 365], ["3y", 1095], ["5y", 1826], ["all", 0]];
  let cur = "5y";
  const last = all.index[all.index.length - 1][0];
  const nFunds = all.funds.length ? all.funds[all.funds.length - 1][1] : 0;
  $("#indnote").textContent = `NAV total return of every fund, dividends reinvested, weighted by fund size (AUM). Monthly steps before mid-2022, weekly after. Rebased to 100 at the start of the period, so the label at the end of each line is its total return. CAGR is the yearly growth rate that gives the same total return; for an index of funds it is the time-weighted return. Latest week covers ${nFunds} funds with a fresh NAV. NEPSE is a price index and excludes dividends. Click a name above the chart to show or hide it. Click two dates on the chart to see the return between them.`;
  const COL = { "All funds": "#0b3d6b", "Closed end": "#2a9d8f", "Open end": "#8e5ea2", NEPSE: "#d9822b" };
  const RK = { "All funds": "a", "Closed end": "c", "Open end": "o", NEPSE: "n" };  // label style key per line
  const shown = { "All funds": true, "Closed end": false, "Open end": false, NEPSE: true };
  let view = null, cache = {};
  const c = chart($("#ind"), {
    grid: { left: 54, right: 70, top: 52, bottom: 54 },
    legend: { top: 0, selected: { "Closed end": false, "Open end": false } },
    xAxis: timeAxis, yAxis: { type: "value", scale: true }, dataZoom: zoom,
    tooltip: { trigger: "axis", valueFormatter: v => num(v) },
  });
  // total return and CAGR between the first and last points of a line inside [s, e]
  const stat = (data, s, e) => {
    const pts = data.filter(p => p[0] >= s && p[0] <= e);
    if (pts.length < 2) return null;
    const [d0, v0] = pts[0], [d1, v1] = pts[pts.length - 1];
    const yrs = (new Date(d1) - new Date(d0)) / 864e5 / 365;
    const tot = v1 / v0 - 1;
    return { tot, cagr: yrs >= 1 ? Math.pow(1 + tot, 1 / yrs) - 1 : null, d0, d1, yrs };
  };
  let pick = [];  // dates the user clicked on the chart: [] none, [start], or [start, end]
  const tiles = () => {
    if (!view) return;
    const rng = pick.length === 2 ? pick : view;
    const names = Object.keys(COL).filter(n => shown[n] && cache[n]);
    const st = Object.fromEntries(names.map(n => [n, stat(cache[n], rng[0], rng[1])]));
    const a = st["All funds"], b = st.NEPSE;
    const any = Object.values(st).find(Boolean);
    const span = any ? `${fdate(any.d0)} to ${fdate(any.d1)}, ${num(any.yrs, 1)} years` : "";
    const tile = (label, color, big, sub) => `<div class="stat"><div class="lbl"><i style="background:${color}"></i>${label}</div><div class="val">${big}</div><div class="note">${sub}</div></div>`;
    let h = names.filter(n => st[n]).map(n => tile(n, COL[n], pc(st[n].tot, 1), st[n].cagr != null ? `${pct(st[n].cagr, 1)} a year (CAGR)` : "Under 1 year, not annualised")).join("");
    if (a && b) {
      const ex = a.cagr != null && b.cagr != null ? `${pct(a.cagr - b.cagr, 1)} a year` : "";
      h += tile("Funds vs NEPSE", "#9aa5b1", `<span class="${cls(a.tot - b.tot)}">${a.tot - b.tot > 0 ? "+" : ""}${num((a.tot - b.tot) * 100, 1)} pts</span>`, ex ? `${ex} ahead in CAGR` : "Difference in total return");
    }
    const help = pick.length === 2 ? `Showing the two dates you clicked. <a href="#" id="indclear">Clear</a> to go back to the full range.`
      : pick.length === 1 ? `Start set at ${fdate(pick[0])}. Now click the end date on the chart.`
      : `Click any two dates on the chart to see the return between them. The slider under the chart works too.`;
    $("#indstats").innerHTML = `<div class="statstrip">${h}</div><div class="small muted">${span}. ${help}</div>`;
    const clr = $("#indclear");
    if (clr) clr.onclick = ev => { ev.preventDefault(); setPick([]); };
  };
  // show the clicked dates on the chart: a line at each, and the range between them shaded
  const setPick = arr => {
    pick = arr;
    const ml = pick.map(d => ({ xAxis: d, label: { formatter: fdate(d), position: "end", color: "#555", fontSize: 11 } }));
    // callout inside the shaded range with each shown line's total return between the two dates
    const txt = pick.length === 2 ? Object.keys(COL).filter(n => shown[n] && cache[n]).map(n => {
      const r = stat(cache[n], pick[0], pick[1]);
      return r ? `{k|${n}} {${RK[n]}|${pct(r.tot, 1)}}` : "";
    }).filter(Boolean).join("   ") : "";
    const ma = pick.length === 2 ? [[{ xAxis: pick[0], label: { show: true, position: "insideTop", distance: 8, formatter: txt, backgroundColor: "rgba(255,255,255,0.9)", padding: [4, 8], borderRadius: 4,
      rich: Object.assign({ k: { color: "#555", fontSize: 11, padding: [0, 4, 0, 0] } }, ...Object.keys(COL).map(n => ({ [RK[n]]: { color: COL[n], fontWeight: "bold", fontSize: 12 } }))) } }, { xAxis: pick[1] }]] : [];
    c.setOption({ series: [{ markLine: { silent: true, symbol: "none", lineStyle: { color: "#555", type: "dashed", width: 1 }, data: ml }, markArea: { silent: true, itemStyle: { color: "rgba(11,61,107,0.07)" }, data: ma } }] });
    tiles();
  };
  // snap a clicked date to the nearest industry point, so every line is measured from the same date
  const snap = ms => {
    const pts = cache["All funds"] || [];
    let best = null, bd = Infinity;
    for (const p of pts) { const d = Math.abs(new Date(p[0]) - ms); if (d < bd) { bd = d; best = p[0]; } }
    return best;
  };
  const zr = c.getZr && c.getZr();
  if (zr) {
    zr.on("click", ev => {
      if (!c.containPixel("grid", [ev.offsetX, ev.offsetY])) return;
      const ms = c.convertFromPixel({ xAxisIndex: 0 }, ev.offsetX);
      const d = snap(ms);
      if (!d) return;
      if (pick.length !== 1) setPick([d]);
      else if (d === pick[0]) return;
      else setPick([pick[0], d].sort());
    });
  }
  const draw = () => {
    const days = periods.find(p => p[0] === cur)[1];
    const target = days ? new Date(new Date(last).getTime() - days * 864e5).toISOString().slice(0, 10) : all.index[0][0];
    // start every line on the same date: the industry point on or before the lookback date, as in the table below
    const from = (all.index.filter(p => p[0] <= target).pop() || all.index[0])[0];
    cache = {};
    const series = lines.filter(([k]) => G[k] && G[k].index.length).map(([k, name, w]) => {
      cache[name] = rebase(G[k].index, from);
      return { name, type: "line", showSymbol: false, data: cache[name], lineStyle: { width: w }, color: COL[name] };
    });
    cache.NEPSE = rebase(S.nepse.filter(p => p[0] <= last), from);
    series.push({ name: "NEPSE", type: "line", showSymbol: false, color: COL.NEPSE, lineStyle: { width: 1.6 }, data: cache.NEPSE });
    // label each line's end with its total return over the window
    series.forEach(se => { se.endLabel = { show: true, color: se.color, fontWeight: "bold", formatter: p => `${p.value[1] >= 100 ? "+" : ""}${num(p.value[1] - 100, 1)}%` }; });
    c.setOption({ series, dataZoom: [{ start: 0, end: 100 }, { start: 0, end: 100 }] }, { replaceMerge: ["series"] });
    view = [from, last];
    pick = [];
    tiles();
  };
  c.on("datazoom", () => {
    const o = c.getOption().dataZoom[0];
    if (o.startValue == null) return;
    const iso = v => new Date(v).toISOString().slice(0, 10);
    view = [iso(o.startValue), iso(o.endValue)];
    tiles();
  });
  c.on("legendselectchanged", e => { Object.assign(shown, e.selected); pick.length ? setPick(pick) : tiles(); });
  $("#iper").innerHTML = periods.map(p => `<span class="pill ${p[0] === cur ? "on" : ""}" data-p="${p[0]}">${p[0] === "all" ? "Max" : p[0].toUpperCase()}</span>`).join("");
  $("#iper").querySelectorAll(".pill").forEach(p => p.onclick = () => { cur = p.dataset.p; $("#iper").querySelectorAll(".pill").forEach(x => x.classList.toggle("on", x === p)); draw(); });
  draw();
  const keys = ["1m", "3m", "6m", "ytd", "1y", "3y", "5y", "inception"];
  const lab = k => k === "inception" ? `Since ${fdate(all.index[0][0])}` : PERIOD_LABELS[k];
  $("#indper").innerHTML = `<table><tr><th class="l">Period</th><th>All funds</th><th>Closed end</th><th>Open end</th><th>NEPSE</th><th>Difference</th></tr>${keys.map(k => {
    const a = all.periods[k], ce = G.closed && G.closed.periods[k], oe = G.open && G.open.periods[k];
    return `<tr><td class="l">${lab(k)}${a && a.annualised ? ' <span class="small muted">p.a.</span>' : ""}</td><td>${a ? pc(a.ret) : "n/a"}</td><td>${ce ? pc(ce.ret) : '<span class="muted">n/a</span>'}</td><td>${oe && k !== "inception" ? pc(oe.ret) : '<span class="muted">n/a</span>'}</td><td>${a ? pc(a.nepse) : ""}</td><td>${a ? pc(a.alpha) : ""}</td></tr>`;
  }).join("")}</table><div class="small muted">Difference is all funds minus NEPSE. Open end shows n/a where its history is shorter than the period.</div>`;
  $("#indfy").innerHTML = yearTable(all.fiscal, "All funds");
}
const kpi = (l, v, n) => `<div class="card kpi"><div class="lbl">${l}</div><div class="val">${v}</div><div class="note">${n}</div></div>`;
function miniTable(rows) {
  return `<table><tr><th class="l">Fund</th><th>Type</th><th>1Y</th><th>NEPSE 1Y</th><th>Alpha</th></tr>${rows.map(f =>
    `<tr><td class="l"><a href="#/fund/${f.symbol}">${f.symbol}</a> <span class="small muted">${esc(f.name)}</span></td><td>${typeTag(f.type)}</td><td>${pc(f.returns["1y"])}</td><td>${pc(f.returns["1y"] - f.alpha["1y"])}</td><td>${pc(f.alpha["1y"])}</td></tr>`).join("")}</table>`;
}
function healthTable() {
  const s = S.summary, src = s.sources || {};
  const stale = liveFunds().filter(f => f.status === "stale");
  const names = { nepsealpha_nav: "NAVs (NepseAlpha)", sharesansar_nav: "NAVs, backup (ShareSansar)", sharesansar_live: "Live and closing prices (ShareSansar)", nepsealpha_live: "Live prices, backup (NepseAlpha)", nepalstock_live: "Live prices, backup (nepalstock.com)", merolagani_history: "Daily prices and NEPSE history (Merolagani)", nepalstock_index: "NEPSE index, backup (nepalstock.com)" };
  const rows = Object.entries(names).map(([k, n]) => { const x = src[k]; return `<tr><td>${n}</td><td>${x ? (x.ok ? '<span class="pos">OK</span>' : '<span class="neg">Failed</span>') : '<span class="muted">Not run yet</span>'}</td><td>${x?.last_success || "n/a"}</td><td class="small muted">${esc(x?.note || "")}</td></tr>`; }).join("");
  return `<table class="health"><tr><th>Source</th><th>Status</th><th>Last success (NPT)</th><th>Note</th></tr>${rows}</table>
  <p class="small">Latest open-end NAV: <b>${fdate(s.latest.nav_open_end)}</b>. Latest closed-end weekly NAV: <b>${fdate(s.latest.nav_closed_end)}</b>. Latest price: <b>${fdate(s.latest.price)}</b>. Site built ${esc(s.generated_at)}.</p>
  ${stale.length ? `<p class="small amber">NAV older than expected for: ${stale.map(f => `<a href="#/fund/${f.symbol}">${f.symbol}</a> (${f.nav_age_days} days)`).join(", ")}</p>` : ""}`;
}

// ---------- leaderboard
const COLS = [
  { k: "symbol", t: "Symbol", l: 1, v: f => f.symbol, h: f => `<a href="#/fund/${f.symbol}">${f.symbol}</a>`, c: "sym" },
  { k: "name", t: "Name", l: 1, v: f => f.name, h: f => `<span class="small">${esc(f.name)}</span>` },
  { k: "type", t: "Type", l: 1, v: f => f.type, h: f => typeTag(f.type) },
  { k: "manager", t: "Manager", l: 1, v: f => f.manager, h: f => `<span class="small">${esc((f.manager || "").replace(/ Limited| Limted/, ""))}</span>` },
  { k: "nav", t: "NAV", v: f => f.nav, h: f => `${num(f.nav)} <span class="small ${f.status === "stale" ? "stale" : "muted"}">${fdate(f.nav_date)}</span>` },
  { k: "ltp", t: "LTP", v: f => f.type === "Closed End" ? f.ltp : null, h: f => f.type === "Closed End" ? num(f.ltp) : "" },
  { k: "discount", t: "Disc./Prem.", v: f => f.discount, h: f => f.type === "Closed End" ? pc(f.discount) : "" },
  { k: "r1w", t: "1W", v: f => f.returns["1w"], h: f => pc(f.returns["1w"]) },
  { k: "r1m", t: "1M", v: f => f.returns["1m"], h: f => pc(f.returns["1m"]) },
  { k: "r3m", t: "3M", v: f => f.returns["3m"], h: f => pc(f.returns["3m"]) },
  { k: "rytd", t: "YTD (FY)", v: f => f.returns["ytd"], h: f => pc(f.returns["ytd"]) },
  { k: "r1y", t: "1Y", v: f => f.returns["1y"], h: f => pc(f.returns["1y"]) },
  { k: "r3y", t: "3Y CAGR", v: f => f.returns["3y"], h: f => pc(f.returns["3y"]) },
  { k: "r5y", t: "5Y CAGR", v: f => f.returns["5y"], h: f => pc(f.returns["5y"]) },
  { k: "twrr", t: "Since inception", v: f => f.twrr, h: f => `${pc(f.twrr)}${f.twrr_annualised ? "" : ' <span class="small muted">abs.</span>'}` },
  { k: "sip", t: "SIP XIRR", v: f => f.sip_xirr ?? f.sip_abs, h: f => isNum(f.sip_xirr) ? pc(f.sip_xirr) : `${pc(f.sip_abs)} <span class="small muted">abs.</span>` },
  { k: "alpha", t: "Alpha 1Y", v: f => f.alpha["1y"], h: f => pc(f.alpha["1y"]) },
  { k: "vol", t: "Volatility", v: f => f.volatility, h: f => pct(f.volatility, 1, false) },
  { k: "mdd", t: "Max DD", v: f => f.max_drawdown, h: f => pc(f.max_drawdown, 1) },
  { k: "sharpe", t: "Sharpe", v: f => f.sharpe, h: f => num(f.sharpe) },
  { k: "aum", t: "AUM", v: f => f.aum, h: f => bn(f.aum) },
  { k: "ytm", t: "Yrs to maturity", v: f => f.years_to_maturity, h: f => isNum(f.years_to_maturity) ? num(f.years_to_maturity, 1) : "" },
];
async function leaderboard() {
  const mgrs = [...new Set(S.summary.funds.map(f => f.manager).filter(Boolean))].sort();
  app.innerHTML = `<h1>Leaderboard</h1>
  <div class="toolbar">
    ${["live", "Open End", "Closed End", "Matured", "all"].map(t => `<span class="pill ${S.filters.type === t ? "on" : ""}" data-t="${t}">${{ live: "All live", all: "Everything" }[t] || t}</span>`).join("")}
    <select id="mgr"><option value="">All managers</option>${mgrs.map(m => `<option ${S.filters.mgr === m ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>
    <input id="q" placeholder="Search symbol or name" value="${esc(S.filters.q)}">
    <span class="small muted">Click a column to sort. Returns use NAV with dividends reinvested. Periods of 1 year or more are annualised (CAGR); shorter ones are absolute.</span>
  </div>
  <div class="tablewrap"><table id="lb"></table></div>`;
  app.querySelectorAll(".pill").forEach(p => p.onclick = () => { S.filters.type = p.dataset.t; leaderboard(); });
  $("#mgr").onchange = e => { S.filters.mgr = e.target.value; drawLB(); };
  $("#q").oninput = e => { S.filters.q = e.target.value; drawLB(); };
  drawLB();
}
function drawLB() {
  const { type, q, mgr } = S.filters;
  let rows = S.summary.funds.filter(f => (type === "all" || (type === "live" ? f.type !== "Matured" : f.type === type))
    && (!mgr || f.manager === mgr) && (!q || (f.symbol + " " + f.name).toLowerCase().includes(q.toLowerCase())));
  const col = COLS.find(c => c.k === S.sort.key);
  rows.sort((a, b) => { const x = col.v(a), y = col.v(b); if (x == null || x === "") return 1; if (y == null || y === "") return -1; return (x > y ? 1 : x < y ? -1 : 0) * S.sort.dir; });
  $("#lb").innerHTML = `<thead><tr>${COLS.map(c => `<th class="${c.l ? "l" : ""} ${c.c || ""}" data-k="${c.k}">${c.t}${S.sort.key === c.k ? `<span class="arrow">${S.sort.dir < 0 ? "▼" : "▲"}</span>` : ""}</th>`).join("")}</tr></thead>
  <tbody>${rows.map(f => `<tr>${COLS.map(c => `<td class="${c.l ? "l" : ""} ${c.c || ""}">${c.h(f)}</td>`).join("")}</tr>`).join("")}</tbody>`;
  $("#lb").querySelectorAll("th").forEach(th => th.onclick = () => { const k = th.dataset.k; S.sort = { key: k, dir: S.sort.key === k ? -S.sort.dir : (COLS.find(c => c.k === k).l ? 1 : -1) }; drawLB(); });
}

// ---------- fund page
const PERIOD_LABELS = { "1w": "1 week", "1m": "1 month", "3m": "3 months", "6m": "6 months", ytd: "YTD (fiscal year)", "1y": "1 year", "2y": "2 years", "3y": "3 years", "5y": "5 years", inception: "Since inception" };
async function fundPage(sym) {
  const d = await detail(sym), f = d.fund, ce = f.type === "Closed End";
  const meta = (S.summary.meta || {})[sym] || {};
  app.innerHTML = `
  <div class="flex"><h1 style="margin-right:6px">${f.symbol}: ${esc(f.name)}</h1>${typeTag(f.type)}</div>
  <p class="small muted" style="margin-top:-8px">${esc(f.manager)} · Inception ${fdate(f.inception)}${f.maturity ? " · Matures " + fdate(f.maturity) : ""}${f.website ? ` · <a href="${esc(f.website)}" target="_blank" rel="noopener">Manager's NAV page</a>` : ""}</p>
  <div class="grid kpis">
    ${kpi("Latest NAV", "NRs. " + num(f.nav), `${fdate(f.nav_date)} <span class="${cls(f.nav_change)}">${pct(f.nav_change)}</span>`)}
    ${ce ? kpi("Market price (LTP)", isNum(f.ltp) ? "NRs. " + num(f.ltp) : "n/a", esc(f.ltp_time || "")) : kpi("AUM", bn(f.aum), `${num(f.units, 0)} units`)}
    ${ce ? kpi("Discount / premium", pc(f.discount), isNum(f.discount_avg_1y) ? `1Y average ${pct(f.discount_avg_1y)}, z-score ${num(f.discount_z)}` : "Price vs latest NAV") : kpi("Expense ratio", isNum(meta.expense_ratio) ? meta.expense_ratio + "%" : "n/a", meta.asset_stock != null ? `Equity ${meta.asset_stock}%, fixed income ${meta.asset_fixed}%, cash ${meta.asset_cash}%` : "")}
    ${kpi(f.twrr_annualised ? "TWRR since inception (p.a.)" : "Return since inception", pc(f.twrr), `NEPSE ${pct(d.periods.inception.nepse)} over the same period`)}
    ${kpi("SIP of NRs. 1,000 a month", d.sip ? nrs(d.sip.value) : "n/a", d.sip ? `Invested ${nrs(d.sip.invested)} · ${isNum(f.sip_xirr) ? "XIRR " + pct(f.sip_xirr) : "Gain " + pct(f.sip_abs) + " (under 1 year)"}` : "")}
    ${ce && isNum(f.maturity_pull) ? kpi("Discount pull to maturity", pc(f.maturity_pull), `Extra p.a. if price meets NAV by ${fdate(f.maturity)}`) : kpi("Max drawdown", pc(f.max_drawdown, 1), "Largest fall from a peak (NAV, dividends reinvested)")}
  </div>
  ${ce && isNum(f.maturity_pull) && f.years_to_maturity < 2 && f.discount < -0.05 ? `<div class="note-box mt">Within 2 years of maturity and trading more than 5% below NAV. At maturity unitholders receive NAV, so the discount should close.</div>` : ""}
  <div class="card mt">
    <div class="flex" style="justify-content:space-between"><h2>Growth of NRs. 100</h2><div id="per" class="flex"></div></div>
    <div class="chart tall" id="g1"></div>
    <div class="small muted">NAV line includes dividends reinvested at the ex-dividend NAV. ${ce ? "Price line includes dividends reinvested at the market price." : ""} NEPSE is a price index and excludes dividends.</div>
  </div>
  <div class="grid two mt">
    <div class="card"><h2>Period returns</h2>${periodTable(d)}</div>
    <div class="card"><h2>Risk (3 years, weekly)</h2>${riskTable(d)}</div>
  </div>
  ${ce ? `<div class="card mt"><h2>Discount / premium history</h2><div class="chart" id="g2"></div></div>` : ""}
  <div class="grid two mt">
    <div class="card"><h2>Rolling 1-year return</h2><div class="chart short" id="g3"></div><div class="small">${rollNote(d.rolling_1y, "1-year")}</div></div>
    <div class="card"><h2>Drawdown</h2><div class="chart short" id="g4"></div></div>
  </div>
  <div class="grid two mt">
    <div class="card"><h2>Fiscal-year returns (BS)</h2>${yearTable(d.fiscal)}</div>
    <div class="card"><h2>Calendar-year returns</h2>${yearTable(d.calendar)}</div>
  </div>
  <div class="card mt"><h2>Dividend history</h2>${divTable(d)}</div>`;
  const periods = [["1y", 365], ["3y", 1095], ["5y", 1826], ["all", 0]];
  let cur = "all";
  const drawGrowth = () => {
    const last = d.tr_index[d.tr_index.length - 1][0];
    const days = periods.find(p => p[0] === cur)[1];
    const from = days ? new Date(new Date(last).getTime() - days * 864e5).toISOString().slice(0, 10) : null;
    const series = [{ name: "NAV total return", type: "line", showSymbol: false, data: rebase(d.tr_index, from), lineStyle: { width: 2 } },
      { name: "NEPSE", type: "line", showSymbol: false, data: rebase(d.nepse, from), lineStyle: { width: 1.5 } }];
    if (ce && d.price.length) { const pi = priceTR(d); series.push({ name: "Market price total return", type: "line", showSymbol: false, data: rebase(pi, from && from > pi[0]?.[0] ? from : pi[0]?.[0]), lineStyle: { width: 1.5 } }); }
    g1.setOption({ series, legend: { top: 0 } }, { replaceMerge: ["series"] });
  };
  $("#per").innerHTML = periods.map(p => `<span class="pill ${p[0] === cur ? "on" : ""}" data-p="${p[0]}">${p[0] === "all" ? "Max" : p[0].toUpperCase()}</span>`).join("");
  $("#per").querySelectorAll(".pill").forEach(p => p.onclick = () => { cur = p.dataset.p; $("#per").querySelectorAll(".pill").forEach(x => x.classList.toggle("on", x === p)); drawGrowth(); });
  const g1 = chart($("#g1"), { xAxis: timeAxis, yAxis: { type: "value", scale: true }, dataZoom: zoom, tooltip: { trigger: "axis", valueFormatter: v => num(v) } });
  drawGrowth();
  if (ce) chart($("#g2"), {
    xAxis: timeAxis, yAxis: { type: "value", axisLabel: { formatter: v => v + "%" } }, dataZoom: zoom, tooltip: { trigger: "axis", valueFormatter: v => v + "%" },
    series: [{ type: "line", showSymbol: false, name: "Discount / premium", data: d.discount_history.map(([t, v]) => [t, +(v * 100).toFixed(2)]), areaStyle: { opacity: .08 },
      markLine: { symbol: "none", data: [{ yAxis: 0 }], lineStyle: { color: "#999" }, label: { show: false } } }],
    graphic: d.discount_history.length ? [] : [{ type: "text", left: "center", top: "middle", style: { text: "No price history for this fund yet", fill: "#888" } }],
  });
  chart($("#g3"), { legend: { top: 0 }, xAxis: timeAxis, yAxis: { type: "value", axisLabel: { formatter: v => v + "%" } }, tooltip: { trigger: "axis", valueFormatter: v => v + "%" },
    series: [{ name: "Fund", type: "line", showSymbol: false, data: d.rolling_1y.series.map(r => [r[0], +(r[1] * 100).toFixed(2)]) },
      { name: "NEPSE", type: "line", showSymbol: false, data: d.rolling_1y.series.map(r => [r[0], +(r[2] * 100).toFixed(2)]) }] });
  chart($("#g4"), { xAxis: timeAxis, yAxis: { type: "value", axisLabel: { formatter: v => v + "%" } }, tooltip: { trigger: "axis", valueFormatter: v => v + "%" },
    series: [{ type: "line", showSymbol: false, data: d.drawdown_series.map(([t, v]) => [t, +(v * 100).toFixed(2)]), areaStyle: { color: "rgba(180,38,28,.15)" }, lineStyle: { color: "#b4261c", width: 1 } }] });
}
function priceTR(d) {
  const ev = d.div_events; const px = d.price; const out = []; let idx = px[0][1];
  const bcd = d.dividends.filter(x => x.book_closure && (x.cash_pct > 0 || x.bonus_pct > 0)).map(x => ({ d: x.book_closure, c: (x.cash_pct || 0) / 10, b: (x.bonus_pct || 0) / 100 }));
  const used = new Set();
  out.push([px[0][0], idx]);
  for (let i = 1; i < px.length; i++) {
    let r = px[i][1] / px[i - 1][1];
    bcd.forEach((e, j) => { if (!used.has(j) && px[i][0] >= e.d && px[i - 1][0] < e.d) { r = (px[i][1] * (1 + e.b) + e.c) / px[i - 1][1]; used.add(j); } });
    idx *= r; out.push([px[i][0], idx]);
  }
  return out;
}
function periodTable(d) {
  const pp = d.price_periods || {};
  const ce = d.fund.type === "Closed End";
  return `<table><tr><th class="l">Period</th><th>NAV return</th>${ce ? "<th>Price return</th>" : ""}<th>NEPSE</th><th>Alpha</th></tr>${Object.entries(PERIOD_LABELS).map(([k, l]) => {
    const p = d.periods[k], q = pp[k];
    return `<tr><td class="l">${l}${p && p.annualised ? ' <span class="small muted">p.a.</span>' : ""}</td><td>${p ? pc(p.ret) : '<span class="muted">n/a</span>'}</td>${ce ? `<td>${q ? pc(q.ret) : '<span class="muted">n/a</span>'}</td>` : ""}<td>${p ? pc(p.nepse) : ""}</td><td>${p ? pc(p.alpha) : ""}</td></tr>`;
  }).join("")}</table>`;
}
function riskTable(d) {
  const r = d.risk;
  const rows = [["Volatility (annualised)", pct(r.volatility, 1, false)], ["Sharpe ratio", num(r.sharpe), `Risk-free ${pct(S.summary.risk_free_rate, 1, false)} (364-day T-bill)`],
    ["Beta vs NEPSE", num(r.beta)], ["Jensen's alpha (p.a.)", pc(r.alpha)], ["Tracking error", pct(r.tracking_error, 1, false)],
    ["Max drawdown (since inception)", pc(r.max_drawdown, 1), `${fdate(r.dd_peak?.slice(0, 10))} to ${fdate(r.dd_trough?.slice(0, 10))}`],
    ["Current drawdown", pc(r.current_drawdown, 1)], ["Rolling 1Y beat NEPSE", pct(d.rolling_1y.pct_beat, 0, false)], ["Rolling 3Y beat NEPSE", pct(d.rolling_3y.pct_beat, 0, false)]];
  return `<table>${rows.map(x => `<tr><td class="l">${x[0]}</td><td>${x[1]}</td><td class="l small muted">${x[2] || ""}</td></tr>`).join("")}</table><p class="small muted">Window: ${num(r.window_years, 1)} years of weekly NAV. Risk figures need at least 26 weeks.</p>`;
}
const rollNote = (r, l) => r.pct_beat == null ? "Not enough history yet." : `Beat NEPSE in ${pct(r.pct_beat, 0, false)} of rolling ${l} windows. Range ${pct(r.min, 1)} to ${pct(r.max, 1)}, average ${pct(r.avg, 1)}.`;
const yearTable = (rows, label = "Fund") => rows.length ? `<table><tr><th class="l">Year</th><th>${label}</th><th>NEPSE</th><th>Difference</th></tr>${rows.slice().reverse().map(r => `<tr><td class="l">${r.period}${r.partial ? ' <span class="small muted">part</span>' : ""}</td><td>${pc(r.ret)}</td><td>${pc(r.nepse)}</td><td>${pc(isNum(r.nepse) ? r.ret - r.nepse : null)}</td></tr>`).join("")}</table>` : '<p class="muted">No full periods yet.</p>';
function divTable(d) {
  if (!d.dividends.length) return '<p class="muted">No dividends recorded.</p>';
  return `<table><tr><th class="l">Fiscal year</th><th>Cash %</th><th>Bonus %</th><th>NRs. per unit</th><th>Announced</th><th>Book closure</th></tr>${d.dividends.filter(x => x.cash_pct || x.bonus_pct || x.book_closure).map(x => `<tr><td class="l">${esc(x.fy || "")}</td><td>${num(x.cash_pct)}</td><td>${x.bonus_pct ? num(x.bonus_pct) : ""}</td><td>${num((x.cash_pct || 0) / 10)}</td><td>${fdate(x.announced)}</td><td>${x.book_closure ? fdate(x.book_closure) : '<span class="amber">not found, estimated from NAV</span>'}</td></tr>`).join("")}</table>`;
}

// ---------- compare
async function comparePage(arg) {
  let picks = (arg || "").split(",").filter(Boolean);
  if (!picks.length) picks = liveFunds().filter(f => isNum(f.returns["3y"])).sort((a, b) => b.returns["3y"] - a.returns["3y"]).slice(0, 3).map(f => f.symbol);
  const opts = S.summary.funds.map(f => `<option value="${f.symbol}">${f.symbol}: ${esc(f.name)}</option>`).join("");
  app.innerHTML = `<h1>Compare funds</h1>
  <div class="toolbar"><select id="add"><option value="">Add a fund (up to 5)</option>${opts}</select><span id="chips" class="flex"></span>
  <span class="flex" id="cper"></span></div>
  <div class="card"><div class="chart tall" id="cc"></div><div class="small muted">Rebased to 100 at the common start date. NAV with dividends reinvested.</div></div>
  <div class="card mt"><div class="tablewrap" style="max-height:none"><table id="ct"></table></div></div>`;
  let per = "3y";
  const cc = chart($("#cc"), { legend: { top: 0 }, xAxis: timeAxis, yAxis: { type: "value", scale: true }, dataZoom: zoom, tooltip: { trigger: "axis", valueFormatter: v => num(v) } });
  const draw = async () => {
    location.replace(`#/compare/${picks.join(",")}`);
    $("#chips").innerHTML = picks.map(p => `<span class="pill on" data-s="${p}">${p} ✕</span>`).join("");
    $("#chips").querySelectorAll(".pill").forEach(p => p.onclick = () => { picks = picks.filter(x => x !== p.dataset.s); draw(); });
    $("#cper").innerHTML = ["1y", "3y", "5y", "all"].map(p => `<span class="pill ${p === per ? "on" : ""}" data-p="${p}">${p === "all" ? "Common max" : p.toUpperCase()}</span>`).join("");
    $("#cper").querySelectorAll(".pill").forEach(p => p.onclick = () => { per = p.dataset.p; draw(); });
    const ds = await Promise.all(picks.map(detail));
    const lastAll = ds.map(d => d.tr_index[d.tr_index.length - 1][0]).sort()[0] || "";
    const firstCommon = ds.map(d => d.tr_index[0][0]).sort().pop();
    const days = { "1y": 365, "3y": 1095, "5y": 1826 }[per];
    let from = days ? new Date(new Date(lastAll).getTime() - days * 864e5).toISOString().slice(0, 10) : firstCommon;
    if (from < firstCommon) from = firstCommon;
    const series = ds.map(d => ({ name: d.fund.symbol, type: "line", showSymbol: false, data: rebase(d.tr_index, from) }));
    if (ds.length) series.push({ name: "NEPSE", type: "line", showSymbol: false, lineStyle: { type: "dashed", width: 1 }, data: rebase(S.nepse.filter(p => p[0] <= lastAll), from) });
    cc.setOption({ series }, { replaceMerge: ["series"] });
    const rows = [["Type", f => typeTag(f.type)], ["Manager", f => esc(f.manager)], ["NAV", f => `${num(f.nav)} <span class="small muted">${fdate(f.nav_date)}</span>`],
      ["Discount / premium", f => f.type === "Closed End" ? pc(f.discount) : ""], ["1 month", f => pc(f.returns["1m"])], ["YTD (FY)", f => pc(f.returns.ytd)], ["1 year", f => pc(f.returns["1y"])],
      ["3 year CAGR", f => pc(f.returns["3y"])], ["5 year CAGR", f => pc(f.returns["5y"])], ["Since inception", f => pc(f.twrr)], ["SIP XIRR", f => isNum(f.sip_xirr) ? pc(f.sip_xirr) : "n/a"],
      ["Volatility", f => pct(f.volatility, 1, false)], ["Sharpe", f => num(f.sharpe)], ["Beta", f => num(f.beta)], ["Max drawdown", f => pc(f.max_drawdown, 1)], ["AUM", f => bn(f.aum)]];
    $("#ct").innerHTML = `<tr><th class="l">Metric</th>${ds.map(d => `<th><a href="#/fund/${d.fund.symbol}">${d.fund.symbol}</a></th>`).join("")}</tr>` + rows.map(([l, fn]) => `<tr><td class="l">${l}</td>${ds.map(d => `<td>${fn(d.fund)}</td>`).join("")}</tr>`).join("");
  };
  $("#add").onchange = e => { const v = e.target.value; if (v && !picks.includes(v) && picks.length < 5) { picks.push(v); draw(); } e.target.value = ""; };
  draw();
}

// ---------- discount monitor
async function discountPage() {
  const ce = S.summary.funds.filter(f => f.type === "Closed End" && isNum(f.discount)).sort((a, b) => a.discount - b.discount);
  app.innerHTML = `<h1>Closed-end discount monitor</h1>
  <p class="small muted" style="margin-top:-8px">Discount = market price / latest NAV minus 1. At maturity a closed-end fund pays out NAV, so a discount implies extra return if it closes. Maturity pull assumes NAV stays flat.</p>
  <div class="grid two">
    <div class="card"><h2>Discount vs years to maturity</h2><div class="chart" id="d1" style="height:${Math.max(420, ce.length * 18 + 60)}px"></div></div>
    <div class="card"><h2>Discount today vs its own 1-year average</h2><div class="chart" id="d2" style="height:${Math.max(420, ce.length * 18 + 60)}px"></div></div>
  </div>
  <div class="tablewrap mt"><table>
  <tr><th class="l sym">Symbol</th><th class="l">Name</th><th>NAV</th><th>NAV date</th><th>LTP</th><th>Discount</th><th>1Y avg</th><th>Z-score</th><th>Yrs to maturity</th><th>Maturity pull p.a.</th><th>Flag</th></tr>
  ${ce.map(f => `<tr><td class="l sym"><a href="#/fund/${f.symbol}">${f.symbol}</a></td><td class="l small">${esc(f.name)}</td><td>${num(f.nav)}</td><td class="${f.status === "stale" ? "stale" : ""}">${fdate(f.nav_date)}</td><td>${num(f.ltp)}</td><td>${pc(f.discount)}</td><td>${pc(f.discount_avg_1y)}</td><td>${num(f.discount_z)}</td><td>${num(f.years_to_maturity, 1)}</td><td>${pc(f.maturity_pull)}</td><td>${f.years_to_maturity < 2 && f.discount < -0.05 ? '<span class="amber">Near maturity, wide discount</span>' : isNum(f.discount_z) && f.discount_z < -1.5 ? '<span class="amber">Unusually wide</span>' : ""}</td></tr>`).join("")}
  </table></div>`;
  chart($("#d1"), {
    tooltip: { trigger: "item", formatter: p => `${p.data[2]}<br>Discount ${p.data[1]}%<br>${p.data[0]} years to maturity` },
    xAxis: { type: "value", name: "Years to maturity", nameLocation: "middle", nameGap: 28 }, yAxis: { type: "value", axisLabel: { formatter: v => v + "%" } },
    series: [{ type: "scatter", symbolSize: 10, data: ce.map(f => [+f.years_to_maturity.toFixed(2), +(f.discount * 100).toFixed(2), f.symbol]),
      label: { show: true, formatter: p => p.data[2], position: "right", fontSize: 9, color: "#5d6b7c" }, labelLayout: { hideOverlap: true },
      markLine: { symbol: "none", data: [{ yAxis: 0 }], label: { show: false }, lineStyle: { color: "#999" } } }],
  });
  const z = ce.filter(f => isNum(f.discount_avg_1y));
  chart($("#d2"), {
    grid: { left: 64, right: 20, top: 30, bottom: 30 }, legend: { top: 0 },
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: v => v + "%" },
    yAxis: { type: "category", data: z.map(f => f.symbol), axisLabel: { fontSize: 10, interval: 0 } }, xAxis: { type: "value", axisLabel: { formatter: v => v + "%" } },
    series: [{ name: "Today", type: "bar", data: z.map(f => +(f.discount * 100).toFixed(2)), barMaxWidth: 8 },
      { name: "1-year average", type: "bar", data: z.map(f => +(f.discount_avg_1y * 100).toFixed(2)), barMaxWidth: 8 }],
  });
}

// ---------- SIP simulator
function xirr(flows) {
  if (!flows.some(f => f[1] > 0) || !flows.some(f => f[1] < 0)) return null;
  const t0 = new Date(flows[0][0]).getTime();
  const ts = flows.map(f => (new Date(f[0]).getTime() - t0) / (365 * 864e5));
  const npv = r => flows.reduce((a, f, i) => a + f[1] / Math.pow(1 + r, ts[i]), 0);
  let lo = -0.99, hi = 10, flo = npv(lo);
  if (flo * npv(hi) > 0) return null;
  for (let i = 0; i < 200; i++) { const m = (lo + hi) / 2, fm = npv(m); if (flo * fm < 0) hi = m; else { lo = m; flo = fm; } }
  return (lo + hi) / 2;
}
const onOrBefore = (arr, d) => { let lo = 0, hi = arr.length - 1, ans = null; while (lo <= hi) { const m = (lo + hi) >> 1; if (arr[m][0] <= d) { ans = arr[m]; lo = m + 1; } else hi = m - 1; } return ans; };
function addMonth(d, n, day) { const x = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, 1)); const last = new Date(Date.UTC(x.getUTCFullYear(), x.getUTCMonth() + 1, 0)).getUTCDate(); x.setUTCDate(Math.min(day, last)); return x; }
function runSIP({ buy, value, events, start, end, amount, day, step, reinvest }) {
  if (!buy.length) return null;
  if (start < buy[0][0]) start = buy[0][0];
  const sched = [start]; const s0 = new Date(start + "T00:00:00Z");
  for (let n = 1; ; n++) { const d = addMonth(s0, n, day).toISOString().slice(0, 10); if (d > end) break; sched.push(d); }
  let units = 0, inv = 0, cash = 0, ei = 0; const flows = [], path = [];
  const evs = events.slice().sort((a, b) => a.ex_date < b.ex_date ? -1 : 1);
  const applyEv = upto => { while (ei < evs.length && evs[ei].ex_date <= upto) { const e = evs[ei++]; if (units > 0) { const c = units * e.cash; units *= 1 + e.bonus; const rp = onOrBefore(value, e.ex_date); if (reinvest && rp) units += c / rp[1]; else { cash += c; flows.push([e.ex_date, c]); } } } };
  sched.forEach((d, k) => {
    applyEv(d);
    const p = onOrBefore(buy, d); if (!p) return;
    const amt = amount * Math.pow(1 + step, Math.floor(k / 12));
    units += amt / p[1]; inv += amt; flows.push([d, -amt]);
    const vp = onOrBefore(value, d); path.push([d, inv, units * (vp ? vp[1] : p[1])]);
  });
  applyEv(end);
  const vp = onOrBefore(value, end); if (!vp || !inv) return null;
  const val = units * vp[1]; flows.push([vp[0] > flows[flows.length - 1][0] ? vp[0] : flows[flows.length - 1][0], val]); path.push([vp[0], inv, val]);
  const yrs = (new Date(vp[0]) - new Date(start)) / (365 * 864e5);
  return { inv, val, units, cash, gain: val + cash - inv, xirr: yrs >= 1 ? xirr(flows) : null, abs: (val + cash) / inv - 1, path, n: sched.length, start, end: vp[0], yrs };
}
async function sipPage(arg) {
  const funds = S.summary.funds;
  const sym = arg || "NIBLSF";
  app.innerHTML = `<h1>SIP simulator</h1>
  <p class="small muted" style="margin-top:-8px">What a fixed monthly investment would be worth today. Open-end funds buy at NAV; closed-end funds buy at the market price, because after the IPO you can only buy them on NEPSE. The measure is SIP XIRR (the annual rate your money actually earned, given when each instalment went in).</p>
  <div class="card"><div class="toolbar">
    <label>Fund <select id="sf">${funds.map(f => `<option value="${f.symbol}" ${f.symbol === sym ? "selected" : ""}>${f.symbol}: ${esc(f.name)}</option>`).join("")}</select></label>
    <label>Monthly amount (NRs.) <input id="sa" type="number" value="1000" min="100" step="100" style="width:110px"></label>
    <label>Day of month <input id="sd" type="number" value="15" min="1" max="28" style="width:64px"></label>
    <label>Start <input id="ss" type="date"></label>
    <label>Annual step-up % <input id="su" type="number" value="0" min="0" max="50" step="1" style="width:70px"></label>
    <label>Dividends <select id="sr"><option value="1">Reinvest</option><option value="0">Take as cash</option></select></label>
  </div><div id="sipout"></div></div>
  <div class="card mt"><h2>Invested vs value</h2><div class="chart tall" id="s1"></div></div>`;
  const ch = chart($("#s1"), { legend: { top: 0 }, xAxis: timeAxis, yAxis: { type: "value", axisLabel: { formatter: v => (v / 1000) + "k" } }, tooltip: { trigger: "axis", valueFormatter: v => nrs(v) }, dataZoom: zoom });
  let loaded = null;
  const go = async (resetStart) => {
    const s = $("#sf").value; const d = await detail(s); history.replaceState(null, "", `#/sip/${s}`);
    if (resetStart || !$("#ss").value) $("#ss").value = d.fund.inception;
    const ce = d.fund.type === "Closed End";
    const usePrice = ce && d.price.length > 5;
    const navs = d.nav, end = [d.nav[d.nav.length - 1][0], usePrice ? d.price[d.price.length - 1][0] : ""].sort().pop();
    const cfg = { start: $("#ss").value, end, amount: +$("#sa").value || 1000, day: +$("#sd").value || 15, step: (+$("#su").value || 0) / 100, reinvest: $("#sr").value === "1" };
    const ev = d.div_events;
    const pev = usePrice ? d.dividends.filter(x => x.book_closure && x.cash_pct).map(x => { const p = d.price.find(q => q[0] >= x.book_closure); return p ? { ex_date: p[0], cash: x.cash_pct / 10, bonus: (x.bonus_pct || 0) / 100 } : null; }).filter(Boolean) : ev;
    const r = runSIP({ ...cfg, buy: usePrice ? d.price : navs, value: usePrice ? d.price : navs, events: pev });
    const rn = runSIP({ ...cfg, start: r ? r.start : cfg.start, buy: S.nepse, value: S.nepse, events: [] });
    const lumpIdx = d.tr_index; const ls = r ? onOrBefore(lumpIdx, r.start) || lumpIdx[0] : null, le = onOrBefore(lumpIdx, end);
    const lump = r && ls && le ? r.inv * le[1] / ls[1] : null;
    if (!r) { $("#sipout").innerHTML = '<p class="muted">Not enough data for this start date.</p>'; return; }
    const rateTxt = x => isNum(x.xirr) ? `XIRR ${pct(x.xirr)}` : `Absolute ${pct(x.abs)} (under 1 year, not annualised)`;
    $("#sipout").innerHTML = `
    ${ce && !usePrice ? '<div class="note-box">No market price history for this fund yet, so this uses NAV as the buying price.</div>' : ""}
    <div class="grid kpis mt">
      ${kpi("Total invested", nrs(r.inv), `${r.n} instalments from ${fdate(r.start)}`)}
      ${kpi("Value today", nrs(r.val), `${num(r.units, 1)} units at ${fdate(r.end)}${r.cash ? ` + ${nrs(r.cash)} cash dividends` : ""}`)}
      ${kpi("Gain", `<span class="${cls(r.gain)}">${nrs(r.gain)}</span>`, rateTxt(r))}
      ${kpi("Same SIP in NEPSE", rn ? nrs(rn.val) : "n/a", rn ? rateTxt(rn) + " (price index, no dividends)" : "")}
      ${kpi("Lump sum instead", nrs(lump), `${nrs(r.inv)} invested on ${fdate(r.start)} (NAV total return)`)}
    </div>`;
    ch.setOption({ series: [
      { name: "Invested", type: "line", step: "end", showSymbol: false, data: r.path.map(p => [p[0], Math.round(p[1])]) },
      { name: `Value (${s})`, type: "line", showSymbol: false, data: r.path.map(p => [p[0], Math.round(p[2])]), areaStyle: { opacity: .08 } },
      ...(rn ? [{ name: "Value (NEPSE)", type: "line", showSymbol: false, data: rn.path.map(p => [p[0], Math.round(p[2])]), lineStyle: { type: "dashed" } }] : []),
    ] }, { replaceMerge: ["series"] });
  };
  $("#sf").onchange = () => go(true);
  ["#sa", "#sd", "#ss", "#su", "#sr"].forEach(id => $(id).onchange = () => go(false));
  go(true);
}

// ---------- methodology
async function methodPage() {
  app.innerHTML = `<div class="card method"><h1>Methodology</h1>
  <h2>Dividend-adjusted NAV</h2><p>Every return starts from a total return index. On the first NAV published on or after a dividend's book closure date (the ex-dividend NAV), the cash dividend per unit (dividend % of the NRs. 10 par value) is treated as reinvested at that NAV, and bonus units increase the units held. Without this, funds that pay dividends would look worse than they are. Where a book closure date is missing, the ex-date is estimated from the NAV fall closest to the dividend amount, and is flagged.</p>
  <h2>TWRR (time-weighted return)</h2><p>The chained return of the adjusted NAV between observations. It removes the effect of when investors put money in or took it out, so it measures the fund manager's skill. It is the main ranking measure.</p>
  <h2>CAGR and period returns</h2><p>Point-to-point returns use the nearest NAV on or before each lookback date. Periods under 1 year (1W, 1M, 3M, 6M, YTD) are absolute. Periods of 1 year or more are annualised (CAGR). A fund younger than a period shows n/a, never 0%. YTD runs from 1 Shrawan, the start of Nepal's fiscal year.</p>
  <h2>Industry index</h2><p>The industry line on the overview combines all mutual funds into one index. In each step, every fund with a NAV close to both ends of the step counts, weighted by its size at the start of the step (units multiplied by NAV, using each fund's latest known number of units). Returns use the dividend-adjusted NAV, so dividends are reinvested. Until 2022 most funds published only monthly NAVs, so the index moves month to month until weekly NAVs cover at least 15 funds every week, and week to week after that. A one-week move of more than 25% (40% for a month) is treated as a data error and left out. If fewer than 3 funds report in a step, the step is joined to the next one. Closed-end and open-end versions use the same method on each group. The index starts in the first month with at least 3 funds reporting.</p>
  <h2>XIRR (money-weighted return) and SIP</h2><p>XIRR is the annual rate that makes the value of all cash flows (each instalment, any cash dividends and the final value) equal to zero. It is the right measure for an investor's own experience when money goes in at different times, such as a monthly SIP. The SIP buys at the latest price on or before each instalment date: NAV for open-end funds, the market price for closed-end funds. The first instalment is on the start date, then on the chosen day of each following month. XIRR is shown only once the SIP is at least 1 year old.</p>
  <h2>Closed-end funds: two lenses</h2><p><b>NAV total return</b> shows how well the manager invested. <b>Market price total return</b> shows what a buyer on NEPSE earned, with dividends reinvested at the market price. <b>Discount / premium</b> is price / latest NAV minus 1, with the NAV date shown. The z-score compares today's discount with the fund's own last 12 months. <b>Maturity pull</b> = (NAV / price) raised to the power (1 / years to maturity), minus 1: the extra yearly return if the discount closes by maturity and NAV stays the same.</p>
  <h2>Risk</h2><p>Computed on weekly data (closed-end NAVs are weekly) over the last 3 years, or the fund's life if shorter, with at least 26 weeks needed. Volatility is annualised by the square root of 52. Sharpe = (annualised return minus the risk-free rate) / volatility; the risk-free rate is the 364-day Treasury bill yield in <code>data/config.json</code>. Beta and Jensen's alpha are against NEPSE.</p>
  <h2>Benchmark</h2><p>The NEPSE index over exactly the same dates. NEPSE is a price index (it excludes dividends), so fund versus NEPSE comparisons slightly favour the funds.</p>
  <h2>Data sources and updates</h2><p>NAVs: NepseAlpha's mutual fund page, which collects the weekly, monthly and (for open-end funds) more frequent NAVs that fund managers publish, with ShareSansar's NAV table as a backup. Prices: ShareSansar's live trading page, with NepseAlpha and nepalstock.com as backups. Daily price and NEPSE index history: Merolagani, with nepalstock.com as a backup for the index. History before December 2026 comes from the original research workbook. A GitHub workflow fetches new NAVs twice a day, live prices every 30 minutes during market hours and closing prices after 15:00 on trading days. New data is appended each run and never rewrites history. A new NAV that moves more than 25% from the previous one is held back in <code>data/quarantine_nav.csv</code> for checking.</p>
  <h2>Data health</h2>${healthTable()}</div>`;
}

// ---------- boot
(async function boot() {
  try {
    [S.summary, S.nepse] = await Promise.all([getJSON("data/summary.json"), getJSON("data/nepse.json")]);
    $("#updated").textContent = `Updated ${S.summary.generated_at} · FY ${S.summary.fiscal_year}`;
    route();
  } catch (e) { app.innerHTML = `<div class="card">Could not load data: ${esc(e.message)}</div>`; }
})();
