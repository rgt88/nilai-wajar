/* Nilai Wajar: front end.
   Reads data/meta.json and data/stocks.json (built by scripts/fetch_data.py) and renders
   the screener and the stock page. No framework and no build step.

   Sections: 1 formatting, 2 state and loading, 3 screener, 4 snowflake and gauge,
             5 anomalies, 6 stock page, 7 charts, 8 start-up */
"use strict";

/* ================= 1. Formatting (Indonesian: 9.500 and 12,5) ================= */
const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const has = (v) => v !== null && v !== undefined && Number.isFinite(v);
const nf = (v, min = 0, max = min) =>
  new Intl.NumberFormat("id-ID", { minimumFractionDigits: min, maximumFractionDigits: max }).format(v);

const DASH = "–";
const NB = "\u00a0"; // keeps "Rp" and its number on one line
const rp = (v) => (has(v) ? `Rp${NB}${nf(v, 0, Math.abs(v) < 100 && v % 1 ? 1 : 0)}` : DASH);
const pct = (v, d = 1) => (has(v) ? `${nf(v * 100, d)}%` : DASH);
const signed = (v, d = 1) => {
  if (!has(v)) return DASH;
  const x = +(v * 100).toFixed(d) || 0; // also turns -0 into 0
  return `${x > 0 ? "+" : ""}${nf(x, d)}%`;
};
const times = (v, d = 1) => (has(v) ? `${nf(v, d)}x` : DASH);

/** Large rupiah amounts: Rp 737,1 T (triliun), Rp 850 M (miliar), Rp 12 Jt (juta). */
function big(v, prefix = `Rp${NB}`) {
  if (!has(v)) return DASH;
  const a = Math.abs(v);
  const [div, unit] = a >= 1e12 ? [1e12, `${NB}T`] : a >= 1e9 ? [1e9, `${NB}M`] : a >= 1e6 ? [1e6, `${NB}Jt`] : [1, ""];
  const x = v / div;
  return `${prefix}${nf(x, 0, Math.abs(x) >= 100 ? 0 : 1)}${unit}`;
}
const date = (iso) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

function stars(n) {
  if (!n) return `<span class="stars none">Not rated</span>`;
  return `<span class="stars" role="img" aria-label="${n} of 5 stars">${"★".repeat(n)}<i>${"★".repeat(5 - n)}</i></span>`;
}
const STATUS = {
  "Undervalued": { cls: "good", icon: "▼" },
  "Fairly Valued": { cls: "fair", icon: "◆" },
  "Overvalued": { cls: "bad", icon: "▲" },
  "Not rated": { cls: "none", icon: "?" },
};
const badge = (s) => `<span class="badge ${STATUS[s].cls}"><i aria-hidden="true">${STATUS[s].icon}</i>${s}</span>`;
const moveClass = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");

/* ================= 2. State and loading ================= */
const RISK = ["Low", "Medium", "High", "Very High"];
const state = {
  meta: null, stocks: [], tab: "all", query: "", sort: { key: "upside", dir: -1 },
  watch: new Set(), helpFor: "", charts: [], listScroll: 0, list: "#/", oddModel: "", oddTrend: "", oddClean: false,
  long: {}, dvYear: "",
};

// Storage can be blocked (private mode), so every access is guarded.
function loadPrefs() {
  try {
    state.watch = new Set(JSON.parse(localStorage.getItem("watch") || "[]"));
  } catch { /* start with an empty watchlist */ }
}
function saveWatch() {
  try { localStorage.setItem("watch", JSON.stringify([...state.watch])); } catch { /* not saved */ }
}

async function getJSON(url, options) {
  const r = await fetch(url, options);
  if (!r.ok) throw Object.assign(new Error(`${url}: ${r.status}`), { status: r.status });
  return r.json();
}

/** Load data; does nothing when the published data has not changed. */
async function load() {
  const btn = $("#updated");
  btn.classList.add("busy");
  try {
    const meta = await getJSON("data/meta.json", { cache: "no-store" });
    if (!state.meta || state.meta.built !== meta.built) {
      const data = await getJSON(`data/stocks.json?v=${encodeURIComponent(meta.built || meta.last_updated)}`);
      // Defaults keep the app working if saved data comes from an older version of the script.
      state.meta = { withheld: [], manual: { shown: 0, rejected: [], due: [] }, ...meta };
      state.long = {};
      state.stocks = data.stocks.map((s) => ({ manual: [], corrections: [], checks: [], fair_history: [], yardsticks: {}, steps: [], anomaly: null, ...s }));
      renderMeta();
      route();
    }
    if (!navigator.onLine) note("You are offline. Showing the last data saved on this device.");
    else renderNotices();
  } catch (e) {
    if (state.stocks.length) note("Could not check for new data. Showing what was loaded earlier.");
    else if (e.status === 404) note("No data yet. In your GitHub repository, open Actions, choose “Update data and deploy” and press Run workflow. The first run takes a few minutes.");
    else note("Could not load the data. Check your connection, then tap Last updated to try again.");
    if (!state.meta) $("#updated-time").textContent = "No data";
  } finally {
    btn.classList.remove("busy");
  }
}

function note(text, listOnly = false) {
  const el = $("#notice");
  el.textContent = text;
  el.dataset.listOnly = listOnly;
  placeNotice();
}
/** Update problems are shown on the list only; a stock page has its own notice. */
function placeNotice() {
  const el = $("#notice");
  el.hidden = !el.textContent || (el.dataset.listOnly === "true" && !$("#detail").hidden);
}

function renderNotices() {
  const { meta } = state;
  const parts = [];
  const days = (Date.now() - new Date(meta.last_updated)) / 864e5;
  if (days > 4) parts.push(`This data is ${Math.floor(days)} days old. Check the Actions tab in your repository.`);
  const some = (a) => (a.length > 8 ? `${a.length} stocks` : a.join(", "));
  if (meta.stale.length) parts.push(`Last update failed for ${some(meta.stale)}; older figures are shown.`);
  if (meta.withheld.length) parts.push(`Ratings and key figures are hidden for ${meta.withheld.join(", ")} because the source data failed a check.`);
  if (meta.manual.rejected.length) parts.push(`${meta.manual.rejected.length} manual ${meta.manual.rejected.length === 1 ? "figure was" : "figures were"} rejected; reasons are at the bottom of this page.`);
  if (meta.manual.due.length) parts.push(`Manual figures are due for an update: ${meta.manual.due.join(", ")}.`);
  const failed = Object.keys(meta.failed || {}).map((t) => t.replace(".JK", ""));
  if (failed.length) parts.push(`No data yet for ${some(failed)}.`);
  note(parts.join(" "), true);
}

const ASSUMPTION_LABELS = {
  risk_free_rate: "10-year government bond yield", sovereign_default_spread: "Sovereign default spread (deducted)",
  equity_risk_premium: "Equity risk premium", beta_floor: "Lowest beta used", beta_cap: "Highest beta used",
  corporate_tax_rate: "Corporate tax rate", debt_spread: "Borrowing cost above the bond yield",
  terminal_growth: "Long-run growth", bank_terminal_growth: "Long-run growth, banks",
  cyclical_growth: "Long-run growth, commodities", max_stage1_growth: "Highest DCF growth, years 1–5",
  property_nav_discount: "Property discount to RNAV", property_revaluation: "Property uplift over book cost",
  holding_discount: "Holding company discount", star_uncertainty_adjustment: "Star bands widen with uncertainty",
};
function renderMeta() {
  const { manual } = state.meta;
  $("#manual-log summary").textContent = `Manual figures: ${manual.shown} in use, ${manual.rejected.length} rejected`;
  $("#manual-log div").innerHTML = `<p>Entered in manual_data.json. Each one needs a source and must pass every check before it is shown.</p>
    ${manual.rejected.length ? `<ul>${manual.rejected.map((r) => `<li><b>${esc(r.entry)}</b> ${esc(r.reason)}.</li>`).join("")}</ul>` : ""}`;
  $("#updated-time").textContent = state.meta.last_updated_wib;
  $("#assumptions dl").innerHTML = Object.entries(state.meta.assumptions).map(([k, v]) =>
    `<div><dt>${esc(ASSUMPTION_LABELS[k] || k)}</dt><dd>${typeof v === "boolean" ? (v ? "Yes" : "No")
      : k.startsWith("beta") ? nf(v, 2) : pct(v)}</dd></div>`).join("");
}

/* ================= 3. Screener ================= */
/** Gap between the last price and the price that a yardstick implies, e.g. at its median P/E. */
const toPrice = (s, key, point) => {
  const p = s.yardsticks[key]?.price[point];
  return has(p) ? p / s.price - 1 : null;
};
const sdText = (z) => (has(z) ? `${z > 0 ? "+" : ""}${nf(+z.toFixed(1) || 0, 1)} SD` : DASH);

/** Rough estimates are marked, and listed after the others when sorting by % to fair value. */
const isRough = (s) => (s.valuation.rough || []).length > 0;

const COLUMNS = [
  { key: "code", label: "Stock", get: (s) => s.code, text: true, cell: (s) => `
      <a href="#/${s.code}" class="stock-link">${s.withheld ? `<svg class="flake" viewBox="0 0 40 40" width="40" height="40" aria-hidden="true"><circle cx="20" cy="20" r="19"/></svg>` : snowflake(s.snowflake.scores, s.snowflake.total)}
        <span><b>${s.code}</b><small>${esc(s.name)}</small></span></a>` },
  { key: "price", label: "Price", get: (s) => s.price, cell: (s) => `
      ${rp(s.price)}<small class="${moveClass(s.change)}">${signed(s.change)}</small>` },
  { key: "upside", label: "% to fair value", get: (s) => s.valuation.upside, cell: (s) => `
      <span class="${moveClass(s.valuation.upside)}">${signed(s.valuation.upside, 0)}</span>${stars(s.valuation.stars)}${isRough(s) ? `<small class="rough">Rough estimate</small>` : ""}` },
  { key: "fair", label: "Fair value", get: (s) => s.valuation.fair_value, cell: (s) => rp(s.valuation.fair_value) },
  ...[["pe", "P/E"], ["pb", "P/B"], ["ev_ebitda", "EV/EBITDA"]].map(([k, name]) => ({
    key: `to-${k}`, label: `% to median ${name}`, get: (s) => toPrice(s, k, "median"),
    cell: (s) => `<span class="${moveClass(toPrice(s, k, "median"))}">${signed(toPrice(s, k, "median"), 0)}</span>` })),
  { key: "to-ps", label: "% to median P/S", get: (s) => toPrice(s, "ps", "median"),
    cell: (s) => `<span class="${moveClass(toPrice(s, "ps", "median"))}">${signed(toPrice(s, "ps", "median"), 0)}</span>` },
  { key: "pz", label: "Price vs past", get: (s) => s.anomaly?.price?.score, low: true, cell: (s) => sdText(s.anomaly?.price?.score) },
  { key: "z", label: "Fundamentals vs past", get: (s) => s.anomaly?.score, low: true, cell: (s) => sdText(s.anomaly?.score) },
  { key: "dv", label: "Price vs results", get: (s) => s.divergence?.z, low: true, cell: (s) => (s.divergence ? `<span class="${s.divergence.signal === "behind" ? "low" : s.divergence.signal === "ahead" ? "high" : ""}">${n2(s.divergence.z, 1)}</span><small>since ${s.divergence.from}</small>` : DASH) },
  { key: "layak", label: "Layak?", get: (s) => (s.decision ? { study: 6, falling: 5, pricey: 4, reason: 3, no: 2, unproven: 1 }[s.decision.verdict] : null), cell: (s) => (s.decision ? `${{ study: "Kaji serius", falling: "Sedang turun", pricey: "Belum murah", reason: "Ada kelemahan", no: "Belum cukup", unproven: "Belum terbukti", unknown: DASH }[s.decision.verdict]}<small>${s.decision.yes} dari 5 lolos</small>` : DASH) },
  { key: "cash", label: "Uji kas", get: (s) => (s.cash && s.cash.label !== "unknown" ? { backed: 200, look: 100, off: 0 }[s.cash.label] + s.cash.ok / s.cash.of : null), cell: (s) => (s.cash ? `<span class="${{ backed: "up", off: "down" }[s.cash.label] || ""}">${{ backed: "Didukung", look: "Perlu cek", off: "Kurang", unknown: DASH }[s.cash.label]}</span><small>${s.cash.ok} dari ${s.cash.of} cocok</small>` : DASH) },
  { key: "biz", label: "Business", get: (s) => ({ Improving: 3, Steady: 2, Mixed: 1, Weakening: 0 })[s.anomaly?.business], cell: (s) => s.anomaly?.business || DASH },
  { key: "score", label: "Snowflake", get: (s) => (s.withheld ? null : s.snowflake.total), cell: (s) => (s.withheld ? DASH : `${s.snowflake.total}/30`) },
  { key: "moat", label: "Moat", get: (s) => (s.withheld ? null : s.moat.score), cell: (s) => (s.withheld ? DASH : s.moat.rating.replace(" Moat", "")) },
  { key: "risk", label: "Uncertainty", get: (s) => (s.withheld ? null : -RISK.indexOf(s.uncertainty.rating)), cell: (s) => (s.withheld ? DASH : s.uncertainty.rating) },
  { key: "yield", label: "Yield", get: (s) => s.stats.dividend_yield, cell: (s) => pct(s.stats.dividend_yield) },
  { key: "pe", label: "P/E", get: (s) => s.stats.pe, low: true, cell: (s) => times(s.stats.pe) },
  { key: "pb", label: "P/B", get: (s) => s.stats.pb, low: true, cell: (s) => times(s.stats.pb) },
  { key: "roe", label: "ROE", get: (s) => s.stats.roe, cell: (s) => pct(s.stats.roe) },
  { key: "cap", label: "Market cap", get: (s) => s.market_cap, cell: (s) => big(s.market_cap) },
];

function renderTabs() {
  const tabs = [["all", "All"], ["watch", "Watchlist"],
    ...Object.entries(state.meta.models).filter(([k]) => state.stocks.some((s) => s.model === k))];
  $("#tabs").innerHTML = tabs.map(([k, label]) =>
    `<button type="button" data-tab="${k}" aria-pressed="${state.tab === k}">${esc(label)}</button>`).join("");
}

function visibleStocks() {
  const f = (id) => $(`#f-${id}`).value;
  const q = state.query.trim().toLowerCase();
  const rows = state.stocks.filter((s) =>
    (state.tab === "all" || (state.tab === "watch" ? state.watch.has(s.code) : s.model === state.tab)) &&
    (!q || s.code.toLowerCase().includes(q) || s.name.toLowerCase().includes(q)) &&
    (!f("status") || s.valuation.status === f("status")) &&
    (!f("quality") || !isRough(s)) &&
    (!s.withheld || !(f("moat") || f("risk") || f("yield") || f("score"))) &&
    (!f("moat") || s.moat.rating === "Wide Moat" || s.moat.rating === f("moat")) &&
    (!f("risk") || RISK.indexOf(s.uncertainty.rating) <= +f("risk")) &&
    (!f("yield") || (s.stats.dividend_yield || 0) >= +f("yield")) &&
    (!f("score") || s.snowflake.total >= +f("score")));
  const col = COLUMNS.find((c) => c.key === state.sort.key);
  return rows.sort((a, b) => {
    const [x, y] = [col.get(a), col.get(b)];
    if (col.text) return state.sort.dir * x.localeCompare(y);
    if (!has(x) || !has(y)) return has(x) ? -1 : has(y) ? 1 : 0; // missing values always last
    if (col.key === "upside" && isRough(a) !== isRough(b)) return isRough(a) ? 1 : -1;
    return state.sort.dir * (x - y);
  });
}

/** What each column means, in Indonesian. The README has the same list. */
const COLUMN_HELP = {
  "code": "Kode dan nama perusahaan. Gambar bunganya merangkum lima nilai Snowflake.",
  "price": "Harga penutupan terakhir, dengan perubahan dari hari sebelumnya.",
  "upside": "Jarak harga ke nilai wajar. +50% berarti nilai wajarnya 50% di atas harga; minus berarti harga sudah di atasnya. Bintang 5 paling murah, 1 paling mahal.",
  "fair": "Perkiraan nilai wajar per saham dari beberapa metode. \"Rough estimate\" berarti perkiraannya kasar.",
  "to-pe": "Perubahan harga kalau P/E kembali ke mediannya sejak 2023. Menyesatkan saat laba sedang anjlok atau melonjak.",
  "to-pb": "Perubahan harga kalau P/B kembali ke mediannya sejak 2023.",
  "to-ev_ebitda": "Perubahan harga kalau EV/EBITDA kembali ke mediannya sejak 2023. Tidak berlaku untuk bank.",
  "to-ps": "Perubahan harga kalau rasio harga terhadap pendapatan kembali ke mediannya sejak 2023. Tidak berlaku untuk bank.",
  "pz": "Posisi harga dibanding masa lalunya, dalam SD. 0 berarti seperti biasa, minus berarti di bawah kebiasaan, dan lewat ±2 jarang terjadi.",
  "z": "Posisi valuasi (harga dibanding laba, aset, dan penjualan) terhadap kebiasaannya, dalam SD. Minus berarti lebih murah dari biasanya.",
  "dv": "Skor z divergensi, sejak laporan sekitar 3 tahun lalu. Minus berarti harga tertinggal dari kinerja, plus berarti mendahului. Di antara -1 dan +1 masih gerak wajar.",
  "layak": "Hasil lima pertanyaan: untung nyata, untung cukup, harga masuk akal, tahan kondisi buruk, dan kinerja bertahan. Ini saringan untuk memilih apa yang dikaji, bukan saran beli.",
  "cash": "Apakah laba didukung uang tunai: penerimaan pelanggan, kas operasi, dividen, pajak, bunga, piutang, dan aset yang sulit dicek. Kurang berarti laba jauh di atas kasnya, bukan bukti manipulasi. Tidak berlaku untuk bank.",
  "biz": "Arah bisnis: Improving membaik, Steady stabil, Mixed campuran, Weakening melemah.",
  "score": "Jumlah syarat yang lolos dari 30: nilai, prospek, kinerja, kesehatan keuangan, dan dividen.",
  "moat": "Keunggulan bersaing: No tidak terlihat, Narrow ada, Wide kuat.",
  "risk": "Seberapa tidak pasti nilai wajarnya, dari Low sampai Very High. Makin tinggi, makin hati-hati.",
  "yield": "Dividen setahun dibagi harga saham.",
  "pe": "Harga dibagi laba per saham 12 bulan terakhir.",
  "pb": "Harga dibagi nilai buku (modal bersih) per saham.",
  "roe": "Laba setahun dibanding modal pemegang saham.",
  "cap": "Nilai seluruh saham perusahaan di bursa.",
};

