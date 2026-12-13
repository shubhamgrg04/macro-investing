import { el, lineChart, dualChart, barChart, sparkline, rotationChart, showTip, hideTip, tipRow, fmtDate } from './charts.js';

const $ = id => document.getElementById(id);
const GROUPS = [['sector', 'Sectors'], ['theme', 'Themes'], ['size', 'Market cap'], ['style', 'Styles']];
const PERIODS = ['1D', '1W', '1M', '3M', '6M', '1Y', '3Y', '5Y'];
const PERIOD_DAYS = { '1D': 30, '1W': 30, '1M': 30, '3M': 91, '6M': 182, '1Y': 365, '3Y': 1095, '5Y': 1826 };
const HEAT = { '1D': 2.5, '1W': 5, '1M': 10, '3M': 18, '6M': 28, '1Y': 45, '3Y': 110, '5Y': 200 };
const VALS = [['pe', 'P/E'], ['pb', 'P/B'], ['dy', 'Dividend yield']];
const SCREENS = [['', 'Everything'], ['high', 'Near 1-year high'], ['volume', 'Unusual volume'], ['oversold', 'Oversold'], ['overbought', 'Overbought']];
const PAGE = 50;

let D;                       // the data file
let byId = {};               // index id -> index
const state = {
  group: 'sector', period: '1M', focus: null, val: 'pe', earn: '1Y',
  perfSort: { key: '1M', dir: -1 },
  stock: { q: '', ind: '', cap: '', trend: '', screen: '', sort: '1M', dir: -1, shown: PAGE },
};

// ---- formatting ------------------------------------------------------------
const minus = s => s.replace('-', '−');
const pct = (v, d = 1) => v == null ? '–' : minus((v > 0 ? '+' : '') + v.toFixed(d) + '%');
const num = (v, d = 2) => v == null ? '–' : v.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
const crore = v => v == null ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + '₹' + Math.abs(Math.round(v)).toLocaleString('en-IN') + ' cr';
const ordinal = n => { const r = Math.round(n), s = ['th', 'st', 'nd', 'rd'], v = r % 100; return r + (s[(v - 20) % 10] || s[v] || s[0]); };
const sum = a => a.reduce((s, v) => s + (v || 0), 0);

// ---- state <-> URL ---------------------------------------------------------
function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  if (GROUPS.some(g => g[0] === p.get('g'))) state.group = p.get('g');
  if (PERIODS.includes(p.get('p'))) { state.period = p.get('p'); state.perfSort = { key: state.period, dir: -1 }; }
  if (VALS.some(v => v[0] === p.get('v'))) state.val = p.get('v');
  state.focus = byId[p.get('f')] ? p.get('f') : null;
}
function writeHash() {
  const p = new URLSearchParams({ g: state.group, p: state.period });
  if (state.focus) p.set('f', state.focus);
  if (state.val !== 'pe') p.set('v', state.val);
  history.replaceState(null, '', '#' + p);
}

const focusIndex = () => byId[state.focus] || byId[D.meta.benchmark];
const inGroup = () => D.indices.filter(i => i.group === state.group && (state.group !== 'size' || true));
const cutoff = (days) => { const d = new Date(D.meta.asOf + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() - days); return d.toISOString().slice(0, 10); };
const startAt = (dates, iso) => { let i = dates.findIndex(d => d >= iso); return i < 0 ? dates.length : i; };

function setFocus(id, scroll = true) {
  state.focus = id === D.meta.benchmark ? null : id;
  state.stock.shown = PAGE;
  render();
  if (scroll) $('sec-focus').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
}

function seg(host, options, current, onPick) {
  host.replaceChildren(...options.map(([value, label]) => el('button', {
    type: 'button', 'aria-pressed': String(value === current), text: label, onclick: () => onPick(value),
  })));
}

const focusButton = (idx, text) => el('button', { type: 'button', text: text || idx.short, onclick: () => setFocus(idx.id) });

// ---- filters ---------------------------------------------------------------
function renderFilters() {
  seg($('f-group'), GROUPS, state.group, v => { state.group = v; render(); });
  seg($('f-period'), PERIODS.map(p => [p, p]), state.period, v => { state.period = v; state.perfSort = { key: v, dir: -1 }; render(); });
  seg($('f-val'), VALS, state.val, v => { state.val = v; render(); });
  seg($('f-earn'), [['1Y', 'Past year'], ['3Y', 'Three years, per year'], ['5Y', 'Five years, per year']], state.earn, v => { state.earn = v; render(); });
  const sel = $('f-focus');
  if (!sel.options.length) {
    for (const [g, label] of GROUPS) {
      sel.append(el('optgroup', { label }, D.indices.filter(i => i.group === g).map(i => el('option', { value: i.id, text: i.short }))));
    }
    sel.addEventListener('change', () => setFocus(sel.value, false));
    $('f-clear').addEventListener('click', () => setFocus(D.meta.benchmark, false));
  }
  sel.value = focusIndex().id;
  $('f-clear').hidden = !state.focus;
}

