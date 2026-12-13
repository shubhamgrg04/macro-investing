// Small SVG chart helpers. No dependencies.
const NS = 'http://www.w3.org/2000/svg';

export function el(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else if (k === 'html') node.innerHTML = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) if (kid != null) node.append(kid);
  return node;
}

export function sv(tag, attrs = {}, ...kids) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null) continue;
    if (k === 'text') node.textContent = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null) node.append(kid);
  return node;
}

// ---- tooltip -------------------------------------------------------------
const tip = () => document.getElementById('tip');
export function showTip(html, x, y) {
  const t = tip();
  t.innerHTML = html;
  t.hidden = false;
  const r = t.getBoundingClientRect();
  let left = x + 14, top = y + 14;
  if (left + r.width > innerWidth - 8) left = x - r.width - 14;
  if (top + r.height > innerHeight - 8) top = y - r.height - 14;
  t.style.left = Math.max(8, left) + 'px';
  t.style.top = Math.max(8, top) + 'px';
}
export function hideTip() { tip().hidden = true; }
export function tipRow(label, value, color) {
  const sw = color ? `<i style="background:${color}"></i>` : '';
  return `<div class="row"><span>${sw}${label}</span><b>${value}</b></div>`;
}

// ---- scales and ticks ----------------------------------------------------
export function niceTicks(lo, hi, count = 4) {
  if (lo === hi) { lo -= 1; hi += 1; }
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw);
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) ticks.push(+v.toFixed(10));
  return ticks;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function fmtDate(iso, style = 'full') {
  const [y, m, d] = iso.split('-').map(Number);
  if (style === 'month') return `${MONTHS[m - 1]} ${y}`;
  if (style === 'day') return `${d} ${MONTHS[m - 1]}`;
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

function dateTicks(dates, x, width) {
  const n = dates.length;
  if (!n) return [];
  const spanDays = (Date.parse(dates[n - 1]) - Date.parse(dates[0])) / 864e5;
  const style = spanDays > 150 ? 'month' : 'day';
  const want = Math.max(2, Math.min(6, Math.floor(width / 90)));
  const out = [];
  for (let k = 0; k < want; k++) {
    const i = Math.round((n - 1) * k / (want - 1));
    out.push({ x: x(i), label: fmtDate(dates[i], style) });
  }
  return out;
}

function frame(host, height, margin) {
  host.replaceChildren();
  const width = Math.max(260, host.clientWidth || 600);
  const svg = sv('svg', { viewBox: `0 0 ${width} ${height}`, role: 'img' });
  host.append(svg);
  return { svg, width, iw: width - margin.l - margin.r, ih: height - margin.t - margin.b };
}

function yAxis(svg, ticks, y, margin, width, fmt) {
  for (const t of ticks) {
    svg.append(sv('line', { class: 'grid-line', x1: margin.l, x2: width - margin.r, y1: y(t), y2: y(t) }),
      sv('text', { x: margin.l - 8, y: y(t) + 4, 'text-anchor': 'end', text: fmt(t) }));
  }
}

function xAxis(svg, dates, x, margin, width, height) {
  const ticks = dateTicks(dates, x, width - margin.l - margin.r);
  ticks.forEach((t, i) => svg.append(sv('text', {
    x: t.x, y: height - 6, text: t.label,
    'text-anchor': i === 0 ? 'start' : i === ticks.length - 1 ? 'end' : 'middle',
  })));
}

// ---- line chart ----------------------------------------------------------
// series: [{name, color, values, width?}]  values may contain nulls.
// opts: yFmt, refs: [{value, label}], band: {lo, hi}, endLabels (default true)
export function lineChart(host, dates, series, opts = {}) {
  const height = opts.height || 250;
  const endLabels = opts.endLabels !== false;
  const labelW = endLabels ? 8 + 6.4 * Math.max(...series.map(s => s.name.length), 4) : 12;
  const margin = { t: 10, r: Math.min(labelW, 130), b: 24, l: 46 };
  const fmt = opts.yFmt || (v => v.toLocaleString('en-IN'));
  const all = series.flatMap(s => s.values).filter(v => v != null);
  if (all.length < 2) {
    host.replaceChildren(el('p', { class: 'empty', text: opts.empty || 'Not enough history to draw this yet.' }));
    return;
  }
  const { svg, width, iw, ih } = frame(host, height, margin);
  if (series.length > 1) {
    host.prepend(el('div', { class: 'legend' }, series.map(s =>
      el('span', {}, el('i', { style: `background:${s.color}` }), s.name))));
  }
  let lo = Math.min(...all), hi = Math.max(...all);
  for (const r of opts.refs || []) { lo = Math.min(lo, r.value); hi = Math.max(hi, r.value); }
  if (opts.band) { lo = Math.min(lo, opts.band.lo); hi = Math.max(hi, opts.band.hi); }
  if (opts.yDomain) [lo, hi] = opts.yDomain;
  else { const pad = (hi - lo) * 0.06 || 1; lo -= pad; hi += pad; }
  const n = dates.length;
  const x = i => margin.l + (n === 1 ? 0 : iw * i / (n - 1));
  const y = v => margin.t + ih * (1 - (v - lo) / (hi - lo));

  yAxis(svg, niceTicks(lo, hi, 4).filter(t => t >= lo && t <= hi), y, margin, width, fmt);
  xAxis(svg, dates, x, margin, width, height);

  if (opts.band) {
    svg.append(sv('rect', { x: margin.l, width: iw, y: y(opts.band.hi), height: Math.max(0, y(opts.band.lo) - y(opts.band.hi)),
      fill: 'var(--neutral-mark)', opacity: 0.16 }));
  }
  for (const r of opts.refs || []) {
    svg.append(sv('line', { class: 'zero-line', x1: margin.l, x2: width - margin.r, y1: y(r.value), y2: y(r.value), 'stroke-dasharray': r.dash ? '4 4' : null }));
    if (r.label) svg.append(sv('text', { x: width - margin.r - 4, y: y(r.value) - 5, 'text-anchor': 'end', text: r.label }));
  }

  const ends = [];
  for (const s of series) {
    let d = '', pen = false, lastI = -1;
    s.values.forEach((v, i) => {
      if (v == null) { pen = false; return; }
      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true; lastI = i;
    });
    svg.append(sv('path', { d, fill: 'none', stroke: s.color, 'stroke-width': s.width || 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
    if (lastI >= 0) ends.push({ s, px: x(lastI), py: y(s.values[lastI]) });
  }
  if (endLabels) {
    ends.sort((a, b) => a.py - b.py);
    ends.forEach((e, i) => { e.ly = i ? Math.max(e.py, ends[i - 1].ly + 14) : e.py; });  // keep labels apart
    for (const e of ends) {
      svg.append(sv('circle', { cx: e.px, cy: e.py, r: 4, fill: e.s.color, stroke: 'var(--surface)', 'stroke-width': 2 }),
        sv('text', { class: 'lbl', x: e.px + 8, y: e.ly + 4, text: e.s.name }));
    }
  }

  // hover: crosshair + one tooltip for every series at that day
  const cross = sv('line', { class: 'zero-line', y1: margin.t, y2: margin.t + ih, visibility: 'hidden' });
  const dots = series.map(s => sv('circle', { r: 4, fill: s.color, stroke: 'var(--surface)', 'stroke-width': 2, visibility: 'hidden' }));
  const hit = sv('rect', { x: margin.l, y: margin.t, width: iw, height: ih, fill: 'transparent' });
  svg.append(cross, ...dots, hit);
  const move = ev => {
    const box = svg.getBoundingClientRect();
    const px = (ev.clientX - box.left) * (width / box.width);
    const i = Math.max(0, Math.min(n - 1, Math.round((px - margin.l) / iw * (n - 1))));
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
    let html = `<div class="hd">${fmtDate(dates[i])}</div>`;
    series.forEach((s, k) => {
      const v = s.values[i];
      if (v == null) { dots[k].setAttribute('visibility', 'hidden'); return; }
      dots[k].setAttribute('cx', x(i)); dots[k].setAttribute('cy', y(v)); dots[k].setAttribute('visibility', 'visible');
      html += tipRow(s.name, (opts.tipFmt || fmt)(v), s.color);
    });
    showTip(html, ev.clientX, ev.clientY);
  };
  const leave = () => { cross.setAttribute('visibility', 'hidden'); dots.forEach(d => d.setAttribute('visibility', 'hidden')); hideTip(); };
  hit.addEventListener('pointermove', move);
  hit.addEventListener('pointerleave', leave);
}

// ---- two measures on one plot: left axis and right axis ---------------------
// left / right: {title, series: [{name, color, values, width?, connect?, dotted?}], yFmt, tipFmt, refs}
// A series with connect: true is drawn through its gaps (weekly readings on daily dates).
// A dotted series is a reference level (a median), drawn dotted and left out of the hover dots.
export function dualChart(host, dates, left, right, opts = {}) {
  const sides = [left, right].filter(sd => sd && sd.series.some(s => s.values.filter(v => v != null).length >= 2));
  if (!sides.length) {
    host.replaceChildren(el('p', { class: 'empty', text: opts.empty || 'Not enough history to draw this yet.' }));
    return;
  }
  const hasRight = sides.includes(right);
  const height = opts.height || 340;
  const margin = { t: 26, r: hasRight ? 44 : 14, b: 24, l: 50 };
  const { svg, width, iw, ih } = frame(host, height, margin);
  const all = sides.flatMap(sd => sd.series);
  host.prepend(el('div', { class: 'legend' }, all.map(s => el('span', {},
    el('i', { style: s.dotted ? `background:none;height:0;border-top:2px dotted ${s.color}` : `background:${s.color}` }), s.name))));

  const n = dates.length;
  const x = i => margin.l + (n === 1 ? 0 : iw * i / (n - 1));
  const scale = sd => {
    const vals = sd.series.flatMap(s => s.values).filter(v => v != null);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    for (const r of sd.refs || []) { lo = Math.min(lo, r.value); hi = Math.max(hi, r.value); }
    const pad = (hi - lo) * 0.07 || 1; lo -= pad; hi += pad;
    return { lo, hi, y: v => margin.t + ih * (1 - (v - lo) / (hi - lo)) };
  };
  const marks = [];
  sides.forEach(sd => {
    const sc = scale(sd), fmt = sd.yFmt || (v => v.toLocaleString('en-IN')), isRight = sd === right && sides.length > 1;
    const ticks = niceTicks(sc.lo, sc.hi, 4).filter(t => t >= sc.lo && t <= sc.hi);
    if (!isRight) yAxis(svg, ticks, sc.y, margin, width, fmt);  // grid lines follow the left axis only
    else for (const t of ticks) svg.append(sv('text', { x: width - margin.r + 8, y: sc.y(t) + 4, text: fmt(t) }));
    svg.append(sv('text', { class: 'pane-title', x: isRight ? width : 0, y: 12, 'text-anchor': isRight ? 'end' : 'start', text: sd.title }));
    for (const r of sd.refs || []) svg.append(sv('line', { class: 'zero-line', x1: margin.l, x2: width - margin.r, y1: sc.y(r.value), y2: sc.y(r.value) }));
    for (const s of sd.series) {
      let d = '', pen = false;
      s.values.forEach((v, i) => {
        if (v == null) { if (!s.connect) pen = false; return; }
        d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${sc.y(v).toFixed(1)}`;
        pen = true;
      });
      svg.append(sv('path', { d, fill: 'none', stroke: s.color, 'stroke-width': s.width || 2, 'stroke-linejoin': 'round',
        'stroke-linecap': 'round', 'stroke-dasharray': s.dotted ? '1 5' : null }));
      const dot = s.dotted ? null : sv('circle', { r: 4, fill: s.color, stroke: 'var(--surface)', 'stroke-width': 2, visibility: 'hidden' });
      marks.push({ s, y: sc.y, dot, fmt: sd.tipFmt || fmt });
    }
  });
  xAxis(svg, dates, x, margin, width, height);

  const cross = sv('line', { class: 'zero-line', y1: margin.t, y2: margin.t + ih, visibility: 'hidden' });
  const hit = sv('rect', { x: margin.l, y: margin.t, width: iw, height: ih, fill: 'transparent' });
  svg.append(cross, ...marks.map(m => m.dot).filter(Boolean), hit);
  const at = (values, i, connect) => {  // a gap in a connected series reads as its latest value
    if (values[i] != null || !connect) return values[i];
    for (let k = i - 1; k >= 0; k--) if (values[k] != null) return values[k];
    return null;
  };
  hit.addEventListener('pointermove', ev => {
    const box = svg.getBoundingClientRect();
    const px = (ev.clientX - box.left) * (width / box.width);
    const i = Math.max(0, Math.min(n - 1, Math.round((px - margin.l) / iw * (n - 1))));
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
    let html = `<div class="hd">${fmtDate(dates[i])}</div>`;
    for (const m of marks) {
      const v = at(m.s.values, i, m.s.connect);
      if (v == null) { if (m.dot) m.dot.setAttribute('visibility', 'hidden'); continue; }
      if (m.dot) { m.dot.setAttribute('cx', x(i)); m.dot.setAttribute('cy', m.y(v)); m.dot.setAttribute('visibility', 'visible'); }
      html += tipRow(m.s.name, m.fmt(v), m.s.color);
    }
    showTip(html, ev.clientX, ev.clientY);
  });
  hit.addEventListener('pointerleave', () => { cross.setAttribute('visibility', 'hidden'); marks.forEach(m => m.dot && m.dot.setAttribute('visibility', 'hidden')); hideTip(); });
}

// ---- signed bar chart (one value per day) ---------------------------------
export function barChart(host, dates, values, opts = {}) {
  const height = opts.height || 200;
  const margin = { t: 10, r: 12, b: 24, l: 56 };
  const fmt = opts.yFmt || (v => v.toLocaleString('en-IN'));
  const seen = values.filter(v => v != null);
  if (!seen.length) {
    host.replaceChildren(el('p', { class: 'empty', text: opts.empty || 'No data for this period yet.' }));
    return;
  }
  const { svg, width, iw, ih } = frame(host, height, margin);
  let lo = Math.min(0, ...seen), hi = Math.max(0, ...seen);
  const pad = (hi - lo) * 0.06 || 1;
  if (lo < 0) lo -= pad;
  if (hi > 0) hi += pad;
  const n = dates.length, band = iw / n;
  const bw = Math.max(1, Math.min(24, band - (band > 5 ? 2 : 0.5)));
  const x = i => margin.l + band * (i + 0.5);
  const y = v => margin.t + ih * (1 - (v - lo) / (hi - lo));
  yAxis(svg, niceTicks(lo, hi, 4).filter(t => t >= lo && t <= hi), y, margin, width, fmt);
  xAxis(svg, dates, i => x(i), margin, width, height);
  const r = Math.min(4, bw / 2);
  values.forEach((v, i) => {
    if (v == null || v === 0) return;
    const top = y(Math.max(v, 0)), h = Math.max(1, Math.abs(y(v) - y(0)));
    const x0 = x(i) - bw / 2, x1 = x0 + bw;
    // rounded at the data end, square on the baseline
    const d = v > 0
      ? `M${x0},${top + h}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x1 - r}Q${x1},${top} ${x1},${top + r}V${top + h}Z`
      : `M${x0},${top}V${top + h - r}Q${x0},${top + h} ${x0 + r},${top + h}H${x1 - r}Q${x1},${top + h} ${x1},${top + h - r}V${top}Z`;
    svg.append(sv('path', { d: h > r ? d : `M${x0},${top}h${bw}v${h}h${-bw}Z`, fill: v > 0 ? 'var(--up)' : 'var(--down)' }));
  });
  svg.append(sv('line', { class: 'zero-line', x1: margin.l, x2: width - margin.r, y1: y(0), y2: y(0) }));
  const mark = sv('rect', { y: margin.t, height: ih, width: band, fill: 'var(--ink)', opacity: 0.07, visibility: 'hidden' });
  const hit = sv('rect', { x: margin.l, y: margin.t, width: iw, height: ih, fill: 'transparent' });
  svg.append(mark, hit);
  hit.addEventListener('pointermove', ev => {
    const box = svg.getBoundingClientRect();
    const px = (ev.clientX - box.left) * (width / box.width);
    const i = Math.max(0, Math.min(n - 1, Math.floor((px - margin.l) / band)));
    mark.setAttribute('x', margin.l + band * i); mark.setAttribute('visibility', 'visible');
    const v = values[i];
    showTip(`<div class="hd">${fmtDate(dates[i])}</div>` + tipRow(opts.name || 'Value', v == null ? 'No data' : (opts.tipFmt || fmt)(v)), ev.clientX, ev.clientY);
  });
  hit.addEventListener('pointerleave', () => { mark.setAttribute('visibility', 'hidden'); hideTip(); });
}

// ---- sparkline -----------------------------------------------------------
export function sparkline(values, w = 84, h = 24) {
  const vs = values.filter(v => v != null);
  const svg = sv('svg', { class: 'spark', width: w, height: h, viewBox: `0 0 ${w} ${h}`, 'aria-hidden': 'true' });
  if (vs.length < 2) return svg;
  const lo = Math.min(...vs), hi = Math.max(...vs), span = hi - lo || 1;
  const d = vs.map((v, i) => `${i ? 'L' : 'M'}${(2 + (w - 4) * i / (vs.length - 1)).toFixed(1)},${(h - 3 - (h - 6) * (v - lo) / span).toFixed(1)}`).join('');
  const up = vs[vs.length - 1] >= vs[0];
  svg.append(sv('path', { d, fill: 'none', stroke: up ? 'var(--up)' : 'var(--down)', 'stroke-width': 1.5, 'stroke-linejoin': 'round' }));
  return svg;
}

// ---- rotation scatter ----------------------------------------------------
// items: [{id, label, tail: [[strength, momentum], ...], focus}]
export function rotationChart(host, items, opts = {}) {
  if (!items.length) {
    host.replaceChildren(el('p', { class: 'empty', text: 'Not enough history to place these yet.' }));
    return;
  }
  const height = Math.max(340, Math.min(520, (host.clientWidth || 600) * 0.62));
  const margin = { t: 14, r: 14, b: 34, l: 46 };
  const { svg, width, iw, ih } = frame(host, height, margin);
  // Scale to where things are now (plus the highlighted path); other paths are clipped on hover.
  const pts = items.flatMap(it => it.focus ? it.tail : [it.tail[it.tail.length - 1]]);
  const dx = Math.max(1.5, ...pts.map(p => Math.abs(p[0] - 100))) * 1.12;
  const dy = Math.max(1, ...pts.map(p => Math.abs(p[1] - 100))) * 1.15;
  const x = v => margin.l + iw * (v - (100 - dx)) / (2 * dx);
  const y = v => margin.t + ih * (1 - (v - (100 - dy)) / (2 * dy));
  const cx = x(100), cy = y(100);

  svg.append(
    sv('rect', { x: cx, y: margin.t, width: margin.l + iw - cx, height: cy - margin.t, fill: 'var(--up)', opacity: 0.07 }),
    sv('rect', { x: margin.l, y: cy, width: cx - margin.l, height: margin.t + ih - cy, fill: 'var(--down)', opacity: 0.07 }),
    sv('rect', { x: margin.l, y: margin.t, width: iw, height: ih, fill: 'none', stroke: 'var(--rule)' }),
    sv('line', { class: 'zero-line', x1: cx, x2: cx, y1: margin.t, y2: margin.t + ih }),
    sv('line', { class: 'zero-line', x1: margin.l, x2: margin.l + iw, y1: cy, y2: cy }),
    sv('text', { class: 'quad-label', x: margin.l + iw - 8, y: margin.t + 18, 'text-anchor': 'end', text: 'Leading' }),
    sv('text', { class: 'quad-label', x: margin.l + iw - 8, y: margin.t + ih - 8, 'text-anchor': 'end', text: 'Weakening' }),
    sv('text', { class: 'quad-label', x: margin.l + 8, y: margin.t + ih - 8, text: 'Lagging' }),
    sv('text', { class: 'quad-label', x: margin.l + 8, y: margin.t + 18, text: 'Improving' }),
    sv('text', { x: margin.l + iw / 2, y: height - 6, 'text-anchor': 'middle', text: 'Strength against the Nifty 500 (100 = in line) →' }),
    sv('text', { x: 12, y: margin.t + ih / 2, 'text-anchor': 'middle', transform: `rotate(-90 12 ${margin.t + ih / 2})`, text: 'Momentum of that strength →' }),
  );
  for (const t of niceTicks(100 - dx, 100 + dx, 4)) svg.append(sv('text', { x: x(t), y: margin.t + ih + 14, 'text-anchor': 'middle', text: t }));
  for (const t of niceTicks(100 - dy, 100 + dy, 4)) svg.append(sv('text', { x: margin.l - 6, y: y(t) + 4, 'text-anchor': 'end', text: t }));

  const clipId = 'rot-clip-' + Math.random().toString(36).slice(2, 8);
  svg.append(sv('clipPath', { id: clipId }, sv('rect', { x: margin.l, y: margin.t, width: iw, height: ih })));
  const ordered = [...items].sort((a, b) => (a.focus ? 1 : 0) - (b.focus ? 1 : 0));
  for (const it of ordered) {
    const d = it.tail.map((p, i) => `${i ? 'L' : 'M'}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join('');
    it.path = sv('path', { class: 'rot-tail' + (it.focus ? ' is-focus' : ''), d, 'clip-path': `url(#${clipId})` });
    svg.append(it.path);
  }
  // greedy label placement: try right, left, above, below; hide if all collide
  const boxes = [];
  const hits = b => boxes.some(o => b.x < o.x + o.w && o.x < b.x + b.w && b.y < o.y + o.h && o.y < b.y + b.h);
  const heads = ordered.map(it => ({ it, px: x(it.tail[it.tail.length - 1][0]), py: y(it.tail[it.tail.length - 1][1]) }));
  heads.forEach(h => boxes.push({ x: h.px - 7, y: h.py - 7, w: 14, h: 14 }));
  for (const h of [...heads].reverse()) {
    const w = h.it.label.length * 6.3 + 4;
    const tries = [
      { x: h.px + 10, y: h.py - 7, anchor: 'start', tx: h.px + 10 },
      { x: h.px - 10 - w, y: h.py - 7, anchor: 'end', tx: h.px - 10 },
      { x: h.px - w / 2, y: h.py - 24, anchor: 'middle', tx: h.px },
      { x: h.px - w / 2, y: h.py + 10, anchor: 'middle', tx: h.px },
    ];
    const spot = tries.find(t => t.x > margin.l && t.x + w < margin.l + iw && t.y > margin.t && !hits({ x: t.x, y: t.y, w, h: 14 }));
    if (spot) { boxes.push({ x: spot.x, y: spot.y, w, h: 14 }); h.label = spot; }
  }
  for (const h of heads) {
    const dot = sv('circle', { class: 'rot-dot' + (h.it.focus ? ' is-focus' : ''), cx: h.px, cy: h.py, r: 6, tabindex: 0, role: 'button', 'aria-label': h.it.label });
    const big = sv('circle', { cx: h.px, cy: h.py, r: 14, fill: 'transparent', style: 'cursor:pointer' });
    const tipHtml = `<div class="hd">${h.it.label}</div>` + (opts.tip ? opts.tip(h.it) : '');
    for (const node of [dot, big]) {
      node.addEventListener('pointermove', ev => { h.it.path.classList.add('show'); showTip(tipHtml, ev.clientX, ev.clientY); });
      node.addEventListener('pointerleave', () => { h.it.path.classList.remove('show'); hideTip(); });
      node.addEventListener('click', () => opts.onPick && opts.onPick(h.it.id));
    }
    dot.addEventListener('focus', () => h.it.path.classList.add('show'));
    dot.addEventListener('blur', () => h.it.path.classList.remove('show'));
    dot.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); opts.onPick && opts.onPick(h.it.id); } });
    svg.append(big, dot);
    if (h.label) svg.append(sv('text', { class: 'lbl' + (h.it.focus ? ' lbl-strong' : ''), x: h.label.tx, y: h.label.y + 11, 'text-anchor': h.label.anchor, text: h.it.label }));
  }
}