function renderScreener() {
  renderTabs();
  $("#thead").innerHTML = COLUMNS.map((c) => {
    const on = state.sort.key === c.key;
    return `<th scope="col" aria-sort="${on ? (state.sort.dir > 0 ? "ascending" : "descending") : "none"}">
      <button type="button" data-sort="${c.key}" title="${esc(COLUMN_HELP[c.key] || "")}">${c.label}<i aria-hidden="true">${on ? (state.sort.dir > 0 ? "↑" : "↓") : ""}</i></button></th>`;
  }).join("");

  const rows = visibleStocks();
  $("#tbody").innerHTML = rows.map((s) =>
    `<tr data-code="${s.code}">${COLUMNS.map((c, i) => (i ? `<td>${c.cell(s)}</td>` : `<th scope="row">${c.cell(s)}</th>`)).join("")}</tr>`).join("");
  const cheap = rows.filter((s) => s.valuation.status === "Undervalued").length;
  $("#count").textContent = rows.length
    ? `${rows.length} ${rows.length === 1 ? "stock" : "stocks"}, ${cheap} undervalued${rows.some(isRough) ? `, ${rows.filter(isRough).length} rough estimates` : ""}`
    : state.tab === "watch" && !state.watch.size
      ? "Your watchlist is empty. Open a stock and tap Watch to add it."
      : state.query && !state.stocks.some((s) => `${s.code} ${s.name}`.toLowerCase().includes(state.query.trim().toLowerCase()))
        ? `"${state.query.trim()}" belum ada di daftar. Aplikasi ini memantau ${state.stocks.length} saham, bukan semua saham BEI.`
        : "No stocks match. Clear a filter or change the search.";
  $(".table-wrap").hidden = $("#col-help").hidden = !rows.length;
  const shown = state.helpFor && COLUMNS.find((c) => c.key === state.helpFor);
  $("#col-help").innerHTML = shown ? `<b>${shown.label}:</b> ${esc(COLUMN_HELP[shown.key])}` : "Ketuk judul kolom untuk mengurutkan dan melihat artinya.";
  $("#col-list dl").innerHTML = COLUMNS.map((c) => `<div><dt>${c.label}</dt><dd>${esc(COLUMN_HELP[c.key] || "")}</dd></div>`).join("");

  const active = document.querySelectorAll("#filters select");
  const n = [...active].filter((s) => s.value).length;
  $("#filter-toggle").textContent = n ? `Filters (${n})` : "Filters";
}

/* ================= 4. Snowflake and fair value gauge ================= */
const AXES = ["Value", "Future", "Past", "Health", "Dividend"];
const scoreColor = (total) => (total >= 18 ? "#57c084" : total >= 11 ? "#e2b857" : "#e67a67");

/** Smooth closed curve through the five axis points (Catmull-Rom to Bezier). */
function flakePath(scores, r, c) {
  const pts = AXES.map((a, i) => {
    const angle = -Math.PI / 2 + (i * 2 * Math.PI) / 5;
    const d = r * (0.1 + 0.9 * (scores[a] / 6));
    return [c + d * Math.cos(angle), c + d * Math.sin(angle)];
  });
  const at = (i) => pts[(i + 5) % 5];
  const n = (v) => v.toFixed(1);
  let path = `M${pts[0].map(n)}`;
  for (let i = 0; i < 5; i++) {
    const [p0, p1, p2, p3] = [at(i - 1), at(i), at(i + 1), at(i + 2)];
    const k = 0.14;
    path += `C${n(p1[0] + (p2[0] - p0[0]) * k)},${n(p1[1] + (p2[1] - p0[1]) * k)} ${n(p2[0] - (p3[0] - p1[0]) * k)},${n(p2[1] - (p3[1] - p1[1]) * k)} ${p2.map(n)}`;
  }
  return `${path}Z`;
}

function snowflake(scores, total) {
  return `<svg class="flake" viewBox="0 0 40 40" width="40" height="40" aria-hidden="true">
    <circle cx="20" cy="20" r="19"/><path d="${flakePath(scores, 18, 20)}" fill="${scoreColor(total)}"/></svg>`;
}

function snowflakeLarge(sf) {
  const c = 170, r = 112;
  const rings = [1, 2, 3, 4, 5, 6].map((i) => `<circle cx="${c}" cy="${c}" r="${(r * (0.1 + 0.15 * i)).toFixed(1)}"/>`).join("");
  const labels = AXES.map((a, i) => {
    const angle = -Math.PI / 2 + (i * 2 * Math.PI) / 5;
    const [x, y] = [c + (r + 26) * Math.cos(angle), c + (r + 22) * Math.sin(angle)];
    return `<line x1="${c}" y1="${c}" x2="${c + r * Math.cos(angle)}" y2="${c + r * Math.sin(angle)}"/>
      <text x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="middle"><tspan>${a}</tspan>
      <tspan class="v" x="${x.toFixed(1)}" dy="17">${sf.scores[a]}/6</tspan></text>`;
  }).join("");
  const desc = AXES.map((a) => `${a} ${sf.scores[a]} of 6`).join(", ");
  return `<svg class="flake-large" viewBox="0 0 340 330" role="img" aria-label="Snowflake score ${sf.total} of 30. ${desc}">
    <g class="grid">${rings}</g><path d="${flakePath(sf.scores, r, c)}" fill="${scoreColor(sf.total)}" fill-opacity=".82"/>
    <g class="grid axes">${labels}</g></svg>`;
}

/** Two bars, last price and fair value, over the undervalued / fair / overvalued zones. */
function gauge(s) {
  const v = s.valuation;
  if (s.withheld) return `<p class="warn">The source data looks wrong, so the fair value, ratings and key figures are hidden. ${esc(s.withheld)}.</p>`;
  if (!has(v.fair_value)) return `<p>No fair value: the company has no positive earnings, cash flow or book value to work with.</p>`;
  const max = Math.max(1.6, Math.min(v.p_fv * 1.12, 2.4)); // the scale stops at 2,4 times fair value
  const at = (x) => `${(Math.min(x / max, 1) * 100).toFixed(2)}%`;
  const [lo, hi] = [v.bands[1], v.bands[2]];
  const over = v.p_fv > max;
  const bar = (label, amount, ratio, cls) => `
    <div class="g-row"><div class="g-label"><span>${label}</span><b>${amount}</b></div>
      <div class="g-bar ${cls}${over && cls === "price" ? " cut" : ""}" style="width:${at(ratio)}"></div></div>`;
  return `
    <div class="gauge" role="img" aria-label="Last price ${rp(s.price)}, estimated fair value ${rp(v.fair_value)}, ${v.status}">
      <div class="zones" aria-hidden="true">
        <i class="z-good" style="width:${at(lo)}"></i><i class="z-fair" style="width:calc(${at(hi)} - ${at(lo)})"></i><i class="z-bad"></i>
      </div>
      ${bar("Current last price", rp(s.price), v.p_fv, "price")}
      ${bar("Estimated fair value", rp(v.fair_value), 1, "fairv")}
    </div>
    <p class="gap"><b class="${moveClass(v.upside)}">${signed(v.upside)}</b> ${v.upside >= 0 ? "from the last price up to the fair value" : "from the last price down to the fair value"}</p>
    ${isRough(s) ? `<p class="warn">Rough estimate: ${esc(v.rough.join(", "))}.</p>` : ""}
    <div class="zone-key"><span class="good">Undervalued below ${rp(v.fair_value * lo)}</span>
      <span class="bad">Overvalued above ${rp(v.fair_value * hi)}</span></div>
    ${over ? `<p class="hint">The price bar is cut off: the price is ${times(v.p_fv)} the fair value.</p>` : ""}`;
}

/** One bar per yardstick: the price range from -1 SD to +1 SD, with the median, against today's price. */
const YARDS = { price: "Price", pe: "P/E", pb: "P/B", ev_ebitda: "EV/EBITDA", ps: "P/S" };
const yardValue = (k, v) => (k === "price" ? rp(v) : times(v, 2));
const POINTS = [["plus2", "Mean +2 SD"], ["plus1", "Mean +1 SD"], ["mean", "Mean"], ["median", "Median"], ["minus1", "Mean \u22121 SD"], ["minus2", "Mean \u22122 SD"]];

function yardstickPanel(s) {
  const keys = Object.keys(YARDS).filter((k) => s.yardsticks[k]);
  const fv = s.valuation.fair_value;
  const missing = Object.keys(YARDS).filter((k) => !s.yardsticks[k] && !(["ev_ebitda", "ps"].includes(k) && s.model === "bank"));
  const why = `${missing.length ? `${missing.map((k) => YARDS[k]).join(" and ")} left out: not enough usable history${missing.includes("pe") ? " (losses or very small profits)" : ""}. ` : ""}${s.model === "bank" ? "EV/EBITDA and price/sales do not apply to banks." : ""}`;
  if (!keys.length) return `<section class="panel wide"><h2>Price against its own history</h2><p class="hint">${why}</p></section>`;

  // Shared price scale. Bars that reach too far are cut so the others stay readable.
  const ends = keys.map((k) => s.yardsticks[k].price.plus1 || 0);
  const max = Math.min(Math.max(s.price, fv || 0, ...ends) * 1.05, s.price * 4);
  const at = (p) => Math.min(Math.max((p || 0) / max, 0), 1) * 100;
  const rows = keys.map((k) => {
    const y = s.yardsticks[k], p = y.price, gap = toPrice(s, k, "median");
    return `<li><div class="y-head"><b>${YARDS[k]}</b><span>now ${yardValue(k, y.now)}, median ${yardValue(k, y.median)}</span></div>
      <div class="y-track"><i class="y-range${(p.plus1 || 0) > max ? " cut" : ""}" style="left:${at(p.minus1)}%;width:${at(p.plus1) - at(p.minus1)}%"></i>
        ${has(p.median) && p.median <= max ? `<i class="y-median" style="left:${at(p.median)}%"></i>` : ""}<i class="y-price" style="left:${at(s.price)}%"></i></div>
      <div class="y-foot"><span>At its median: <b>${rp(p.median)}</b> <b class="${moveClass(gap)}">${signed(gap)}</b></span><span>${!has(y.z) ? "no value now" : `${sdText(y.z)} from mean${has(s.anomaly?.aside?.[k]) ? ", not counted" : ""}`}</span></div></li>`;
  }).join("");
  const table = POINTS.map(([key, label]) => `<tr${key === "median" ? ' class="strong"' : ""}><th scope="row">${label}</th>${keys.map((k) => {
    const y = s.yardsticks[k], m = { median: y.median, mean: y.mean, plus1: y.mean + y.sd, plus2: y.mean + 2 * y.sd, minus1: y.mean - y.sd, minus2: y.mean - 2 * y.sd }[key];
    const p = y.price[key], g = toPrice(s, k, key);
    return `<td>${has(p) ? `${rp(p)}<small class="${moveClass(g)}">${signed(g)}</small>${k === "price" ? "" : `<small>${times(m, 2)}</small>`}` : DASH}</td>`;
  }).join("")}</tr>`).join("");
  return `<section class="panel wide yard"><h2>Price against its own history</h2>
    <p class="hint">What the share would cost if each multiple returned to its usual level since ${s.yardsticks[keys[0]].since}, on today's earnings, book value and sales. The Price row looks only at the share price. P/S is price to sales.</p>
    <div class="y-key"><span><i class="k-price"></i>Last price ${rp(s.price)}</span><span><i class="k-median"></i>Median</span><span><i class="k-range"></i>Mean ±1 SD</span></div>
    <ul class="yards">${rows}</ul>
    <details class="as-table"><summary>All levels, with % from the last price</summary><div class="table-scroll"><table class="levels">
      <thead><tr><th scope="col">Level</th>${keys.map((k) => `<th scope="col">${YARDS[k]}</th>`).join("")}</tr></thead><tbody>${table}</tbody></table></div></details>
    ${why.trim() ? `<p class="hint">${why}</p>` : ""}
</section>`;
}

/* ================= 5. Anomalies ================= */
/** Where a stock belongs, from its fundamentals group and its price group. */
const ZONES = {
  both: { title: "Low on both", short: "Far below usual on fundamentals and price", side: "low",
    text: "Cheap for what the company earns, owns or sells, and the share price itself is far below its past." },
  value: { title: "Low on fundamentals only", short: "Far below usual on fundamentals", side: "low",
    text: "Cheap for what the company earns, owns or sells, while the share price is not unusual. Often the business grew and the price did not follow." },
  price: { title: "Low on price only", short: "Share price far below its past", side: "low",
    text: "The share price is far below its past, but its valuation is not clearly cheaper than the rest of the market." },
  high: { title: "Far above usual", short: "Far above usual", side: "high", text: "Well above its own habit on fundamentals, on price, or on both." },
  firm: { title: "Not cheap while the market is", short: "Priced as usual while most stocks are not", side: "high",
    text: "Fundamentals near their usual valuation while the typical stock is far below its own. Expensive compared with the rest." },
  mixed: { title: "Multiples disagree", short: "Its multiples disagree", side: "mid",
    text: "One multiple says expensive and another says cheap. Check by hand." },
  usual: { title: "As usual", short: "Within its usual range", side: "mid", text: "" },
};
function zone(s) {
  const f = s.anomaly.kind, p = s.anomaly.price?.kind;
  if (f === "below") return p === "below" ? "both" : "value";
  if (f === "above" || p === "above") return "high";
  if (f === "mixed") return "mixed";
  return p === "below" ? "price" : f === "firm" ? "firm" : "usual";
}
const priceScore = (s) => s.anomaly?.price?.score;
const TREND_ICON = { Improving: "▲", Weakening: "▼", Mixed: "◆", Steady: "■" };
const trendTag = (s) => { const b = s.anomaly.business; return b ? `<span class="trend ${b.toLowerCase()}"><i aria-hidden="true">${TREND_ICON[b]}</i> Business ${b.toLowerCase()}</span>` : ""; };
const spot = (z) => (Math.min(Math.max(z, -4), 4) + 4) / 8 * 100;

/** A -4..+4 SD ruler: a dot for the score, thin ticks for its parts and a brass line for the typical stock. */
function ruler(label, score, parts, typical, mark = "dot") {
  return `<div class="ruler" role="img" aria-label="${label} ${sdText(score)}, typical stock ${sdText(typical)}"><i class="mid"></i><i class="market" style="left:${spot(typical)}%"></i>
    ${parts.filter(has).map((z) => `<i class="tick" style="left:${spot(z)}%"></i>`).join("")}<i class="score ${mark} ${score < 0 ? "low" : "high"}" style="left:${spot(score)}%"></i></div>`;
}

function oddRow(s) {
  const a = s.anomaly, cell = (name, z) => `<span>${name} <b class="${has(z) ? (z < 0 ? "low" : "high") : ""}">${sdText(z)}</b></span>`;
  return `<li><a href="#/${s.code}">
    <div class="o-head"><span><b>${s.code}</b> <small>${esc(s.name)}</small></span>${trendTag(s)}</div>
    <div class="o-two">${cell("Fundamentals", a.score)}${cell("Price", priceScore(s))}</div>
    <div class="o-foot"><span>${has(a.price?.year_change) ? `Price ${signed(a.price.year_change, 0)} in a year` : ""}</span><span class="why${a.open ? " open" : ""}">${esc(a.verdict)}</span></div>
    ${s.hsc || s.news ? `<p class="o-note">${s.hsc ? `<b>HSC</b> ` : ""}${esc(s.news?.text || "On IDX's high shareholding concentration list.")}</p>` : ""}</a></li>`;
}