// ---- close-up --------------------------------------------------------------
function renderFocus() {
  const f = focusIndex(), b = byId[D.meta.benchmark], isBench = f.id === b.id;
  $('focus-title').textContent = isBench ? 'Close-up: Nifty 500' : `Close-up: ${f.short}`;
  $('focus-sub').textContent = `${f.name} closed at ${num(f.last)} on ${fmtDate(D.meta.asOf)}, ${pct(f.ret['1D'])} on the day.`;

  const days = PERIOD_DAYS[state.period] < 91 ? 91 : PERIOD_DAYS[state.period];
  const i0 = startAt(D.dates, cutoff(days));
  const dates = D.dates.slice(i0);
  const rebase = idx => { const s = idx.close.slice(i0), base = s.find(v => v != null); return s.map(v => v == null ? null : v / base * 100); };
  const span = days <= 91 ? 'three months' : days <= 182 ? 'six months' : days <= 365 ? 'one year' : days <= 1095 ? 'three years' : 'five years';
  // One chart: price on the left axis, P/E and its five-year median on the right axis.
  const pe = f.val.pe;
  const weekly = new Map(D.weekly.map((d, i) => [d, f.pe[i] > 0 ? f.pe[i] : null]));
  const left = isBench
    ? { title: 'Index level', series: [{ name: 'Nifty 500', color: 'var(--s1)', values: b.close.slice(i0) }], yFmt: v => Math.round(v).toLocaleString('en-IN'), tipFmt: v => num(v) }
    : { title: 'Price, both starting at 100', series: [
        { name: f.short, color: 'var(--s1)', values: rebase(f) },
        { name: 'Nifty 500', color: 'var(--neutral-mark)', values: rebase(b), width: 1.5 },
      ], yFmt: v => v.toFixed(0), tipFmt: v => v.toFixed(1) };
  const right = pe && {
    title: 'P/E ratio', yFmt: v => String(+v.toFixed(1)), tipFmt: v => v.toFixed(1),
    series: [
      { name: 'P/E (right axis)', color: 'var(--s2)', values: dates.map(d => weekly.get(d) ?? null), connect: true },
      { name: `Median P/E, five years (${pe.med.toFixed(1)})`, color: 'var(--s2)', values: dates.map(() => pe.med), dotted: true },
    ],
  };
  $('focus-cap').textContent = `${isBench ? 'Nifty 500' : `${f.short} against the Nifty 500`} over ${span}${pe ? `, with its price-to-earnings ratio (now ${pe.cur.toFixed(1)})` : ' (NSE publishes no P/E for this index)'}`;
  dualChart($('focus-chart'), dates, left, right);
}

// ---- performance table -----------------------------------------------------
function heatCell(v, key) {
  if (v == null) return el('td', { class: 'dim', text: '–' });
  return el('td', { class: `heat ${v >= 0 ? 'pos' : 'neg'}`, style: `--m:${Math.min(1, Math.abs(v) / HEAT[key]).toFixed(2)}`, text: pct(v) });
}

function sortHead(label, key, sort, onSort, cls) {
  return el('th', { scope: 'col', class: cls, 'aria-sort': sort.key === key ? (sort.dir < 0 ? 'descending' : 'ascending') : null },
    el('button', { type: 'button', text: label, onclick: () => onSort(key) }));
}

function sorted(rows, get, dir) {
  return [...rows].sort((a, b) => {
    const x = get(a), y = get(b);
    if (x == null || x === '') return 1;
    if (y == null || y === '') return -1;
    return (typeof x === 'string' ? x.localeCompare(y) : x - y) * dir;
  });
}

