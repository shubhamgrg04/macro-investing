"use strict";
/* Company grid: one company, ten years, one row per test from "The Art of Enduring".
   Reads data/companies.json once, then data/c/SYMBOL.json per company. No build step. */
(() => {
  const $ = (id) => document.getElementById(id);
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const VIEWS = [["week", "Week"], ["month", "Month"], ["year", "Year"]];
  const SVGNS = "http://www.w3.org/2000/svg";
  const MINUS = "−";

  const S = { index: null, rows: [], groups: [], search: [], co: null, sym: null, view: "month", sel: null, bands: [], width: 0 };
  const cache = new Map();

  // ---------- formatting ----------
  const isoDate = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(Date.UTC(y, m - 1, d || 1)); };
  const fmtDay = (s) => { const d = isoDate(s); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };
  const fmtQuarter = (q) => { const d = isoDate(q); return `${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };
  const signed = (v, dp = 1) => (v > 0 ? "+" : v < 0 ? MINUS : "") + Math.abs(v).toFixed(dp);
  const pct = (v, dp = 1) => (v < 0 ? MINUS : "") + Math.abs(v).toFixed(dp) + "%";
  const inr = (v, dp = 0) => "₹" + Number(v).toLocaleString("en-IN", { maximumFractionDigits: dp, minimumFractionDigits: dp });
  const fyOf = (d) => (d.getUTCMonth() >= 3 ? d.getUTCFullYear() + 1 : d.getUTCFullYear());
  const quarterEnd = (d) => { const m = Math.floor(d.getUTCMonth() / 3) * 3 + 2; const end = new Date(Date.UTC(d.getUTCFullYear(), m + 1, 0)); return end.toISOString().slice(0, 10); };
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function fmtValue(rid, v) {
    if (v === null || v === undefined) return "No data";
    switch (rid) {
      case "gdp": case "rel": return signed(v) + " pts";
      case "cash": return pct(v, 0);
      case "val": return v === 0 ? "Loss-making" : v.toFixed(1) + "×";
      default: return pct(v);
    }
  }
  function fmtCompact(rid, v) {
    if (v === null || v === undefined) return "";
    switch (rid) {
      case "gdp": case "rel": return Math.round(v) === 0 ? "0" : signed(v, 0);
      case "val": return v === 0 ? "loss" : Math.round(v) + "×";
      default: return (Math.round(v) < 0 ? MINUS : "") + Math.abs(Math.round(v)) + "%";
    }
  }

  // ---------- periods ----------
  function periodInfo(view, key, partial) {
    if (view === "week") {
      const d = isoDate(key);
      return { label: `Week to ${fmtDay(key)}`, fy: fyOf(d), month: d.getUTCMonth(), quarter: quarterEnd(d) };
    }
    if (view === "month") {
      const d = isoDate(key + "-01");
      return { label: `${MONTHS_LONG[d.getUTCMonth()]} ${d.getUTCFullYear()}`, fy: fyOf(d), month: d.getUTCMonth(), quarter: quarterEnd(d) };
    }
    const fy = Number(key.slice(2));
    return { label: `FY${fy} (Apr ${fy - 1} – Mar ${fy})${partial ? ", so far" : ""}`, fy, month: 3, quarter: `${fy}-03-31`, partial };
  }

  // ---------- verdicts ----------
  const PASS = {
    roc: "Clears the 15% hurdle", rev: "Clears 12%", gdp: "Grew faster than India", eps: "Clears 12%",
    dd: "Crisis ridden out", rel: "Beat the Nifty 500", cash: "Profits turned into cash", val: "At or below its usual P/E",
  };
  const FAIL = {
    roc: "Below the 15% hurdle", rev: "Below 12%", gdp: "Grew slower than India", eps: "Below 12%",
    dd: "Fell with returns below 15%", rel: "Lagged the Nifty 500", cash: "Below 70% conversion", val: "Dearer than its usual P/E",
  };
  const METRIC_OF = { roc: "roc", rev: "rev_g", gdp: "rev_g", eps: "eps_g" };

  function describe(rid, i) {
    const co = S.co, v = co.views[S.view], cells = v.rows[rid];
    const val = cells.v[i], lvl = cells.s[i];
    const per = periodInfo(S.view, v.p[i], v.partial && v.partial[i]);
    let verdict, ctx = "";
    if (lvl === null || lvl === undefined) verdict = "No data";
    else if (lvl === 0 && rid !== "dd") verdict = "Not meaningful";
    else if (lvl === 0) verdict = val !== null && val <= -20 ? "Deep fall, not judged" : "No crisis: any fall was under 20%";
    else verdict = lvl > 0 ? PASS[rid] : FAIL[rid];

    if (cells.q) {
      const qi = cells.q[i];
      const q = qi >= 0 ? co.quarters[qi] : null;
      if (q) {
        const basis = (q.basis[METRIC_OF[rid]] || q.basis.rev_g || q.basis.roc) === "S" ? "standalone" : "consolidated";
        ctx = `12 months to the ${fmtQuarter(q.q)} quarter, ${basis}, filed ${fmtDay(q.filed)}`;
        if (rid === "gdp" && q.gdp_g !== null && q.rev_g !== null) {
          ctx = `Revenue ${signed(q.rev_g)}% against India's nominal GDP ${signed(q.gdp_g)}%. ` + ctx + (q.gdp_note ? `. ${q.gdp_note}` : "");
        }
        if (rid === "eps" && q.eps_from === "pat") ctx = "Profit growth (no EPS in the filings). " + ctx;
        if (rid === "eps" && val === null && q.eps_nm) ctx = "Not meaningful: earnings a year earlier were zero or negative. " + ctx;
        if (rid === "roc" && val === null && q.roc_kind === "nm") ctx = "Not meaningful: net worth was negative. " + ctx;
        if (rid === "roc" && val !== null) {
          ctx = (q.roc_kind === "ROCE" ? "ROCE. " : co.financial ? "RoE. " :
                 "RoE: filings before late 2022 state net worth but not borrowings. ") + ctx;
        }
        if (val === null && rid === "roc" && q.roc_kind !== "nm") ctx = `Net worth was not stated in the filings around the ${fmtQuarter(q.q)} quarter.`;
      } else {
        const last = co.quarters.length ? co.quarters[co.quarters.length - 1].q : "";
        ctx = per.quarter > last ? `Results for the ${fmtQuarter(per.quarter)} quarter are not filed yet.`
                                 : "Not available from the company's NSE filings for this quarter.";
      }
    } else if (rid === "cash") {
      ctx = co.financial ? "Not meaningful for lenders." :
        val === null ? (per.fy >= fyOf(isoDate(co.asof)) ? `FY${per.fy} is not over yet.` : `No cash-flow statement filed for FY${per.fy}.`)
                     : `Operating cash flow / EBITDA for FY${per.fy}.`;
    } else if (rid === "dd") {
      const r = cells.r[i];
      ctx = val === null ? "No prices in this period." :
        `Deepest fall from the previous peak in this period.` +
        (r !== null && r !== undefined ? ` Return on capital at the time: ${pct(r)}.` : " Return on capital at the time is not known, so the fall is not judged.");
    } else if (rid === "rel") {
      ctx = val === null ? "Needs a year of prices." : "12-month price return minus the Nifty 500's, at the end of the period.";
    } else if (rid === "val") {
      ctx = val === null ? "No trailing EPS on file yet." : val === 0 ? "Trailing earnings were negative." :
        `Against a 10-year median of ${co.pe_median.toFixed(1)}× trailing earnings.`;
    }
    return { val, lvl, verdict, ctx, per };
  }

  const levelClass = (l) => (l === null || l === undefined ? "c-na" : l === 0 ? "c-0" : l > 0 ? `c-p${l}` : `c-n${-l}`);

  // ---------- search ----------
  function buildSearch() {
    S.search = S.index.companies.map(([sym, name, built, ind, n500]) => ({
      sym, name, built, ind, n500, s: sym.toLowerCase(), n: name.toLowerCase(),
    }));
    S.bySym = new Map(S.search.map((c) => [c.sym, c]));
  }

  function matches(q) {
    q = q.trim().toLowerCase();
    if (!q) return [];
    const out = [];
    for (const c of S.search) {
      let rank = -1;
      if (c.s === q) rank = 0;
      else if (c.s.startsWith(q)) rank = 1;
      else if (c.n.startsWith(q) || c.n.includes(" " + q)) rank = 2;
      else if (c.n.includes(q) || c.s.includes(q)) rank = 3;
      if (rank >= 0) out.push([rank, -c.built, -c.n500, c.sym, c]);
    }
    out.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || (a[3] < b[3] ? -1 : 1));
    return out.slice(0, 12).map((x) => x[4]);
  }

  function setupSearch() {
    const input = $("q"), list = $("q-list");
    let items = [], active = -1;
    const close = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); active = -1; };
    const paint = () => {
      list.innerHTML = items.map((c, k) => `<li role="option" id="opt-${k}" aria-selected="${k === active}" data-sym="${esc(c.sym)}">
        <span class="sym">${esc(c.sym)}</span><span class="nm">${esc(c.name)}</span>
        <span class="tag ${c.built ? "" : "later"}">${c.built ? "grid ready" : "not fetched yet"}</span></li>`).join("");
      if (active >= 0) input.setAttribute("aria-activedescendant", `opt-${active}`);
    };
    const choose = (sym) => { close(); input.value = ""; go(sym); };
    input.addEventListener("input", () => {
      items = matches(input.value); active = items.length ? 0 : -1;
      if (!items.length) { close(); return; }
      paint(); list.hidden = false; input.setAttribute("aria-expanded", "true");
    });
    input.addEventListener("keydown", (e) => {
      if (list.hidden) { if (e.key === "Enter" && input.value.trim()) { const m = matches(input.value); if (m.length) choose(m[0].sym); } return; }
      if (e.key === "ArrowDown") { active = Math.min(items.length - 1, active + 1); paint(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { active = Math.max(0, active - 1); paint(); e.preventDefault(); }
      else if (e.key === "Enter" && active >= 0) { choose(items[active].sym); e.preventDefault(); }
      else if (e.key === "Escape") close();
    });
    list.addEventListener("mousedown", (e) => { const li = e.target.closest("li"); if (li) { e.preventDefault(); choose(li.dataset.sym); } });
    input.addEventListener("blur", () => setTimeout(close, 120));
  }

  function renderQuick() {
    const five = S.index.book_five.map((s) => S.bySym.get(s)).filter(Boolean);
    const built = S.search.filter((c) => c.built && !S.index.book_five.includes(c.sym));
    let html = `<span>The book's five:</span>` + five.map((c) =>
      `<button type="button" class="chip" data-sym="${esc(c.sym)}">${esc(shortName(c.name))}</button>`).join("");
    if (built.length && built.length <= 24) {
      html += `<span>Also ready:</span>` + built.map((c) =>
        `<button type="button" class="chip" data-sym="${esc(c.sym)}">${esc(shortName(c.name))}</button>`).join("");
    } else if (built.length) {
      html += `<span>${built.length} more companies are ready to search.</span>`;
    }
    $("quick").innerHTML = html;
    $("quick").addEventListener("click", (e) => { const b = e.target.closest("button[data-sym]"); if (b) go(b.dataset.sym); });
  }
  const shortName = (n) => n.replace(/\s+(Limited|Ltd\.?)$/i, "").replace(/^The\s+/i, "");

  // ---------- routing ----------
  function go(sym, view) {
    location.hash = encodeURIComponent(sym) + "/" + (view || S.view);
  }

  async function route() {
    const [rawSym, view] = decodeURIComponent(location.hash.slice(1)).split("/");
    if (view && VIEWS.some(([v]) => v === view)) S.view = view;
    let sym = (rawSym || "").toUpperCase();
    if (!sym) {
      const first = S.index.book_five.find((s) => S.bySym.get(s)?.built) || S.search.find((c) => c.built)?.sym;
      if (!first) { showStatus("No company grids are built yet. Run <code>python3 -m enduring.update</code> from the project folder."); return; }
      sym = first;
    }
    paintViewSeg();
    document.querySelectorAll("#quick .chip").forEach((b) => b.setAttribute("aria-current", String(b.dataset.sym === sym)));
    if (sym === S.sym && S.co) { S.sel = null; renderGrid(); renderDetail(); return; }
    await openCompany(sym);
  }

  function showStatus(html, busy) {
    const el = $("status");
    el.innerHTML = html; el.hidden = !html; el.classList.toggle("busy", !!busy);
  }

  async function openCompany(sym) {
    const known = S.bySym.get(sym);
    if (!known) { $("company").hidden = true; showStatus(`<strong>${esc(sym)}</strong> is not in NSE's list of listed equities.`); return; }
    S.sym = sym;
    let data = cache.get(sym);
    if (!data) {
      const slow = setTimeout(() => showStatus(`Fetching ten years of ${esc(shortName(known.name))}'s filings from NSE. The first time takes up to a minute.`, true), 600);
      try {
        const res = await fetch(`data/c/${encodeURIComponent(sym)}.json`, { cache: "no-cache" });
        if (res.ok) data = await res.json();
        else {
          const msg = res.status === 404 ? "" : (await res.text()).slice(0, 300);
          clearTimeout(slow);
          if (S.sym !== sym) return;
          $("company").hidden = true;
          showStatus(`The grid for <strong>${esc(known.name)}</strong> (${esc(sym)}) has not been built yet.` +
            (msg ? ` The server said: ${esc(msg)}` : "") +
            ` From the project folder, run <code>python3 -m enduring.update ${esc(sym)}</code>, ` +
            `or browse with <code>python3 -m enduring.serve</code>, which builds any company the first time you open it.`);
          return;
        }
      } catch (e) {
        clearTimeout(slow);
        showStatus(`Could not load ${esc(sym)}: ${esc(e.message)}`);
        return;
      }
      clearTimeout(slow);
      cache.set(sym, data);
      if (!known.built) { known.built = 1; }
    }
    if (S.sym !== sym) return;
    showStatus("");
    S.co = data; S.sel = null;
    renderCompany();
  }

  // ---------- company header and scorecard ----------
  function renderCompany() {
    const co = S.co, sm = co.summary;
    $("company").hidden = false;
    document.title = `${shortName(co.name)} · Company grid`;
    $("co-name").textContent = co.name;
    const listed = co.listed ? `listed on NSE since ${isoDate(co.listed).getUTCFullYear()}` : "";
    $("co-meta").textContent = [co.symbol, co.industry, listed, co.financial ? "financial company: return on capital is RoE" : ""].filter(Boolean).join(" · ");
    const stats = [
      ["P/E", co.pe ? `${co.pe.toFixed(1)}× <small>median ${co.pe_median ? co.pe_median.toFixed(1) + "×" : "n/a"}</small>` : "n/a"],
      ["From peak", pct(co.drawdown)],
      [`${Math.round(sm.years)}-year price growth`, sm.price_cagr === null ? "n/a" :
        `${pct(sm.price_cagr)} <small>a year; Nifty 500 ${sm.bench_cagr === null ? "n/a" : pct(sm.bench_cagr)}</small>`],
      ["Worst fall", `${pct(sm.max_drawdown)} <small>${fmtDay(sm.max_drawdown_on)}</small>`],
    ];
    $("co-stats").innerHTML = stats.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("");

    $("checks").innerHTML = sm.checks.map((c) => {
      // every year with data passed, but some years have none: not proven either way
      const cls = c.detail === "no data" ? "none" : !c.pass ? "fail" : c.complete === false ? "none" : "pass";
      const mark = cls === "pass" ? "✓" : cls === "fail" ? "✗" : "?";
      const word = cls === "pass" ? "Passes" : cls === "fail" ? "Misses" : c.detail === "no data" ? "Not enough data" : "Not proven: years missing";
      return `<li class="check ${cls}"><span class="mark" aria-hidden="true">${mark}</span>
        <span class="lbl">${esc(c.label)}</span><span class="det"><span class="visually-hidden">${word}: </span>${esc(c.detail)}</span></li>`;
    }).join("");
    const fys = sm.fys.length ? `${sm.fys[0]} to ${sm.fys[sm.fys.length - 1]}` : "";
    $("sc-note").textContent = `Each test uses fiscal-year-end trailing figures, ${fys}. Growth rates are compound annual rates on one reporting basis end to end.` +
      (co.financial ? " As a financial company, return on capital is return on equity and cash conversion is not shown." : "");
    $("asof").textContent = `Prices to ${fmtDay(co.asof)} · built ${fmtDay(co.built)}`;
    PriceChart.show(co);
    renderGrid();
    renderDetail();
  }

  // ---------- grid ----------
  function visibleRows() {
    return S.rows.filter((r) => !(r.applies === "nonfin" && S.co.financial));
  }

  function svg(tag, attrs, parent) {
    const el = document.createElementNS(SVGNS, tag);
    for (const k in attrs) el.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(el);
    return el;
  }

  function layout(n, avail, view, periods) {
    if (view === "year") {
      return { bands: [[0, n]], pitch: Math.max(30, Math.min(88, Math.floor(avail / n))), rowH: 28, gapX: 3, gapY: 3 };
    }
    const cfg = view === "week" ? { unit: 53, min: 8, max: 15, rowH: 14 } : { unit: 12, min: 15, max: 30, rowH: 19 };
    const fys = [];
    periods.forEach((p, i) => { if (!fys.length || fys[fys.length - 1].fy !== p.fy) fys.push({ fy: p.fy, from: i, to: i + 1 }); else fys[fys.length - 1].to = i + 1; });
    const cap = Math.max(4, Math.floor(avail / cfg.min));   // columns a band can hold
    const bands = [];
    if (cap < cfg.unit) {
      // narrow screen: a fiscal year does not fit, so cut the timeline into equal runs
      for (let i = n; i > 0; i -= cap) bands.unshift([Math.max(0, i - cap), i]);
    } else {
      // whole fiscal years per band, packed from the latest backwards
      let end = fys.length;
      while (end > 0) {
        let start = end - 1, cols = fys[start].to - fys[start].from;
        while (start > 0 && cols + fys[start - 1].to - fys[start - 1].from <= cap) {
          start -= 1; cols += fys[start].to - fys[start].from;
        }
        bands.unshift([fys[start].from, fys[end - 1].to]);
        end = start;
      }
    }
    const widest = Math.max(...bands.map(([a, b]) => b - a));
    const pitch = Math.max(cfg.min, Math.min(cfg.max, Math.floor(avail / widest)));
    return { bands, pitch, rowH: cfg.rowH, gapX: 2, gapY: 2 };
  }

  function renderGrid() {
    const host = $("grid");
    const co = S.co, v = co.views[S.view];
    const rows = visibleRows();
    const width = host.clientWidth - 32;
    S.width = host.clientWidth;
    const narrow = width < 560;
    const LW = narrow ? 84 : 196;
    const avail = Math.max(120, width - LW);
    const periods = v.p.map((key, i) => periodInfo(S.view, key, v.partial && v.partial[i]));
    const L = layout(v.p.length, avail, S.view, periods);
    const showText = S.view === "year" && L.pitch >= 44;
    host.innerHTML = "";
    S.bands = [];

    L.bands.forEach(([from, to], bi) => {
      const head = S.view === "month" && L.pitch >= 17 ? 30 : 18;
      const groupHead = bi === 0 && !narrow ? 16 : 0;
      let y = head;
      const rowY = {};
      let lastGroup = null;
      for (const r of rows) {
        if (r.group !== lastGroup) {
          if (lastGroup !== null) y += 8;
          if (groupHead) y += groupHead;
          lastGroup = r.group;
        }
        rowY[r.id] = y;
        y += L.rowH;
      }
      const h = y + 2, w = LW + (to - from) * L.pitch;
      const s = svg("svg", { class: "band", width: w, height: h, viewBox: `0 0 ${w} ${h}`, "aria-hidden": "true" }, host);
      if (bi === 0) {
        const defs = svg("defs", {}, s);
        const pat = svg("pattern", { id: "hatch", width: 4, height: 4, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
        svg("rect", { class: "hatch-bg", width: 4, height: 4 }, pat);
        svg("line", { class: "hatch-line", x1: 0, y1: 0, x2: 0, y2: 4 }, pat);
      }
      // group labels (first band) and row labels
      lastGroup = null;
      for (const r of rows) {
        if (groupHead && r.group !== lastGroup) {
          const g = S.groups.find((x) => x.id === r.group);
          const t = svg("text", { class: "glabel", x: 0, y: rowY[r.id] - 5 }, s);
          t.textContent = g ? g.label.replace(/\s*\(.*\)$/, "") : "";
        }
        lastGroup = r.group;
        const t = svg("text", { class: "rlabel", x: 0, y: rowY[r.id] + L.rowH / 2 + 4 }, s);
        t.textContent = narrow ? r.short : r.label;
        if (!narrow && r.tag) {
          const sub = svg("text", { class: "rsub", x: LW - 10, y: rowY[r.id] + L.rowH / 2 + 4, "text-anchor": "end" }, s);
          sub.textContent = r.tag;
        }
      }
      // column header
      let lastLabelX = -Infinity;
      for (let i = from; i < to; i++) {
        const x = LW + (i - from) * L.pitch, p = periods[i];
        if (S.view === "year") {
          const t = svg("text", { class: "tick", x: x + (L.pitch - L.gapX) / 2, y: 12, "text-anchor": "middle" }, s);
          t.textContent = (L.pitch >= 52 ? `FY${p.fy}` : `FY${String(p.fy).slice(2)}`) + (p.partial ? "*" : "");
          continue;
        }
        const prev = i > from ? periods[i - 1] : null;
        const newFy = !prev || prev.fy !== p.fy;
        const newMonth = !prev || prev.month !== p.month;
        if (newFy) {
          const t = svg("text", { class: "fy", x, y: 11 }, s);
          t.textContent = `FY${p.fy}`;
          lastLabelX = x + 46;
          if (prev) svg("line", { class: "sep", x1: x - L.gapX / 2, x2: x - L.gapX / 2, y1: 2, y2: h }, s);
        } else if (S.view === "week" && newMonth && p.month % 3 === 0 && x >= lastLabelX) {
          const t = svg("text", { class: "tick", x, y: 11 }, s);
          t.textContent = MONTHS[p.month];
          lastLabelX = x + 26;
        }
        if (S.view === "month" && head > 18) {
          const t = svg("text", { class: "tick", x: x + (L.pitch - L.gapX) / 2, y: 24, "text-anchor": "middle" }, s);
          t.textContent = MONTHS[p.month][0];
        }
      }
      // cells
      for (const r of rows) {
        const cells = v.rows[r.id];
        for (let i = from; i < to; i++) {
          const x = LW + (i - from) * L.pitch;
          const lvl = cells.s[i];
          svg("rect", {
            class: "cell " + levelClass(lvl), x, y: rowY[r.id], width: L.pitch - L.gapX, height: L.rowH - L.gapY,
            rx: S.view === "year" ? 4 : 2, "data-i": i, "data-r": r.id,
          }, s);
          if (showText && cells.v[i] !== null && cells.v[i] !== undefined) {
            const t = svg("text", {
              class: "val" + (lvl !== null && Math.abs(lvl) >= 3 ? " strong" : ""), x: x + (L.pitch - L.gapX) / 2,
              y: rowY[r.id] + (L.rowH - L.gapY) / 2 + 4, "text-anchor": "middle",
            }, s);
            t.textContent = fmtCompact(r.id, cells.v[i]);
          }
        }
      }
      const colsel = svg("rect", { class: "colsel", visibility: "hidden", width: L.pitch - L.gapX + 2, height: h - head + 4, y: head - 3, rx: 3 }, s);
      const sel = svg("rect", { class: "sel", visibility: "hidden", width: L.pitch - L.gapX + 2, height: L.rowH - L.gapY + 2, rx: 3 }, s);
      S.bands.push({ from, to, svg: s, rowY, LW, L, sel, colsel });
    });
    paintSelection();
  }

  function bandOf(i) { return S.bands.find((b) => i >= b.from && i < b.to); }

  function paintSelection() {
    for (const b of S.bands) { b.sel.setAttribute("visibility", "hidden"); b.colsel.setAttribute("visibility", "hidden"); }
    if (!S.sel) return;
    const b = bandOf(S.sel.i);
    if (!b) return;
    const x = b.LW + (S.sel.i - b.from) * b.L.pitch;
    b.colsel.setAttribute("x", x - 1); b.colsel.setAttribute("visibility", "visible");
    b.sel.setAttribute("x", x - 1); b.sel.setAttribute("y", b.rowY[S.sel.r] - 1); b.sel.setAttribute("visibility", "visible");
  }

  // ---------- tooltip ----------
  function showTip(rid, i, anchor) {
    const tip = $("tip");
    const row = S.rows.find((r) => r.id === rid);
    const d = describe(rid, i);
    tip.innerHTML = `<div class="t-head">${esc(row.label)} · ${esc(d.per.label)}</div>
      <div class="t-val">${esc(fmtValue(rid, d.val))}</div>
      <div class="t-verdict">${esc(d.verdict)}</div>
      ${d.ctx ? `<div class="t-ctx">${esc(d.ctx)}</div>` : ""}`;
    tip.hidden = false;
    const r = anchor.getBoundingClientRect(), tw = tip.offsetWidth, th = tip.offsetHeight;
    let left = r.left + r.width / 2 - tw / 2;
    left = Math.max(8, Math.min(window.innerWidth - tw - 8, left));
    let top = r.top - th - 8;
    if (top < 8) top = r.bottom + 8;
    tip.style.left = left + "px"; tip.style.top = top + "px";
  }
  const hideTip = () => { $("tip").hidden = true; };

  function cellEl(i, rid) {
    const b = bandOf(i);
    return b && b.svg.querySelector(`rect.cell[data-i="${i}"][data-r="${rid}"]`);
  }

  function setupGrid() {
    const host = $("grid");
    host.addEventListener("mousemove", (e) => {
      const c = e.target.closest && e.target.closest("rect.cell");
      if (!c) { hideTip(); return; }
      showTip(c.dataset.r, Number(c.dataset.i), c);
    });
    host.addEventListener("mouseleave", hideTip);
    host.addEventListener("click", (e) => {
      const c = e.target.closest && e.target.closest("rect.cell");
      if (!c) return;
      S.sel = { i: Number(c.dataset.i), r: c.dataset.r };
      paintSelection(); renderDetail();
    });
    host.addEventListener("keydown", (e) => {
      if (!S.co) return;
      const rows = visibleRows().map((r) => r.id);
      const n = S.co.views[S.view].p.length;
      if (!S.sel) S.sel = { i: n - 1, r: rows[0] };
      let { i, r } = S.sel, ri = rows.indexOf(r);
      switch (e.key) {
        case "ArrowLeft": i = Math.max(0, i - 1); break;
        case "ArrowRight": i = Math.min(n - 1, i + 1); break;
        case "ArrowUp": ri = Math.max(0, ri - 1); break;
        case "ArrowDown": ri = Math.min(rows.length - 1, ri + 1); break;
        case "Home": i = 0; break;
        case "End": i = n - 1; break;
        case "Escape": hideTip(); return;
        default: return;
      }
      e.preventDefault();
      S.sel = { i, r: rows[ri] };
      paintSelection(); renderDetail();
      const el = cellEl(i, rows[ri]);
      if (el) { el.scrollIntoView({ block: "nearest", inline: "nearest" }); showTip(rows[ri], i, el); }
    });
    host.addEventListener("blur", hideTip);
    let t = null;
    window.addEventListener("resize", () => {
      clearTimeout(t);
      t = setTimeout(() => { if (S.co && $("grid").clientWidth !== S.width) { renderGrid(); PriceChart.redraw(); } }, 150);
    });
  }

  // ---------- detail ----------
  function renderDetail() {
    const el = $("detail");
    const co = S.co, v = co.views[S.view];
    const n = v.p.length;
    const i = S.sel ? S.sel.i : n - 1;
    const rows = visibleRows();
    const per = periodInfo(S.view, v.p[i], v.partial && v.partial[i]);
    const qi = v.rows.roc.q[i] >= 0 ? v.rows.roc.q[i] : v.rows.rev.q[i];
    const q = qi >= 0 ? co.quarters[qi] : null;
    let sub = q ? `Results: 12 months to the ${fmtQuarter(q.q)} quarter, filed ${fmtDay(q.filed)}.` :
      "No results on file for this period yet.";
    if (q && q.url && /^https:\/\/[a-z.]*nseindia\.(com|in)\/.*\.xml$/.test(q.url)) {
      sub += ` <a href="${esc(q.url)}" target="_blank" rel="noopener">Open the filing</a>`;
    }
    const body = rows.map((r) => {
      const d = describe(r.id, i);
      const cls = d.lvl === null || d.lvl === undefined ? "" : d.lvl > 0 ? "ok" : d.lvl < 0 ? "bad" : "";
      return `<tr><th scope="row">${esc(r.label)}</th>
        <td class="v"><span class="sw ${levelClassCss(d.lvl)}" aria-hidden="true"></span>${esc(fmtValue(r.id, d.val))}</td>
        <td class="verdict ${cls}">${esc(d.verdict)}</td><td class="c">${esc(d.ctx)}</td></tr>`;
    }).join("");
    const figs = q ? [
      q.rev_ttm !== null ? `<span>Revenue <b>${inr(q.rev_ttm)} cr</b></span>` : "",
      q.pat_ttm !== null ? `<span>Profit <b>${inr(q.pat_ttm)} cr</b></span>` : "",
      q.eps_ttm !== null ? `<span>EPS <b>${inr(q.eps_ttm, 2)}</b></span>` : "",
    ].filter(Boolean).join("") : "";
    el.innerHTML = `<h3>${esc(per.label)}${S.sel ? "" : " (latest)"}</h3><p class="d-sub">${sub}</p>
      <table><thead class="visually-hidden"><tr><th>Parameter</th><th>Value</th><th>Verdict</th><th>Context</th></tr></thead><tbody>${body}</tbody></table>
      ${figs ? `<p class="figs"><span>Trailing 12 months to the ${fmtQuarter(q.q)} quarter:</span>${figs}</p>` : ""}`;
  }
  const levelClassCss = (l) => (l === null || l === undefined ? "sw-na" : l === 0 ? "sw-0" : l > 0 ? `sw-p${l}` : `sw-n${-l}`);

  // ---------- static pieces ----------
  function paintViewSeg() {
    $("view").innerHTML = VIEWS.map(([v, label]) =>
      `<button type="button" role="radio" aria-checked="${v === S.view}" data-v="${v}">${label}</button>`).join("");
  }
  function setupViewSeg() {
    $("view").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-v]");
      if (b && S.sym) go(S.sym, b.dataset.v);
    });
  }

  function renderLegend() {
    const sw = (c) => `<span class="sw" style="background:var(--${c})"></span>`;
    $("legend").innerHTML =
      `<span class="ramp" aria-label="Undesired, strongest to weakest">Misses the hurdle ${sw("n4")}${sw("n3")}${sw("n2")}${sw("n1")}</span>` +
      `<span class="ramp" aria-label="Desired, weakest to strongest">${sw("p1")}${sw("p2")}${sw("p3")}${sw("p4")} Clears it</span>` +
      `<span class="ramp">${sw("zero")} Neutral (no crisis)</span>` +
      `<span class="ramp"><svg width="13" height="13" aria-hidden="true"><rect width="13" height="13" rx="3" fill="url(#hatch-legend)"></rect>
        <defs><pattern id="hatch-legend" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect class="hatch-bg" width="4" height="4"></rect><line class="hatch-line" x1="0" y1="0" x2="0" y2="4"></line></pattern></defs></svg> No data</span>` +
      `<span>Deeper colour = further from the hurdle</span>`;
  }

  function renderMethod() {
    const groupLabel = (id) => (S.groups.find((g) => g.id === id) || {}).label || "";
    let html = "", last = null;
    for (const r of S.rows) {
      if (r.group !== last) { html += `<dt style="grid-column:1/-1;margin-top:8px;color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em">${esc(groupLabel(r.group))}</dt>`; last = r.group; }
      html += `<dt>${esc(r.label)}<small>Desired: ${esc(r.hurdle)}</small></dt><dd>${esc(r.how)}<em>${esc(r.why)}</em></dd>`;
    }
    $("rows-doc").innerHTML = html;
  }

  // ---------- boot ----------
  async function init() {
    try {
      const res = await fetch("data/companies.json", { cache: "no-cache" });
      if (!res.ok) throw new Error(`companies.json: HTTP ${res.status}`);
      S.index = await res.json();
    } catch (e) {
      showStatus(`No data yet (${esc(e.message)}). Run <code>python3 -m enduring.update</code> from the project folder.`);
      return;
    }
    S.rows = S.index.rows; S.groups = S.index.groups;
    buildSearch(); setupSearch(); renderQuick(); renderLegend(); renderMethod();
    paintViewSeg(); setupViewSeg(); setupGrid();
    PriceChart.mount({ now: $("px-now"), chg: $("px-chg"), when: $("px-when"), ranges: $("px-ranges"), chart: $("px-chart") });
    $("asof").textContent = `Data built ${fmtDay(S.index.asof)}`;
    window.addEventListener("hashchange", route);
    route();
  }
  init();
})();
