import { el, sv, showTip, hideTip, niceTicks, fmtDate } from '../charts.js';

const $ = id => document.getElementById(id);
let D;                                    // the data file
const state = { coYear: null, coBase: null, who: 'individual', ay: null, long: 'amount', sector: null };

// ---- formatting --------------------------------------------------------------
const minus = s => String(s).replace(/^-/, '−');
const pct = (v, d = 1) => { if (v == null || !isFinite(v)) return '–'; const t = v.toFixed(d); return +t === 0 ? (0).toFixed(d) + '%' : minus((v > 0 ? '+' : '') + t + '%'); };
const num1 = (v, d = 1) => minus(Math.abs(+v.toFixed(d)) === 0 ? (0).toFixed(d) : v.toFixed(d));
const up = v => v == null ? '–' : (v >= 0 ? 'up ' : 'down ') + Math.abs(v).toFixed(1) + '%';        // "up 17.8%"
const gr = v => v == null ? '–' : num1(v) + '%';                                                   // "12.0%", "−3.0%"
const vs = v => v == null ? '–' : Math.abs(v).toFixed(1) + '% ' + (v >= 0 ? 'above' : 'below');    // "9.0% below"
const share = (v, d = 1) => v == null || !isFinite(v) ? '–' : minus(v.toFixed(d) + '%');
const lakh = (v, d = 2) => v == null ? '–' : '₹' + (v / 1e5).toFixed(d) + ' lakh crore';
const lakhS = (v, d = 2) => v == null ? '–' : '₹' + (v / 1e5).toFixed(d) + ' lakh cr';
const crore = v => v == null ? '–' : minus('₹' + Math.round(v).toLocaleString('en-IN') + ' cr');
const plain = v => v == null ? '–' : Math.round(v).toLocaleString('en-IN');
const count = v => v == null ? '–' : v >= 1e7 ? (v / 1e7).toFixed(2) + ' crore' : v >= 1e5 ? (v / 1e5).toFixed(2) + ' lakh' : plain(v);
const pts = v => v == null ? '–' : minus((v > 0 ? '+' : '') + v.toFixed(1) + ' pts');
const fyS = fy => 'FY' + fy.slice(5);                    // 2026-27 -> FY27
const ayL = ay => 'AY ' + ay;
const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const yr = fy => +fy.slice(0, 4);
const cagr = (now, then, years) => now > 0 && then > 0 && years > 0 ? ((now / then) ** (1 / years) - 1) * 100 : null;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const smooth = () => matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
const C = { corp: 'var(--s1)', pers: 'var(--s2)', ctx: 'var(--neutral-mark)', ink: 'var(--ink)', ink2: 'var(--ink-2)' };

const trow = (label, value, color, key = 'ln') =>
  `<div class="row"><span>${color ? `<i class="${key}" style="background:${color}"></i>` : ''}${esc(label)}</span><b>${esc(value)}</b></div>`;
const thead = t => `<div class="hd">${esc(t)}</div>`;

// ---- shared pieces -----------------------------------------------------------
function legend(items) {
  return el('div', { class: 'legend' }, items.map(i => el('span', {},
    el('i', { class: 'k ' + (i.kind || 'line'), style: i.kind === 'tick' ? null : (i.kind === 'box' ? `background:${i.color}` : `border-color:${i.color}`) }), i.name)));
}

// Every chart has a table twin: the same numbers, readable without hovering.
function tableView(id, head, body) {
  const slot = $(id);
  const open = slot.querySelector('details')?.open;
  slot.replaceChildren(el('details', { class: 'tv', open: open || null },
    el('summary', { text: 'Show the numbers' }),
    el('div', { class: 'table-scroll' }, el('table', { class: 'grid' },
      el('thead', {}, el('tr', {}, head.map((h, i) => el('th', { class: i ? null : 'l', text: h })))),
      el('tbody', {}, body.map(r => el('tr', {}, r.map((c, i) => el('td', { class: i ? null : 'l', text: c })))))))));
}

function tiles(id, items) {
  $(id).replaceChildren(...items.map(t => el('div', {}, el('dt', { text: t.label }), el('dd', {}, t.value, t.note ? el('small', { text: t.note }) : null))));
}