function renderPerf() {
  const s = state.perfSort;
  const get = { name: i => i.short, off: i => i.offHigh, trend: i => i.trend.d200, pe: i => i.val.pe && i.val.pe.cur };
  const getter = get[s.key] || (i => i.ret[s.key]);
  const onSort = key => { state.perfSort = { key, dir: s.key === key ? -s.dir : (key === 'name' ? 1 : -1) }; renderPerf(); };
  const i0 = startAt(D.dates, cutoff(PERIOD_DAYS[state.period]));
  const sparkWord = PERIOD_DAYS[state.period] <= 30 ? '1 month' : state.period;
  const head = el('thead', {}, el('tr', {},
    sortHead(GROUPS.find(g => g[0] === state.group)[1], 'name', s, onSort),
    el('th', { scope: 'col', class: 'l', text: `Path, ${sparkWord}` }),
    PERIODS.map(p => sortHead(p, p, s, onSort)),
    sortHead('Trend', 'trend', s, onSort, 'l'), sortHead('From 1-yr high', 'off', s, onSort), sortHead('P/E', 'pe', s, onSort)));
  const rows = sorted(inGroup(), getter, s.dir).map(i => el('tr', { class: 'pick' + (i.id === focusIndex().id ? ' is-focus' : ''), onclick: () => setFocus(i.id) },
    el('td', { class: 'name' }, focusButton(i)),
    el('td', { class: 'l' }, sparkline(i.close.slice(i0))),
    PERIODS.map(p => heatCell(i.ret[p], p)),
    el('td', { class: 'l' }, i.trend.state ? el('span', { class: `state-chip ${i.trend.state}`, text: { up: 'Up', down: 'Down', mixed: 'Mixed' }[i.trend.state] }) : el('span', { class: 'dim', text: '–' })),
    el('td', { text: pct(i.offHigh) }),
    el('td', { text: i.val.pe ? i.val.pe.cur.toFixed(1) : '–' })));
  const b = byId[D.meta.benchmark];
  const foot = state.group === 'size' ? null : el('tfoot', {}, el('tr', { class: 'pick', onclick: () => setFocus(b.id) },
    el('td', { class: 'name dim', text: 'Nifty 500, for reference' }), el('td', { class: 'l' }, sparkline(b.close.slice(i0))),
    PERIODS.map(p => heatCell(b.ret[p], p)),
    el('td', { class: 'l' }, el('span', { class: `state-chip ${b.trend.state}`, text: { up: 'Up', down: 'Down', mixed: 'Mixed' }[b.trend.state] })),
    el('td', { text: pct(b.offHigh) }), el('td', { text: b.val.pe ? b.val.pe.cur.toFixed(1) : '–' })));
  $('perf').replaceChildren(head, el('tbody', {}, rows), foot || '');
}

// ---- rotation --------------------------------------------------------------
const QUADS = [
  ['Leading', 'Beating the market, and the lead is growing', p => p[0] >= 100 && p[1] >= 100],
  ['Weakening', 'Still ahead, but losing steam', p => p[0] >= 100 && p[1] < 100],
  ['Lagging', 'Behind the market and still slipping', p => p[0] < 100 && p[1] < 100],
  ['Improving', 'Behind the market, but catching up', p => p[0] < 100 && p[1] >= 100],
];
function renderRotation() {
  const fid = focusIndex().id;
  // Rotation is a sector question, so this section ignores the Compare filter.
  const items = D.indices.filter(i => i.group === 'sector' && i.rot).map(i => ({ id: i.id, label: i.short, tail: i.rot, focus: i.id === fid, idx: i }));
  rotationChart($('rot'), items, {
    onPick: id => setFocus(id),
    tip: it => { const p = it.tail[it.tail.length - 1]; return tipRow('Strength', p[0].toFixed(1)) + tipRow('Momentum', p[1].toFixed(1)) + tipRow('1 month', pct(it.idx.ret['1M'])) + tipRow('3 months', pct(it.idx.ret['3M'])); },
  });
  $('quads').replaceChildren(...QUADS.map(([name, blurb, test]) => {
    const inQ = items.filter(it => test(it.tail[it.tail.length - 1])).sort((a, b) => b.tail[b.tail.length - 1][0] - a.tail[a.tail.length - 1][0]);
    return el('div', {}, el('h3', { text: name }), el('p', { text: blurb }),
      inQ.length ? el('ul', {}, inQ.map(it => el('li', {}, el('button', { type: 'button', class: it.focus ? 'is-focus' : '', text: it.label, onclick: () => setFocus(it.id) })))) : el('p', { text: 'None right now.' }));
  }));
}