/** Every stock as one dot: price against its past (across) and fundamentals (up). */
function map2d(stocks) {
  const list = stocks.filter((s) => has(priceScore(s))), W = 360, H = 300, L = 30, B = 34;
  const cut = (v) => Math.min(Math.max(v, -4), 4), all = list.flatMap((s) => [cut(priceScore(s)), cut(s.anomaly.score)]);
  const lo = Math.floor(Math.min(...all, -2)), hi = Math.ceil(Math.max(...all, 1));
  const x = (v) => L + ((cut(v) - lo) / (hi - lo)) * (W - L - 8), y = (v) => 8 + ((hi - cut(v)) / (hi - lo)) * (H - B - 8);
  const mp = state.meta.market_price_score, mf = state.meta.market_score, taken = [];
  const dots = [...list].sort((a, b) => (ZONES[zone(a)].side === "mid" ? 0 : 1) - (ZONES[zone(b)].side === "mid" ? 0 : 1));
  // Name the most unusual stocks, as long as the names do not touch each other.
  [...list].filter((s) => ZONES[zone(s)].side !== "mid").sort((a, b) => Math.hypot(priceScore(b) - mp, b.anomaly.score - mf) - Math.hypot(priceScore(a) - mp, a.anomaly.score - mf)).forEach((s) => {
    if (taken.length >= 12) return;
    const px = x(priceScore(s)), py = y(s.anomaly.score);
    // Try the right side, then the left. The name must stay inside the map and off the other dots and names.
    const free = (from) => from > L && from + 32 < W - 4 && !taken.some((t) => Math.abs(t.from - from) < 34 && Math.abs(t.py - py) < 12)
      && !list.some((o) => { const ox = x(priceScore(o)), oy = y(o.anomaly.score); return o !== s && ox > from - 5 && ox < from + 35 && Math.abs(oy - py) < 8; });
    const from = [px + 6, px - 38].find(free);
    if (from !== undefined) taken.push({ s, from, py, left: from < px });
  });
  const ticks = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i), sd = (v) => `${v > 0 ? "+" : ""}${v}`;
  return `<svg class="dots" viewBox="0 0 ${W} ${H}" role="img" aria-label="Map of ${list.length} stocks. Across: share price against its past. Up: valuation of fundamentals against its past. The lists below have the same information.">
    <rect class="low-zone" x="${x(lo)}" y="${y(-1.5)}" width="${x(-1.5) - x(lo)}" height="${y(lo) - y(-1.5)}"/><text x="${x(lo) + 4}" y="${y(lo) - 5}">Low on both</text>
    ${ticks.map((v) => `<line x1="${x(v)}" x2="${x(v)}" y1="${y(hi)}" y2="${y(lo)}"/><line x1="${x(lo)}" x2="${x(hi)}" y1="${y(v)}" y2="${y(v)}"/><text x="${x(v)}" y="${H - 20}" text-anchor="middle">${sd(v)}</text><text x="${L - 5}" y="${y(v) + 4}" text-anchor="end">${sd(v)}</text>`).join("")}
    <line class="median" x1="${x(mp)}" x2="${x(mp)}" y1="${y(hi)}" y2="${y(lo)}"/><line class="median" x1="${x(lo)}" x2="${x(hi)}" y1="${y(mf)}" y2="${y(mf)}"/>
    ${dots.map((s) => `<a href="#/${s.code}"><circle class="${ZONES[zone(s)].side}" cx="${x(priceScore(s)).toFixed(1)}" cy="${y(s.anomaly.score).toFixed(1)}" r="4"><title>${s.code}: fundamentals ${sdText(s.anomaly.score)}, price ${sdText(priceScore(s))}</title></circle></a>`).join("")}
    ${taken.map((t) => `<text class="name" x="${t.left ? t.from + 32 : t.from}" y="${t.py + 4}"${t.left ? ' text-anchor="end"' : ""}>${t.s.code}</text>`).join("")}
    <text x="${(L + W) / 2}" y="${H - 4}" text-anchor="middle">Share price, SD from its past</text></svg>`;
}

/** What happened to stocks that got the same flag before. Shown so that nobody takes the flag for a forecast. */
function trackRecord(key) {
  const g = state.meta.track_record?.groups?.[key], half = g?.["26"], year = g?.["52"];
  if (!half) return "";
  const who = { fundamentals: "stocks flagged on fundamentals", price: "stocks flagged on price", both: "stocks low on both" }[key];
  const verdictText = half.beat < 0.47 ? "This flag has not been a good buy signal so far." : half.beat > 0.55 ? "This flag has done better than chance so far." : "This flag has done no better than chance so far.";
  return `<p class="warn"><b>${verdictText}</b> Since ${date(state.meta.track_record.since)}, ${pct(half.beat, 0)} of ${who} did better than the typical stock over the next half year${year ? `, and ${pct(year.beat, 0)} over the next year` : ""}. Chance alone gives about 50%. This covers today's list of stocks, one short period and no dividends. Use the flag to choose what to study, not what to buy.</p>`;
}

function renderOdd() {
  const el = $("#odd"), all = state.stocks.filter((s) => s.anomaly);
  if (!all.length || !has(state.meta.market_score)) {
    el.innerHTML = `<h1 class="o-title">Anomalies</h1><p class="hint">There is not enough history yet to say what is usual. See All stocks.</p>`;
    return;
  }
  const pick = all.filter((s) => (!state.oddModel || s.model === state.oddModel) && (!state.oddTrend || s.anomaly.business === state.oddTrend) && (!state.oddClean || s.anomaly.open));
  const typical = state.meta.market_score, typicalPrice = state.meta.market_price_score;
  const place = (v) => (v <= -0.5 ? `${nf(-v, 1)} SD below` : v >= 0.5 ? `${nf(v, 1)} SD above` : "close to");
  const block = (key) => {
    const total = (s) => s.anomaly.score + (priceScore(s) ?? 0);
    const rows = pick.filter((s) => zone(s) === key).sort((a, b) => (ZONES[key].side === "low" ? 1 : -1) * (total(a) - total(b)));
    const body = rows.length ? `<ul class="odd-list">${rows.map(oddRow).join("")}</ul>` : `<p class="hint none">No stocks here right now.</p>`;
    return ["mixed", "firm"].includes(key) ? `<details class="odd-block panel"><summary><h2>${ZONES[key].title}</h2><b>${rows.length}</b></summary><p class="hint">${ZONES[key].text}</p>${body}</details>`
      : `<section class="odd-block panel"><div class="h-row"><h2>${ZONES[key].title}</h2><b class="total">${rows.length}</b></div><p class="hint">${ZONES[key].text}</p>${body}</section>`;
  };
  const options = (list, now) => list.map(([k, v]) => `<option value="${k}"${now === k ? " selected" : ""}>${esc(v)}</option>`).join("");
  el.innerHTML = `<h1 class="o-title">Which stocks are priced unlike usual?</h1>
    <p class="o-intro">Each stock is judged twice against its own past: on fundamentals and on share price. Right now a typical stock is ${place(typical)} its past on fundamentals${has(typicalPrice) ? ` and ${place(typicalPrice)} on price` : ""}, so only stocks well beyond that are listed.</p>
    <div class="map"><h2 class="map-title">Fundamentals (up) against price (across)</h2>${map2d(all)}</div>
    <div class="y-key"><span><i class="k-score"></i>Unusually low</span><span><i class="k-score high"></i>High or firm</span><span><i class="k-score mid"></i>Others</span><span><i class="k-market"></i>Typical stock</span></div>
    ${trackRecord("both") || trackRecord("fundamentals")}
    <div class="o-filters"><label>Sector <select id="odd-model"><option value="">All</option>${options(Object.entries(state.meta.models), state.oddModel)}</select></label>
      <label>Business <select id="odd-trend"><option value="">All</option>${options(Object.keys(TREND_ICON).map((k) => [k, k]), state.oddTrend)}</select></label>
      <label class="tick-box"><input type="checkbox" id="odd-clean"${state.oddClean ? " checked" : ""}> Only where no reason is known yet</label></div>
    <div class="odd-grid">${block("both")}<div>${block("value")}${block("price")}${block("high")}${block("firm")}${block("mixed")}</div></div>
    <p class="hint">Fundamentals compares P/E, P/B and EV/EBITDA with their own averages since 2023; P/S (price to sales) stands in when profit has collapsed or is negative. Price combines the distance from the average price since 2023, the distance from the 40-week average, and the move over a year. SD is standard deviation: about 1 is normal movement, 2 or more is rare. The app only knows the news that has been written into tickers.json, so check why before acting.</p>`;
  $("#odd-model").onchange = (e) => { state.oddModel = e.target.value; renderOdd(); };
  $("#odd-trend").onchange = (e) => { state.oddTrend = e.target.value; renderOdd(); };
  $("#odd-clean").onchange = (e) => { state.oddClean = e.target.checked; renderOdd(); };
}

