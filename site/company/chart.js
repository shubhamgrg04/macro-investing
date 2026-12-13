"use strict";
/* Share-price chart in the style of Google Finance: range tabs, a line with a soft area
   coloured by direction over the range, and a crosshair that rewrites the quote as you
   move. 1D comes from NSE's intraday chart through the local server (enduring.serve);
   1M-1Y use daily closes, 5Y and Max weekly closes, all restated for splits and bonuses. */
window.PriceChart = (() => {
  const SVGNS = "http://www.w3.org/2000/svg";
  const DAY = 86400000;
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MINUS = "−";
  const RANGES = [
    ["1D", "1D", "today"], ["1M", "1M", "past month"], ["6M", "6M", "past 6 months"],
    ["YTD", "YTD", "year to date"], ["1Y", "1Y", "past year"], ["5Y", "5Y", "past 5 years"], ["MAX", "Max", "since 2015"],
  ];
  const DAILY_RANGES = new Set(["1M", "6M", "YTD", "1Y"]);
  const S = { els: null, co: null, live: null, range: "1Y", chosen: false, series: null, hover: null, geo: null, timer: null, uid: 0 };

  // ---------- formatting ----------
  const money = (v) => "₹" + v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const axisMoney = (v, step) => v.toLocaleString("en-IN", { maximumFractionDigits: step < 1 ? 2 : step < 10 ? 1 : 0 });
  const signed = (v, dp = 2) => (v > 0 ? "+" : v < 0 ? MINUS : "") + Math.abs(v).toLocaleString("en-IN", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  const dayLabel = (ms, year = true) => { const d = new Date(ms); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}${year ? " " + d.getUTCFullYear() : ""}`; };
  const timeLabel = (ms) => {          // NSE writes IST clock times as if UTC
    const d = new Date(ms); let h = d.getUTCHours(); const m = String(d.getUTCMinutes()).padStart(2, "0");
    const ap = h >= 12 ? "pm" : "am"; h = h % 12 || 12; return `${h}:${m} ${ap}`;
  };

  // ---------- data ----------
  function points(src, epochMs) {
    return src && src.t ? src.t.map((t, i) => ({ x: epochMs + t * DAY, v: src.c[i] })) : [];
  }

  function rangeStart(range, last) {
    const d = new Date(last);
    const y = d.getUTCFullYear(), m = d.getUTCMonth(), day = d.getUTCDate();
    switch (range) {
      case "1M": return Date.UTC(y, m - 1, day);
      case "6M": return Date.UTC(y, m - 6, day);
      case "YTD": return Date.UTC(y, 0, 1);
      case "1Y": return Date.UTC(y - 1, m, day);
      case "5Y": return Date.UTC(y - 5, m, day);
      default: return -Infinity;
    }
  }

  function build(range) {
    if (range === "1D") {
      let pts = S.live.points.map(([ms, v]) => ({ x: ms, v }));
      // NSE's feed ends with the official close (set in the 3:30-4:00 pm window); show it at 3:30
      const d = new Date(pts[0].x);
      const bell = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 15, 30);
      const after = pts.filter((p) => p.x > bell);
      if (after.length) {
        pts = pts.filter((p) => p.x <= bell);
        pts.push({ x: bell, v: after[after.length - 1].v, close: true });
      }
      return { range, pts, base: S.live.prev || pts[0].v, intraday: true };
    }
    const epoch = Date.parse(S.co.chart.epoch + "T00:00:00Z");
    const daily = points(S.co.chart.daily, epoch), weekly = points(S.co.chart.weekly, epoch);
    const last = Math.max(daily.length ? daily[daily.length - 1].x : 0, weekly.length ? weekly[weekly.length - 1].x : 0);
    const start = rangeStart(range, last);
    const useDaily = DAILY_RANGES.has(range) && daily.length && daily[0].x <= start + 7 * DAY;
    let pts = (useDaily ? daily : weekly).filter((p) => p.x >= start);
    if (pts.length < 2) pts = (useDaily ? daily : weekly).slice(-2);
    return { range, pts, base: pts[0].v, intraday: false, daily: useDaily };
  }

  function available() {
    return RANGES.filter(([id]) => id !== "1D" || (S.live && S.live.points.length > 1));
  }

  // ---------- quote header ----------
  function paintQuote(i) {
    const { pts, base, intraday, range } = S.series;
    const p = pts[i === null || i === undefined ? pts.length - 1 : i];
    const chg = p.v - base, pct = base ? (chg / base) * 100 : 0;
    const label = RANGES.find((r) => r[0] === range)[2];
    const up = chg >= 0;
    S.els.now.textContent = money(p.v);
    S.els.chg.className = "px-chg " + (up ? "up" : "down");
    S.els.chg.innerHTML = `${signed(chg)} (${signed(pct)}%) <span aria-hidden="true">${up ? "↑" : "↓"}</span> ` +
      `<span class="px-rng">${i === null || i === undefined ? label : intraday ? "since previous close" : "since " + dayLabel(pts[0].x)}</span>`;
    if (intraday) {
      S.els.when.textContent = p.close
        ? `Closed: ${dayLabel(p.x, false)}, ${timeLabel(p.x)} IST · NSE`
        : `${dayLabel(p.x, false)}, ${timeLabel(p.x)} IST · NSE intraday, as published`;
    } else {
      S.els.when.textContent = `${i === null || i === undefined ? "Close" : "Close on"} ${dayLabel(p.x)} · NSE, restated for splits and bonuses`;
    }
  }

  // ---------- drawing ----------
  function el(tag, attrs, parent) {
    const n = document.createElementNS(SVGNS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }

  function niceStep(span, count) {
    const raw = span / count, mag = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / mag;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * mag;
  }

  function xTicks(series, xOf, width) {
    const { pts, intraday, range } = series, out = [];
    if (intraday) {
      const day = new Date(pts[0].x);
      for (let h = 10; h <= 15; h++) {
        const ms = Date.UTC(day.getUTCFullYear(), day.getUTCMonth(), day.getUTCDate(), h);
        out.push({ x: xOf(ms, null), label: timeLabel(ms).replace(":00", "") });
      }
      return out;
    }
    const minGap = 64;
    const push = (i, label) => {
      const x = xOf(pts[i].x, i);
      if (!out.length || x - out[out.length - 1].x >= minGap) out.push({ x, label });
    };
    if (range === "1M") {
      const step = Math.max(1, Math.round(pts.length / Math.max(2, Math.floor(width / 90))));
      for (let i = 0; i < pts.length; i += step) push(i, dayLabel(pts[i].x, false));
    } else if (range === "5Y" || range === "MAX") {
      for (let i = 1; i < pts.length; i++) {
        if (new Date(pts[i].x).getUTCFullYear() !== new Date(pts[i - 1].x).getUTCFullYear()) push(i, String(new Date(pts[i].x).getUTCFullYear()));
      }
    } else {
      for (let i = 1; i < pts.length; i++) {
        const d = new Date(pts[i].x), prev = new Date(pts[i - 1].x);
        if (d.getUTCMonth() !== prev.getUTCMonth()) push(i, d.getUTCMonth() === 0 ? String(d.getUTCFullYear()) : MONTHS[d.getUTCMonth()]);
      }
    }
    return out;
  }

  function draw() {
    const host = S.els.chart;
    host.innerHTML = "";
    if (!S.series) return;
    const { pts, base, intraday } = S.series;
    const W = Math.max(280, host.clientWidth), H = Math.round(Math.min(320, Math.max(210, W * 0.32)));
    const ml = 58, mr = 12, mt = 14, mb = 26, iw = W - ml - mr, ih = H - mt - mb;

    // x: trading-day index for daily/weekly (no weekend gaps); clock time for intraday
    let xOf;
    if (intraday) {
      const d = new Date(pts[0].x);
      const open = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 9, 15);
      const close = Math.max(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), 15, 30), pts[pts.length - 1].x);
      xOf = (ms) => ml + ((ms - open) / (close - open)) * iw;
    } else {
      xOf = (ms, i) => ml + (pts.length > 1 ? (i / (pts.length - 1)) * iw : iw / 2);
    }
    const vals = pts.map((p) => p.v).concat(intraday ? [base] : []);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (hi === lo) { hi += 1; lo -= 1; }
    const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
    const step = niceStep(hi - lo, 4);
    const yOf = (v) => mt + (1 - (v - lo) / (hi - lo)) * ih;
    const up = pts[pts.length - 1].v >= base;

    const svg = el("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: "px-svg " + (up ? "up" : "down") }, host);
    const gid = "pxg" + (++S.uid);
    const grad = el("linearGradient", { id: gid, x1: 0, y1: 0, x2: 0, y2: 1 }, el("defs", {}, svg));
    el("stop", { offset: "0%", "stop-color": "currentColor", "stop-opacity": 0.24 }, grad);
    el("stop", { offset: "100%", "stop-color": "currentColor", "stop-opacity": 0 }, grad);

    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
      const y = yOf(v);
      el("line", { class: "px-grid", x1: ml, x2: W - mr, y1: y, y2: y }, svg);
      const t = el("text", { class: "px-ylab", x: ml - 8, y: y + 4, "text-anchor": "end" }, svg);
      t.textContent = axisMoney(v, step);
    }
    for (const tk of xTicks(S.series, xOf, iw)) {
      if (tk.x < ml - 1 || tk.x > W - mr + 1) continue;
      const t = el("text", { class: "px-xlab", x: tk.x, y: H - 8, "text-anchor": "middle" }, svg);
      t.textContent = tk.label;
    }

    const xy = pts.map((p, i) => [xOf(p.x, i), yOf(p.v)]);
    const line = xy.map(([x, y], i) => (i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1)).join("");
    const floor = mt + ih;
    el("path", { class: "px-area", d: `${line}L${xy[xy.length - 1][0].toFixed(1)} ${floor}L${xy[0][0].toFixed(1)} ${floor}Z`, fill: `url(#${gid})` }, svg);
    if (intraday) {
      const y = yOf(base);
      el("line", { class: "px-prev", x1: ml, x2: W - mr, y1: y, y2: y }, svg);
      const t = el("text", { class: "px-prevlab", x: W - mr, y: y - 6, "text-anchor": "end" }, svg);
      t.textContent = `Previous close ${money(base)}`;
    }
    el("path", { class: "px-line", d: line }, svg);

    const cross = el("line", { class: "px-cross", y1: mt, y2: floor, visibility: "hidden" }, svg);
    const dot = el("circle", { class: "px-dot", r: 4.5, visibility: "hidden" }, svg);
    const stamp = el("text", { class: "px-stamp", y: mt - 2, "text-anchor": "middle", visibility: "hidden" }, svg);
    el("rect", { class: "px-hit", x: ml, y: 0, width: iw, height: H }, svg);
    S.geo = { xy, cross, dot, stamp, ml, mr, W };
    svg.addEventListener("pointermove", (e) => {
      const r = svg.getBoundingClientRect();
      setHover(nearest(e.clientX - r.left));
    });
    svg.addEventListener("pointerleave", () => setHover(null));
    paintQuote(null);
    host.setAttribute("aria-label", `Share price, ${RANGES.find((r) => r[0] === S.series.range)[2]}: ` +
      `${S.els.chg.textContent.replace(/\s+/g, " ")}. Now ${money(pts[pts.length - 1].v)}.`);
    if (S.hover !== null && S.hover < pts.length) setHover(S.hover);
  }

  function nearest(px) {
    const xy = S.geo.xy;
    let lo = 0, hi = xy.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (xy[mid][0] < px) lo = mid; else hi = mid; }
    return Math.abs(xy[lo][0] - px) <= Math.abs(xy[hi][0] - px) ? lo : hi;
  }

  function setHover(i) {
    S.hover = i;
    const g = S.geo;
    if (!g) return;
    const show = i !== null && i !== undefined;
    for (const n of [g.cross, g.dot, g.stamp]) n.setAttribute("visibility", show ? "visible" : "hidden");
    if (show) {
      const [x, y] = g.xy[i], p = S.series.pts[i];
      g.cross.setAttribute("x1", x); g.cross.setAttribute("x2", x);
      g.dot.setAttribute("cx", x); g.dot.setAttribute("cy", y);
      g.stamp.textContent = S.series.intraday ? timeLabel(p.x) + (p.close ? " close" : "") : dayLabel(p.x, S.series.range === "5Y" || S.series.range === "MAX" || S.series.range === "1Y" || S.series.range === "YTD");
      g.stamp.setAttribute("x", Math.max(g.ml + 40, Math.min(g.W - g.mr - 40, x)));
    }
    paintQuote(show ? i : null);
  }

  // ---------- controls ----------
  function paintTabs() {
    S.els.ranges.innerHTML = available().map(([id, label]) =>
      `<button type="button" role="tab" aria-selected="${id === S.range}" data-r="${id}">${label}</button>`).join("");
  }

  function select(range) {
    if (!available().some(([id]) => id === range)) range = "1Y";
    S.range = range; S.hover = null;
    S.series = build(range);
    paintTabs(); draw();
    clearInterval(S.timer);
    if (range === "1D") S.timer = setInterval(refreshLive, 60000);
  }

  async function fetchLive(symbol) {
    try {
      const res = await fetch(`live/${encodeURIComponent(symbol)}.json`, { cache: "no-store" });
      if (!res.ok) return null;
      const data = await res.json();
      return data && data.points && data.points.length > 1 ? data : null;
    } catch (e) {
      return null;
    }
  }

  async function refreshLive() {
    if (!S.co || document.hidden) return;
    const sym = S.co.symbol, data = await fetchLive(sym);
    if (data && S.co && S.co.symbol === sym && S.range === "1D") { S.live = data; S.series = build("1D"); draw(); }
  }

  function mount(els) {
    S.els = els;
    els.ranges.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-r]");
      if (b) { S.chosen = true; select(b.dataset.r); }
    });
    els.chart.addEventListener("keydown", (e) => {
      if (!S.series) return;
      const n = S.series.pts.length;
      let i = S.hover === null ? n - 1 : S.hover;
      if (e.key === "ArrowLeft") i = Math.max(0, i - 1);
      else if (e.key === "ArrowRight") i = Math.min(n - 1, i + 1);
      else if (e.key === "Home") i = 0;
      else if (e.key === "End") i = n - 1;
      else if (e.key === "Escape") { setHover(null); return; }
      else return;
      e.preventDefault(); setHover(i);
    });
    els.chart.addEventListener("blur", () => setHover(null));
  }

  async function show(co) {
    S.co = co; S.live = null; S.hover = null;
    if (!co.chart) { S.els.chart.closest("section").hidden = true; return; }
    S.els.chart.closest("section").hidden = false;
    select(S.chosen ? S.range : "1Y");
    const sym = co.symbol, live = await fetchLive(sym);
    if (!S.co || S.co.symbol !== sym || !live) return;
    S.live = live;
    if (!S.chosen) select("1D"); else paintTabs();   // like Google: open on today's session
  }

  return { mount, show, redraw: () => { if (S.series) draw(); } };
})();