// ---- valuation strips ------------------------------------------------------
function renderValuation() {
  const key = state.val, label = VALS.find(v => v[0] === key)[1], d = key === 'pe' ? 1 : 2;
  const rows = inGroup().filter(i => i.val[key]).sort((a, b) => b.val[key].pct - a.val[key].pct);
  if (!rows.length) { $('val').replaceChildren(el('p', { class: 'empty', text: `NSE does not publish ${label} for these.` })); return; }
  const verdict = p => {
    const rich = key === 'dy' ? p <= 20 : p >= 80, cheap = key === 'dy' ? p >= 80 : p <= 20;
    return rich ? 'expensive' : cheap ? 'cheap' : 'usual range';
  };
  const fid = focusIndex().id;
  const axis = el('div', { class: 'strip-axis' }, el('span'), el('span', {}, el('span', { text: 'Low' }), el('span', { text: 'High' })), el('span', { text: 'Now' }), el('span', { text: 'Against its own history' }));
  $('val').replaceChildren(axis, ...rows.map(i => {
    const v = i.val[key], span = v.hi - v.lo || 1, pos = x => (Math.max(0, Math.min(1, (x - v.lo) / span)) * 100).toFixed(1) + '%';
    const short = v.n < 1000 ? ` (${Math.max(1, Math.round(v.n / 250))} yr of data)` : '';
    const row = el('button', { type: 'button', class: 'strip-row' + (i.id === fid ? ' is-focus' : ''), onclick: () => setFocus(i.id) },
      el('span', { text: i.short }),
      el('span', { class: 'strip' }, el('span', { class: 'box', style: `left:${pos(v.p25)};width:${((v.p75 - v.p25) / span * 100).toFixed(1)}%` }),
        el('span', { class: 'med', style: `left:${pos(v.med)}` }), el('span', { class: 'dot', style: `left:${pos(v.cur)}` })),
      el('span', { class: 'v', text: num(v.cur, d) + (key === 'dy' ? '%' : '') }),
      el('span', { class: 'p', text: `${ordinal(v.pct)} percentile, ${verdict(v.pct)}${short}` }));
    row.addEventListener('pointermove', ev => showTip(`<div class="hd">${i.short}, ${label}</div>` + tipRow('Now', num(v.cur, d)) + tipRow('Median', num(v.med, d)) +
      tipRow('Middle half', `${num(v.p25, d)} to ${num(v.p75, d)}`) + tipRow('Range', `${num(v.min, d)} to ${num(v.max, d)}`), ev.clientX, ev.clientY));
    row.addEventListener('pointerleave', hideTip);
    return row;
  }));
}

// ---- earnings ----------------------------------------------------------------
function renderEarnings() {
  const f = focusIndex(), b = byId[D.meta.benchmark], isBench = f.id === b.id;
  const w0 = Math.max(0, D.weekly.length - 262), dates = D.weekly.slice(w0);
  const pctFmt = v => minus(v.toFixed(0)) + '%';

  $('earn-growth-cap').textContent = isBench ? 'Nifty 500 earnings, change on a year earlier' : `${f.short} earnings against the Nifty 500, change on a year earlier`;
  const growth = [{ name: f.short, color: 'var(--s1)', values: f.epsg.slice(w0) }];
  if (!isBench) growth.push({ name: 'Nifty 500', color: 'var(--neutral-mark)', values: b.epsg.slice(w0), width: 1.5 });
  lineChart($('earn-growth'), dates, growth, { yFmt: pctFmt, tipFmt: v => pct(v), refs: [{ value: 0 }], endLabels: !isBench,
    empty: 'NSE does not publish a P/E for this index, so its earnings cannot be worked out.' });

  // price and earnings from the same starting line: the gap between them is the change in P/E
  const eps = f.eps.slice(w0), i0 = eps.findIndex(v => v != null);
  $('earn-level-cap').textContent = `${f.short}: price and earnings, both starting at 100`;
  if (i0 < 0) {
    $('earn-level').replaceChildren(el('p', { class: 'empty', text: 'NSE does not publish a P/E for this index, so its earnings cannot be worked out.' }));
  } else {
    const px = D.weekly.slice(w0).map(d => f.close[D.dates.indexOf(d)]);
    const rebase = (a) => a.map((v, i) => i < i0 || v == null ? null : v / a[i0] * 100);
    lineChart($('earn-level'), dates, [
      { name: 'Price', color: 'var(--s1)', values: rebase(px) },
      { name: 'Earnings', color: 'var(--s2)', values: rebase(eps) },
    ], { yFmt: v => v.toFixed(0), tipFmt: v => v.toFixed(0), refs: [{ value: 100 }] });
  }

  const key = state.earn, per = key === '1Y' ? '' : ' a year';
  $('earn-split-cap').textContent = `What moved prices: earnings growth against the change in P/E`;
  const rows = inGroup().filter(i => i.earn[key]).sort((x, y) => y.earn[key].eps - x.earn[key].eps);
  if (!rows.length) { $('earn-split').replaceChildren(el('p', { class: 'empty', text: 'Not enough history for this period. Try the past year.' })); return; }
  const all = rows.concat(b.earn[key] && state.group !== 'size' ? [b] : []);
  const max = Math.max(10, ...all.flatMap(i => [Math.abs(i.earn[key].eps), Math.abs(i.earn[key].pe)]));
  const bar = v => el('span', { class: 'track diverge' }, el('span', { class: 'bar ' + (v >= 0 ? 'pos' : 'neg'), style: `width:${Math.min(50, Math.abs(v) / max * 50).toFixed(1)}%` }));
  const row = (i, ref) => {
    const e = i.earn[key];
    const node = el('button', { type: 'button', class: 'split-row' + (i.id === f.id ? ' is-focus' : '') + (ref ? ' ref' : ''), onclick: () => setFocus(i.id) },
      el('span', { text: ref ? 'Nifty 500' : i.short }), bar(e.eps), el('span', { class: 'v', text: pct(e.eps) }), bar(e.pe), el('span', { class: 'v', text: pct(e.pe) }), el('span', { class: 'v', text: pct(e.px) }));
    node.addEventListener('pointermove', ev => showTip(`<div class="hd">${i.short}${key === '1Y' ? ', past year' : `, per year over ${key === '3Y' ? 'three' : 'five'} years`}</div>` +
      tipRow('Earnings', pct(e.eps)) + tipRow('P/E', pct(e.pe)) + tipRow('Price', pct(e.px)), ev.clientX, ev.clientY));
    node.addEventListener('pointerleave', hideTip);
    return node;
  };
  $('earn-split').replaceChildren(
    el('div', { class: 'split-head' }, el('span'), el('span', { text: `Earnings growth${per}` }), el('span', { text: `Change in P/E${per}` }), el('span', { text: `Price${per}` })),
    ...rows.map(i => row(i)), ...(all.length > rows.length ? [row(b, true)] : []));
}