/** Top of the stock page: how unusual the stock is on both sides, and what might explain it. */
function oddPanel(s) {
  const a = s.anomaly;
  if (!a) return "";
  const z = zone(s), p = a.price;
  const list = (title, items, cls, icon) => (items.length ? `<div><h3>${title}</h3><ul class="checks">${items.map((t) => `<li class="${cls}"><i aria-hidden="true">${icon}</i><span>${esc(t)}.</span></li>`).join("")}</ul></div>` : "");
  const news = `https://news.google.com/search?q=${encodeURIComponent(`saham ${s.code}`)}&hl=id&gl=ID&ceid=ID:id`;
  const side = (name, score, body) => `<div class="side"><div class="h-row"><h3>${name}</h3><b class="total ${has(score) ? (score < 0 ? "low" : "high") : ""}">${sdText(score)}</b></div>${body}</div>`;
  const aside = Object.entries(a.aside || {}).map(([k, part]) => `${YARDS[k]} is not counted: ${k === "pe" ? "profit" : "EBITDA"} is only ${pct(Math.max(part, 0), 0)} of its usual level, which makes ${YARDS[k]} look high even when the share is not expensive.`);
  const flag = z === "both" ? "both" : z === "value" ? "fundamentals" : z === "price" ? "price" : null;
  const n = a.counts;
  return `<section class="panel wide odd-panel"><h2>${ZONES[z].short}</h2>
    <div class="sides">
      ${side("Fundamentals", a.score, `${ruler("Fundamentals", a.score, Object.values(a.z), state.meta.market_score)}
        <p class="hint">${Object.entries(a.z).map(([k, v]) => `${YARDS[k]} ${sdText(v)}`).join(", ")}. Typical stock ${sdText(state.meta.market_score)}.</p>${aside.length ? `<p class="warn">${aside.join(" ")}</p>` : ""}`)}
      ${side("Price", p?.score, p ? `${ruler("Price", p.score, Object.values(p.parts), state.meta.market_price_score)}
        <p class="hint">${[has(p.parts.average) ? `Average since ${s.yardsticks.price.since} ${sdText(p.parts.average)}` : "", has(p.trend_gap) ? `40-week average ${signed(p.trend_gap, 0)}${has(p.parts.trend) ? ` (${sdText(p.parts.trend)})` : ""}` : "", has(p.year_change) ? `one year ${signed(p.year_change, 0)} (${sdText(p.parts.year)})` : ""].filter(Boolean).join(", ")}. Typical stock ${sdText(state.meta.market_price_score)}. The price is ${pct(-p.from_high, 0)} under its 52-week high.</p>` : `<p class="hint">Not enough price history yet.</p>`)}
    </div>
    ${a.business ? `<div class="biz"><h3>Direction of the business</h3>${trendTag(s)}<p class="hint">Of ${n.of} measures, ${n.up} ${n.up === 1 ? "is" : "are"} better, ${n.down} ${n.down === 1 ? "is" : "are"} worse${n.of > n.up + n.down ? ` and ${n.of - n.up - n.down} did not clearly change` : ""}.</p></div>` : ""}
    <div class="odd-why">${list("Could justify a lower price", a.worse, "no", "▼")}${list("Could justify a higher price", a.better, "yes", "▲")}</div>
    ${!a.worse.length && !a.better.length ? `<p>Nothing unusual stands out in the accounts themselves.</p>` : ""}
    ${s.hsc ? `<p class="warn"><b>High shareholding concentration (HSC).</b> The largest holders own ${nf(s.hsc.share, 1)}%, so few shares trade. Index providers have been removing such stocks, which forces some funds to sell. <a href="${esc(s.hsc.url)}" target="_blank" rel="noopener">Source</a>, holdings on ${date(s.hsc.as_of)}.</p>` : ""}
    ${s.news ? `<p class="warn"><b>${s.news.kind === "reason" ? "In the news." : "News checked."}</b> ${esc(s.news.text)} ${(s.news.urls || []).map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">Source${s.news.urls.length > 1 ? ` ${i + 1}` : ""}</a>`).join(", ")}${s.news.urls?.length ? ", checked" : "Checked"} ${date(s.news.date)}.</p>` : ""}
    ${flag ? trackRecord(flag) : ""}
    <p class="hint">The app cannot follow the news by itself. <a href="${esc(news)}" target="_blank" rel="noopener">Search news about ${s.code}</a> before drawing a conclusion.</p></section>`;
}

/* ================= 6. Stock page ================= */
const stat = (label, value, sub = "") =>
  `<div><dt>${label}</dt><dd>${value}${sub ? `<small>${sub}</small>` : ""}</dd></div>`;
const reasons = (list) => `<ul>${list.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>`;

function verdict(s) {
  const v = s.valuation;
  if (!has(v.fair_value)) return "";
  return `<dl class="verdict">
    ${stat("% to fair value", `<span class="${moveClass(v.upside)}">${signed(v.upside)}</span>`)}
    ${stat("Margin of safety", v.margin_of_safety > 0 ? pct(v.margin_of_safety) : "None")}
    ${stat("Price / fair value", nf(v.p_fv, 2))}</dl>`;
}

function checksBlock(sf) {
  return AXES.map((a) => `
    <details><summary><span>${a}</span>
        <span class="pips" aria-hidden="true">${[0, 1, 2, 3, 4, 5].map((i) => `<i class="${i < sf.scores[a] ? "on" : ""}"></i>`).join("")}</span>
        <b>${sf.scores[a]}/6</b></summary>
      <ul class="checks">${sf.checks[a].map((c) => `
        <li class="${c.ok === null ? "na" : c.ok ? "yes" : "no"}"><i aria-hidden="true">${c.ok === null ? "?" : c.ok ? "✓" : "✕"}</i>
          <span>${esc(c.label)}<small>${esc(c.detail || (c.ok === null ? "no data" : c.ok ? "Yes" : "No"))}</small></span></li>`).join("")}</ul>
    </details>`).join("");
}

function ratingsBlock(s) {
  const v = s.valuation, fv = v.fair_value, b = v.bands;
  const row = (name, rating, body) =>
    `<details><summary><span>${name}</span><b>${rating}</b></summary>${body}</details>`;
  const ladder = has(fv) ? `<ul class="ladder">
      <li>${stars(5)}<span>below ${rp(fv * b[0])}</span></li>
      <li>${stars(4)}<span>${rp(fv * b[0])} to ${rp(fv * b[1])}</span></li>
      <li>${stars(3)}<span>${rp(fv * b[1])} to ${rp(fv * b[2])}</span></li>
      <li>${stars(2)}<span>${rp(fv * b[2])} to ${rp(fv * b[3])}</span></li>
      <li>${stars(1)}<span>above ${rp(fv * b[3])}</span></li></ul>
      <p>Bands are ${b[1] > 0.9 ? "narrower" : b[1] < 0.9 ? "wider" : "standard"} because uncertainty is ${s.uncertainty.rating.toLowerCase()}.</p>` : "";
  return row("Star rating", stars(v.stars), ladder)
    + row("Economic moat", s.moat.rating, `${reasons(s.moat.reasons)}<p>${s.moat.score} of 100 points. Wide needs 72, narrow needs 45.</p>`)
    + row("Uncertainty", s.uncertainty.rating, reasons(s.uncertainty.reasons))
    + row("Capital allocation", s.capital_allocation.rating, `${reasons(s.capital_allocation.reasons)}<p>${s.capital_allocation.score} of 100 points.</p>`);
}

function methodsBlock(s) {
  const v = s.valuation;
  return `<ul class="methods">${v.methods.map((m) => `
      <li class="${has(m.value) ? "" : "off"}"><div><b>${esc(m.name)}</b><span>${has(m.value) ? rp(m.value) : "Not used"}</span></div>
        <p>${has(m.value) ? `${pct(m.weight, 0)} of the total. ` : ""}${esc(m.note)}.</p></li>`).join("")}</ul>
    <p class="hint">Cost of equity ${pct(v.coe)}${has(v.wacc) ? `, WACC ${pct(v.wacc)}` : ""}, beta ${nf(v.beta, 2)}${v.stage ? `. Treated as: ${esc(v.stage.toLowerCase())}` : ""}.</p>`;
}

function statsBlock(s) {
  const k = s.stats, bank = s.model === "bank";
  const hist = (x) => (has(x) ? `own median ${times(x)}` : "");
  return `<dl class="stats">
    ${stat("P/E", times(k.pe), hist(k.hist_pe))}
    ${stat("P/B", times(k.pb, 2), has(k.hist_pb) ? `own median ${times(k.hist_pb, 2)}` : "")}
    ${bank ? stat("Net interest income / assets", pct(k.nim)) + stat("Costs + provisions / income", pct(k.cost_income, 0))
      : stat("EV/EBITDA", times(k.ev_ebitda), hist(k.hist_ev_ebitda)) + stat("EV/Sales", times(k.ev_sales))}
    ${stat("Dividend yield", pct(k.dividend_yield), k.dps ? `${rp(k.dps)} a share` : "")}
    ${stat("Payout", pct(k.payout, 0))}
    ${stat("ROE", pct(k.roe))}
    ${bank ? stat("Equity / assets", pct(k.equity_assets)) : stat("ROIC, 4-year average", pct(k.roic_avg))}
    ${stat("EPS", rp(k.eps), has(k.forward_eps) ? `forward ${rp(k.forward_eps)}` : "")}
    ${stat("Book value a share", rp(k.bvps))}
    ${stat("Revenue growth a year", signed(k.revenue_cagr))}
    ${stat("Profit growth a year", signed(k.ni_cagr))}
    ${bank ? "" : stat("Net debt", big(k.net_debt), has(k.net_debt_ebitda) && k.net_debt > 0 ? `${times(k.net_debt_ebitda)} EBITDA` : k.net_debt <= 0 ? "net cash" : "")
      + stat("Current ratio", times(k.current_ratio, 2))}
    ${stat("Market cap", big(s.market_cap))}
    ${stat("Volume", big(s.volume, ""), "shares")}
  </dl>`;
}

/** Chart section: canvas plus a table with the same numbers. */
function chartSection(id, title, series, labels, format, extra = "") {
  if (!series.some((x) => x.data.some(has))) {
    return `<section class="panel"><h2>${title}</h2><p class="hint">Yahoo Finance has no ${title.toLowerCase()} figures for this company.</p></section>`;
  }
  const table = `<details class="as-table"><summary>Show as table</summary><div class="table-scroll"><table>
    <thead><tr><th scope="col">Year</th>${series.map((x) => `<th scope="col">${x.label}</th>`).join("")}</tr></thead>
    <tbody>${labels.map((y, i) => `<tr><th scope="row">${y}</th>${series.map((x) => `<td>${format(x.data[i])}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`;
  const legend = series.length > 1
    ? `<div class="legend">${series.map((x) => `<span><i style="background:${x.color}"></i>${x.label}</span>`).join("")}</div>` : "";
  return `<section class="panel chart"><h2>${title}</h2>${legend}
    <div class="canvas"><canvas id="${id}" role="img" aria-label="${title}, ${labels[0]} to ${labels.at(-1)}. The table below has the same numbers."></canvas></div>${extra}${table}</section>`;
}

/** Hand-entered figures: chart, plus a table with the source of every number. */
const monthYear = (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });
const manualValue = (m, v) => (m.unit === "Rp" ? rp(v) : m.unit === "%" ? `${nf(v, 1, 2)}%` : `${nf(v, 0, 1)} ${m.unit}`);
function manualSection(m) {
  const last = m.entries.at(-1), basis = { bank: "Bank only", consolidated: "Consolidated" }[m.basis];
  return `<section class="panel chart"><div class="h-row"><h2>${esc(m.label)}</h2><b class="total">${manualValue(m, last.value)}</b></div>
    <p class="hint">${basis ? `${basis}. ` : ""}Entered by hand from published results. Newest figure: ${monthYear(last.period)}, checked ${date(last.checked)}.</p>
    ${m.fresh ? "" : `<p class="warn">Due for an update. This figure is no longer used in scores or the fair value.</p>`}
    ${m.entries.length > 1 ? `<div class="canvas short"><canvas id="m-${m.metric}" role="img" aria-label="${esc(m.label)} history. The table below has the same numbers."></canvas></div>` : ""}
    <details class="as-table"><summary>Show as table with sources</summary><div class="table-scroll"><table class="sources">
      <thead><tr><th scope="col">Period</th><th scope="col">Value</th><th scope="col">Source</th></tr></thead>
      <tbody>${[...m.entries].reverse().map((e) => `<tr><th scope="row">${monthYear(e.period)}</th><td>${manualValue(m, e.value)}</td>
        <td><a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.source)}</a>${e.note ? `<small>${esc(e.note)}.</small>` : ""}</td></tr>`).join("")}</tbody></table></div></details></section>`;
}

function checksPanel(s) {
  const bad = s.checks.filter((c) => c.ok === false).length;
  return `<section class="panel"><div class="h-row"><h2>Data checks</h2><span class="badge ${bad ? "fair" : "good"}">${bad ? `${bad} to review` : "All passed"}</span></div>
    <ul class="checks">${s.checks.map((c) => `<li class="${c.ok === null ? "na" : c.ok ? "yes" : "no"}"><i aria-hidden="true">${c.ok === null ? "?" : c.ok ? "✓" : "✕"}</i>
      <span>${esc(c.label)}<small>${esc(c.detail)}</small></span></li>`).join("")}
      ${s.corrections.map((c) => `<li class="na"><i aria-hidden="true">✎</i><span>${esc(c)}</span></li>`).join("")}</ul></section>`;
}

const BLUE = "#338ced", ORANGE = "#e76624", AQUA = "#00a888";

function renderDetail(s) {
  const el = $("#detail"), f = s.financials, years = f.years.map(String);
  const watching = state.watch.has(s.code);
  const outlook = s.dividend_outlook;
  const divLabels = s.dividends.map(([y], i, a) => (i === a.length - 1 ? `${y} so far` : String(y)));

  const finance = s.withheld ? [] : [
    ["c-income", "Revenue and net income", [
      { label: "Revenue", data: f.revenue, color: BLUE }, { label: "Net income", data: f.ni, color: ORANGE }], ""],
    ["c-debt", "Debt and equity", [
      { label: "Debt", data: f.debt, color: ORANGE }, { label: "Equity", data: f.equity, color: BLUE }],
      s.model === "bank" ? `<p class="hint">Customer deposits are not counted as debt.</p>` : ""],
    ["c-cash", "Cash flow", [
      { label: "Operating cash flow", data: f.ocf, color: AQUA }, { label: "Free cash flow", data: f.fcf, color: BLUE }],
      s.model === "bank" ? `<p class="hint">Not used in the fair value: deposits and loans swing a bank's cash flow.</p>` : ""],
  ];
  const dividendSeries = [{ label: "Dividend a share", data: s.dividends.map(([, v]) => v), color: AQUA }];

  el.innerHTML = `
    <div class="d-nav"><a href="${state.list}">← ${{ "#/all": "All stocks", "#/divergensi": "Divergensi", "#/layak": "Layak" }[state.list] || "Anomalies"}</a>
      <button type="button" id="watch" aria-pressed="${watching}">${watching ? "Watching" : "Watch"}</button></div>
    <header class="d-head">
      <div><h1>${s.code}</h1><p>${esc(s.name)}<br><small>${esc(s.model_label)}${s.industry ? `, ${esc(s.industry)}` : ""}</small></p></div>
      <div class="d-price"><b>${rp(s.price)}</b><span class="${moveClass(s.change)}">${signed(s.change, 2)}</span>
        <small>Close on ${date(s.price_date)}</small></div>
    </header>
    ${s.stale ? `<p class="notice">The last update failed for this stock. Figures are from ${date(s.fetched_at.slice(0, 10))}.</p>` : ""}

    <div class="grid-2">
      ${s.withheld ? "" : decisionPanel(s) + oddPanel(s)}
      ${s.withheld ? "" : `<section class="panel wide dv" id="dv" lang="id"><h2>Harga lawan kinerja</h2><p class="hint">Memuat data jangka panjang.</p></section><section class="panel wide dv band-panel" id="band" lang="id"><h2>Band valuasi</h2><p class="hint">Memuat data jangka panjang.</p></section><section class="panel wide dv" id="cash" lang="id"><h2>Uji kas</h2><p class="hint">Memuat data jangka panjang.</p></section>`}
      <section class="panel fair">
        <div class="h-row"><h2>Fair value</h2>${badge(s.valuation.status)}</div>
        ${gauge(s)}${verdict(s)}
        ${s.withheld ? "" : `<details class="how"><summary>How this fair value is built</summary>${methodsBlock(s)}
          ${s.warnings.map((w) => `<p class="warn">${esc(w)}</p>`).join("")}</details>`}
      </section>

      ${s.withheld ? checksPanel(s) : `<section class="panel flake-panel">
        <div class="h-row"><h2>Snowflake</h2><b class="total">${s.snowflake.total}<small>/30</small></b></div>
        ${snowflakeLarge(s.snowflake)}
        <div class="rows">${checksBlock(s.snowflake)}</div>
      </section>

      <section class="panel ratings"><h2>Quality ratings</h2><div class="rows">${ratingsBlock(s)}</div></section>

      ${yardstickPanel(s)}
      <section class="panel wide"><h2>Key figures</h2>${statsBlock(s)}
        ${s.currency_note ? `<p class="hint">${esc(s.currency_note)}.</p>` : ""}
        <p class="hint">Balance sheet as of ${date(s.balance_date)}.</p></section>`}

      <section class="panel chart wide">
        <div class="h-row"><h2>Price and fair value</h2><div class="seg" role="group" aria-label="Period">
          <button type="button" data-range="52" aria-pressed="false">1Y</button>
          <button type="button" data-range="156" aria-pressed="true">3Y</button>
          <button type="button" data-range="260" aria-pressed="false">5Y</button></div></div>
        <div class="canvas"><canvas id="c-price" role="img" aria-label="Weekly closing price with today's fair value as a reference line"></canvas></div>
        <p class="hint">${s.fair_history.length > 1 ? `The orange line is the fair value this app gave at the time, recorded since ${date(s.fair_since)}. ` : ""}The dashed line is today's fair value.${s.fair_history.length > 1 ? "" : " Its own history builds up from now on, one record per trading day."}</p>
      </section>

      ${s.manual.map(manualSection).join("")}
      ${finance.map(([id, title, series, extra]) => chartSection(id, title, series, years, big, extra)).join("")}
      ${s.dividends.some(([, v]) => v > 0)
        ? chartSection("c-div", "Dividend a share", dividendSeries, divLabels, rp, outlook ? `
          <p class="outlook ${outlook.verdict === "Sustainable" ? "good" : "bad"}"><b>${outlook.verdict} at mid-cycle prices.</b>
          Average commodity earnings support a yield of about ${pct(outlook.mid_cycle_yield)}; the current yield is ${pct(outlook.current_yield)}.</p>` : "")
        : `<section class="panel"><h2>Dividend a share</h2><p class="hint">No dividends paid since ${s.dividends[0][0]}.</p></section>`}
      ${s.withheld ? "" : checksPanel(s)}
    </div>`;

  drawCharts(s, finance, dividendSeries, years, divLabels);
  divergencePanel(s);
  $("#watch").onclick = (e) => {
    state.watch.has(s.code) ? state.watch.delete(s.code) : state.watch.add(s.code);
    saveWatch();
    const on = state.watch.has(s.code);
    e.target.setAttribute("aria-pressed", on);
    e.target.textContent = on ? "Watching" : "Watch";
  };
}

/* ================= 7. Charts (Chart.js) ================= */
const INK = "#ecf2ee", MUTED = "#9db3b0", GRID = "#2b4548", SURFACE = "#16282b";

function baseOptions(format, tick) {
  return {
    responsive: true, maintainAspectRatio: false,
    animation: matchMedia("(prefers-reduced-motion: reduce)").matches ? false : { duration: 350 },
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: "#0b1719", titleColor: MUTED, bodyColor: INK, borderColor: GRID, borderWidth: 1,
        padding: 10, boxWidth: 12, boxHeight: 2, bodyFont: { weight: 600 },
        callbacks: { label: (c) => ` ${format(c.raw)}  ${c.dataset.label}` },
      },
    },
    scales: {
      x: { grid: { display: false }, border: { color: GRID }, ticks: { color: MUTED, maxRotation: 0, autoSkipPadding: 24 } },
      y: { grid: { color: GRID }, border: { display: false }, ticks: { color: MUTED, maxTicksLimit: 5, callback: tick } },
    },
  };
}

function barChart(id, series, labels, format, tick) {
  return new Chart(document.getElementById(id), {
    type: "bar",
    data: {
      labels,
      datasets: series.map((x) => ({
        label: x.label, data: x.data, backgroundColor: x.color, hoverBackgroundColor: x.color,
        maxBarThickness: 24, categoryPercentage: 0.7, barPercentage: 0.92,
        borderRadius: 4, borderSkipped: "start",
      })),
    },
    options: baseOptions(format, tick),
  });
}

/** Draws the dashed fair value line and its label over the price chart. */
const fairLine = {
  id: "fairLine",
  afterDatasetsDraw(chart, _args, opts) {
    if (!has(opts.value)) return;
    const { ctx, chartArea: a, scales: { y } } = chart;
    const py = y.getPixelForValue(opts.value);
    if (py < a.top - 1 || py > a.bottom + 1) return;
    ctx.save();
    ctx.strokeStyle = MUTED; ctx.lineWidth = 1.5; ctx.setLineDash([6, 4]);
    ctx.beginPath(); ctx.moveTo(a.left, py); ctx.lineTo(a.right, py); ctx.stroke();
    const text = `Fair value ${rp(opts.value)}`;
    ctx.font = `600 12px ${getComputedStyle(document.body).fontFamily}`;
    const w = ctx.measureText(text).width, ty = py - 8 < a.top + 12 ? py + 18 : py - 8;
    ctx.fillStyle = SURFACE; ctx.fillRect(a.left + 4, ty - 12, w + 8, 16);
    ctx.fillStyle = INK; ctx.fillText(text, a.left + 8, ty);
    ctx.restore();
  },
};

function priceChart(s, weeks) {
  const labels = s.history.dates.slice(-weeks), data = s.history.closes.slice(-weeks);
  const options = baseOptions(rp, (v) => nf(v));
  const fv = s.valuation.fair_value;
  // Match recorded fair values to chart weeks (the current week is labelled with its last trading day).
  const recorded = Object.fromEntries(s.fair_history), lastWeek = s.fair_history.at(-1);
  const past = labels.map((d, i) => recorded[d] ?? (i === labels.length - 1 && lastWeek?.[0] >= d ? lastWeek[1] : null));
  if (s.fair_history.length < 2) past.fill(null);
  options.plugins.fairLine = { value: fv };
  options.plugins.tooltip.callbacks.title = (items) => `Week to ${date(items[0].label)}`;
  options.scales.x.ticks.callback = function (i) { return labels[i].slice(2, 7).split("-").reverse().join("/"); };
  // Include the fair value in the scale unless it is so far away that it would flatten the price.
  const [min, max] = [Math.min(...data), Math.max(...data)];
  if (has(fv) && fv < max * 2.5 && fv > min / 4) { options.scales.y.suggestedMin = Math.min(min, fv) * 0.95; options.scales.y.suggestedMax = Math.max(max, fv) * 1.05; }
  return new Chart($("#c-price"), {
    type: "line",
    data: { labels, datasets: [...(past.some(has) ? [{ label: "Fair value then", data: past, borderColor: ORANGE, borderWidth: 2,
      stepped: true, spanGaps: true, pointRadius: past.filter(has).length < 3 ? 4 : 0, pointHoverRadius: 4, backgroundColor: ORANGE }] : []), { label: "Close", data, borderColor: BLUE, borderWidth: 2, backgroundColor: "rgba(51,140,237,.10)",
      fill: "start", pointRadius: 0, pointHitRadius: 14, pointHoverRadius: 4, pointHoverBorderColor: SURFACE, pointHoverBorderWidth: 2, pointHoverBackgroundColor: BLUE, tension: 0.15 }] },
    options, plugins: [fairLine],
  });
}

/* Bands: a multiple through time, with its mean and standard deviations over the range on screen. */
const BANDS = { pe: ["P/E", "laba"], pb: ["P/B", "nilai buku"], ev_ebitda: ["EV/EBITDA", "EBITDA"], ps: ["P/S", "pendapatan"], price: ["Harga", ""] };
const LEVELS = [["+2 SD", 2, "#d55181"], ["+1 SD", 1, "#e76624"], ["Rata-rata", 0, "#00a888"], ["\u22121 SD", -1, "#c98500"], ["\u22122 SD", -2, "#9085e9"]];
const BAND_CAP = { pe: 100, pb: 60, ev_ebitda: 60, ps: 100, price: Infinity };

/** One multiple at a price, from a step [day, EPS, book value, EBITDA, net debt, sales] per share; and the price a multiple implies. */
const multipleAt = (s, key, close, [, eps, book, ebitda, debt, sales]) => {
  if (key === "price") return close;
  if (key === "ev_ebitda") return ebitda > 0 && has(debt) ? (close / s.parent_share + debt) / ebitda : null;
  const base = { pe: eps, pb: book, ps: sales }[key];
  return base > 0 ? close / base : null;
};
const priceAt = (s, key, x, [, eps, book, ebitda, debt, sales]) => key === "price" ? x
  : key === "ev_ebitda" ? (x * ebitda - debt) * s.parent_share : x * { pe: eps, pb: book, ps: sales }[key];

function bandData(s, d, key, years) {
  const from = Date.parse(`${d.now.date}T00:00:00Z`) - years * 365.25 * 864e5, out = [];
  // Only yearly accounts are known for the past. When book value a share changes over 1.5 times within a year (new shares, a
  // merger), nobody can tell from them when it changed, so P/B is left out until the next report.
  const jump = (i) => key === "pb" && i < d.steps.length - 1 && d.steps[i][2] > 0 && d.steps[i + 1][2] > 0 && Math.abs(Math.log(d.steps[i + 1][2] / d.steps[i][2])) > Math.log(1.5);
  const skipped = new Set();
  weeklyPrices(d).filter((q) => q.x >= from).forEach((q) => {
    const day = new Date(q.x).toISOString().slice(0, 10), i = d.steps.findLastIndex((x) => x[0] <= day);
    if (key !== "price" && i >= 0 && jump(i)) { skipped.add(i); return; }
    const v = key === "price" ? q.y : i >= 0 ? multipleAt(s, key, q.y, d.steps[i]) : null;
    if (out.length && q.x - out.at(-1).x > 60 * 864e5) out.push({ x: q.x - 1, y: null });      // no line across a gap
    out.push({ x: q.x, y: v > 0 && v <= BAND_CAP[key] ? v : null });
  });
  const points = out.slice(Math.max(0, out.findIndex((q) => has(q.y)))), good = points.filter((q) => has(q.y)).map((q) => q.y);
  const gaps = [...skipped].map((i) => [d.steps[i][0], d.steps[i + 1][0]]);
  if (good.length < 52) return { points, good, gaps };
  const mean = good.reduce((a, b) => a + b, 0) / good.length;
  return { points, good, gaps, mean, sd: Math.sqrt(good.reduce((a, b) => a + (b - mean) ** 2, 0) / good.length), now: multipleAt(s, key, d.now.price, d.steps.at(-1) || []) };
}

/** Level lines with their value at the right edge. Values that would touch are pushed apart. */
const bandLines = {
  id: "bandLines",
  beforeDatasetsDraw(chart, _args, opts) {
    const { ctx, chartArea: a, scales: { y } } = chart, tags = [];
    ctx.save();
    ctx.font = `600 12px ${getComputedStyle(document.body).fontFamily}`;
    ctx.textBaseline = "middle";
    (opts.lines || []).forEach(({ value, color, text }) => {
      const py = y.getPixelForValue(value);
      ctx.strokeStyle = color; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(a.left, py); ctx.lineTo(a.right, py); ctx.stroke();
      tags.push({ py, color, text });
    });
    tags.sort((p, q) => p.py - q.py);
    tags.forEach((t, i) => { if (i) t.py = Math.max(t.py, tags[i - 1].py + 14); });
    for (let i = tags.length - 1, floor = a.bottom; i >= 0; i--) { tags[i].py = Math.min(tags[i].py, floor); floor = tags[i].py - 14; }
    tags.forEach((t) => { ctx.fillStyle = t.color; ctx.fillRect(a.right + 5, t.py - 4, 4, 8); ctx.fillStyle = INK; ctx.fillText(t.text, a.right + 13, t.py); });
    ctx.restore();
  },
};

function bandPanel(s, d) {
  const el = $("#band"), keys = Object.keys(BANDS).filter((k) => bandData(s, d, k, 10).good.length >= 52);
  if (!el) return;
  if (!keys.length) { el.innerHTML = `<h2>Band valuasi</h2><p class="hint">Riwayatnya belum sampai setahun, jadi rata-rata dan simpangan bakunya belum bisa dihitung.</p>`; return; }
  // Book value suits banks and property, and stocks whose profit has collapsed; earnings suit the rest.
  const order = ["bank", "property"].includes(s.model) || has(s.anomaly?.aside?.pe) ? ["pb", "pe"] : ["pe", "pb"];
  const view = { key: order.find((k) => keys.includes(k)) || keys[0], years: 10, chart: null };
  el.innerHTML = `<h2>Band valuasi</h2>
    <div class="seg" role="group" aria-label="Ukuran">${keys.map((k) => `<button type="button" data-band="${k}">${BANDS[k][0]}</button>`).join("")}</div>
    <div class="seg" role="group" aria-label="Rentang band">${[3, 5, 10].map((y) => `<button type="button" data-span="${y}">${y} tahun</button>`).join("")}</div>
    <div id="band-body"></div>`;
  const show = () => {
    el.querySelectorAll("[data-band]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.band === view.key));
    el.querySelectorAll("[data-span]").forEach((b) => b.setAttribute("aria-pressed", +b.dataset.span === view.years));
    if (view.chart) { state.charts = state.charts.filter((c) => c !== view.chart); view.chart.destroy(); view.chart = null; }
    const { key, years } = view, b = bandData(s, d, key, years), [name, base] = BANDS[key], body = $("#band-body"), last = d.steps.at(-1), plain = key === "price";
    if (!has(b.mean)) { body.innerHTML = `<p class="hint">Dalam ${years} tahun terakhir, ${name} yang bisa dihitung kurang dari setahun${key === "pe" ? " karena rugi atau labanya terlalu kecil" : ""}. Coba rentang yang lebih panjang.</p>`; return; }
    const say = (v) => (plain ? rp(Math.round(v)) : times(v, Math.abs(v) < 10 ? 2 : 1)), at = (n) => b.mean + n * b.sd, z = b.now > 0 && b.sd > 0 ? (b.now - b.mean) / b.sd : null;
    const from = b.points[0].x, to = Date.parse(`${d.now.date}T00:00:00Z`) + 10 * 864e5, full = (to - from) / (365.25 * 864e5) > years - 0.3, start = new Date(from).toISOString().slice(0, 10);
    const row = (label, color, v, now) => {
      const p = now ? d.now.price : v > 0 && last ? priceAt(s, key, v, last) : null, g = p > 0 ? p / d.now.price - 1 : null;
      return `<tr class="${now ? "strong" : ""}"><th scope="row"><i style="background:${color}"></i>${label}</th><td>${v > 0 ? say(v) : has(v) ? "&lt; 0" : DASH}</td>${plain ? "" : `<td>${p > 0 ? nf(p, 0) : DASH}</td>`}<td class="${now ? "" : moveClass(g)}">${now ? "" : signed(g, 0)}</td></tr>`;
    };
    const place = !has(z) ? `${has(b.now) && b.now <= 0 ? `${name} sekarang di bawah nol karena kas bersihnya lebih besar dari nilai pasarnya, jadi tidak dibandingkan dengan rata-rata.` : `${name} sekarang tidak bisa dihitung${key === "pe" ? " karena rugi" : ""}.`}`
      : `Sekarang <b>${say(b.now)}</b>, ${Math.abs(z) < 0.1 ? "hampir sama dengan" : `<b>${nf(Math.abs(z), 1)} SD di ${z < 0 ? "bawah" : "atas"}</b>`} rata-rata ${full ? `${years} tahun` : `sejak ${monthYear(start)}`} (${say(b.mean)}).`;
    const notes = [
      full ? "" : `Data ${name} baru mulai ${date(start)}, jadi rentang ${years} tahun belum penuh.`,
      plain ? "" : `Kolom harga = harga saham kalau ${name} kembali ke garis itu, dengan ${base} terakhir.`,
      ...b.gaps.map(([a, z]) => `${monthYear(a)} sampai ${monthYear(z)} tidak dihitung karena nilai buku per saham berubah lebih dari 1,5 kali di antara dua laporan tahunan.`),
      key === "pe" ? "Minggu dengan rugi atau P/E di atas 100x tidak dihitung." : "",
      has(b.now) && b.now > BAND_CAP[key] ? `${name} sekarang di atas ${BAND_CAP[key]}x karena ${base}nya sangat kecil, jadi garisnya terputus dan jaraknya dari rata-rata tidak berarti banyak.` : "",
      plain ? "" : "Memakai laporan tahunan yang sudah terbit saat itu, ditambah kuartal terakhir.",
      "Skor anomali di atas memakai rata-rata sejak 2023, jadi bisa berbeda."];
    body.innerHTML = `<p class="dv-say">${place}</p>
      <div class="canvas band"><canvas id="c-band" role="img" aria-label="${name} tiap minggu dengan garis rata-rata dan simpangan baku. Angkanya ada di tabel di bawah."></canvas></div>
      <div class="table-scroll"><table class="band-table"><thead><tr><th>Garis</th><th>${name}</th>${plain ? "" : "<th>Harga (Rp)</th>"}<th>Dari kini</th></tr></thead>
      <tbody>${row("Sekarang", BLUE, b.now, true)}${LEVELS.map(([label, n, color]) => row(label, color, at(n))).join("")}</tbody></table></div>
      <p class="hint">${notes.filter(Boolean).join(" ")}</p>`;
    if (!window.Chart) { body.querySelector(".canvas").hidden = true; return; }
    const o = timeOptions(from, to, say, (v) => (plain ? nf(v) : `${nf(v, 0, 1)}x`), true);
    o.layout = { autoPadding: false, padding: { right: 58, top: 8, bottom: 2 } };
    o.scales.y.afterFit = (axis) => { axis.width = plain ? 54 : 42; };
    o.scales.y.grid = { display: false };
    o.scales.y.min = 0;
    o.scales.y.max = Math.max(...b.good, at(2)) * 1.04;
    o.scales.y.ticks.includeBounds = false;
    o.plugins.bandLines = { lines: LEVELS.map(([, n, color]) => ({ value: at(n), color, text: plain ? nf(at(n), 0) : nf(at(n), at(n) < 10 ? 2 : 1) })).filter((x) => x.value > 0) };
    view.chart = new Chart($("#c-band"), { type: "line", options: o, plugins: [yearLines, bandLines],
      data: { datasets: [{ label: name, data: b.points, parsing: false, borderColor: BLUE, borderWidth: 2, pointRadius: 0, pointHitRadius: 14, pointHoverRadius: 4,
        pointHoverBackgroundColor: BLUE, pointHoverBorderColor: SURFACE, pointHoverBorderWidth: 2, spanGaps: false }] } });
    state.charts.push(view.chart);
  };
  el.querySelectorAll("[data-band]").forEach((b) => { b.onclick = () => { view.key = b.dataset.band; show(); }; });
  el.querySelectorAll("[data-span]").forEach((b) => { b.onclick = () => { view.years = +b.dataset.span; show(); }; });
  show();
}

function drawCharts(s, finance, dividendSeries, years, divLabels) {
  state.charts.forEach((c) => c.destroy());
  state.charts = [];
  if (!window.Chart) { // library failed to load: the tables still carry every number
    document.querySelectorAll("#detail .canvas").forEach((c) => { c.hidden = true; });
    document.querySelectorAll("#detail .as-table").forEach((d) => { d.open = true; });
    return;
  }
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 12;
  let price = priceChart(s, 156);
  finance.filter(([id]) => $(`#${id}`)).forEach(([id, , series]) => state.charts.push(barChart(id, series, years, big, (v) => big(v, ""))));
  if ($("#c-div")) state.charts.push(barChart("c-div", dividendSeries, divLabels, rp, (v) => nf(v, 0, 1)));
  s.manual.filter((m) => m.entries.length > 1).forEach((m) => state.charts.push(barChart(`m-${m.metric}`,
    [{ label: m.label, data: m.entries.map((e) => e.value), color: BLUE }], m.entries.map((e) => monthYear(e.period)),
    (v) => manualValue(m, v), (v) => nf(v, 0, 1) + (m.unit === "%" ? "%" : ""))));
  state.charts.push(price);
  document.querySelectorAll("[data-range]").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll("[data-range]").forEach((x) => x.setAttribute("aria-pressed", x === b));
      state.charts = state.charts.filter((c) => c !== price);
      price.destroy();
      price = priceChart(s, +b.dataset.range);
      state.charts.push(price);
    };
  });
}