function frame(host, height, margin, label) {
  host.replaceChildren();
  const width = Math.max(280, host.clientWidth || 600);
  const svg = sv('svg', { viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': label || null });
  host.append(svg);
  return { svg, width, iw: width - margin.l - margin.r, ih: height - margin.t - margin.b };
}

function tipAt(node, html) {
  const r = node.getBoundingClientRect();
  showTip(html, r.left + r.width / 2, r.top + Math.min(r.height / 2, 40));
}

// ---- lines on a numeric x (years, days, dates) --------------------------------
// o.series: [{name, color, width, opacity, dots, end, points: [{x, y, seg}]}]
// A change of `seg` between points starts a new stretch of line (a new fiscal year).
function lines(host, o) {
  const series = o.series.filter(s => s.points.some(p => p.y != null));
  if (!series.length) { host.replaceChildren(el('p', { class: 'empty', text: o.empty || 'No data for this choice.' })); return; }
  const fmt = o.yFmt || (v => v.toLocaleString('en-IN'));
  const endLabels = o.endLabels !== false;
  const labelW = endLabels ? Math.min(150, 14 + 6.4 * Math.max(...series.map(s => (s.end || s.name).length))) : 14;
  const height = o.height || 260;
  const margin = { t: o.vlines ? 22 : 12, r: labelW, b: 26, l: o.ml || 44 };
  const { svg, width, iw, ih } = frame(host, height, margin, o.label);
  if (o.legend ?? series.length > 1) host.prepend(legend(series.map(s => ({ name: s.name, color: s.color, kind: 'line' }))));

  const xs = series.flatMap(s => s.points.filter(p => p.y != null).map(p => p.x));
  const [x0, x1] = o.xDomain || [Math.min(...xs), Math.max(...xs)];
  const ys = series.flatMap(s => s.points.map(p => p.y)).filter(v => v != null);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  for (const r of o.refs || []) { lo = Math.min(lo, r.y); hi = Math.max(hi, r.y); }
  if (o.fromZero) lo = Math.min(0, lo);
  if (o.zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  const pad = (hi - lo) * 0.08 || 1;
  if (!(o.fromZero && lo === 0)) lo -= pad;
  hi += pad;
  const X = v => margin.l + iw * (v - x0) / ((x1 - x0) || 1);
  const Y = v => margin.t + ih * (1 - (v - lo) / (hi - lo));

  for (const t of niceTicks(lo, hi, o.yTicks || 4).filter(t => t >= lo && t <= hi)) {
    svg.append(sv('line', { class: 'grid-line', x1: margin.l, x2: width - margin.r, y1: Y(t), y2: Y(t) }),
      sv('text', { x: margin.l - 8, y: Y(t) + 4, 'text-anchor': 'end', text: fmt(t) }));
  }
  if (lo < 0 && hi > 0) svg.append(sv('line', { class: 'zero-line', x1: margin.l, x2: width - margin.r, y1: Y(0), y2: Y(0) }));
  // keep the last tick, then walk left keeping each label that clears the one kept before it
  const anchor = px => px - margin.l < 30 ? 'start' : width - margin.r - px < 30 ? 'end' : 'middle';
  const extent = t => { const px = X(t.x), w = 6.2 * t.label.length, a = anchor(px);
    return a === 'start' ? [px, px + w] : a === 'end' ? [px - w, px] : [px - w / 2, px + w / 2]; };
  let edge = Infinity;
  for (const t of [...(o.xTicks || [])].filter(t => t.x >= x0 && t.x <= x1).sort((a, b) => b.x - a.x)) {
    const [l, r] = extent(t);
    if (r + 8 > edge) continue;
    edge = l;
    svg.append(sv('text', { x: X(t.x), y: height - 6, text: t.label, 'text-anchor': anchor(X(t.x)) }));
  }
  for (const v of o.vlines || []) {
    if (v.x < x0 || v.x > x1) continue;
    svg.append(sv('line', { class: 'grid-line', x1: X(v.x), x2: X(v.x), y1: margin.t - 14, y2: margin.t + ih }),
      sv('text', { class: 'fy-label', x: X(v.x) + 5, y: margin.t - 5, text: v.label }));
  }
  for (const r of o.refs || []) {
    svg.append(sv('line', { class: 'ref-line', x1: margin.l, x2: width - margin.r, y1: Y(r.y), y2: Y(r.y) }),
      sv('text', { class: 'ref-label', x: width - margin.r - 2, y: Y(r.y) - 6, 'text-anchor': 'end', text: r.label }));
  }

  const ends = [];
  for (const s of series) {
    let d = '', pen = false, seg;
    for (const p of s.points) {
      if (p.y == null) { pen = false; continue; }
      if (pen && p.seg !== seg) pen = false;
      d += `${pen ? 'L' : 'M'}${X(p.x).toFixed(1)},${Y(p.y).toFixed(1)}`;
      pen = true; seg = p.seg;
    }
    svg.append(sv('path', { d, fill: 'none', stroke: s.color, 'stroke-width': s.width || 2, opacity: s.opacity,
      'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
    if (s.dots) for (const p of s.points) if (p.y != null) {
      svg.append(sv('circle', { cx: X(p.x), cy: Y(p.y), r: 4, fill: s.color, stroke: 'var(--surface)', 'stroke-width': 2, opacity: s.opacity }));
    }
    const last = [...s.points].reverse().find(p => p.y != null);
    if (last) ends.push({ s, px: X(last.x), py: Y(last.y) });
  }
  if (endLabels) {
    ends.sort((a, b) => a.py - b.py);
    const placed = [];
    let dropped = false;
    for (const e of ends) {
      if (!e.s.dots) svg.append(sv('circle', { cx: e.px, cy: e.py, r: 4, fill: e.s.color, stroke: 'var(--surface)', 'stroke-width': 2, opacity: e.s.opacity }));
      let ly = e.py;
      const clash = q => Math.abs(q.px - e.px) < 70 && Math.abs(q.ly - ly) < 13;
      for (const q of placed) if (clash(q)) ly = q.ly + 13;
      if (ly - e.py > 9 || placed.some(clash)) { dropped = true; continue; }
      placed.push({ px: e.px, ly });
      svg.append(sv('text', { class: 'lbl', x: e.px + 8, y: ly + 4, text: e.s.end || e.s.name }));
    }
    if (dropped && !(o.legend ?? series.length > 1)) host.prepend(legend(series.map(s => ({ name: s.name, color: s.color, kind: 'line' }))));
  }

  // hover and arrow keys: snap to the nearest x that has data
  const stops = [...new Set(xs)].sort((a, b) => a - b);
  const tol = o.snap ?? 0;
  const cross = sv('line', { class: 'zero-line', y1: margin.t, y2: margin.t + ih, visibility: 'hidden' });
  const dots = series.map(s => sv('circle', { r: 4.5, fill: s.color, stroke: 'var(--surface)', 'stroke-width': 2, visibility: 'hidden' }));
  const hit = sv('rect', { x: margin.l, y: margin.t, width: iw, height: ih, fill: 'transparent' });
  svg.append(cross, ...dots, hit);
  svg.setAttribute('tabindex', '0');
  let at = stops.length - 1;
  const show = (k, cx, cy) => {
    at = k;
    const xv = stops[k];
    cross.setAttribute('x1', X(xv)); cross.setAttribute('x2', X(xv)); cross.setAttribute('visibility', 'visible');
    let html = thead(o.tipTitle ? o.tipTitle(xv) : String(xv));
    series.forEach((s, j) => {
      let best = null;
      for (const p of s.points) if (p.y != null && Math.abs(p.x - xv) <= tol && (!best || Math.abs(p.x - xv) < Math.abs(best.x - xv))) best = p;
      if (!best) { dots[j].setAttribute('visibility', 'hidden'); return; }
      dots[j].setAttribute('cx', X(best.x)); dots[j].setAttribute('cy', Y(best.y)); dots[j].setAttribute('visibility', 'visible');
      html += trow(s.name, (o.tipFmt || fmt)(best.y, best), s.color);
    });
    if (o.tipExtra) html += o.tipExtra(xv);
    if (cx == null) { const b = svg.getBoundingClientRect(); cx = b.left + X(xv) * b.width / width; cy = b.top + 30; }
    showTip(html, cx, cy);
  };
  const hide = () => { cross.setAttribute('visibility', 'hidden'); dots.forEach(d => d.setAttribute('visibility', 'hidden')); hideTip(); };
  hit.addEventListener('pointermove', ev => {
    const b = svg.getBoundingClientRect();
    const xv = x0 + ((ev.clientX - b.left) * (width / b.width) - margin.l) / iw * (x1 - x0);
    let k = 0;
    stops.forEach((s, i) => { if (Math.abs(s - xv) < Math.abs(stops[k] - xv)) k = i; });
    show(k, ev.clientX, ev.clientY);
  });
  hit.addEventListener('pointerleave', hide);
  svg.addEventListener('focus', () => show(at));
  svg.addEventListener('blur', hide);
  svg.addEventListener('keydown', ev => {
    if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
      ev.preventDefault();
      show(Math.max(0, Math.min(stops.length - 1, at + (ev.key === 'ArrowLeft' ? -1 : 1))));
    }
  });
}

// ---- columns: one or two series per category, signed ---------------------------
// o.cats: [{label, sub}], o.series: [{name, color, values}], o.refs: [{y, label}], o.capLabels
function columns(host, o) {
  const series = o.series;
  const all = series.flatMap(s => s.values).filter(v => v != null);
  if (!all.length) { host.replaceChildren(el('p', { class: 'empty', text: 'No data for this choice.' })); return; }
  const fmt = o.yFmt || (v => v.toLocaleString('en-IN'));
  const height = o.height || 240;
  const margin = { t: 16, r: 12, b: o.cats.some(c => c.sub) ? 40 : 26, l: 44 };
  const { svg, width, iw, ih } = frame(host, height, margin, o.label);
  if (series.length > 1) host.prepend(legend(series.map(s => ({ name: s.name, color: s.color, kind: 'box' }))));
  let lo = Math.min(0, ...all), hi = Math.max(0, ...all);
  for (const r of o.refs || []) { lo = Math.min(lo, r.y); hi = Math.max(hi, r.y); }
  const pad = (hi - lo) * 0.08 || 1;
  if (lo < 0) lo -= pad;
  hi += pad;
  const Y = v => margin.t + ih * (1 - (v - lo) / (hi - lo));
  for (const t of niceTicks(lo, hi, 4).filter(t => t >= lo && t <= hi)) {
    svg.append(sv('line', { class: 'grid-line', x1: margin.l, x2: width - margin.r, y1: Y(t), y2: Y(t) }),
      sv('text', { x: margin.l - 8, y: Y(t) + 4, 'text-anchor': 'end', text: fmt(t) }));
  }
  const n = o.cats.length, band = iw / n, k = series.length, gap = 2;
  const bw = Math.max(2, Math.min(24, (band * 0.7 - gap * (k - 1)) / k));
  const groupW = bw * k + gap * (k - 1);
  const fits = o.cats.every(c => 6.2 * c.label.length <= band - 6);
  const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(iw / 46))));
  o.cats.forEach((c, i) => {
    const cx = margin.l + band * (i + 0.5);
    series.forEach((s, j) => {
      const v = s.values[i];
      if (v == null || v === 0) return;
      const x0 = cx - groupW / 2 + j * (bw + gap), x1 = x0 + bw;
      const top = Y(Math.max(v, 0)), h = Math.max(1, Math.abs(Y(v) - Y(0))), r = Math.min(4, bw / 2, h);
      // rounded at the data end, square on the baseline
      const d = v > 0
        ? `M${x0},${top + h}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x1 - r}Q${x1},${top} ${x1},${top + r}V${top + h}Z`
        : `M${x0},${top}V${top + h - r}Q${x0},${top + h} ${x0 + r},${top + h}H${x1 - r}Q${x1},${top + h} ${x1},${top + h - r}V${top}Z`;
      svg.append(sv('path', { d, fill: s.color }));
      if (o.capLabels) svg.append(sv('text', { class: 'cap-label', x: (x0 + x1) / 2, y: v > 0 ? top - 5 : top + h + 12, 'text-anchor': 'middle', text: (o.capFmt || fmt)(v) }));
    });
    if (i % every === 0 || o.cats.length <= 10) {
      svg.append(sv('text', { x: cx, y: margin.t + ih + 15, 'text-anchor': 'middle', text: fits ? c.label : (c.short || c.label) }));
      if (c.sub) svg.append(sv('text', { class: 'fy-label', x: cx, y: margin.t + ih + 30, 'text-anchor': 'middle', text: c.sub }));
    }
  });
  svg.append(sv('line', { class: 'zero-line', x1: margin.l, x2: width - margin.r, y1: Y(0), y2: Y(0) }));
  for (const r of o.refs || []) {
    svg.append(sv('line', { class: 'ref-line', x1: margin.l, x2: width - margin.r, y1: Y(r.y), y2: Y(r.y) }),
      sv('text', { class: 'ref-label', x: width - margin.r - 2, y: Y(r.y) - 6, 'text-anchor': 'end', text: r.label }));
  }
  // each category's whole band is its hit target, by pointer or by keyboard
  o.cats.forEach((c, i) => {
    const html = thead(c.title || c.label) + (o.tip ? o.tip(i) : series.map(s => trow(s.name, s.values[i] == null ? 'No data' : (o.tipFmt || fmt)(s.values[i]), s.color, 'bx')).join(''));
    const hb = sv('rect', { class: 'hitband', x: margin.l + band * i, y: margin.t, width: band, height: ih, tabindex: 0, role: 'img', 'aria-label': c.title || c.label });
    hb.addEventListener('pointermove', ev => showTip(html, ev.clientX, ev.clientY));
    hb.addEventListener('pointerleave', hideTip);
    hb.addEventListener('focus', () => tipAt(hb, html));
    hb.addEventListener('blur', hideTip);
    svg.append(hb);
  });
}

// ---- row lists: name, bar on a track, figures -----------------------------------
// rows: [{key, name, bars: [{v, color}], tick, cells: [...], tip, cls}]; o: {cols, max, head, ref, onPick, focus}
function rowList(host, rows, o) {
  host.style.setProperty('--cols', o.cols);
  host.style.setProperty('--cols-s', o.colsS || o.cols);
  const at = v => Math.max(0, Math.min(100, v / o.max * 100)).toFixed(2) + '%';
  const head = o.head ? el('div', { class: 'srow head', 'aria-hidden': 'true' }, o.head.map((h, i) => el('span', { class: (i > 1 ? 'v' : '') + (o.hideS?.includes(i) ? ' hide-s' : ''), text: h }))) : null;
  host.replaceChildren(...[head].filter(Boolean), ...rows.map(r => {
    const track = el('span', { class: 'bars' + (r.bars.length > 1 ? ' two' : '') + (o.track ? ' bg' : '') },
      r.bars.map(b => el('span', { class: 'b', style: `width:${at(Math.max(0, b.v || 0))};background:${b.color}` })),
      r.tick != null ? el('span', { class: 'tick', style: `left:${at(r.tick)}` }) : null,
      o.ref != null ? el('span', { class: 'ref', style: `left:${at(o.ref)}` }) : null);
    const kids = [el('span', { class: 'n', text: r.name, title: r.name }), track,
      ...r.cells.map((c, i) => el('span', { class: 'v' + (o.hideS?.includes(i + 2) ? ' hide-s' : ''), text: c }))];
    const pick = o.onPick && !r.cls;
    const row = el(pick ? 'button' : 'div', { class: 'srow' + (r.cls ? ' ' + r.cls : '') + (o.focus && r.key === o.focus ? ' is-focus' : ''),
      type: pick ? 'button' : null, onclick: pick ? () => o.onPick(r.key) : null, 'aria-pressed': pick ? String(r.key === o.focus) : null }, kids);
    if (r.tip) {
      row.addEventListener('pointermove', ev => showTip(r.tip, ev.clientX, ev.clientY));
      row.addEventListener('pointerleave', hideTip);
      if (pick) { row.addEventListener('focus', () => tipAt(row, r.tip)); row.addEventListener('blur', hideTip); }
    }
    return row;
  }));
}

// ---- state <-> URL -----------------------------------------------------------
function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  const co = D.companies, fl = D.filers;
  const coYears = co.size_years;
  state.coYear = coYears.includes(p.get('c')) ? p.get('c') : coYears[coYears.length - 1];
  state.coBase = co.years.includes(p.get('b')) ? p.get('b') : co.years[0];
  state.who = p.get('w') === 'all' ? 'all' : 'individual';
  state.ay = fl.ays.includes(p.get('a')) ? p.get('a') : fl.ays[fl.ays.length - 1];
  state.long = p.get('l') === 'share' ? 'share' : 'amount';
  state.sector = co.sectors.some(s => s.sector === p.get('s')) ? p.get('s') : co.sectors[0].sector;
}
function writeHash() {
  const p = new URLSearchParams({ c: state.coYear, b: state.coBase, w: state.who, a: state.ay, l: state.long, s: state.sector });
  history.replaceState(null, '', '#' + p);
}

function seg(host, options, current, onPick) {
  host.replaceChildren(...options.map(([value, label]) => el('button', {
    type: 'button', 'aria-pressed': String(value === current), text: label, onclick: () => onPick(value),
  })));
}

function renderControls() {
  const co = D.companies;
  const fill = (sel, opts, value, onChange) => {
    if (!sel.options.length) { opts.forEach(([v, t]) => sel.append(el('option', { value: v, text: t }))); sel.addEventListener('change', () => onChange(sel.value)); }
    sel.value = value;
  };
  fill($('f-coyear'), [...co.size_years].reverse().map(y => [y, 'FY ' + y]), state.coYear, v => { state.coYear = v; render(); });
  fill($('f-cobase'), co.years.map(y => [y, 'FY ' + y]), state.coBase, v => { state.coBase = v; render(); });
  fill($('f-ay'), [...D.filers.ays].reverse().map(a => [a, ayL(a)]), state.ay, v => { state.ay = v; render(); });
  seg($('f-who'), [['individual', 'Individuals'], ['all', 'All filers']], state.who, v => { state.who = v; render(); });
  seg($('f-long'), [['amount', '₹ lakh crore'], ['share', 'Share of the total']], state.long, v => { state.long = v; render(); });
}

// ---- the findings ------------------------------------------------------------
const line = key => D.ytd.lines.find(l => l.key === key);

function sectorShift() {
  const co = D.companies, a = co.years[0], b = co.years[co.years.length - 1];
  const moves = co.sectors.filter(s => s.years[a] && s.years[b]).map(s => ({ s, d: s.years[b].share - s.years[a].share }));
  moves.sort((x, y) => y.d - x.d);
  return { a, b, up: moves[0], down: moves[moves.length - 1] };
}

function renderReads() {
  const y = D.ytd, co = D.companies, fl = D.filers;
  const ct = line('corporate'), pi = line('personal');
  const reads = [];
  reads.push({
    sec: 'sec-ytd',
    title: ct.implied_vs_budget >= 0 ? 'Corporation tax is running ahead of the budget' : 'Corporation tax is running behind the budget',
    text: `Collections to ${fmtDate(y.asOf)} are ${up(ct.growth)} on a year earlier. The budget assumed growth of ${gr(ct.budget_growth)} for the year; the rest of the year now needs ${gr(ct.needed_growth)}. At this pace the year ends ${vs(ct.implied_vs_budget)} the budget.`,
  });
  reads.push({
    sec: 'sec-ytd',
    title: pi.implied_vs_budget >= 0 ? 'Income tax is on course for the budget' : 'Income tax is falling short of the budget',
    text: `Income tax and securities transaction tax are ${up(pi.growth)}, against the ${gr(pi.budget_growth)} the budget assumed. At this pace the year ends near ${lakhS(pi.implied)}, ${vs(pi.implied_vs_budget)} the ${lakhS(pi.budget)} budgeted; meeting it needs ${gr(pi.needed_growth)} growth for the rest of the year.`,
  });
  const adv = D.advance.filter(a => a.corporate_growth != null);
  const last = adv[adv.length - 1];
  const before = adv.find(a => a.instalment === last.instalment && a.fy !== last.fy && yr(a.fy) === yr(last.fy) - 1);
  if (last && before) {
    reads.push({
      sec: 'sec-adv',
      title: last.corporate_growth > before.corporate_growth ? 'Advance tax points to faster profit growth' : 'Advance tax points to slower profit growth',
      text: `Companies’ advance tax to ${fmtDate(last.date)}, paid on this year’s expected profits, is ${up(last.corporate_growth)}, against ${gr(before.corporate_growth)} growth at the same instalment a year earlier. Non-corporate advance tax is ${up(last.personal_growth)}${before.personal_growth < 0 ? `, after falling a year earlier` : ''}.`,
    });
  }
  const sh = sectorShift();
  reads.push({
    sec: 'sec-sectors',
    title: `${sh.up.s.sector} keeps taking a bigger share of profits`,
    text: `${sh.up.s.sector} earned ${share(sh.up.s.years[sh.b].share)} of the profits of profit-making companies in FY ${sh.b}, up from ${share(sh.up.s.years[sh.a].share)} in FY ${sh.a}. ${sh.down.s.sector}’s share fell the most, from ${share(sh.down.s.years[sh.a].share)} to ${share(sh.down.s.years[sh.b].share)}.`,
  });
  const fy = co.size_years[co.size_years.length - 1], first = co.size_years[0];
  const big = co.size[fy].find(b => b.band === '>500'), allc = co.size[fy].find(b => b.band === 'all');
  const big0 = co.size[first].find(b => b.band === '>500');
  reads.push({
    sec: 'sec-size',
    title: big.etr < allc.etr ? 'The largest companies pay the lowest tax rates' : 'The largest companies pay higher tax rates',
    text: `The ${plain(big.companies)} companies with profits over ₹500 crore (${plain(big0.companies)} in FY ${first}) earned ${share(big.share_pbt)} of all profits in FY ${fy} and paid ${share(big.etr)} of profit in tax, against ${share(allc.etr)} for all companies.`,
  });
  const ind = fl.by.individual, a0 = fl.ays[0], a1 = fl.ays[fl.ays.length - 1];
  const big10 = d => { const g = d.tax_groups.slice(4); return { r: g.reduce((t, x) => t + x.returns, 0) / d.returns * 100, t: g.reduce((t, x) => t + x.tax, 0) / d.tax * 100 }; };
  reads.push({
    sec: 'sec-filers',
    title: 'Many more people report crore-plus incomes',
    text: `${count(ind[a1].over_1cr)} individuals reported income over ₹1 crore for ${ayL(a1)}, ${(ind[a1].over_1cr / ind[a0].over_1cr).toFixed(1)} times as many as for ${ayL(a0)}, and ${share(ind[a1].over_1cr_income / ind[a1].income * 100)} of all individuals’ income. Returns owing more than ₹10 lakh of tax, ${share(big10(ind[a1]).r, 1)} of the total, account for ${share(big10(ind[a1]).t, 0)} of the tax individuals owe, up from ${share(big10(ind[a0]).t, 0)}.`,
  });
  const stt = y.heads.stt.net;
  const mix = ays => ays.map(a => ind[a].mix.capital_gains / Object.values(ind[a].mix).reduce((s, v) => s + v, 0) * 100);
  const [cg0, cg1] = mix([a0, a1]);
  const peak = fl.ays.reduce((b, a) => (mix([a])[0] > mix([b])[0] ? a : b));
  reads.push({
    sec: 'sec-filers',
    title: 'Markets show up in the tax take',
    text: `Securities transaction tax collected this year is ${up(stt.growth)}. Capital gains were ${share(cg1)} of individuals’ income for ${ayL(a1)}, from ${share(cg0)} for ${ayL(a0)}${peak !== a1 ? `, after a high of ${share(mix([peak])[0])} for ${ayL(peak)}` : ''}.`,
  });
  const st = D.states, sy = st.years[st.years.length - 1];
  const top3 = st.rows.slice(0, 3);
  reads.push({
    sec: 'sec-states',
    title: `${top3.map(s => s.state).join(', ').replace(/, ([^,]*)$/, ' and $1')} collect ${share(top3.reduce((t, s) => t + s.values[sy], 0) / st.total[sy] * 100, 0)} of direct taxes`,
    text: `Tax is collected where the taxpayer is assessed, so the head offices of large companies weigh heavily. ${st.rows[0].state} alone collected ${share(st.rows[0].values[sy] / st.total[sy] * 100)} in FY ${sy}.`,
  });
  $('reads').replaceChildren(...reads.map(r => el('li', {}, el('button', { type: 'button', onclick: () => $(r.sec).scrollIntoView({ behavior: smooth(), block: 'start' }) },
    el('strong', { text: r.title }), el('span', { text: r.text })))));
}

// ---- this year so far --------------------------------------------------------
function renderYtd() {
  const y = D.ytd, h = y.heads;
  const reproduced = D.sources[y.source]?.reproduced;
  $('ytd-title').textContent = `FY ${y.fy} so far`;
  $('ytd-sub').textContent = `Net direct tax collections to ${fmtDate(y.asOf)}, as released by the Income Tax Department, against the Union Budget for the year. Growth is on the same date a year earlier.`;
  tiles('ytd-tiles', [
    { label: 'Net direct taxes', value: lakh(h.total.net.now), note: `${pct(h.total.net.growth)} on a year earlier` },
    { label: 'Corporation tax', value: lakh(line('corporate').ytd), note: `${pct(line('corporate').growth)} on a year earlier` },
    { label: 'Income tax and STT', value: lakh(line('personal').ytd), note: `${pct(line('personal').growth)} · STT alone ${pct(h.stt.net.growth)}` },
    { label: 'Refunds paid', value: lakh(h.total.refund.now), note: `${pct(h.total.refund.growth)}, against ${pct(h.total.gross.growth)} for gross collections` },
  ]);

  const colors = { corporate: C.corp, personal: C.pers, total: C.ink2 };
  const host = $('ytd-budget');
  const box = el('div', { class: 'rows' });
  host.replaceChildren(legend([
    { name: 'Collected so far, as a share of the year’s budget', color: C.ink2, kind: 'box' },
    { name: 'Share of the full year collected by this date last year', kind: 'tick' }]), box);
  rowList(box, y.lines.map(l => ({
    key: l.key, name: l.name, bars: [{ v: l.share_of_budget, color: colors[l.key] }], tick: l.prior_share,
    cells: [share(l.share_of_budget, 0), share(l.prior_share, 0), pct(l.needed_growth), `${lakhS(l.implied)} (${pct(l.implied_vs_budget)})`],
    tip: thead(l.name) + trow('Collected', lakh(l.ytd)) + trow('Budget for the year', lakh(l.budget)) + trow('Growth so far', pct(l.growth))
      + trow('Budget growth on last year', pct(l.budget_growth)) + trow('Rest of year must grow', pct(l.needed_growth)) + trow('Year at this pace', lakh(l.implied)),
  })), { cols: '150px minmax(80px, 1fr) 64px 64px 92px 150px', colsS: '96px minmax(50px, 1fr) 48px 64px', max: 100, track: true, head: ['', '', 'Of budget', 'Last year', 'Needed', 'At this pace'], hideS: [3, 5] });
  tableView('ytd-budget-tv', ['', 'Collected, ₹ cr', 'Budget, ₹ cr', 'Share of budget', 'Last year by this date', 'Growth so far', 'Rest of year must grow', 'Year at this pace, ₹ cr', 'Against budget'],
    y.lines.map(l => [l.name, plain(l.ytd), plain(l.budget), share(l.share_of_budget), share(l.prior_share), pct(l.growth), pct(l.needed_growth), plain(l.implied), pct(l.implied_vs_budget)]));
  $('ytd-budget-note').textContent = `The track is the budget for FY ${y.fy}; the tick is how much of last year’s total had come in by the same date, so a bar short of its tick is behind the pace the budget needs. “At this pace” grows last year’s total by this year’s growth so far. Budget estimates are from the Receipt Budget ${y.fy}; its “Taxes on Income” includes securities transaction tax.`;

  // the running total through the year: this year against the two before it
  const daysToLabel = d => { const t = new Date(Date.UTC(2001, 3, 1) + d * 864e5); return `${t.getUTCDate()} ${MONTHS[t.getUTCMonth()]}`; };
  const monthTicks = [[0, 'Apr'], [61, 'Jun'], [122, 'Aug'], [183, 'Oct'], [244, 'Dec'], [306, 'Feb'], [364, 'Mar']].map(([x, label]) => ({ x, label }));
  const paths = y.paths;
  const styles = [{ color: C.ctx, width: 1.5, opacity: 0.55 }, { color: C.ctx, width: 2 }, { color: C.ink, width: 2.5 }].slice(-paths.length);
  const total = line('total');
  lines($('ytd-path'), {
    label: 'Net direct tax collections through the year',
    series: paths.map((p, i) => ({ name: 'FY ' + p.fy, end: fyS(p.fy), ...styles[i], points: p.points.map(q => ({ x: q.day, y: q.total / 1e5, date: q.date })) })),
    xDomain: [0, 365], xTicks: monthTicks, fromZero: true, snap: 8, legend: false,
    refs: [{ y: total.budget / 1e5, label: `Budget ${fyS(y.fy)} ₹${(total.budget / 1e5).toFixed(2)}` }],
    yFmt: v => v.toFixed(0), tipFmt: v => '₹' + v.toFixed(2) + ' lakh cr', tipTitle: d => 'Around ' + daysToLabel(d),
  });
  tableView('ytd-path-tv', ['Date', 'Financial year', 'Net, ₹ cr', 'Corporation tax, ₹ cr', 'Income tax and STT, ₹ cr'],
    paths.flatMap(p => p.points.map(q => [fmtDate(q.date), p.fy, plain(q.total), plain(q.corporate), plain(q.personal)])));

  // growth at each release, broken at the start of each financial year
  const day = iso => Date.parse(iso) / 864e5;
  const t0 = day(y.track[0].date), t1 = day(y.track[y.track.length - 1].date);
  const fys = [...new Set(y.track.map(t => t.fy))];
  const marks = fys.map(fy => ({ x: Math.max(t0, day(`${yr(fy)}-04-01`)), label: fyS(fy) }));
  const ticks = [];
  for (let v = yr(fys[0]); v <= yr(fys[fys.length - 1]); v++) {
    for (const [m, name] of [['04', 'Apr'], ['10', 'Oct']]) {
      const x = day(`${v}-${m}-01`);
      if (x >= t0 - 20 && x <= t1 + 5) ticks.push({ x: Math.max(x, t0), label: `${name} ${v}` });
    }
  }
  lines($('ytd-track'), {
    label: 'Growth in net collections on a year earlier, corporation tax and income tax',
    series: [
      { name: 'Corporation tax', color: C.corp, points: y.track.map(t => ({ x: day(t.date), y: t.corporate, seg: t.fy })) },
      { name: 'Income tax and STT', color: C.pers, points: y.track.map(t => ({ x: day(t.date), y: t.personal, seg: t.fy })) },
    ],
    xDomain: [t0, t1], zero: true, endLabels: false, vlines: marks, xTicks: ticks,
    yFmt: v => v.toFixed(0) + '%', tipFmt: v => pct(v),
    tipTitle: x => { const t = y.track.reduce((b, r) => Math.abs(day(r.date) - x) < Math.abs(day(b.date) - x) ? r : b); return fmtDate(t.date); },
    tipExtra: x => { const t = y.track.reduce((b, r) => Math.abs(day(r.date) - x) < Math.abs(day(b.date) - x) ? r : b); return trow('All direct taxes', pct(t.total)) + trow('Refunds', pct(t.refunds)); },
  });
  tableView('ytd-track-tv', ['Release', 'Financial year', 'Corporation tax', 'Income tax and STT', 'All direct taxes', 'Refunds'],
    y.track.map(t => [fmtDate(t.date), t.fy, pct(t.corporate), pct(t.personal), pct(t.total), pct(t.refunds)]));

  const repro = Object.entries(D.sources).filter(([id, s]) => id.startsWith('itd_dtc_') && s.reproduced).map(([id]) => fmtDate(id.slice(8)));
  $('ytd-note').textContent = `Income tax and STT is non-corporate tax plus securities transaction tax, which the department reports separately. Each growth figure compares two columns of the same release. ${repro.length ? `The department’s releases of ${repro.join(', ')} are not in the web archive, so they are read from the tables reproduced by TaxGuru and TaxClue (see Sources). ` : ''}${reproduced ? 'The latest figures are therefore from a reproduction of the official table.' : ''}`;
}

// ---- advance tax -------------------------------------------------------------
function renderAdvance() {
  const rows = D.advance.filter(a => a.corporate_growth != null);
  const last = rows[rows.length - 1];
  const before = rows.find(a => a.instalment === last.instalment && yr(a.fy) === yr(last.fy) - 1);
  tiles('adv-tiles', [
    { label: `Companies, to ${fmtDate(last.date)}`, value: lakh(last.corporate), note: `${pct(last.corporate_growth)} on a year earlier` },
    { label: 'Same instalment a year earlier', value: before ? pct(before.corporate_growth) : '–', note: before ? `companies’ growth to ${fmtDate(before.date)}` : '' },
    { label: `Non-corporate, to ${fmtDate(last.date)}`, value: lakh(last.personal), note: `${pct(last.personal_growth)} on a year earlier` },
    { label: 'Same instalment a year earlier', value: before ? pct(before.personal_growth) : '–', note: before ? `non-corporate growth to ${fmtDate(before.date)}` : '' },
  ]);
  const seen = new Set();
  columns($('adv-chart'), {
    label: 'Growth in advance tax at each instalment, companies and non-corporate taxpayers',
    cats: rows.map(a => {
      const first = !seen.has(a.fy); seen.add(a.fy);
      return { label: a.instalment.slice(0, 3), sub: first ? fyS(a.fy) : '', title: `${a.instalment} instalment, FY ${a.fy} (to ${fmtDate(a.date)})` };
    }),
    series: [{ name: 'Companies', color: C.corp, values: rows.map(a => a.corporate_growth) },
      { name: 'Non-corporate', color: C.pers, values: rows.map(a => a.personal_growth) }],
    yFmt: v => v.toFixed(0) + '%',
    tip: i => { const a = rows[i]; return trow('Companies', `${pct(a.corporate_growth)} · ${lakhS(a.corporate)}`, C.corp, 'bx') + trow('Non-corporate', `${pct(a.personal_growth)} · ${lakhS(a.personal)}`, C.pers, 'bx') + trow('All', pct(a.total_growth)); },
  });
  tableView('adv-chart-tv', ['Date', 'Instalment', 'Companies, ₹ cr', 'Growth', 'Non-corporate, ₹ cr', 'Growth', 'All, growth'],
    D.advance.map(a => [fmtDate(a.date), `${a.instalment}, FY ${a.fy}`, plain(a.corporate), pct(a.corporate_growth), plain(a.personal), pct(a.personal_growth), pct(a.total_growth)]));
}

// ---- the long run ------------------------------------------------------------
function renderLong() {
  const s = D.long.series;
  const first = s[0], last = s[s.length - 1];
  const over = s.filter(r => r.personal > r.corporate);
  const firstOver = over[0];
  let since = null;
  for (let i = s.length - 1; i >= 0 && s[i].personal > s[i].corporate; i--) since = s[i];
  const back = s.find(r => yr(r.fy) === yr(last.fy) - 10);
  const g = k => cagr(last[k], back[k], 10);
  $('long-sub').textContent = `Corporation tax and income tax (with STT) from FY ${first.fy} to FY ${last.fy}. Over the last ten years corporation tax grew ${share(g('corporate'))} a year and income tax ${share(g('personal'))}.`
    + (firstOver ? ` Income tax first passed corporation tax in FY ${firstOver.fy}${since && since.fy !== firstOver.fy ? `, and has been larger every year since FY ${since.fy}` : ''}.` : '');
  const amount = state.long === 'amount';
  $('long-cap').textContent = amount ? 'Net collections, ₹ lakh crore' : 'Share of all direct taxes, %';
  const val = (r, k) => amount ? r[k] / 1e5 : r[k] / r.total * 100;
  const tick5 = s.filter(r => yr(r.fy) % 5 === 0).map(r => ({ x: yr(r.fy), label: r.fy }));
  lines($('long-chart'), {
    label: 'Corporation tax and income tax since FY ' + first.fy,
    series: [
      { name: 'Corporation tax', color: C.corp, points: s.map(r => ({ x: yr(r.fy), y: val(r, 'corporate') })) },
      { name: 'Income tax and STT', color: C.pers, points: s.map(r => ({ x: yr(r.fy), y: val(r, 'personal') })) },
    ],
    xTicks: tick5, fromZero: amount, height: 300,
    yFmt: v => amount ? v.toFixed(0) : v.toFixed(0) + '%',
    tipFmt: v => amount ? '₹' + v.toFixed(2) + ' lakh cr' : share(v),
    tipTitle: x => { const r = s.find(q => yr(q.fy) === x); return `FY ${r.fy}${r.status === 'provisional' ? ' (provisional)' : ''}`; },
  });
  tableView('long-chart-tv', ['Financial year', 'Corporation tax, ₹ cr', 'Income tax and STT, ₹ cr', 'Other, ₹ cr', 'Total, ₹ cr', 'Income tax share'],
    s.map(r => [r.fy + (r.status === 'provisional' ? ' (provisional)' : ''), plain(r.corporate), plain(r.personal), plain(r.other), plain(r.total), share(r.personal / r.total * 100)]));

  const gdp = D.long.gdp;
  lines($('long-gdp'), {
    label: 'Direct taxes as a share of GDP',
    series: [{ name: 'Direct taxes / GDP', color: C.ink, points: gdp.map(r => ({ x: yr(r.fy), y: r.ratio })) }],
    xTicks: gdp.filter(r => yr(r.fy) % 5 === 0).map(r => ({ x: yr(r.fy), label: r.fy })), fromZero: true, endLabels: false,
    yFmt: v => v.toFixed(0) + '%', tipFmt: v => v.toFixed(2) + '%',
    tipTitle: x => 'FY ' + gdp.find(r => yr(r.fy) === x).fy,
    tipExtra: x => { const r = gdp.find(q => yr(q.fy) === x); return trow('Direct tax growth', pct(r.tax_growth)) + trow('GDP growth', pct(r.gdp_growth)); },
  });
  tableView('long-gdp-tv', ['Financial year', 'Direct taxes / GDP', 'Direct tax growth', 'Nominal GDP growth', 'Buoyancy'],
    gdp.map(r => [r.fy, r.ratio.toFixed(2) + '%', pct(r.tax_growth), pct(r.gdp_growth), r.buoyancy == null ? '–' : r.buoyancy.toFixed(2)]));
  const bu = gdp.filter(r => yr(r.fy) >= 2001);
  columns($('long-buoy'), {
    label: 'Buoyancy of direct taxes',
    cats: bu.map(r => ({ label: "'" + r.fy.slice(5), title: 'FY ' + r.fy })),
    series: [{ name: 'Buoyancy', color: C.ink2, values: bu.map(r => r.buoyancy) }],
    refs: [{ y: 1, label: '1.0 = in step with GDP' }],
    yFmt: v => v.toFixed(1),
    tip: i => { const r = bu[i]; return trow('Buoyancy', r.buoyancy == null ? 'Not meaningful' : r.buoyancy.toFixed(2)) + trow('Direct tax growth', pct(r.tax_growth)) + trow('GDP growth', pct(r.gdp_growth)); },
  });
  tableView('long-buoy-tv', ['Financial year', 'Buoyancy'], bu.map(r => [r.fy, r.buoyancy == null ? '–' : r.buoyancy.toFixed(2)]));
  $('long-note').textContent = `FY 1995-96 to 1999-2000 are from the Department of Revenue; FY 2000-01 to ${s[s.length - 2].fy} from the Income Tax Department’s time series; FY ${last.fy} is provisional, from the department’s release of 31 March ${yr(last.fy) + 1}. The ratio to GDP and buoyancy are as the department publishes them, on the GDP series it used; they are not restated for the 2022-23 GDP base. Buoyancy is blank for FY 2020-21, when both taxes and GDP fell.`;
}

// ---- where profits are made --------------------------------------------------
function coYear() { return D.companies.years.includes(state.coYear) ? state.coYear : D.companies.years[D.companies.years.length - 1]; }

function renderSectors() {
  const co = D.companies, y = coYear(), b = state.coBase === y ? co.years[0] : state.coBase;
  const span = yr(y) - yr(b);
  const summ = co.summary.find(s => s.fy === y);
  const yrs = co.sectors.filter(s => s.years[y]);
  const big = yrs.filter(s => s.years[y].share >= 0.5);
  const rest = yrs.filter(s => s.years[y].share < 0.5);
  const sum = (list, yy, k) => list.reduce((t, s) => t + (s.years[yy]?.[k] || 0), 0);
  $('sec-sub').textContent = `Profit before tax of profit-making companies, by industry, from the company statement in each year’s Receipt Budget, which analyses every company return filed electronically for the year. In FY ${y}, ${count(summ.companies)} companies filed; ${count(summ.profit_companies)} made a profit, together ${lakh(summ.profit_pbt)}, and ${count(summ.loss_companies)} made losses of ${lakh(summ.losses)}.`;
  $('sec-cap').textContent = `Share of profits by industry, FY ${y}${y !== b ? `, against FY ${b}` : ''}. Select an industry to see the lines inside it.`;
  $('sec-legend').replaceChildren(...legend([{ name: `Share of profits, FY ${y}`, color: C.corp, kind: 'box' }, ...(y !== b ? [{ name: `FY ${b}`, kind: 'tick' }] : [])]).childNodes);
  const max = Math.max(...yrs.map(s => Math.max(s.years[y].share, s.years[b]?.share || 0)));
  const rowOf = s => {
    const a = s.years[y], z = s.years[b];
    const g = z ? cagr(a.pbt, z.pbt, span) : null;
    return {
      key: s.sector, name: s.sector, bars: [{ v: a.share, color: C.corp }], tick: y !== b && z ? z.share : null,
      cells: [share(a.share), crore(a.pbt), share(a.etr), y !== b ? (g == null ? '–' : pct(g)) : '–'],
      tip: thead(s.sector) + trow(`Share of profits, FY ${y}`, share(a.share, 2)) + (z ? trow(`Share, FY ${b}`, share(z.share, 2)) : '')
        + trow('Profit before tax', crore(a.pbt)) + trow('Tax payable', crore(a.tax)) + trow('Effective tax rate', share(a.etr)) + trow('Companies', plain(a.companies))
        + (g != null ? trow(`Profit growth a year since FY ${b}`, pct(g)) : ''),
    };
  };
  const restRow = rest.length ? {
    key: '_rest', name: `${rest.length} smaller industries`, cls: 'dim', bars: [{ v: sum(rest, y, 'share'), color: C.ctx }], tick: y !== b ? sum(rest, b, 'share') : null,
    cells: [share(sum(rest, y, 'share')), crore(sum(rest, y, 'pbt')), share(sum(rest, y, 'tax') / sum(rest, y, 'pbt') * 100), '–'],
    tip: thead('Smaller industries') + `<div class="sub">${esc(rest.map(s => s.sector).join(', '))}</div>`,
  } : null;
  rowList($('sec-rows'), [...big.map(rowOf), restRow].filter(Boolean), {
    cols: '170px minmax(80px, 1fr) 56px 120px 56px 90px', colsS: '110px minmax(50px, 1fr) 50px 50px', max,
    head: ['Industry', '', 'Share', 'Profit', 'Tax rate', y !== b ? `A year since ${fyS(b)}` : ''], hideS: [3, 5],
    onPick: k => { state.sector = k; render(); }, focus: state.sector,
  });
  tableView('sec-rows-tv', ['Industry', `Share, FY ${y}`, `Share, FY ${b}`, 'Profit before tax, ₹ cr', 'Tax payable, ₹ cr', 'Effective tax rate', 'Companies', `Profit growth a year since FY ${b}`],
    yrs.map(s => { const a = s.years[y], z = s.years[b]; return [s.sector, share(a.share, 2), z ? share(z.share, 2) : '–', plain(a.pbt), plain(a.tax), share(a.etr), plain(a.companies), z ? pct(cagr(a.pbt, z.pbt, span)) : '–']; }));

  // the lines inside the chosen industry
  const sector = yrs.some(s => s.sector === state.sector) ? state.sector : yrs[0].sector;
  const lns = co.lines.filter(l => l.fy === y && l.sector === sector).sort((p, q) => q.pbt - p.pbt);
  const tot = lns.reduce((t, l) => t + l.pbt, 0);
  $('sec-detail-cap').textContent = `Inside ${sector}, FY ${y}`;
  const head = ['Line', 'Companies', 'Profit, ₹ cr', 'Share of industry', 'Tax rate', 'Growth on last edition'];
  $('sec-detail').replaceChildren(
    el('thead', {}, el('tr', {}, head.map((h, i) => el('th', { class: i ? null : 'l', text: h })))),
    el('tbody', {}, lns.map(l => el('tr', {},
      el('td', { class: 'l', text: l.line }), el('td', { text: plain(l.companies) }), el('td', { text: plain(l.pbt) }),
      el('td', { text: share(l.pbt / tot * 100) }), el('td', { text: share(l.etr) }),
      el('td', { text: l.prev_pbt ? `${pct((l.pbt / l.prev_pbt - 1) * 100)} on FY ${l.prev_fy}` : '–' })))));
  const src = lns[0] && D.sources[lns[0].source];
  $('sec-detail-note').textContent = `Lines are as the statement names them (${src ? src.title : ''}, page ${lns[0]?.page ?? '–'}). The list of lines changes between editions, so growth is shown only where the previous edition used the same line.`;

  // effective tax rate by industry, against all companies
  const allEtr = summ.etr;
  const byEtr = [...big].sort((p, q) => p.years[y].etr - q.years[y].etr);
  $('sec-etr-cap').textContent = `Effective tax rate by industry, FY ${y}: tax payable as a share of profit before tax. The dashed line is all profit-making companies, ${share(allEtr)}.`;
  rowList($('sec-etr'), byEtr.map(s => ({
    key: s.sector, name: s.sector, bars: [{ v: s.years[y].etr, color: C.corp }],
    cells: [share(s.years[y].etr), share(s.years[y].share)],
    tip: thead(s.sector) + trow('Effective tax rate', share(s.years[y].etr)) + trow('All companies', share(allEtr)) + trow('Share of profits', share(s.years[y].share)),
  })), { cols: '170px minmax(80px, 1fr) 60px 90px', colsS: '110px minmax(50px, 1fr) 50px', hideS: [3], max: Math.max(35, ...byEtr.map(s => s.years[y].etr)), ref: allEtr,
    head: ['Industry', '', 'Tax rate', 'Share of profits'], onPick: k => { state.sector = k; render(); $('sec-detail-fig').scrollIntoView({ behavior: smooth(), block: 'nearest' }); }, focus: sector });
  tableView('sec-etr-tv', ['Industry', 'Effective tax rate', 'Share of profits'], byEtr.map(s => [s.sector, share(s.years[y].etr), share(s.years[y].share, 2)]));

  const missing = D.companies.size_years.filter(v => !co.years.includes(v));
  $('sec-note').textContent = `Industry figures cover FY ${co.years[0]} to FY ${co.years[co.years.length - 1]}. ${missing.length ? `FY ${missing.join(', ')} used an older list of industries, so it appears only in the company-size figures below. ` : ''}The statement for FY 2020-21 was published as scanned images and is not included. Industries with less than 0.5% of profits are grouped. “A year” growth is compound annual growth in profit before tax.`;
}

// ---- who makes the profits ---------------------------------------------------
const BAND = { '0-1': 'Up to ₹1 cr', '1-10': '₹1–10 cr', '10-50': '₹10–50 cr', '50-100': '₹50–100 cr', '100-500': '₹100–500 cr', '>500': 'Over ₹500 cr' };
const BAND_S = { '0-1': '<1', '1-10': '1–10', '10-50': '10–50', '50-100': '50–100', '100-500': '100–500', '>500': '500+' };

function renderSize() {
  const co = D.companies, ys = co.size_years;
  const y = ys.includes(state.coYear) ? state.coYear : ys[ys.length - 1];
  const f0 = ys[0];
  const pick = (yy, band) => co.size[yy].find(b => b.band === band);
  const big = pick(y, '>500'), all = pick(y, 'all'), big0 = pick(f0, '>500');
  const summ = co.summary.find(s => s.fy === y);
  tiles('size-tiles', [
    { label: 'Companies with profits over ₹500 crore', value: plain(big.companies), note: y !== f0 ? `${plain(big0.companies)} in FY ${f0}` : `FY ${y}` },
    { label: 'Their share of all profits', value: share(big.share_pbt), note: `and ${share(big.share_tax)} of the tax` },
    { label: 'Their effective tax rate', value: share(big.etr), note: `against ${share(all.etr)} for all companies` },
    { label: 'Companies that made a loss', value: count(summ.loss_companies), note: `losses of ${lakh(summ.losses)} in FY ${y}` },
  ]);
  // a missing year shows as a gap, not as a straight line across it
  const years = [];
  for (let v = yr(f0); v <= yr(ys[ys.length - 1]); v++) years.push(v);
  const at = (v, band, k) => { const fy = ys.find(q => yr(q) === v); return fy ? pick(fy, band)[k] : null; };
  const fyOf = v => `${v}-${String((v + 1) % 100).padStart(2, '0')}`;
  const ticks = years.filter((v, i) => i % 2 === 0 || i === years.length - 1).map(v => ({ x: v, label: fyOf(v) }));
  lines($('size-share'), {
    label: 'Share of profits earned by companies with profits over ₹500 crore',
    series: [{ name: 'Over ₹500 crore', color: C.corp, dots: true, points: years.map(v => ({ x: v, y: at(v, '>500', 'share_pbt') })) }],
    xTicks: ticks, endLabels: false, yFmt: v => v.toFixed(0) + '%', tipFmt: v => share(v),
    tipTitle: v => 'FY ' + fyOf(v), tipExtra: v => at(v, '>500', 'companies') == null ? '' : trow('Companies', plain(at(v, '>500', 'companies'))) + trow('Share of tax', share(at(v, '>500', 'share_tax'))),
  });
  tableView('size-share-tv', ['Financial year', 'Companies over ₹500 crore', 'Share of profits', 'Share of tax'],
    ys.map(fy => { const r = pick(fy, '>500'); return [fy, plain(r.companies), share(r.share_pbt), share(r.share_tax)]; }));
  lines($('size-etr'), {
    label: 'Effective tax rate, largest companies against all companies',
    series: [
      { name: 'Over ₹500 crore', color: C.corp, dots: true, points: years.map(v => ({ x: v, y: at(v, '>500', 'etr') })) },
      { name: 'All companies', color: C.ctx, dots: true, points: years.map(v => ({ x: v, y: at(v, 'all', 'etr') })) },
    ],
    xTicks: ticks, yFmt: v => v.toFixed(0) + '%', tipFmt: v => share(v), tipTitle: v => 'FY ' + fyOf(v),
  });
  tableView('size-etr-tv', ['Financial year', 'Over ₹500 crore', 'All companies'], ys.map(fy => [fy, share(pick(fy, '>500').etr), share(pick(fy, 'all').etr)]));

  const bands = co.size[y].filter(b => BAND[b.band]);
  $('size-bands-cap').textContent = `Effective tax rate by profit before tax (₹ crore), FY ${y}`;
  columns($('size-bands'), {
    label: 'Effective tax rate by size of profit',
    cats: bands.map(b => ({ label: BAND[b.band], short: BAND_S[b.band], sub: share(b.etr), title: `Profit ${BAND[b.band]}` })),
    series: [{ name: 'Effective tax rate', color: C.corp, values: bands.map(b => b.etr) }],
    refs: [{ y: all.etr, label: `All companies ${share(all.etr)}` }], height: 250,
    yFmt: v => v.toFixed(0) + '%',
    tip: i => { const b = bands[i]; return trow('Effective tax rate', share(b.etr), C.corp, 'bx') + trow('Companies', plain(b.companies)) + trow('Share of profits', share(b.share_pbt)) + trow('Share of tax', share(b.share_tax)); },
  });
  tableView('size-bands-tv', ['Profit before tax', 'Companies', 'Share of profits', 'Share of tax', 'Effective tax rate'],
    co.size[y].map(b => [BAND[b.band] || ({ '<0': 'Loss', '0': 'Nil', all: 'All companies' }[b.band] || b.band), plain(b.companies), share(b.share_pbt), share(b.share_tax), share(b.etr)]));
  const indEtr = co.summary.find(s => s.fy === y)?.etr;
  $('size-note').textContent = `From Table 1 of each year’s company statement (Receipt Budget). Effective tax rate is tax payable as a share of profit before tax. Table 1 puts the rate for all companies at ${share(all.etr)} in FY ${y}${indEtr ? `; the statement’s industry table, used above, totals ${share(indEtr)}. The statement does not reconcile the two` : ''}. FY 2020-21 is missing because its statement was published as scanned images.`;
}

// ---- filers ------------------------------------------------------------------
function renderFilers() {
  const fl = D.filers, who = state.who, ay = state.ay, by = fl.by[who];
  const a0 = fl.ays[0], d = by[ay], d0 = by[a0];
  const whoL = who === 'individual' ? 'Individuals' : 'All filers';
  $('filers-sub').textContent = `Income tax returns for each assessment year, by gross total income (income before deductions). ${ayL(ay)} covers income earned in FY ${yr(ay) - 1}-${ay.slice(2, 4)}: ${count(d.returns)} returns from ${who === 'individual' ? 'individuals' : 'all kinds of filer'}, reporting ${lakh(d.income)} of income and ${lakh(d.tax)} of tax payable.`;
  const nilTax = d.tax_groups[0].returns / d.returns * 100;
  tiles('filers-tiles', [
    { label: 'Returns', value: count(d.returns), note: ay !== a0 ? `${count(d0.returns)} for ${ayL(a0)}` : ayL(ay) },
    { label: 'Reporting over ₹1 crore', value: count(d.over_1cr), note: ay !== a0 ? `${(d.over_1cr / d0.over_1cr).toFixed(1)} times ${ayL(a0)}` : ayL(ay) },
    { label: 'Their share of income', value: share(d.over_1cr_income / d.income * 100), note: `over ₹50 lakh: ${share(d.over_50l_income / d.income * 100)}` },
    { label: 'Returns with no tax to pay', value: share(nilTax, 0), note: ay !== a0 ? `${share(d0.tax_groups[0].returns / d0.returns * 100, 0)} for ${ayL(a0)}` : ayL(ay) },
  ]);
  $('filers-bands-cap').textContent = `${whoL}: returns and income by gross total income, ${ayL(ay)}`;
  $('filers-legend').replaceChildren(...legend([{ name: 'Share of returns', color: C.ctx, kind: 'box' }, { name: 'Share of income', color: C.corp, kind: 'box' }]).childNodes);
  const gs = d.groups;
  rowList($('filers-bands'), fl.groups.map((name, i) => {
    const g = gs[i], r = g.returns / d.returns * 100, inc = g.income / d.income * 100;
    return {
      key: name, name, bars: [{ v: r, color: C.ctx }, { v: inc, color: C.corp }], cells: [share(r), share(inc)],
      tip: thead(name) + trow('Returns', `${count(g.returns)} · ${share(r)}`, C.ctx, 'bx') + trow('Income', `${lakhS(g.income)} · ${share(inc)}`, C.corp, 'bx'),
    };
  }), { cols: '120px minmax(60px, 1fr) 56px 56px', max: Math.max(...gs.map(g => Math.max(g.returns / d.returns, g.income / d.income))) * 100, head: ['Income', '', 'Returns', 'Income'] });
  tableView('filers-bands-tv', ['Gross total income', 'Returns', 'Share of returns', 'Income, ₹ cr', 'Share of income'],
    fl.groups.map((name, i) => { const g = gs[i]; return [name, plain(g.returns), share(g.returns / d.returns * 100), plain(g.income), share(g.income / d.income * 100)]; }));

  const tg = d.tax_groups;
  $('filers-tax-cap').textContent = `${whoL}: returns and tax by size of the tax bill, ${ayL(ay)}`;
  $('filers-tax-legend').replaceChildren(...legend([{ name: 'Share of returns', color: C.ctx, kind: 'box' }, { name: 'Share of tax', color: C.corp, kind: 'box' }]).childNodes);
  rowList($('filers-tax'), fl.tax_groups.map((name, i) => {
    const g = tg[i], r = g.returns / d.returns * 100, t = g.tax / d.tax * 100;
    return {
      key: name, name, bars: [{ v: r, color: C.ctx }, { v: t, color: C.corp }], cells: [share(r), share(t)],
      tip: thead('Tax bill: ' + name) + trow('Returns', `${count(g.returns)} · ${share(r)}`, C.ctx, 'bx') + trow('Tax payable', `${lakhS(g.tax)} · ${share(t)}`, C.corp, 'bx'),
    };
  }), { cols: '120px minmax(60px, 1fr) 56px 56px', max: Math.max(...tg.map(g => Math.max(g.returns / d.returns, g.tax / d.tax))) * 100, head: ['Tax bill', '', 'Returns', 'Tax'] });
  tableView('filers-tax-tv', ['Tax payable', 'Returns', 'Share of returns', 'Tax, ₹ cr', 'Share of tax'],
    fl.tax_groups.map((name, i) => { const g = tg[i]; return [name, plain(g.returns), share(g.returns / d.returns * 100), plain(g.tax), share(g.tax / d.tax * 100)]; }));

  $('filers-top-cap').textContent = `${whoL} reporting more than ₹50 lakh and ₹1 crore, lakh`;
  lines($('filers-top'), {
    label: 'Returns reporting high incomes',
    series: [
      { name: 'Over ₹50 lakh', color: C.corp, dots: true, points: fl.ays.map(a => ({ x: yr(a), y: by[a].over_50l / 1e5 })) },
      { name: 'Over ₹1 crore', color: C.pers, dots: true, points: fl.ays.map(a => ({ x: yr(a), y: by[a].over_1cr / 1e5 })) },
    ],
    xTicks: fl.ays.filter((a, i) => i % 2 === 0 || i === fl.ays.length - 1).map(a => ({ x: yr(a), label: a })), fromZero: true,
    yFmt: v => (v % 1 ? v.toFixed(1) : v.toFixed(0)), tipFmt: v => v.toFixed(2) + ' lakh', tipTitle: x => ayL(fl.ays.find(a => yr(a) === x)),
  });
  tableView('filers-top-tv', ['Assessment year', 'Over ₹50 lakh', 'Over ₹1 crore', 'Share of income, over ₹50 lakh', 'Share of income, over ₹1 crore'],
    fl.ays.map(a => [a, plain(by[a].over_50l), plain(by[a].over_1cr), share(by[a].over_50l_income / by[a].income * 100), share(by[a].over_1cr_income / by[a].income * 100)]));

  const mixShare = a => { const m = by[a].mix, t = Object.values(m).reduce((s, v) => s + v, 0); return Object.fromEntries(Object.entries(m).map(([k, v]) => [k, v / t * 100])); };
  const m1 = mixShare(ay), m0 = mixShare(a0);
  $('filers-mix-cap').textContent = `Where ${who === 'individual' ? 'individuals’' : 'filers’'} income comes from, ${ayL(ay)}`;
  $('filers-mix-legend').replaceChildren(...legend([{ name: ayL(ay), color: C.corp, kind: 'box' }, ...(ay !== a0 ? [{ name: ayL(a0), kind: 'tick' }] : [])]).childNodes);
  rowList($('filers-mix'), fl.mix_heads.map(([k, name]) => ({
    key: k, name, bars: [{ v: m1[k], color: C.corp }], tick: ay !== a0 ? m0[k] : null,
    cells: [share(m1[k]), ay !== a0 ? pts(m1[k] - m0[k]) : '–'],
    tip: thead(name) + trow(ayL(ay), `${share(m1[k])} · ${lakhS(by[ay].mix[k])}`) + (ay !== a0 ? trow(ayL(a0), share(m0[k])) : ''),
  })), { cols: '180px minmax(60px, 1fr) 56px 72px', colsS: '124px minmax(50px, 1fr) 50px 60px', max: Math.max(...Object.values(m1), ...Object.values(m0)), head: ['Income from', '', 'Share', ay !== a0 ? `Since ${a0.slice(0, 4)}` : ''] });
  tableView('filers-mix-tv', ['Income from', ...fl.ays.map(a => ayL(a))], fl.mix_heads.map(([k, name]) => [name, ...fl.ays.map(a => share(mixShare(a)[k]))]));

  const P = fl.people, tp = P['taxpayers|Individual'], rf = P['return_filers|Individual'];
  const yrsP = [...new Set([...Object.keys(tp), ...Object.keys(rf)])].sort();
  lines($('filers-people'), {
    label: 'Individual taxpayers and return filers',
    series: [
      { name: 'Paid tax (incl. deducted at source)', end: 'Paid tax', color: C.corp, points: yrsP.map(v => ({ x: yr(v), y: tp[v] != null ? tp[v] / 1e7 : null })) },
      { name: 'Filed a return', end: 'Filed', color: C.pers, points: yrsP.map(v => ({ x: yr(v), y: rf[v] != null ? rf[v] / 1e7 : null })) },
    ],
    xTicks: yrsP.filter((v, i) => i % 3 === 0 || i === yrsP.length - 1).map(v => ({ x: yr(v), label: v })), fromZero: true, height: 240,
    yFmt: v => v.toFixed(0), tipFmt: v => v.toFixed(2) + ' crore', tipTitle: x => yrsP.find(v => yr(v) === x),
  });
  tableView('filers-people-tv', ['Year', 'Individual taxpayers (assessment year)', 'Individuals filing (financial year)'], yrsP.map(v => [v, plain(tp[v]), plain(rf[v])]));
  $('filers-note').textContent = `Assessment years ${['2015-16', '2018-19'].filter(a => !fl.ays.includes(a)).join(' and ')} are not included. The department publishes 22 income ranges; they are grouped here. Gross total income is before deductions such as section 80C. Capital gains include long- and short-term gains. The department groups tax payable by the size of the tax bill, not by income, so tax cannot be split by income band.`;
}

// ---- states ------------------------------------------------------------------
function renderStates() {
  const st = D.states, y = st.years[st.years.length - 1], b = st.years[0], span = yr(y) - yr(b);
  const tot = st.total;
  const top = st.rows.slice(0, 15), rest = st.rows.slice(15);
  $('states-sub').textContent = `Net direct tax collections by the state where they were collected, FY ${b} to FY ${y}. Tax is collected where the taxpayer is assessed, which for most large companies is the state of their head office, so this shows where companies are based as much as where incomes are earned.`;
  $('states-cap').textContent = `Share of collections, FY ${y}`;
  $('states-legend').replaceChildren(...legend([{ name: `FY ${y}`, color: C.corp, kind: 'box' }, { name: `FY ${b}`, kind: 'tick' }]).childNodes);
  const mk = (name, now, then, cls) => ({
    key: name, name, cls, bars: [{ v: now / tot[y] * 100, color: cls ? C.ctx : C.corp }], tick: then != null ? then / tot[b] * 100 : null,
    cells: [share(now / tot[y] * 100), crore(now), then ? pct(cagr(now, then, span)) : '–'],
    tip: thead(name) + trow(`FY ${y}`, `${crore(now)} · ${share(now / tot[y] * 100)}`) + (then != null ? trow(`FY ${b}`, `${crore(then)} · ${share(then / tot[b] * 100)}`) + trow('Growth a year', pct(cagr(now, then, span))) : ''),
  });
  const restNow = rest.reduce((t, s) => t + (s.values[y] || 0), 0), restThen = rest.reduce((t, s) => t + (s.values[b] || 0), 0);
  const rows = [...top.map(s => mk(s.state, s.values[y], s.values[b])),
    mk(`${rest.length} other states and UTs`, restNow, restThen, 'dim'),
    mk('Not assigned to a state', st.central[y], st.central[b], 'dim')];
  rowList($('states-rows'), rows, {
    cols: '190px minmax(80px, 1fr) 56px 120px 84px', colsS: '110px minmax(50px, 1fr) 50px 70px', max: Math.max(...rows.map(r => Math.max(r.bars[0].v, r.tick || 0))),
    head: ['State', '', 'Share', 'Collected', `A year since ${fyS(b)}`], hideS: [3],
  });
  tableView('states-rows-tv', ['State', ...st.years.map(v => 'FY ' + v)], [...st.rows.map(s => [s.state, ...st.years.map(v => plain(s.values[v]))]),
    ['Not assigned to a state', ...st.years.map(v => plain(st.central[v]))], ['Total', ...st.years.map(v => plain(tot[v]))]]);
  const sp = st.split, prev = st.years[st.years.indexOf(y) - 2] || b, mid = st.years[st.years.indexOf(y) - 1];
  $('states-note').textContent = `Andhra Pradesh and Telangana are shown together: in FY ${mid} collections moved from Andhra Pradesh’s books to Telangana’s (Andhra Pradesh ${crore(sp[prev]['Andhra Pradesh'])} in FY ${prev}, ${crore(sp[mid]['Andhra Pradesh'])} in FY ${mid}; Telangana ${crore(sp[prev].Telangana)} and ${crore(sp[mid].Telangana)}). “Not assigned to a state” is tax deducted at source by central government offices, tax from non-residents and unapportioned amounts. Growth is compound annual growth.`;
}

// ---- sources -----------------------------------------------------------------
function renderSources() {
  const S = D.sources;
  const link = (id, text) => { const s = S[id]; return s ? el('a', { href: s.url, text: text || s.title, rel: 'noopener' }) : null; };
  const copy = id => { const s = S[id]; return s && s.copy && s.copy !== s.url ? [' · ', el('a', { class: 'copy', href: s.copy, rel: 'noopener', text: s.reproduced ? 'reproduction used' : 'archived copy used' })] : []; };
  const ids = pre => Object.keys(S).filter(k => k.startsWith(pre)).sort();
  const group = (title, items) => el('div', {}, el('h3', { text: title }), el('ul', {}, items.map(i => el('li', {}, i))));
  const rel = ids('itd_dtc_').reverse();
  $('sources').replaceChildren(
    group('Income Tax Department', [
      [link('itd_timeseries'), ...copy('itd_timeseries')],
      ['Income Tax Return statistics, by assessment year: ', ...ids('itd_itr_').flatMap((id, i) => [i ? ', ' : '', link(id, 'AY ' + id.slice(8)), ...(S[id].copy ? [' (', el('a', { class: 'copy', href: S[id].copy, rel: 'noopener', text: 'archived' }), ')'] : [])])],
      ['Direct tax collection releases (marked * where read from a reproduction of the official table): ',
        el('ul', { class: 'dates' }, rel.map(id => el('li', {}, link(id, fmtDate(id.slice(8)) + (S[id].reproduced ? '*' : '')), ...(S[id].reproduced ? [' (', el('a', { class: 'copy', href: S[id].copy, rel: 'noopener', text: new URL(S[id].copy).hostname.replace('www.', '') }), ')'] : []))))],
      'The department’s website blocks automated downloads; originals were taken from the Internet Archive’s copies of the same URLs. The FY 2026-27 releases of 17 June, 13 July, 17 September and 10 November are not archived and were read from TaxGuru and TaxClue, which reproduce the department’s table; their reproduction of the 14 October release matches the original exactly.',
    ]),
    group('Union Budget', [
      ['Receipt Budget, statement of revenue impact of tax incentives (company profits by industry and size), editions ',
        ...ids('rb_annex7_').flatMap((id, i) => [i ? ', ' : '', link(id, id.slice(10))]), ', and the full Receipt Budget 2025-26 for the FY 2022-23 industry table: ', link('rb_allrec_2025-26', 'Receipt Budget 2025-26')],
      [link('rb_tr_2026-27')],
    ]),
    group('Department of Revenue', [[link('dor_direct_taxes')]]),
    group('How the figures were made', [
      'The extraction step (python3 -m taxes.extract) reads each original and checks every table against its own totals: components against totals, gross less refunds against net, rows against the printed total. It stops on any difference it has not been told about. The build step (python3 -m taxes.build) does all arithmetic shown on this page.',
      'Shares, growth rates, the pace needed to meet the budget and “at this pace” estimates are calculated here from the published figures; they are not official estimates.',
    ]),
  );
  $('known').replaceChildren(...D.known.map(k => el('li', {}, el('b', { text: k.where + ': ' }), k.note)));
}

// ---- page map ------------------------------------------------------------------
const SECTIONS = [['sec-reads', 'Findings'], ['sec-ytd', 'This year'], ['sec-adv', 'Advance tax'], ['sec-long', 'Thirty years'],
  ['sec-sectors', 'Industries'], ['sec-size', 'Company size'], ['sec-filers', 'Filers'], ['sec-states', 'States'], ['sec-sources', 'Sources']];
let mapItems = [];
function buildMap() {
  mapItems = SECTIONS.map(([id, label]) => ({ sec: $(id), btn: el('button', { type: 'button', text: label, onclick: () => $(id).scrollIntoView({ behavior: smooth(), block: 'start' }) }) }));
  $('minimap').replaceChildren(...mapItems.map(m => m.btn), el('div', { class: 'view', id: 'map-view' }));
  let queued = false;
  addEventListener('scroll', () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; updateMap(); }); } }, { passive: true });
}
function updateMap() {
  if (!mapItems.length || !$('minimap').offsetParent) return;
  const tops = mapItems.map(m => m.sec.getBoundingClientRect().top + scrollY);
  const end = mapItems[mapItems.length - 1].sec.getBoundingClientRect().bottom + scrollY;
  mapItems.forEach((m, i) => { m.btn.style.flexGrow = Math.max(1, Math.round((tops[i + 1] ?? end) - tops[i])); });
  const toMap = yy => {
    if (yy <= tops[0]) return 0;
    for (let i = mapItems.length - 1; i >= 0; i--) {
      if (yy >= tops[i]) { const b = mapItems[i].btn, span = (tops[i + 1] ?? end) - tops[i]; return b.offsetTop + b.offsetHeight * Math.min(1, (yy - tops[i]) / span); }
    }
    return 0;
  };
  const a = toMap(scrollY), b = toMap(scrollY + innerHeight), view = $('map-view');
  view.style.top = a + 'px';
  view.style.height = Math.max(6, b - a) + 'px';
  const mark = scrollY + Math.min(160, innerHeight / 3);
  let current = 0;
  tops.forEach((t, i) => { if (mark >= t) current = i; });
  mapItems.forEach((m, i) => m.btn.setAttribute('aria-current', String(i === current)));
}