// ---- breadth ---------------------------------------------------------------
function hbars(host, rows, { diverge, max, value, text, tip, empty }) {
  if (!rows.length) { host.replaceChildren(el('p', { class: 'empty', text: empty })); return; }
  const fid = focusIndex().id;
  host.replaceChildren(...rows.map(i => {
    const v = value(i), w = Math.min(100, Math.abs(v) / max * (diverge ? 50 : 100)).toFixed(1);
    const row = el('button', { type: 'button', class: 'hbar-row' + (i.id === fid ? ' is-focus' : ''), onclick: () => setFocus(i.id) },
      el('span', { text: i.short }),
      el('span', { class: 'track ' + (diverge ? 'diverge' : 'full') }, el('span', { class: 'bar ' + (diverge ? (v >= 0 ? 'pos' : 'neg') : ''), style: `width:${w}%` }), diverge ? null : el('span', { class: 'half' })),
      el('span', { class: 'v', text: text(i) }));
    row.addEventListener('pointermove', ev => showTip(`<div class="hd">${i.short}</div>` + tip(i), ev.clientX, ev.clientY));
    row.addEventListener('pointerleave', hideTip);
    return row;
  }));
}

function renderBreadth() {
  const B = D.breadth;
  if (!B || !B.dates.length) {
    for (const id of ['breadth-line', 'breadth-hl']) $(id).replaceChildren(el('p', { class: 'empty', text: 'Stock prices have not been loaded yet.' }));
  } else {
    const i0 = startAt(B.dates, cutoff(Math.max(91, PERIOD_DAYS[state.period])));
    lineChart($('breadth-line'), B.dates.slice(i0), [
      { name: 'Above 50-day', color: 'var(--s1)', values: B.a50.slice(i0) },
      { name: 'Above 200-day', color: 'var(--s2)', values: B.a200.slice(i0) },
    ], { yDomain: [0, 100], yFmt: v => v + '%', tipFmt: v => v.toFixed(0) + '%', refs: [{ value: 50, dash: true }] });
    const net = B.nh.map((h, i) => h == null ? null : h - B.nl[i]);
    barChart($('breadth-hl'), B.dates.slice(i0), net.slice(i0), { name: 'Highs minus lows', height: 250, tipFmt: v => minus((v > 0 ? '+' : '') + v),
      empty: 'This needs a full year of stock prices in the store.' });
  }
  $('breadth-bars-cap').textContent = `Share of each group's stocks above their 50-day average`;
  hbars($('breadth-bars'), inGroup().filter(i => i.breadth && i.breadth.a50 != null).sort((a, b) => b.breadth.a50 - a.breadth.a50), {
    max: 100, value: i => i.breadth.a50, text: i => `${i.breadth.a50}% of ${i.breadth.n}`,
    tip: i => tipRow('Above 50-day average', i.breadth.a50 + '%') + tipRow('Above 200-day average', i.breadth.a200 == null ? '–' : i.breadth.a200 + '%') + tipRow('Rose / fell on the day', `${i.breadth.adv} / ${i.breadth.dec}`),
    empty: 'NSE does not publish member lists for these indices, so there is no stock count to show. Try Sectors or Market cap.',
  });
}