/* ================= 8. Divergence: price against results (in Indonesian) ================= */
const RESULT = { revenue: "Pendapatan", ebitda: "EBITDA operasi", ni: "Laba bersih" };
const LINE = { price: BLUE, revenue: AQUA, ebitda: "#d55181", ni: ORANGE };
const MARK = { revenue: "rect", ebitda: "triangle", ni: "circle" }, DASHES = { revenue: [7, 4], ebitda: [2, 3], ni: [] };   // told apart without colour too
const PATTERN = {
  profit_up: ["Laba naik, harga turun", "Laba per saham bertambah, tetapi harganya turun."],
  below_ebitda: ["Pendapatan naik, laba turun, harga turun", "EBITDA operasinya tidak turun. Laba tertekan pos di bawah EBITDA: penyusutan, bunga, pajak, atau investasi."],
  margin: ["Pendapatan naik, laba turun, harga turun", "EBITDA operasinya juga turun atau tidak tersedia, jadi penurunan laba bisa berasal dari usaha utamanya."],
  holding: ["Kinerja bertahan, harga turun", "Pendapatan naik atau laba stabil, tetapi harganya turun."],
  both_down: ["Laba dan harga sama-sama turun", "Harga turun searah dengan labanya."],
  both_up: ["Laba dan harga sama-sama naik", "Harga naik searah dengan labanya."],
  price_only: ["Laba turun, harga naik", "Harga naik walaupun laba per saham turun."],
  lagging: ["Laba naik, harga diam", "Laba per saham bertambah, tetapi harganya hampir tidak bergerak."],
  unclear: ["Arah tidak jelas", "Laba dan harga tidak menunjukkan arah yang jelas."],
};
const signalText = (x) => x.signal === "behind" ? `Harga ${x.z <= -2 ? "jauh " : ""}tertinggal dari kinerja`
  : x.signal === "ahead" ? `Harga ${x.z >= 2 ? "jauh " : ""}mendahului kinerja`
    : x.measures < 2 ? "Belum bisa disimpulkan, datanya kurang" : !x.agree ? "Ukurannya tidak sepakat" : "Masih dalam gerak wajar";
const n2 = (v, d = 2) => (has(v) ? nf(v, d) : DASH);
const perShare = (v) => (has(v) ? `Rp${NB}${nf(v, 0, Math.abs(v) < 1000 ? 1 : 0)}` : DASH);
const rowName = (r) => (r.year ? String(r.year) : "12 bulan");
const addDays = (iso, n) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * 864e5).toISOString().slice(0, 10);

function weeklyPrices(d, adjusted) {
  const p = d.prices, values = (adjusted && p.adj) || p.close;
  return values.map((v, i) => ({ x: Date.parse(`${p.dates ? p.dates[i] : addDays(p.start, 7 * i)}T00:00:00Z`), y: v })).filter((q) => has(q.y) && q.x);
}

/** Time axis without a date library. Each year is named in its middle, so a year-end result sits at the end of its own year. */
function timeOptions(from, to, format, tick, showYears) {
  const o = baseOptions(format, tick);
  o.scales.x = { type: "linear", min: from, max: to, grid: { display: false }, border: { color: GRID },
    afterBuildTicks: (axis) => { axis.ticks = []; for (let y = new Date(from).getUTCFullYear(); Date.UTC(y, 6) <= to; y++) if (Date.UTC(y, 6) >= from) axis.ticks.push({ value: Date.UTC(y, 6) }); },
    ticks: { display: showYears, color: MUTED, maxRotation: 0, autoSkip: true, autoSkipPadding: 14, callback: (v) => new Date(v).getUTCFullYear() } };
  o.scales.y.afterFit = (axis) => { axis.width = 62; };      // same left edge, so the years line up
  o.layout = { autoPadding: false, padding: { right: 18, top: 6, bottom: 2 } };
  o.interaction = { mode: "nearest", axis: "x", intersect: false };
  o.plugins.tooltip.callbacks.title = (items) => date(new Date(items[0].parsed.x).toISOString().slice(0, 10));
  o.plugins.tooltip.callbacks.label = (c) => ` ${format(c.parsed.y)}  ${c.dataset.label}${c.raw.note ? `, ${c.raw.note}` : ""}`;
  return o;
}
/** Thin lines where one year ends and the next begins. */
const yearLines = {
  id: "yearLines",
  beforeDatasetsDraw({ ctx, chartArea: a, scales: { x } }) {
    ctx.save(); ctx.strokeStyle = GRID; ctx.lineWidth = 1;
    for (let y = new Date(x.min).getUTCFullYear() + 1; Date.UTC(y, 0) <= x.max; y++) { const px = x.getPixelForValue(Date.UTC(y, 0)); ctx.beginPath(); ctx.moveTo(px, a.top); ctx.lineTo(px, a.bottom); ctx.stroke(); }
    ctx.restore();
  },
};
const lineSet = (key, label, data) => ({ label, data, borderColor: LINE[key], backgroundColor: LINE[key], borderWidth: 2, tension: 0, parsing: false,
  pointRadius: key === "price" ? 0 : data.map((q) => (q.hollow ? 5 : 4)), pointHoverRadius: 6, pointHitRadius: 14, pointBorderWidth: 2, pointStyle: MARK[key] || "circle",
  pointBackgroundColor: key === "price" ? LINE.price : data.map((q) => (q.hollow ? SURFACE : LINE[key])) });

function drawDivergence(d, view) {
  view.charts.forEach((c) => { state.charts = state.charts.filter((x) => x !== c); c.destroy(); });
  view.charts = [];
  const box = $("#dv-charts");
  if (!window.Chart) { box.innerHTML = `<p class="hint">Grafik tidak bisa dimuat. Semua angkanya ada di tabel di bawah.</p>`; return; }
  const index = view.mode === "index";
  const to = Date.parse(`${d.now.date}T00:00:00Z`) + 20 * 864e5;
  let from = to - view.years * 365.25 * 864e5;
  const at = (r) => Date.parse(`${r.date}T00:00:00Z`), out = (r) => at(r) + (r.year ? 90 * 864e5 : 0);   // out: when investors could read it
  let first = null;
  if (index) {
    // The first report inside the chosen range that has a price, or the starting year picked for the formula.
    const all = weeklyPrices(d, view.adjusted), priced = d.rows.filter((r) => r.year && all.some((q) => q.x <= out(r) && q.x > out(r) - 15 * 864e5));
    first = view.since ? priced.find((r) => r.year === view.since) : priced.find((r) => out(r) >= from) || priced.at(-1);
    if (first) from = out(first) - 10 * 864e5;
  }
  const prices = weeklyPrices(d, view.adjusted).filter((q) => q.x >= from), keys = d.bank ? ["revenue", "ni"] : ["revenue", "ebitda", "ni"];
  const add = (canvas, options, datasets) => { const c = new Chart(canvas, { type: "line", data: { datasets }, options, plugins: [yearLines] }); view.charts.push(c); state.charts.push(c); };
  if (index) {
    if (!first) { box.innerHTML = `<p class="hint">Belum ada laporan yang harganya juga diketahui.</p>`; return; }
    const shown = d.rows.slice(d.rows.indexOf(first)), notes = [], start = prices.filter((q) => q.x <= out(first)).at(-1), p0 = start.y;
    const sets = [lineSet("price", "Harga", prices.filter((q) => q.x >= start.x).map((q) => ({ x: q.x, y: q.y / p0 * 100 })))];
    keys.forEach((k) => {
      // Results per share, as in the formula. Years from before a restatement are linked with the year that was published both ways.
      const [limit, , link] = d.breaks[k] || [];
      const old = (r) => limit && r.year && r.year < limit;
      const value = (r) => (has(r[k]) && r.shares ? r[k] * (k === "ni" ? 1 : r.own) / r.shares * (old(r) && link ? link : 1) : null);
      const rows = shown.filter((r) => has(value(r)) && (!old(r) || link)), base = rows.findIndex((r) => value(r) > 0);
      if (base < 0 || rows.length - base < 2) { notes.push(`${RESULT[k]} tidak ditampilkan karena rugi atau datanya tidak ada`); return; }
      const b = rows[base];
      if (b !== first) notes.push(`${RESULT[k]} mulai dari 100 pada laporan ${rowName(b)}, karena sebelumnya rugi, tidak ada, atau tidak sebanding`);
      if (link && rows.slice(base).some(old)) notes.push(`${RESULT[k]} sebelum ${limit} disambung dengan angka ${limit} yang disajikan dalam dua versi`);
      sets.push(lineSet(k, RESULT[k], rows.slice(base).map((r) => ({ x: Math.min(out(r), to), y: value(r) / value(b) * 100, hollow: !r.year, note: rowName(r) }))));
    });
    sets.forEach((x) => { const k = keys.find((q) => RESULT[q] === x.label); if (k) x.borderDash = DASHES[k]; });
    const o = timeOptions(from, to, (v) => nf(v, 0), (v) => nf(v), true), ys = sets.flatMap((s) => s.data.map((q) => q.y));
    // Profit can swing so far that it flattens every other line, so the scale follows the others.
    const calm = sets.filter((s) => s.label !== RESULT.ni).flatMap((s) => s.data.map((q) => q.y));
    const top = Math.min(600, Math.max(200, Math.ceil(Math.max(...calm) * 1.1 / 50) * 50)), low = Math.min(...ys) < 0 ? -100 : 0;
    if (Math.max(...ys) > top || Math.min(...ys) < low) { notes.push(`Garis di luar ${low} sampai ${nf(top)} terpotong supaya garis lain terbaca; ketuk titiknya di mode Rupiah untuk angka lengkapnya`); }
    if (Math.max(...ys) > top) o.scales.y.max = top;
    o.scales.y.min = low;
    box.innerHTML = `<div class="dv-key">${sets.map((s) => { const k = keys.find((q) => RESULT[q] === s.label); return `<span><svg width="26" height="12" aria-hidden="true"><line x1="0" x2="26" y1="6" y2="6" stroke="${s.borderColor}" stroke-width="2" stroke-dasharray="${k ? DASHES[k].join(" ") : ""}"/>${k ? { rect: `<rect x="9" y="2" width="8" height="8" fill="${s.borderColor}"/>`, triangle: `<path d="M13 1 18 10H8Z" fill="${s.borderColor}"/>`, circle: `<circle cx="13" cy="6" r="4" fill="${s.borderColor}"/>` }[MARK[k]] : ""}</svg>${s.label}</span>`; }).join("")}</div><div class="canvas tall"><canvas id="dv-index" role="img" aria-label="Harga dan kinerja per saham, awal sama dengan 100"></canvas></div>
      <p class="hint">Mulai dari 100 saat laporan ${rowName(first)} terbit, per saham. Garis kinerja di atas garis harga berarti harga tertinggal. ${notes.map((t) => `${t}.`).join(" ")}</p>`;
    add($("#dv-index"), o, sets);
    return;
  }
  const part = (key, title, last) => `<div class="dv-part"><h3><i style="background:${LINE[key]}"></i>${title}</h3><div class="canvas ${last ? "last" : ""}"><canvas id="dv-${key}" role="img" aria-label="${title}"></canvas></div></div>`;
  const show = keys.filter((k) => d.rows.some((r) => has(r[k]) && at(r) >= from));
  box.innerHTML = part("price", view.adjusted && d.prices.adj ? "Harga saham, termasuk dividen" : "Harga saham", !show.length) + show.map((k, i) => part(k, RESULT[k], i === show.length - 1)).join("");
  add($("#dv-price"), timeOptions(from, to, rp, (v) => nf(v), !show.length), [lineSet("price", "Harga", prices)]);
  show.forEach((k, i) => {
    const o = timeOptions(from, to, big, (v) => big(v, ""), i === show.length - 1);
    o.scales.y.grid = { color: (c) => (c.tick.value === 0 ? MUTED : GRID) };
    const rows = d.rows.filter((r) => has(r[k]) && at(r) >= from);
    if (rows.every((r) => r[k] >= 0)) o.scales.y.beginAtZero = true;
    add($(`#dv-${k}`), o, [lineSet(k, RESULT[k], rows.map((r) => ({ x: at(r), y: r[k], hollow: !r.year, note: rowName(r) })))]);
  });
}