// ---- boot --------------------------------------------------------------------
function render() {
  writeHash();
  renderControls(); renderReads(); renderYtd(); renderAdvance(); renderLong(); renderSectors(); renderSize(); renderFilers(); renderStates();
  updateMap();
}

async function boot() {
  try {
    const res = await fetch('data/tax.json', { cache: 'no-cache' });
    if (!res.ok) throw new Error(res.status);
    D = await res.json();
  } catch (err) {
    $('state').replaceChildren('The data file is missing or unreadable. Build it with ', el('code', { text: 'python3 -m taxes.build' }), ' and reload.');
    return;
  }
  readHash();
  $('state').hidden = true;
  $('app').hidden = false;
  const m = D.meta;
  $('asof').textContent = `Collections to ${fmtDate(m.collectionsAsOf)} · company profits to FY ${m.companiesFy} · returns to AY ${m.filersAy}`;
  $('foot-made').textContent = `Built ${new Date(m.generatedAt).toLocaleString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })} from the files listed under Sources.`;
  renderSources(); buildMap(); render();
  addEventListener('hashchange', () => { readHash(); render(); });
  let timer, lastW = 0;
  new ResizeObserver(([e]) => {
    const w = Math.round(e.contentRect.width);
    if (w === lastW) return;
    lastW = w; clearTimeout(timer); timer = setTimeout(render, 150);
  }).observe(document.querySelector('.main'));
}
boot();