// ---- flows -----------------------------------------------------------------
function renderFlows() {
  const F = D.flows, n = F.dates.length;
  const tile = (k, v, small) => el('div', {}, el('dt', { text: k }), el('dd', {}, v, el('small', { text: small })));
  if (!n) {
    $('flow-tiles').replaceChildren();
    for (const id of ['flow-fii', 'flow-dii', 'flow-cum']) $(id).replaceChildren(el('p', { class: 'empty', text: 'Flow data could not be fetched on the last update. It will fill in on the next run.' }));
  } else {
    const last = k => F[k][n - 1], tot = (k, m) => sum(F[k].slice(-m));
    const m5 = Math.min(5, n), m20 = Math.min(20, n);
    $('flow-tiles').replaceChildren(
      tile(`Foreign, last ${m5} sessions`, crore(tot('fii', m5)), `${crore(last('fii'))} on ${fmtDate(F.dates[n - 1], 'day')}`),
      tile(`Foreign, last ${m20} sessions`, crore(tot('fii', m20)), `Index futures ${crore(sum(F.fiiFut.slice(-m20)))}`),
      tile(`Domestic, last ${m5} sessions`, crore(tot('dii', m5)), `${crore(last('dii'))} on ${fmtDate(F.dates[n - 1], 'day')}`),
      tile(`Domestic, last ${m20} sessions`, crore(tot('dii', m20)), `Both together ${crore(tot('fii', m20) + tot('dii', m20))}`));
    const i0 = startAt(F.dates, cutoff(Math.max(91, PERIOD_DAYS[state.period])));
    const dates = F.dates.slice(i0), k = v => v === 0 ? '0' : minus((v / 1000).toFixed(Math.abs(v) < 10000 ? 1 : 0)) + 'k';
    barChart($('flow-fii'), dates, F.fii.slice(i0), { name: 'Foreign net', yFmt: k, tipFmt: crore });
    barChart($('flow-dii'), dates, F.dii.slice(i0), { name: 'Domestic net', yFmt: k, tipFmt: crore });
    const run = a => { let t = 0; return a.slice(i0).map(v => (t += v || 0)); };
    lineChart($('flow-cum'), dates, [
      { name: 'Foreign', color: 'var(--s1)', values: run(F.fii) },
      { name: 'Domestic', color: 'var(--s2)', values: run(F.dii) },
    ], { yFmt: k, tipFmt: crore, refs: [{ value: 0 }], height: 220 });
  }
  $('share-cap').textContent = 'Where trading activity is shifting: change in each group\'s share of market turnover';
  const rows = inGroup().filter(i => i.share && i.id !== D.meta.benchmark).sort((a, b) => b.share.shift - a.share.shift);
  hbars($('share'), rows, {
    diverge: true, max: Math.max(10, ...rows.map(i => Math.abs(i.share.shift))), value: i => i.share.shift, text: i => pct(i.share.shift),
    tip: i => tipRow('Last 5 sessions', i.share.now.toFixed(2) + '% of turnover') + tipRow('Last 60 sessions', i.share.base.toFixed(2) + '%') + tipRow('Change', pct(i.share.shift)),
    empty: 'No turnover data for these.',
  });
}