/** Each year against the year before: the price on the last trading week of the year, and the results of that year. */
function yearByYear(d) {
  const prices = weeklyPrices(d), t = (iso) => Date.parse(`${iso}T00:00:00Z`);
  const close = (r) => { if (!r.year) return d.now.price; const p = prices.filter((q) => q.x <= t(r.date)).at(-1); return p && t(r.date) - p.x <= 14 * 864e5 ? p.y : null; };
  return d.rows.map((r, i) => {
    const before = d.rows[i - 1], prev = before && (!r.year || r.year === before.year + 1) ? before : null, out = { r, price: close(r), change: {}, why: {} };
    const p0 = prev && close(prev);
    out.change.price = has(out.price) && p0 ? out.price / p0 - 1 : null;
    ["revenue", "ebitda", "ni"].forEach((k) => {
      const a = prev?.[k], b = r[k], limit = d.breaks[k]?.[0];
      if (!has(a) || !has(b)) return;
      if (limit && prev.year < limit && (!r.year || r.year >= limit)) out.why[k] = DASH;
      else if (b <= 0) out.why[k] = "rugi";
      else if (a <= 0) out.why[k] = "dari rugi";
      else out.change[k] = b / a - 1;
    });
    // Direction of profit per share, because new shares can raise the total while each share earns less.
    out.shares = prev?.shares && r.shares ? r.shares / prev.shares - 1 : 0;
    const each = has(out.change.ni) ? (1 + out.change.ni) / (1 + out.shares) - 1 : null;
    out.each = each;
    const way = (v) => { const p = Math.round(v * 100); return p >= 5 ? "naik" : p <= -5 ? "turun" : "hampir tetap"; };   // rounded as shown
    out.ni = has(each) ? way(each) : has(prev?.ni) && has(r.ni) && out.why.ni !== DASH ? (r.ni > prev.ni ? "naik" : "turun") : null;
    out.px = has(out.change.price) ? way(out.change.price) : null;
    out.opposite = (out.ni === "naik" && out.px === "turun") || (out.ni === "turun" && out.px === "naik");
    return out;
  });
}

function yearTable(d, all) {
  const list = yearByYear(d).filter((x) => has(x.price) || ["revenue", "ebitda", "ni"].some((k) => has(x.r[k]))).reverse(), keys = d.bank ? ["revenue", "ni"] : ["revenue", "ebitda", "ni"];
  const rows = all ? list : list.slice(0, 6), known = list.filter((x) => x.ni && x.px), against = known.filter((x) => x.opposite);
  const move = (x, k) => (has(x.change[k]) ? `<small class="${moveClass(+x.change[k].toFixed(2))}">${signed(x.change[k], 0)}</small>` : x.why[k] ? `<small>${x.why[k]}</small>` : "");
  const until = (r) => new Date(`${r.date}T00:00:00Z`).toLocaleDateString("id-ID", { month: "short", year: "numeric", timeZone: "UTC" });
  const line = (x) => {
    const t = [];
    if (x.ni && x.px) t.push(`${x.opposite ? `<b class="against">Berlawanan:</b> laba` : x.ni === x.px ? "<b>Searah:</b> laba" : "Laba"}${Math.abs(x.shares) > 0.02 ? " per saham" : ""} ${x.ni}, harga ${x.px}.`);
    if (Math.abs(x.shares) > 0.02) t.push(`Jumlah saham ${x.shares > 0 ? "bertambah" : "berkurang"} ${pct(Math.abs(x.shares), 0)}${has(x.each) ? `, jadi laba per saham ${signed(x.each, 0)}` : ""}.`);
    const other = keys.filter((k) => x.why[k] === DASH).map((k) => ({ revenue: "pendapatan", ebitda: "EBITDA", ni: "laba" }[k]));
    if (other.length) t.push(`Cara menghitung ${other.join(" dan ")} berubah, jadi tidak dibandingkan.`);
    return t.length ? `<tr class="way"><td colspan="${keys.length + 2}">${t.join(" ")}</td></tr>` : "";
  };
  const now = list.find((x) => !x.r.year);
  return `<p class="dv-say">${now?.ni && now.px ? `Tahun ini laba ${now.ni}, harga ${now.px}. ` : ""}${known.length ? `Dari ${known.length} tahun yang bisa dibandingkan, laba dan harga <b>berlawanan arah ${against.length} kali</b>.` : ""}</p>
    <div class="table-scroll"><table class="years"><thead><tr><th>Tahun</th><th>Harga</th>${keys.map((k) => `<th>${{ revenue: "Pendapatan", ebitda: "EBITDA", ni: "Laba" }[k]}</th>`).join("")}</tr></thead>
    ${rows.map((x) => `<tbody><tr><th scope="row">${x.r.year || "Kini"}</th><td>${has(x.price) ? nf(x.price, 0) : DASH}${move(x, "price")}</td>${keys.map((k) => `<td>${big(x.r[k], "")}${move(x, k)}</td>`).join("")}</tr>${line(x)}</tbody>`).join("")}</table></div>
    ${list.length > rows.length ? `<button type="button" class="more" id="dv-all-years">Tampilkan semua ${list.length} baris</button>` : ""}
    <p class="hint">Persen = perubahan dari tahun sebelumnya, yaitu baris di bawahnya. Harga dalam rupiah pada akhir tahun.${now ? ` Kini = harga ${date(d.now.date)} dan kinerja 12 bulan sampai ${until(now.r)}, dibandingkan dengan ${list[1]?.r.year ?? "tahun lalu"}.` : ""} Perubahan di bawah 5% disebut hampir tetap.</p>`;
}