// ---- stocks ----------------------------------------------------------------
const STOCK_COLS = [
  ['name', 'Stock', s => s.s], ['ind', 'Industry', s => s.ind], ['cap', 'Size', s => s.cap], ['c', 'Price ₹', s => s.c],
  ...['1D', '1W', '1M', '3M', '6M', '1Y'].map((k, i) => [k, k, s => s.r[i]]),
  ['off', 'From high', s => s.off], ['t', 'Trend', s => s.d200], ['rsi', 'RSI', s => s.rsi],
  ['to', '₹ cr a day', s => s.to], ['dv', 'Delivered', s => s.dv], ['surge', 'Volume', s => s.surge],
];
function renderStocks() {
  requestAnimationFrame(updateMap);  // the table's height drives the map
  const st = state.stock, f = focusIndex();
  const members = state.focus && f.members.length ? new Set(f.members) : null;
  const q = st.q.trim().toLowerCase();
  const screen = { high: s => s.off != null && s.off >= -5, volume: s => s.surge >= 1.5, oversold: s => s.rsi != null && s.rsi <= 30, overbought: s => s.rsi >= 70 }[st.screen];
  let rows = D.stocks.filter(s => (!members || members.has(s.s)) && (!st.ind || s.ind === st.ind) && (!st.cap || s.cap === st.cap) &&
    (!st.trend || s.t === st.trend) && (!screen || screen(s)) && (!q || s.s.toLowerCase().includes(q) || s.n.toLowerCase().includes(q)));
  const col = STOCK_COLS.find(c => c[0] === st.sort) || STOCK_COLS[6];
  rows = sorted(rows, col[2], st.dir);

  const scope = members ? `in ${f.short}` : state.focus ? `in the Nifty 500 (NSE publishes no member list for ${f.short})` : 'in the Nifty 500';
  $('stocks-sub').textContent = D.stocks.length
    ? `${rows.length} ${rows.length === 1 ? 'stock' : 'stocks'} ${scope}${rows.length < (members ? members.size : D.stocks.length) ? ' match your filters' : ''}. Prices as of ${fmtDate(D.meta.stocksAsOf)}. From high is the gap to the one-year high, ₹ cr a day is the 20-day average traded value, Delivered is the share of trades taken into demat, and Volume compares the last five sessions with the last sixty.`
    : 'Stock prices have not been loaded yet.';
  $('s-count').textContent = `${rows.length} of ${members ? members.size : D.stocks.length} stocks shown.`;
  $('s-reset').hidden = !(st.q || st.ind || st.cap || st.trend || st.screen);

  const onSort = key => { st.dir = st.sort === key ? -st.dir : (['name', 'ind', 'cap'].includes(key) ? 1 : -1); st.sort = key; renderStocks(); };
  const sort = { key: st.sort, dir: st.dir };
  const head = el('thead', {}, el('tr', {}, STOCK_COLS.map(([key, label]) => sortHead(label, key, sort, onSort, ['ind', 'cap', 't'].includes(key) ? 'l' : ''))));
  const body = el('tbody', {}, rows.slice(0, st.shown).map(s => el('tr', {},
    el('td', { class: 'name' }, s.s, el('small', { text: s.n })),
    el('td', { class: 'l', text: s.ind }), el('td', { class: 'l', text: s.cap || '–' }), el('td', { text: num(s.c) }),
    ['1D', '1W', '1M', '3M', '6M', '1Y'].map((k, i) => heatCell(s.r[i], k)),
    el('td', { text: pct(s.off) }),
    el('td', { class: 'l' }, s.t ? el('span', { class: `state-chip ${s.t}`, text: { up: 'Up', down: 'Down', mixed: 'Mixed' }[s.t] }) : el('span', { class: 'dim', text: '–' })),
    el('td', { text: s.rsi == null ? '–' : s.rsi }),
    el('td', { text: s.to == null ? '–' : num(s.to, 1) }),
    el('td', { text: s.dv == null ? '–' : s.dv + '%', title: s.dvb == null ? null : `60-day average ${s.dvb}%` }),
    el('td', { text: s.surge == null ? '–' : s.surge.toFixed(1) + '×' }))));
  $('stocks').replaceChildren(head, body);
  if (!rows.length && D.stocks.length) body.append(el('tr', {}, el('td', { colspan: STOCK_COLS.length, class: 'l dim', text: 'No stocks match. Loosen a filter or clear the search.' })));
  const left = rows.length - st.shown;
  $('s-more').hidden = left <= 0;
  $('s-more').textContent = `Show ${Math.min(PAGE, left)} more`;
}

function renderStockFilters() {
  const st = state.stock, again = patch => { Object.assign(st, patch, { shown: PAGE }); renderStockFilters(); renderStocks(); };
  seg($('s-cap'), [['', 'All'], ['Large', 'Large'], ['Mid', 'Mid'], ['Small', 'Small']], st.cap, v => again({ cap: v }));
  seg($('s-trend'), [['', 'All'], ['up', 'Up'], ['mixed', 'Mixed'], ['down', 'Down']], st.trend, v => again({ trend: v }));
  seg($('s-screen'), SCREENS, st.screen, v => again({ screen: v }));
  const sel = $('s-ind');
  if (!sel.options.length) {
    sel.append(el('option', { value: '', text: 'All industries' }), ...[...new Set(D.stocks.map(s => s.ind))].sort().map(i => el('option', { value: i, text: i })));
    sel.addEventListener('change', () => again({ ind: sel.value }));
    $('s-q').addEventListener('input', ev => { st.q = ev.target.value; st.shown = PAGE; renderStocks(); });
    $('s-more').addEventListener('click', () => { st.shown += PAGE; renderStocks(); });
    $('s-reset').addEventListener('click', () => { $('s-q').value = ''; sel.value = ''; again({ q: '', ind: '', cap: '', trend: '', screen: '' }); });
  }
}

// ---- page map ----------------------------------------------------------------
const SECTIONS = [['sec-focus', 'Close-up'], ['sec-perf', 'Leaders and laggards'], ['sec-rot', 'Rotation'],
  ['sec-val', 'Valuations'], ['sec-earn', 'Earnings'], ['sec-breadth', 'Breadth'], ['sec-flow', 'Flows'], ['sec-stocks', 'Stocks']];
let mapItems = [];
function buildMap() {
  const smooth = () => matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
  mapItems = SECTIONS.map(([id, label]) => ({ sec: $(id), btn: el('button', { type: 'button', text: label, onclick: () => $(id).scrollIntoView({ behavior: smooth(), block: 'start' }) }) }));
  $('minimap').replaceChildren(...mapItems.map(m => m.btn), el('div', { class: 'view', id: 'map-view' }));
  let queued = false;
  addEventListener('scroll', () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; updateMap(); }); } }, { passive: true });
}
function updateMap() {
  if (!mapItems.length || !$('minimap').offsetParent) return;
  // each block is as tall, relative to the others, as the section it stands for
  const tops = mapItems.map(m => m.sec.getBoundingClientRect().top + scrollY);
  const end = mapItems[mapItems.length - 1].sec.getBoundingClientRect().bottom + scrollY;
  mapItems.forEach((m, i) => { m.btn.style.flexGrow = Math.max(1, Math.round((tops[i + 1] ?? end) - tops[i])); });
  const toMap = y => {  // page position -> position on the map
    if (y <= tops[0]) return 0;
    for (let i = mapItems.length - 1; i >= 0; i--) {
      if (y >= tops[i]) {
        const b = mapItems[i].btn, span = (tops[i + 1] ?? end) - tops[i];
        return b.offsetTop + b.offsetHeight * Math.min(1, (y - tops[i]) / span);
      }
    }
    return 0;
  };
  const a = toMap(scrollY), b = toMap(scrollY + innerHeight);
  const view = $('map-view');
  view.style.top = a + 'px';
  view.style.height = Math.max(6, b - a) + 'px';
  const mark = scrollY + Math.min(160, innerHeight / 3);
  let current = 0;
  tops.forEach((t, i) => { if (mark >= t) current = i; });
  mapItems.forEach((m, i) => m.btn.setAttribute('aria-current', String(i === current)));
}

// ---- boot ------------------------------------------------------------------
function render() {
  writeHash();
  renderFilters(); renderFocus(); renderPerf(); renderRotation(); renderValuation(); renderEarnings(); renderBreadth(); renderFlows(); renderStocks();
  updateMap();
}

function renderMeta() {
  const age = Math.floor((Date.now() - Date.parse(D.meta.asOf + 'T10:00:00Z')) / 864e5);
  const made = new Date(D.meta.generatedAt).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  $('asof').replaceChildren(`Market close of ${fmtDate(D.meta.asOf)}`, age > 4 ? el('span', { class: 'stale', text: `, ${age} days old. Run the update to refresh.` }) : `, refreshed ${made}`);
  $('foot-sources').textContent = `Indices to ${fmtDate(D.meta.asOf)}, stocks to ${D.meta.stocksAsOf ? fmtDate(D.meta.stocksAsOf) : 'not loaded'}, flows to ${D.meta.flowsAsOf ? fmtDate(D.meta.flowsAsOf) : 'not loaded'}.`;
}

async function boot() {
  try {
    // "no-cache" revalidates with the server on every visit: a 304 when nothing
    // changed, the new file as soon as the daily update lands.
    const res = await fetch('data/dashboard.json', { cache: 'no-cache' });
    if (!res.ok) throw new Error(res.status);
    D = await res.json();
  } catch (err) {
    $('state').replaceChildren('The data file is missing or unreadable. Build it with ', el('code', { text: 'python3 -m pipeline.update' }), ' and reload.');
    return;
  }
  byId = Object.fromEntries(D.indices.map(i => [i.id, i]));
  readHash();
  $('state').hidden = true;
  $('app').hidden = false;
  renderMeta(); renderStockFilters(); buildMap(); render();
  addEventListener('hashchange', () => { readHash(); render(); });
  let timer;
  new ResizeObserver(() => { clearTimeout(timer); timer = setTimeout(render, 150); }).observe(document.querySelector('.main'));
}
boot();