/** Where the profit went, year by year: only when the parts are known. */
function bridgeBlock(d) {
  if (!d.bridge.length) return "";
  const lines = [["ebitda", "EBITDA operasi"], ["depreciation", "Penyusutan"], ["interest", "Bunga"], ["other", "Investasi, kurs, dan pos lain"], ["tax", "Pajak"], ["minority", "Bagian pemegang saham lain"], ["ni", "Laba bersih"]];
  return `<details class="as-table"><summary>Dari EBITDA ke laba bersih</summary><div class="table-scroll"><table class="mini"><thead><tr><th></th>${d.bridge.map((b) => `<th>${b.year}</th>`).join("")}</tr></thead>
    <tbody>${lines.map(([k, l]) => `<tr class="${k === "ebitda" || k === "ni" ? "sum" : ""}"><th scope="row">${l}</th>${d.bridge.map((b) => `<td class="${b[k] < 0 ? "down" : ""}">${big(b[k], "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
    <p class="hint">Dalam rupiah. Pos lain adalah selisihnya, jadi kolomnya selalu pas dijumlahkan.</p></details>`;
}

/** Every step of the formula with this stock's own numbers, so a client can repeat it. */
function stepsBlock(d, x) {
  const keys = Object.keys(RESULT).filter((k) => x.k[k]), used = keys.filter((k) => x.k[k].weight), F = (v) => n2(v, 3);
  const rows = keys.map((k) => { const m = x.k[k]; return `<tr><th scope="row">${RESULT[k]}</th><td>${perShare(m.start)}</td><td>${perShare(m.end)}${m.end_year ? ` <small>(${m.end_year})</small>` : ""}</td><td>${m.growth ? `${F(m.growth)}x` : DASH}</td><td>${m.weight ? pct(m.weight, 0) : "0%"}</td></tr>${m.why ? `<tr class="why-row"><td colspan="5">${RESULT[k]}: ${esc(m.why)}.</td></tr>` : ""}`; }).join("");
  const step = (n, title, formula, result) => `<li><b>${n}. ${title}</b><code>${formula}</code><span>= ${result}</span></li>`;
  const market = x.market_known ? `Median ${nf(state.long.all?.market?.[x.from]?.stocks || 0)} saham sejak laporan ${x.from}` : "Kurang dari 20 saham punya data sejauh ini, jadi pasar tidak disesuaikan";
  return `<div class="table-scroll"><table class="mini"><thead><tr><th>Per saham</th><th>Awal (${x.from})</th><th>Sekarang</th><th>Tumbuh</th><th>Bobot</th></tr></thead><tbody>${rows}</tbody></table></div>
    <ol class="steps">
      ${step(1, "Pertumbuhan kinerja (G)", used.map((k) => `${F(x.k[k].growth)}^${n2(x.k[k].weight, 3)}`).join(" × "), `${F(x.growth)}x`)}
      ${step(2, "Harga teoretis, rasio valuasi tetap", `${rp(x.price0)} × ${F(x.growth)}`, rp(Math.round(x.theory)))}
      ${step(3, "Penyesuaian pasar (M pangkat beta)", `${F(x.market)}^${n2(x.beta, 3)}`, `${F(x.market ** x.beta)}x`)}
      <li class="note">${market}. M di bawah 1 berarti pasar kini membayar lebih murah untuk kinerja yang sama.</li>
      ${step(4, "Harga yang diharapkan", `${rp(Math.round(x.theory))} × ${F(x.market ** x.beta)}`, rp(Math.round(x.expected)))}
      ${step(5, "Selisih", `${rp(d.now.price)} / ${rp(Math.round(x.expected))} − 1`, signed(x.gap))}
      ${step(6, "Gerak wajar", `volatilitas ${pct(x.vol)} × √${n2(x.years)} tahun`, n2(x.normal, 3))}
      ${step(7, "Skor z", `ln(${rp(d.now.price)} / ${rp(Math.round(x.expected))}) / ${n2(x.normal, 3)}`, `${n2(x.z)}`)}
    </ol>
    <p class="hint">Harga awal adalah penutupan ${date(x.date0)}, 90 hari setelah tahun buku ${x.from}, saat laporannya sudah bisa dibaca. Pendapatan dan EBITDA hanya menghitung bagian milik pemegang saham. Skor di luar ±1 terjadi kebetulan sekitar 1 dari 3 kali, dan di luar ±2 sekitar 1 dari 20 kali.</p>`;
}

function trackNote(signal) {
  const t = state.meta.divergence?.track, g = t?.groups?.[signal], half = g?.["26"], year = g?.["52"];
  if (!half) return "";
  const good = (b) => (signal === "behind" ? b > 0.55 : b < 0.45);
  const proven = good(half.beat) && year && good(year.beat) && half.stocks >= 30;
  return `<p class="warn"><b>${proven ? "Ada tanda, tetapi buktinya belum cukup." : "Belum terbukti sebagai sinyal."}</b> Sejak ${date(t.since)}, ${pct(half.beat, 0)} saham yang ${signal === "behind" ? "tertinggal" : "mendahului"} mengalahkan saham pada umumnya dalam 6 bulan berikutnya${year ? `, dan ${pct(year.beat, 0)} dalam setahun` : ""} (${half.cases} kasus dari ${half.stocks} saham). Kebetulan saja sekitar 50%. Hanya mencakup saham di daftar sekarang, tanpa dividen.</p>`;
}

function renderVerdict(d, view) {
  const x = d.starts[view.start], el = $("#dv-result");
  if (!x) { el.innerHTML = `<p class="hint">Rumusnya belum bisa dihitung: ${d.usd ? "kurs historisnya belum tersedia" : "belum ada tahun awal dengan harga, jumlah saham, dan kinerja yang lengkap"}.</p>`; return; }
  const [title] = PATTERN[x.pattern], over = x.price_rate !== undefined ? d.now.price / x.price0 - 1 : null;
  const cell = (label, change, from, to) => `<div><dt>${label}</dt><dd class="${moveClass(change)}">${signed(change, 0)}<small>${from} ke ${to}</small></dd></div>`;
  const ks = Object.keys(RESULT).filter((k) => x.k[k]), size = pct(Math.abs(x.gap), 0), side = x.gap < 0 ? "lebih rendah" : "lebih tinggi";
  const why = x.signal !== "none" ? `Selisih ini melewati gerak wajar saham ini (skor ${n2(x.z, 1)}, wajarnya antara -1 dan 1).`
    : x.measures < 2 ? "Ukuran kinerjanya kurang dari dua, jadi belum bisa disimpulkan."
      : !x.agree && Math.abs(x.z) >= 1 ? "Ukuran kinerjanya tidak sepakat, jadi belum bisa disimpulkan."
        : `Selisih sebesar itu masih biasa untuk saham yang harganya bergerak ${pct(x.vol, 0)} setahun (skor ${n2(x.z, 1)}, wajarnya antara -1 dan 1).`;
  el.innerHTML = `<dl class="dv-stats">${cell("Harga", over, rp(x.price0), rp(d.now.price))}${ks.map((k) => { const m = x.k[k]; return has(m.growth) ? cell(`${RESULT[k]} per saham`, m.growth - 1, perShare(m.start), perShare(m.end)) : `<div><dt>${RESULT[k]} per saham</dt><dd>${m.end <= 0 ? "Rugi" : m.start <= 0 ? "Dari rugi" : "Tidak sebanding"}<small>${perShare(m.start)} ke ${perShare(m.end)}</small></dd></div>`; }).join("")}</dl>
    <div class="dv-head"><b class="${x.signal === "behind" ? "low" : x.signal === "ahead" ? "high" : ""}">${signalText(x)}</b><span>${title}</span></div>
    <p>Kalau harga mengikuti kinerja dan gerak pasar, seharusnya sekitar <b>${rp(Math.round(x.expected))}</b>. Harganya kini ${rp(d.now.price)}, ${size} ${side}. ${why}</p>
    <details class="as-table" ${view.open ? "open" : ""} id="dv-steps"><summary>Langkah perhitungan</summary>${stepsBlock(d, x)}</details>${bridgeBlock(d)}${x.signal === "none" ? "" : trackNote(x.signal)}`;
  $("#dv-steps").ontoggle = (e) => { view.open = e.target.open; };
}

/** Semicolons and decimal commas, so that Indonesian Excel opens it as a table. */
function saveCSV(name, rows) {
  const cell = (v) => (typeof v === "number" ? String(+v.toPrecision(12)).replace(".", ",") : `"${String(v ?? "").replace(/"/g, '""')}"`);
  const url = URL.createObjectURL(new Blob([`\ufeffsep=;\r\n${rows.map((r) => r.map(cell).join(";")).join("\r\n")}`], { type: "text/csv" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
function stockCSV(code, d) {
  const out = [[`${code}: harga lawan kinerja`], ["Harga sekarang", d.now.price, d.now.date], [], ["Tahun", "Akhir periode", "Pendapatan", "EBITDA operasi", "Laba bersih", "Jumlah saham (setelah split)", "Bagian pemegang saham", "Sumber"]];
  d.rows.forEach((r) => out.push([rowName(r), r.date, r.revenue, r.ebitda, r.ni, r.shares, r.own, d.sources[r.source]?.name || r.source]));
  out.push([], ["Tahun awal", "Tanggal harga awal", "Harga awal", "Lama (tahun)", "G laba", "Bobot", "G EBITDA", "Bobot", "G pendapatan", "Bobot", "G gabungan", "Harga teoretis", "M pasar", "Beta", "Harga diharapkan", "Selisih", "Volatilitas", "Gerak wajar", "z", "Hasil", "Pola"]);
  Object.values(d.starts).forEach((x) => out.push([x.from, x.date0, x.price0, x.years, ...["ni", "ebitda", "revenue"].flatMap((k) => [x.k[k]?.growth, x.k[k]?.weight || 0]), x.growth, x.theory, x.market, x.beta, x.expected, x.gap, x.vol, x.normal, x.z, signalText(x), PATTERN[x.pattern][0]]));
  out.push([], ["Minggu", "Harga penutupan", "Termasuk dividen"]);
  const p = d.prices;
  p.close.forEach((c, i) => has(c) && out.push([p.dates ? p.dates[i] : addDays(p.start, 7 * i), c, p.adj?.[i]]));
  saveCSV(`${code}-harga-lawan-kinerja.csv`, out);
}

const longFile = (name) => state.long[name] ? Promise.resolve(state.long[name])
  : getJSON(`data/long/${name}.json?v=${encodeURIComponent(state.meta.built)}`).then((d) => (state.long[name] = d));

async function divergencePanel(s) {
  const el = $("#dv");
  if (!el) return;
  let d;
  try { [d] = await Promise.all([longFile(s.code), longFile("all")]); } catch {
    if ($("#dv") === el) $("#cash").innerHTML = `<h2>Uji kas</h2><p class="hint">Datanya belum tersedia. Data ini muncul setelah pembaruan berikutnya selesai.</p>`;
    if ($("#dv") === el) $("#band").innerHTML = `<h2>Band valuasi</h2><p class="hint">Datanya belum tersedia. Data ini muncul setelah pembaruan berikutnya selesai.</p>`;
    if ($("#dv") === el) el.innerHTML = `<h2>Harga lawan kinerja</h2><p class="hint">Data jangka panjangnya belum tersedia. Data ini muncul setelah pembaruan berikutnya selesai.</p>`;
    return;
  }
  if ($("#dv") !== el) return;      // the reader has already opened another stock
  const span = (Date.parse(d.now.date) - (weeklyPrices(d)[0]?.x || 0)) / (365.25 * 864e5), firstYear = d.rows[0]?.year;
  const view = { years: span > 5.5 ? 10 : 5, mode: "rupiah", adjusted: false, start: d.default, since: null, open: false, charts: [] };
  const starts = Object.keys(d.starts), src = Object.values(d.sources), last = d.rows.at(-1);
  el.innerHTML = `<h2>Harga lawan kinerja</h2>
    <h3 class="dv-title">Tahun ke tahun</h3>
    <div id="dv-years"></div>
    <div class="h-row dv-title"><h3>Grafik</h3><div class="seg" role="group" aria-label="Rentang grafik">${[1, 3, 5, 10].map((y) => `<button type="button" data-years="${y}">${y}T</button>`).join("")}</div></div>
    <div class="dv-bar"><div class="seg" role="group" aria-label="Skala"><button type="button" data-mode="rupiah">Rupiah</button><button type="button" data-mode="index">Awal = 100</button></div>
      ${d.prices.adj ? `<label class="tick-box"><input type="checkbox" id="dv-adj"> Harga termasuk dividen</label>` : ""}</div>
    <div id="dv-charts"></div>
    <p class="hint">Harga sejak ${date(new Date(weeklyPrices(d)[0].x).toISOString().slice(0, 10))}, kinerja sejak ${firstYear}. Titik kosong adalah 12 bulan terakhir.${span < 9.5 ? " Rentang 10 tahun terisi sejauh datanya ada." : ""}${d.usd ? " Laporan dalam dolar dihitung dengan kurs tiap akhir tahun." : ""} ${Object.values(d.breaks).map((b) => esc(b[1])).filter((t, i, a) => a.indexOf(t) === i).map((t) => `${t}.`).join(" ")}</p>
    <h3 class="dv-title">Dulu lawan sekarang</h3>
    <p class="dv-say">Bagian ini hanya membandingkan dua titik: laporan tahun yang kamu pilih dan laporan terbaru${last.year ? "" : ` (12 bulan sampai ${new Date(`${last.date}T00:00:00Z`).toLocaleDateString("id-ID", { month: "long", year: "numeric", timeZone: "UTC" })})`}. Naik turun di antaranya ada di tabel di atas.</p>
    ${starts.length ? `<label class="dv-start">Tahun awal <select id="dv-start">${starts.map((y) => `<option value="${y}"${+y === view.start ? " selected" : ""}>Laporan ${y}</option>`).join("")}</select></label>` : ""}
    <div id="dv-result"></div>
    <div class="dv-foot"><button type="button" id="dv-csv">Unduh data dan hitungan (CSV)</button>
    <p class="hint">Sumber: Yahoo Finance untuk harga dan laporan 2022 ke atas.${src.map((x) => ` <a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.name)}</a>${x.official ? "" : " (bukan sumber resmi)"}.`).join("")}</p></div>`;
  const draw = () => {
    el.querySelectorAll("[data-years]").forEach((b) => b.setAttribute("aria-pressed", +b.dataset.years === view.years && !(view.mode === "index" && view.since)));
    el.querySelectorAll("[data-mode]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.mode === view.mode));
    drawDivergence(d, view);
  };
  el.querySelectorAll("[data-years]").forEach((b) => { b.onclick = () => { view.years = +b.dataset.years; view.since = null; draw(); }; });
  el.querySelectorAll("[data-mode]").forEach((b) => { b.onclick = () => { view.mode = b.dataset.mode; draw(); }; });
  if ($("#dv-adj")) $("#dv-adj").onchange = (e) => { view.adjusted = e.target.checked; draw(); };
  if ($("#dv-start")) $("#dv-start").onchange = (e) => { view.start = view.since = +e.target.value; renderVerdict(d, view); if (view.mode === "index") draw(); };
  $("#dv-csv").onclick = () => stockCSV(s.code, d);
  const years = (all) => { $("#dv-years").innerHTML = yearTable(d, all); if ($("#dv-all-years")) $("#dv-all-years").onclick = () => years(true); };
  years(false);
  if (d.steps) bandPanel(s, d);
  cashPanel(s, d.cash);
  draw();
  renderVerdict(d, view);
}

/** The list of all stocks for one starting year. */
async function renderDivergence() {
  const el = $("#divergence");
  let all;
  try { all = await longFile("all"); } catch { el.innerHTML = `<h1 class="o-title">Divergensi</h1><p class="hint">Datanya belum tersedia. Data ini muncul setelah pembaruan berikutnya selesai.</p>`; return; }
  const years = Object.keys(all.years).filter((y) => all.market[y]);
  if (!years.length) { el.innerHTML = `<h1 class="o-title">Divergensi</h1><p class="hint">Belum cukup saham dengan data lengkap.</p>`; return; }
  const middle = years.reduce((a, y) => (Math.abs(all.years[y][0].years - 3) < Math.abs(all.years[a][0].years - 3) ? y : a), years.at(-1));
  if (!years.includes(state.dvYear)) state.dvYear = middle;
  const y = state.dvYear, list = all.years[y], m = all.market[y], name = Object.fromEntries(state.stocks.map((s) => [s.code, s.name]));
  const until = list.reduce((a, x) => (x.until > a ? x.until : a), ""), late = list.filter((x) => x.until !== until).length;
  const idMonth = (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("id-ID", { month: "long", year: "numeric", timeZone: "UTC" });
  const order = (sign) => (a, b) => sign * (a.z - b.z);
  const row = (x) => `<li><a href="#/${x.code}"><div class="o-head"><span><b>${x.code}</b> <small>${esc(name[x.code])}</small></span><b class="${x.z < 0 ? "low" : "high"}">z ${n2(x.z, 1)}</b></div>
    <div class="o-foot"><span>${PATTERN[x.pattern][0]}</span><span>${x.gap < 0 ? `${pct(-x.gap, 0)} di bawah` : `${pct(x.gap, 0)} di atas`} harga yang diharapkan</span></div>
    <div class="o-foot"><span>Harga ${signed(x.price1 / x.price0 - 1, 0)}, dari ${rp(Math.round(x.price0))} ke ${rp(x.price1)}</span></div>
    <div class="o-foot"><span>${Object.keys(RESULT).filter((k) => x.trend[k]).map((k) => `${{ revenue: "Pendapatan", ebitda: "EBITDA", ni: "Laba" }[k]} ${has(x.trend[k][2]) ? signed(x.trend[k][2] - 1, 0) : x.trend[k][0] === "down" ? "rugi/turun" : DASH}`).join(", ")}${x.until !== until ? ` (sampai ${idMonth(x.until)})` : ""}</span></div></a></li>`;
  const block = (title, text, rows, closed) => { const body = rows.length ? `<ul class="odd-list">${rows.map(row).join("")}</ul>` : `<p class="hint none">Tidak ada saat ini.</p>`;
    return closed ? `<details class="odd-block panel"><summary><h2>${title}</h2><b>${rows.length}</b></summary><p class="hint">${text}</p>${body}</details>` : `<section class="odd-block panel"><div class="h-row"><h2>${title}</h2><b class="total">${rows.length}</b></div><p class="hint">${text}</p>${body}</section>`; };
  const quiet = list.filter((x) => x.signal === "none"), fell = ["profit_up", "below_ebitda", "holding", "lagging"];
  el.innerHTML = `<h1 class="o-title">Apakah harga bergerak searah dengan kinerja?</h1>
    <p class="o-intro">Kalau pasar menilai perusahaan sama seperti dulu, harganya seharusnya tumbuh secepat kinerja per sahamnya. Daftar ini menunjukkan saham yang menyimpang, setelah disesuaikan dengan pergerakan pasar.</p>
    <label class="dv-start">Titik awal <select id="dv-year">${years.map((v) => `<option value="${v}"${v === y ? " selected" : ""}>Laporan ${v}</option>`).join("")}</select></label>
    <p class="dv-say"><b>Titik akhirnya selalu laporan terbaru:</b> kinerja 12 bulan sampai ${idMonth(until)} dan harga ${date(state.meta.market_date)}.${late ? ` ${late} saham memakai laporan yang lebih lama, dan ditandai.` : ""} Titik awalnya laporan ${y}, dengan harga saat laporan itu terbit (sekitar akhir Maret ${+y + 1}). Kinerja dihitung per saham.</p>
    <p class="hint">Sejak laporan ${y}, saham pada umumnya kini dihargai ${m.factor < 1 ? `${pct(1 - m.factor, 0)} lebih murah` : `${pct(m.factor - 1, 0)} lebih mahal`} untuk kinerja yang sama (median ${m.stocks} saham). Perubahan itu sudah dikeluarkan dari hitungan.</p>
    ${trackNote("behind")}
    <div class="odd-grid">${block("Harga tertinggal dari kinerja", "Harga di bawah yang diharapkan, melewati gerak wajar, dan minimal dua ukuran kinerja sepakat.", list.filter((x) => x.signal === "behind").sort(order(1)))}
      <div>${block("Harga mendahului kinerja", "Harga di atas yang diharapkan, melewati gerak wajar, dan minimal dua ukuran kinerja sepakat.", list.filter((x) => x.signal === "ahead").sort(order(-1)))}
      ${block("Kinerja naik atau bertahan, harga tidak ikut", "Arahnya berlawanan, tetapi selisihnya masih dalam gerak wajar atau datanya belum cukup.", quiet.filter((x) => fell.includes(x.pattern)).sort(order(1)), true)}
      ${block("Laba turun, harga naik", "Arahnya berlawanan, tetapi selisihnya masih dalam gerak wajar atau datanya belum cukup.", quiet.filter((x) => x.pattern === "price_only").sort(order(-1)), true)}</div></div>
    <div class="dv-foot"><button type="button" id="dv-all">Unduh semua saham (CSV)</button><p class="hint">Isinya termasuk rasio tiap saham, jadi faktor pasar M bisa dihitung ulang: mediannya adalah ${n2(m.factor, 3)}.</p></div>`;
  $("#dv-year").onchange = (e) => { state.dvYear = e.target.value; renderDivergence(); };
  $("#dv-all").onclick = () => saveCSV(`divergensi-sejak-${y}.csv`, [["Kode", "Tanggal awal", "Harga awal", "Lama (tahun)", "G gabungan", "Harga teoretis", "Harga sekarang", "Rasio (sekarang / teoretis)", "M pasar", "Beta", "Harga diharapkan", "Selisih", "Volatilitas", "z", "Hasil", "Pola"],
    ...[...list].sort((a, b) => a.code.localeCompare(b.code)).map((x) => [x.code, x.date0, x.price0, x.years, x.growth, x.theory, x.price1, x.ratio, m.factor, x.beta, x.expected, x.gap, x.vol, x.z, signalText(x), PATTERN[x.pattern][0]])]);
}

/* ================= Cash test: is the profit backed by money that outsiders can confirm? ================= */
const CASH_LABEL = { backed: ["Laba didukung kas", "good", "✓"], look: ["Ada yang perlu dijelaskan", "fair", "!"], off: ["Laba kurang didukung kas", "bad", "✕"], unknown: ["Data belum cukup", "none", "–"] };
const CHECK_ICON = { ok: ["yes", "✓"], look: ["maybe", "!"], off: ["no", "✕"] };

/** [question, answer, why it matters, ordinary explanations for a warning] */
function cashRows(s, t) {
  const c = t.checks, span = `${t.from}–${t.to}`, d = (v) => `${nf(v, 0)} hari`;
  return [
    ["customers", "Apakah penjualan benar-benar dibayar pelanggan?", c.customers.toll ? "Tidak dinilai: perusahaan jalan tol mencatat pembangunan jalan sebagai pendapatan, padahal tidak ada kas dari pelanggan."
      : has(c.customers.ratio) ? `Dari setiap Rp 100 penjualan, Rp ${nf(c.customers.ratio * 100, 0)} diterima tunai.` : "Penerimaan dari pelanggan tidak dilaporkan terpisah.",
    "Penjualan fiktif tidak menghasilkan uang masuk. Angka 95 atau lebih wajar; di atas 100 biasanya karena PPN atau uang muka.", "Bisa wajar kalau penjualan tumbuh cepat atau pelanggannya membayar bertahap."],
    ["profit", "Apakah laba berubah menjadi kas?", !has(c.profit.profit) ? "Labanya tidak lengkap." : c.profit.profit <= 0 ? `Total ${span} rugi ${big(-c.profit.profit)}, dan kas operasinya ${c.profit.cash > 0 ? "tetap positif" : "negatif"}: ${big(c.profit.cash)}.`
      : `Laba ${big(c.profit.profit)}, kas operasi ${big(c.profit.cash)}, atau ${pct(c.profit.ratio, 0)} dari laba.`,
    "Kas operasi biasanya lebih besar dari laba, karena penyusutan mengurangi laba tetapi tidak memakai kas. Bunga sudah dikurangkan.", s.model === "property" ? "Untuk properti, pembelian tanah dihitung sebagai kas keluar, jadi angka rendah belum tentu buruk." : "Sering karena untung investasi atau penilaian ulang, atau modal kerja membesar saat usaha tumbuh. Sewa toko dan menara tidak terlihat di sini."],
    ["dividends", "Dari mana dividen dibayar?", c.dividends.paid > 0 ? `Dividen ${big(c.dividends.paid)}, sedangkan kas setelah belanja modal ${big(c.dividends.free)}.` : `Tidak ada dividen. Kas setelah belanja modal ${big(c.dividends.free)}.`,
    "Dividen paling sulit dipalsukan karena uangnya sampai ke pemegang saham. Yang sehat dibayar dari kas usaha sendiri, bukan dari utang.", "Wajar kalau perusahaan sedang membangun besar-besaran, asalkan tidak berlangsung terus."],
    ["tax", "Apakah pajaknya sepadan dengan labanya?", has(c.tax.ratio) ? (c.tax.ratio >= 0 ? `Pajak yang dibayar tunai ${pct(c.tax.ratio, 0)} dari laba sebelum pajak.` : "Pengembalian pajak lebih besar dari yang dibayar.") : "Pembayaran pajaknya tidak dilaporkan terpisah, atau perusahaan rugi.",
    "Jarang ada yang mau membayar pajak atas laba palsu. Tarif umumnya 19–22%; di bawah 12% perlu dijelaskan.", "Bisa karena tax holiday, pajak final, untung investasi, rugi tahun lalu, atau Yahoo menggabungkan pengembalian pajak di angka ini."],
    ["interest", "Apakah kasnya menghasilkan bunga?", has(c.interest.ratio) ? `Bunga yang diterima ${pct(c.interest.ratio)} setahun dari rata-rata kas. Kasnya ${pct(c.interest.share, 0)} dari aset.` : c.interest.share < 0.05 ? "Tidak dinilai: kasnya di bawah 5% dari aset." : "Bunga yang diterima tidak dilaporkan terpisah.",
    "Kas yang benar-benar ada di bank menghasilkan bunga. Bunga di bawah 1% bisa berarti kasnya tidak selalu ada sepanjang tahun.", "Bisa karena kasnya baru masuk di akhir tahun, atau disimpan di giro."],
    ["working", "Apakah piutang dan persediaan menumpuk?", [c.working.receivables && `Piutang ${d(c.working.receivables[0])} menjadi ${d(c.working.receivables[1])} penjualan`, c.working.stock && `persediaan ${d(c.working.stock[0])} menjadi ${d(c.working.stock[1])}`].filter(Boolean).join(", ").replace(/^p/, "P").replace(/$/, ".").replace(/^\.$/, "Datanya tidak lengkap."),
    "Kalau penjualan dipaksakan, piutang naik lebih cepat dari penjualan. Persediaan yang menumpuk bisa berarti barang tidak laku.", "Bisa karena akuisisi, proyek baru, atau pelanggan besar yang membayar lebih lama."],
    ["hard", "Berapa nilai buku tanpa aset yang sulit dicek?", has(c.hard.hard) ? `${rp(Math.round(c.hard.hard))} per saham, dari ${rp(Math.round(c.hard.book))} yang dilaporkan.${c.hard.hard > 0 ? ` Harga sekarang ${times(s.price / c.hard.hard, 2)} nilai itu.` : ""}` : "Modalnya negatif atau tidak lengkap.",
    `Dikurangi goodwill dan aset tak berwujud, piutang lain-lain, dan pajak tangguhan.${has(c.hard.hard) ? ` Per saham: ${rp(Math.round(c.hard.intangibles))}, ${rp(Math.round(c.hard.other_receivables))}, dan ${rp(Math.round(c.hard.deferred_tax))}.` : ""}`, "Izin frekuensi, konsesi jalan tol, dan merek bisa benar-benar bernilai, jadi ini hitungan yang paling hati-hati."],
  ];
}

function cashPanel(s, t) {
  const el = $("#cash");
  if (!el) return;
  if (!t) {
    el.innerHTML = `<h2>Uji kas</h2><p class="hint">${s.model === "bank" ? "Tidak berlaku untuk bank dan asuransi, karena uang adalah barang dagangannya: kas naik turun mengikuti simpanan dan kredit. Untuk bank, periksa kredit macet, cadangan kerugian, dan rasio modalnya di laporan resmi." : "Laporan arus kasnya belum lengkap."}</p>`;
    return;
  }
  const [label, tone, icon] = CASH_LABEL[t.label], sum = (k) => t.years.reduce((a, y) => a + y[k], 0), n = t.count;
  const row = (name, y, cls = "") => `<tr class="${cls}"><th scope="row">${name}</th>${["profit", "cash", "free", "paid"].map((k) => `<td class="${y[k] < 0 ? "down" : ""}">${big(y[k], "")}</td>`).join("")}</tr>`;
  el.innerHTML = `<div class="h-row"><h2>Uji kas</h2><span class="badge ${tone}"><i aria-hidden="true">${icon}</i>${label}</span></div>
    <p class="dv-say">Laba bisa diatur lewat perkiraan. Uang yang masuk dan keluar punya catatan di pihak lain: pelanggan, kantor pajak, bank, dan pemegang saham. ${n.ok} dari ${n.of} pemeriksaan cocok.</p>
    <div class="table-scroll"><table class="band-table cash-table"><thead><tr><th>Tahun</th><th>Laba</th><th>Kas operasi</th><th>Sisa kas</th><th>Dividen</th></tr></thead>
      <tbody>${t.years.map((y) => row(y.year, y)).join("")}${row("Total", { profit: sum("profit"), cash: sum("cash"), free: sum("free"), paid: sum("paid") }, "strong")}</tbody></table></div>
    <p class="hint">Sisa kas = kas operasi dikurangi belanja modal. Laba termasuk bagian pemegang saham minoritas.${s.currency_note ? " Laporan dolar dihitung dengan kurs hari ini." : ""}</p>
    <div class="rows cash-rows">${cashRows(s, t).map(([k, q, answer, why, other]) => { const st = t.checks[k].status, [cls, mark] = CHECK_ICON[st] || ["na", "–"];
      return `<details><summary><span class="cash-q ${cls}"><i aria-label="${{ ok: "cocok", look: "perlu dijelaskan", off: "tidak cocok" }[st] || "tidak dinilai"}">${mark}</i><span><b>${q}</b><small>${answer}</small></span></span></summary><p>${why}</p>${st === "look" || st === "off" ? `<p>${other}</p>` : ""}</details>`; }).join("")}</div>
    <p class="warn"><b>Tanda peringatan bukan bukti manipulasi.</b> Ini daftar hal yang perlu ditanyakan atau dicari di catatan laporan keuangan. Sebaliknya, lolos semua juga bukan jaminan. Ujinya belum dites sebagai sinyal beli atau jual. Sumber: arus kas dan neraca dari Yahoo Finance.</p>`;
}

/* ================= Worth a serious look? Five questions, the reasons, and what would change the answer ================= */
const VERDICT = {
  study: ["Layak dikaji serius", "good", "✓", "Untungnya nyata, cukup besar, harganya masuk akal, dan kinerjanya masih bertahan."],
  falling: ["Bagus dan murah, tapi sedang turun", "fair", "!", "Empat syarat utamanya lolos, tetapi laba terbarunya melemah. Cari tahu dulu apakah turunnya sementara."],
  pricey: ["Bisnis bagus, harga belum murah", "fair", "!", "Perusahaannya memenuhi syarat, tetapi harganya belum memberi imbalan yang cukup."],
  reason: ["Murah, tapi ada kelemahan", "fair", "!", "Harganya murah, tetapi untungnya kurang besar atau keuangannya kurang kuat. Murahnya bisa beralasan."],
  no: ["Belum cukup alasan", "none", "–", "Untungnya nyata, tetapi harga dan kualitasnya belum memenuhi syarat."],
  unproven: ["Untungnya belum terbukti", "bad", "✕", "Labanya belum terlihat sebagai uang tunai, jadi murah atau mahalnya belum ada artinya."],
  unknown: ["Data belum cukup", "none", "–", "Datanya belum lengkap untuk menjawab."],
};

function decisionRows(s) {
  const q = s.decision.q, bank = s.model === "bank", r = q.real, p = q.price, g = q.strong, t = q.trend;
  const quarter = has(t.quarter) ? ` Laba kuartal terakhir ${signed(t.quarter, 0)} dari setahun sebelumnya.` : "";
  return [
    [r, "Benar-benar untung?", r.ok === null ? "Arus kasnya belum lengkap." : bank ? `Total laba ${r.years} tahun ${big(r.profit)}.${has(r.npl) ? ` Kredit macet ${pct(r.npl / 100)}.` : ""}`
      : r.profit <= 0 ? `Dalam ${r.years} tahun totalnya rugi ${big(-r.profit)}.` : `Dalam ${r.years} tahun: laba ${big(r.profit)}, kas operasi ${big(r.cash)}, sisa kas setelah belanja modal ${big(r.free)}.`,
    bank ? "Syarat: laba tiap tahun dan kredit macet paling tinggi 5%. Kas bank tidak bisa diuji seperti perusahaan biasa." : "Syarat: total laba positif, kas operasi minimal 70% dari laba, dan masih ada sisa kas setelah belanja modal. Cicilan sewa toko atau menara belum dikurangkan."],
    [q.enough, "Untungnya cukup besar?", has(q.enough.roe) ? `Tiap Rp 100 modal menghasilkan Rp ${nf(q.enough.roe * 100, 1)} setahun. Imbalan yang wajar untuk risikonya Rp ${nf(q.enough.cost * 100, 1)}.` : "Modalnya pernah negatif.",
      "Syarat: ROE rata-rata 3 tahun di atas biaya modal. Kalau di bawahnya, perusahaan untung tetapi kalah dari imbalan yang sepadan dengan risikonya. ROE bisa terlihat tinggi kalau modalnya kecil atau ada untung sekali jadi."],
    [p, "Harganya masuk akal?", `Laba setara ${pct(p.earnings)} dari harga, sedangkan obligasi negara ${pct(p.bond)}.${has(p.free) ? ` Sisa kas rata-rata setara ${pct(p.free)} dari harga.` : ""}`,
      `Syarat: laba dibagi harga di atas bunga obligasi negara 10 tahun${bank ? "" : ", dan sisa kas minimal 5% dari harga"}. Dipakai laba yang lebih rendah antara tahun lalu dan 12 bulan terakhir. Perusahaan yang tumbuh sangat cepat bisa gagal di sini walaupun bagus.`],
    [g, "Tahan kalau kondisi buruk?", bank ? (has(g.equity) ? `Modalnya ${pct(g.equity, 0)} dari aset.` : "Datanya belum lengkap.") : g.net_cash ? "Kasnya lebih besar dari utangnya." : has(g.ratio) ? `Utang bersih ${nf(g.ratio, 1)} kali EBITDA setahun.` : "EBITDA-nya tidak diketahui atau negatif.",
      bank ? "Syarat: modal minimal 10% dari aset." : "Syarat: utang bersih di bawah 2,5 kali EBITDA, atau punya kas bersih."],
    [t, "Kinerjanya masih bertahan?", `${has(t.change) ? `Laba ${t.since === s.financials.years.at(-1) ? "12 bulan terakhir" : `${s.financials.years.at(-1)}`} ${signed(t.change, 0)} dibanding ${t.since}.` : "Perubahan labanya tidak bisa dihitung."}${quarter}`,
      "Syarat: laba tidak turun lebih dari 5%, dan laba kuartal terakhir tidak turun lebih dari 30%."],
  ];
}

function decisionTrack() {
  const list = state.meta.divergence?.decision || [];
  if (!list.length) return "";
  const cell = (x) => (x ? `<td>${signed(x.median, 0)}</td>` : `<td>${DASH}</td>`), won = list.filter((x) => x.pass && x.pass.beat > 0.55).length;
  return `<details class="as-table"><summary>Apakah saringan ini pernah berhasil?</summary><div class="table-scroll"><table class="band-table"><thead><tr><th>Mulai April</th><th>Lolos</th><th>Tidak lolos</th><th>Lolos menang</th></tr></thead>
    <tbody>${list.map((x) => `<tr><th scope="row">${x.from.slice(0, 4)}</th>${cell(x.pass)}${cell(x.rest)}<td>${x.pass ? pct(x.pass.beat, 0) : DASH}</td></tr>`).join("")}</tbody></table></div>
    <p class="hint">Imbal hasil saham di tengah (median) selama setahun, termasuk dividen, untuk yang lolos empat syarat pertama. Periode terakhir sampai ${date(list.at(-1).to)}. "Lolos menang" = bagian yang mengalahkan saham pada umumnya; kebetulan saja 50%. Saringan ini unggul di ${won} dari ${list.length} periode. Bukti ini tipis: hanya ${list.length} periode, memakai daftar saham sekarang, dan sekitar 20 saham tiap periode.</p></details>`;
}

function decisionPanel(s) {
  const d = s.decision;
  if (!d) return "";
  const [label, tone, icon, text] = VERDICT[d.verdict], q = d.q, limit = q.price.limit, dear = has(limit) && s.price > limit, change = [];
  if (has(limit) && d.verdict !== "unproven") change.push(dear ? `Harga turun ke sekitar <b>${rp(Math.floor(limit))}</b> atau labanya naik: syarat harga jadi lolos.` : `Harga naik di atas <b>${rp(Math.floor(limit))}</b> tanpa kenaikan laba: tidak lagi tergolong murah.`);
  if (d.verdict === "unproven" && s.model !== "bank") change.push("Kas operasi menyusul laba dan ada sisa kas setelah belanja modal.");
  if (q.trend.ok === false) change.push("Laba kuartal berikutnya pulih, atau justru turun lagi.");
  else change.push("Laba kuartal berikutnya turun lebih dari 30%.");
  if (s.model === "cyclical") change.push("Harga komoditasnya berbalik. Rata-rata kasnya termasuk 2022, saat harga banyak komoditas sangat tinggi, jadi bisa terlihat terlalu bagus.");
  if (s.hsc) change.push(`Kepemilikannya sangat terkonsentrasi (${pct(s.hsc.share / 100, 0)}, daftar HSC BEI). Harganya bisa tidak mencerminkan nilai perusahaan.`);
  const mark = { true: ["yes", "✓", "ya"], false: ["no", "✕", "tidak"], null: ["na", "–", "tidak diketahui"] };
  return `<section class="panel wide decision" id="decision" lang="id"><div class="h-row"><h2>Layak dibeli?</h2><span class="badge ${tone}"><i aria-hidden="true">${icon}</i>${label}</span></div>
    <p class="dv-say">${text}</p>
    <div class="rows cash-rows">${decisionRows(s).map(([x, title, answer, why]) => { const [cls, sign, say] = mark[String(x.ok)];
      return `<details><summary><span class="cash-q ${cls}"><i aria-label="${say}">${sign}</i><span><b>${title}</b><small>${answer}</small></span></span></summary><p>${why}</p></details>`; }).join("")}</div>
    <h3 class="dv-title">Yang bisa mengubah jawaban ini</h3><ul class="change">${change.map((x) => `<li>${x}</li>`).join("")}</ul>
    ${s.news ? `<p class="hint">Baca juga catatan berita di bawah sebelum menyimpulkan.</p>` : ""}
    ${decisionTrack()}
    <p class="warn"><b>Ini saringan, bukan saran beli.</b> Aplikasi tidak tahu tujuan, jangka waktu, dan batas rugimu. Rumusnya juga tidak menilai manajemen, persaingan, atau berita.</p></section>`;
}

function renderDecision() {
  const el = $("#layak"), group = (v) => state.stocks.filter((s) => s.decision?.verdict === v);
  const cheap = (a, b) => (b.decision.q.price.earnings || 0) - (a.decision.q.price.earnings || 0);
  const row = (s) => { const q = s.decision.q, fails = [["real", "untung nyata"], ["enough", "untung cukup"], ["price", "harga"], ["strong", "ketahanan"], ["trend", "kinerja terbaru"]].filter(([k]) => q[k].ok === false).map(([, n]) => n);
    return `<li><a href="#/${s.code}"><div class="o-head"><span><b>${s.code}</b> <small>${esc(s.name)}</small></span><b>${rp(s.price)}</b></div>
      <div class="o-foot"><span>Laba ${pct(q.price.earnings)} dari harga${has(q.price.free) ? `, sisa kas ${pct(q.price.free)}` : ""}</span>${has(q.enough.roe) ? `<span>ROE ${pct(q.enough.roe, 0)}</span>` : ""}</div>
      ${fails.length ? `<div class="o-foot"><span>Belum lolos: ${fails.join(", ")}</span></div>` : ""}${s.hsc ? `<div class="o-foot"><span>Kepemilikan sangat terkonsentrasi (HSC)</span></div>` : ""}</a></li>`; };
  const block = (v, open) => { const list = group(v).sort(cheap); return list.length ? `<details class="odd-block panel" ${open ? "open" : ""}><summary><h2>${VERDICT[v][0]}</h2><b>${list.length}</b></summary><p class="hint">${VERDICT[v][3]}</p><ul class="odd-list">${list.map(row).join("")}</ul></details>` : ""; };
  el.innerHTML = `<h1 class="o-title">Mana yang layak dikaji?</h1>
    <p class="o-intro">Lima pertanyaan, berurutan: benar-benar untung, untungnya cukup, harganya masuk akal, tahan kondisi buruk, dan kinerjanya bertahan. Ketuk saham untuk melihat angkanya.</p>
    ${decisionTrack()}
    <p class="warn"><b>Ini saringan, bukan saran beli.</b> Gunakan untuk memilih apa yang dipelajari dulu.</p>
    <div class="odd-grid"><div>${block("study", true)}${block("falling")}${block("pricey")}</div><div>${block("reason")}${block("no")}${block("unproven")}${block("unknown")}</div></div>`;
}

/* ================= 9. Start-up and navigation ================= */
function route() {
  if (!state.meta) return;
  const code = decodeURIComponent(location.hash.replace(/^#\/?/, "")).toUpperCase();
  const stock = state.stocks.find((s) => s.code === code);
  const wasList = $("#detail").hidden;
  const view = code === "" ? "odd" : code === "DIVERGENSI" ? "divergence" : code === "LAYAK" ? "decision" : "all";   // unknown codes open the full list
  const all = view === "all";
  document.querySelectorAll(".views a").forEach((a) => {
    const on = !stock && a.dataset.view === view;
    on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  });
  if (stock) {
    if (wasList) state.listScroll = scrollY;
    $("#screener").hidden = $("#odd").hidden = $("#divergence").hidden = $("#layak").hidden = true;
    $("#detail").hidden = false; // visible before drawing, so the charts can measure themselves
    renderDetail(stock);
    document.title = `${stock.code}: ${rp(stock.price)}, fair value ${rp(stock.valuation.fair_value)}`;
    scrollTo(0, 0);
  } else {
    const list = { all: "#/all", odd: "#/", divergence: "#/divergensi", decision: "#/layak" }[view];
    if (list !== state.list) state.listScroll = 0;
    state.list = list;
    $("#detail").hidden = true;
    $("#screener").hidden = !all;
    $("#odd").hidden = view !== "odd";
    $("#divergence").hidden = view !== "divergence";
    $("#layak").hidden = view !== "decision";
    ({ all: renderScreener, odd: renderOdd, divergence: renderDivergence, decision: renderDecision })[view]();
    document.title = "Nilai Wajar: Indonesian stock research";
    scrollTo(0, wasList ? 0 : state.listScroll);
  }
  placeNotice();
}

function start() {
  loadPrefs();
  addEventListener("hashchange", route);
  $("#updated").onclick = load;
  $("#search").oninput = (e) => { state.query = e.target.value; renderScreener(); };
  $("#search").onkeydown = (e) => {
    const rows = visibleStocks();
    if (e.key === "Enter" && rows.length === 1) location.hash = `#/${rows[0].code}`;
  };
  $("#tabs").onclick = (e) => {
    const b = e.target.closest("[data-tab]");
    if (b) { state.tab = b.dataset.tab; const x = $("#tabs").scrollLeft; renderScreener(); $("#tabs").scrollLeft = x; }
  };
  $("#thead").onclick = (e) => {
    const b = e.target.closest("[data-sort]");
    if (!b) return;
    const col = COLUMNS.find((c) => c.key === b.dataset.sort);
    state.helpFor = col.key;
    state.sort = state.sort.key === col.key ? { key: col.key, dir: -state.sort.dir } : { key: col.key, dir: col.text || col.low ? 1 : -1 };
    renderScreener();
    $(`[data-sort="${col.key}"]`).focus();
  };
  $("#tbody").onclick = (e) => {
    const row = e.target.closest("tr");
    if (row && !e.target.closest("a")) location.hash = `#/${row.dataset.code}`;
  };
  $("#filter-toggle").onclick = (e) => {
    const open = $("#filters").hidden;
    $("#filters").hidden = !open;
    e.currentTarget.setAttribute("aria-expanded", open);
  };
  $("#filters").onchange = renderScreener;
  $("#f-clear").onclick = () => {
    document.querySelectorAll("#filters select").forEach((s) => { s.value = ""; });
    renderScreener();
  };
  // Returning to the app after a while picks up new data without a manual refresh.
  let last = Date.now();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && Date.now() - last > 6e5) { last = Date.now(); load(); }
  });
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => { /* offline mode is optional */ });
  load();
}
document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", start) : start();
