/* Alphaprint dashboard. Reads JSON from the local server and draws five pages.
   All data values go in with textContent, never innerHTML. */

const C = { strategy: '#d28e05', nifty: '#338ced', ew: '#00a888', gain: '#56d39b', loss: '#ff7a6b',
            grid: '#1d2740', text: '#a8a495', slate: '#7d8597', ivory: '#ece6d6' };
const NAMES = { strategy: 'Alphaprint', equity: 'Paper account', nifty: 'Nifty 50', ew: 'All stocks, equal weight' };

// ---------- helpers ----------
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k != null) n.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return n;
};
const inr = (v, opts = {}) => {
  if (v == null || isNaN(v)) return '–';
  const sign = v < 0 ? '−' : (opts.signed && v > 0 ? '+' : '');
  const a = Math.abs(v);
  if (a >= 1e7) return `${sign}₹${(a / 1e7).toFixed(2)}\u00a0Cr`;
  if (a >= 1e5) return `${sign}₹${(a / 1e5).toFixed(2)}\u00a0L`;
  return `${sign}₹${Math.round(a).toLocaleString('en-IN')}`;
};
const pct = (v, d = 1, signed = true) => (v == null || isNaN(v)) ? '–'
  : `${signed && v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v * 100).toFixed(d)}%`;
const px = (v) => (v == null || isNaN(v)) ? '–' : `₹${(+v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const tone = (v) => v > 0 ? 'up' : v < 0 ? 'down' : '';
const fmtDate = (s) => {
  if (!s) return '–';
  const d = new Date(String(s).slice(0, 10) + 'T00:00:00');
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
};
async function getJSON(url) {
  const r = await fetch(url);
  const body = await r.json().catch(() => ({}));
  if (r.status === 503) return { busy: true, ...body };
  if (!r.ok) throw new Error(body.message || r.statusText);
  return body;
}
const busyNotice = () => el('p', { class: 'notice', text: 'The evening run is updating the data right now. This page refreshes itself in a minute.' });
const failNotice = (what, err) => el('p', { class: 'notice', text: `Couldn't load ${what}: ${err.message}. Check that the dashboard server is still running.` });

const baseLayout = (extra = {}) => ({
  paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)',
  font: { family: 'Ubuntu, Noto Sans, sans-serif', color: C.text, size: 12 },
  margin: { l: 64, r: 16, t: 10, b: 34 }, hovermode: 'x unified', showlegend: false,
  hoverlabel: { bgcolor: '#151e33', bordercolor: '#1d2740', font: { color: C.ivory } },
  xaxis: { gridcolor: 'rgba(0,0,0,0)', linecolor: C.grid, tickcolor: C.grid, zeroline: false },
  yaxis: { gridcolor: C.grid, zeroline: false, tickformat: ',.0f' },
  ...extra,
});
const plot = (node, traces, layout) => Plotly.react(node, traces, layout, { displayModeBar: false, responsive: true });
const line = (rows, key, name, color, width = 2) => ({
  x: rows.map((r) => r.date), y: rows.map((r) => r[key]), name, type: 'scatter', mode: 'lines',
  line: { color, width, shape: 'linear' }, hovertemplate: `%{y:,.0f}<extra>${name}</extra>`,
});
const legend = (items) => el('p', { class: 'legend' }, items.map(([name, color, box]) =>
  el('span', {}, el('i', { class: box ? 'box' : '', style: `background:${color}` }), name)));

// ---------- visual pieces ----------
const SVGNS = 'http://www.w3.org/2000/svg';
const sv = (tag, attrs = {}) => {
  const n = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) n.setAttribute(k, v);
  return n;
};
const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const drawnOnce = new Set();  // the draw-in plays once per chart per visit
let previewMode = sessionStorage.getItem('ap-preview') === '1';
let previewAvailable = false;

/* Hero line chart in SVG: the main series glows and draws itself in; the crosshair shows values.
   series: [{key, name, color, width, main}] over rows [{date, ...}] */
function heroChart(node, rows, series, opts = {}) {
  const id = opts.id || 'hero';
  const render = () => {
    const W = node.clientWidth || 800, H = node.clientHeight || 360;
    const m = { t: 14, r: opts.endLabels ? 96 : 16, b: 28, l: 64 };
    const xs = rows.map((r) => new Date(String(r.date).slice(0, 10) + 'T00:00:00').getTime());
    const vals = rows.flatMap((r) => series.map((s) => r[s.key])).filter((v) => v != null && v > 0);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const pad = (hi - lo) * 0.08 || hi * 0.02; lo -= pad; hi += pad;
    const tf = opts.log ? Math.log : (v) => v;
    const X = (t) => m.l + (t - xs[0]) / ((xs[xs.length - 1] - xs[0]) || 1) * (W - m.l - m.r);
    const Y = (v) => H - m.b - (tf(v) - tf(lo)) / ((tf(hi) - tf(lo)) || 1) * (H - m.t - m.b);
    const svg = sv('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': opts.label || 'Line chart' });
    const defs = sv('defs');
    const glow = sv('filter', { id: `${id}-glow`, x: '-20%', y: '-20%', width: '140%', height: '140%' });
    glow.append(sv('feGaussianBlur', { stdDeviation: '6', result: 'b' }));
    const merge = sv('feMerge'); merge.append(sv('feMergeNode', { in: 'b' }), sv('feMergeNode', { in: 'SourceGraphic' }));
    glow.append(merge);
    const main = series.find((s) => s.main) || series[0];
    const grad = sv('linearGradient', { id: `${id}-fill`, x1: 0, y1: 0, x2: 0, y2: 1 });
    grad.append(sv('stop', { offset: '0%', 'stop-color': main.color, 'stop-opacity': '0.28' }),
                sv('stop', { offset: '100%', 'stop-color': main.color, 'stop-opacity': '0' }));
    defs.append(glow, grad); svg.append(defs);
    // grid and ticks
    const ticks = opts.yTicks ? opts.yTicks.filter((t) => t >= lo && t <= hi) : niceTicks(lo, hi, 5);
    for (const t of ticks) {
      svg.append(sv('line', { class: 'gridl', x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t) }));
      const tx = sv('text', { class: 'tick', x: m.l - 10, y: Y(t) + 4, 'text-anchor': 'end' });
      tx.textContent = opts.yFmt ? opts.yFmt(t) : inr(t); svg.append(tx);
    }
    const spanDays = (xs[xs.length - 1] - xs[0]) / 864e5;
    const xt = xTicks(xs[0], xs[xs.length - 1], Math.max(3, Math.floor((W - m.l - m.r) / 110)));
    for (const t of xt) {
      const tx = sv('text', { class: 'tick', x: X(t), y: H - 6, 'text-anchor': 'middle' });
      tx.textContent = new Date(t).toLocaleDateString('en-IN', spanDays > 500 ? { year: 'numeric' } : { day: 'numeric', month: 'short' });
      svg.append(tx);
    }
    // area under the main line, then lines (others first so main sits on top)
    const pts = (key) => rows.map((r, i) => r[key] == null ? null : [X(xs[i]), Y(r[key])]).filter(Boolean);
    const d = (p) => p.map((q, i) => `${i ? 'L' : 'M'}${q[0].toFixed(1)},${q[1].toFixed(1)}`).join('');
    const mp = pts(main.key);
    const animate = !drawnOnce.has(id) && !reduceMotion();
    node.classList.toggle('animate', animate);
    if (mp.length) svg.append(sv('path', { class: 'fade', d: `${d(mp)}L${mp[mp.length - 1][0]},${H - m.b}L${mp[0][0]},${H - m.b}Z`, fill: `url(#${id}-fill)` }));
    for (const s of [...series].sort((a, b) => (a.main ? 1 : 0) - (b.main ? 1 : 0))) {
      const p = pts(s.key); if (!p.length) continue;
      svg.append(sv('path', { class: 'ser draw', d: d(p), stroke: s.color, 'stroke-width': s.width || 2, pathLength: 1,
        filter: s.main ? `url(#${id}-glow)` : null, opacity: s.main ? 1 : 0.85 }));
      if (opts.endLabels) {
        const last = p[p.length - 1], v = rows[rows.length - 1][s.key];
        const lab = sv('text', { class: 'endlabel fade', x: last[0] + 8, y: last[1] + 4, fill: s.color });
        lab.textContent = opts.endFmt ? opts.endFmt(v, s) : inr(v); svg.append(lab);
      }
    }
    if (mp.length) svg.append(sv('circle', { class: 'fade', cx: mp[mp.length - 1][0], cy: mp[mp.length - 1][1], r: 4.5, fill: main.color, filter: `url(#${id}-glow)` }));
    // crosshair
    const cross = sv('line', { class: 'cross', y1: m.t, y2: H - m.b, opacity: 0 });
    const dots = series.map((s) => sv('circle', { r: 4, fill: s.color, stroke: '#070b16', 'stroke-width': 2, opacity: 0 }));
    svg.append(cross, ...dots);
    const hit = sv('rect', { x: m.l, y: m.t, width: Math.max(0, W - m.l - m.r), height: Math.max(0, H - m.t - m.b), fill: 'transparent' });
    svg.append(hit);
    const tip = el('div', { class: 'tip', hidden: true });
    hit.addEventListener('pointermove', (ev) => {
      const box = svg.getBoundingClientRect();
      const x = (ev.clientX - box.left) / box.width * W;
      let i = 0, best = Infinity;
      xs.forEach((t, k) => { const dd = Math.abs(X(t) - x); if (dd < best) { best = dd; i = k; } });
      const cx = X(xs[i]);
      cross.setAttribute('x1', cx); cross.setAttribute('x2', cx); cross.setAttribute('opacity', 1);
      series.forEach((s, k) => { const v = rows[i][s.key]; if (v == null) return; dots[k].setAttribute('cx', cx); dots[k].setAttribute('cy', Y(v)); dots[k].setAttribute('opacity', 1); });
      tip.replaceChildren(el('div', { class: 't', text: fmtDate(rows[i].date) }),
        ...series.map((s) => el('div', {}, el('i', { style: `background:${s.color}` }), `${s.name}: ${rows[i][s.key] == null ? '–' : (opts.tipFmt ? opts.tipFmt(rows[i][s.key]) : inr(rows[i][s.key]))}`)));
      tip.hidden = false;
      const left = cx / W * box.width;
      tip.style.left = `${Math.min(Math.max(left + 14, 0), box.width - tip.offsetWidth - 4)}px`;
      tip.style.top = '6px';
    });
    hit.addEventListener('pointerleave', () => { tip.hidden = true; cross.setAttribute('opacity', 0); dots.forEach((c) => c.setAttribute('opacity', 0)); });
    node.replaceChildren(svg, tip);
    if (animate) setTimeout(() => drawnOnce.add(id), 2200);
  };
  render();
  if (!node._ro) { node._ro = new ResizeObserver(() => { drawnOnce.add(id); render(); }); node._ro.observe(node); }
}
function niceTicks(lo, hi, n) {
  const step0 = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= step0) || mag * 10;
  const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(v);
  return out;
}
function xTicks(t0, t1, n) {
  const days = (t1 - t0) / 864e5, out = [];
  if (days > 500) {
    for (let y = new Date(t0).getFullYear() + 1; y <= new Date(t1).getFullYear(); y++) out.push(new Date(`${y}-01-01T00:00:00`).getTime());
    return out;
  }
  const step = (t1 - t0) / n;
  for (let k = 0; k <= n; k++) out.push(t0 + k * step);
  return out;
}

/* Count a number up once, on first show. */
function countUp(node, value, fmt, key) {
  if (reduceMotion() || drawnOnce.has(`count-${key}`)) { node.textContent = fmt(value); return; }
  drawnOnce.add(`count-${key}`);
  const t0 = performance.now(), dur = 1100, from = value * 0.9;
  const step = (t) => {
    const k = Math.min(1, (t - t0) / dur), e = 1 - (1 - k) ** 3;
    node.textContent = fmt(from + (value - from) * e);
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
const inrFull = (v) => `₹${Math.round(v).toLocaleString('en-IN')}`;

/* Small line of a holding's closes since it was bought. */
function sparkline(values, up) {
  const s = sv('svg', { class: 'spark', viewBox: '0 0 124 40', role: 'img', 'aria-label': 'Price since it was bought' });
  if (!values || values.length < 2) return s;
  const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1;
  const p = values.map((v, i) => [2 + i / (values.length - 1) * 118, 36 - (v - lo) / span * 32]);
  const col = up ? C.gain : C.loss;
  const base = 36 - (values[0] - lo) / span * 32;
  s.append(sv('line', { x1: 2, x2: 120, y1: base, y2: base, stroke: 'rgba(236,230,214,0.15)', 'stroke-dasharray': '2 3' }));
  s.append(sv('polyline', { points: p.map((q) => q.map((n) => n.toFixed(1)).join(',')).join(' '), fill: 'none', stroke: col, 'stroke-width': 1.8, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
  const e = p[p.length - 1]; s.append(sv('circle', { cx: e[0], cy: e[1], r: 2.6, fill: col }));
  return s;
}

/* Scrolling strip; the content is doubled so the loop is seamless. */
function ticker(items) {
  if (!items.length) return null;
  const one = items.map(([sym, text, cls]) => el('span', {}, el('b', { text: sym }), el('em', { class: cls || '', text })));
  const two = items.map(([sym, text, cls]) => el('span', { 'aria-hidden': 'true' }, el('b', { text: sym }), el('em', { class: cls || '', text })));
  return el('div', { class: 'ticker', role: 'marquee', 'aria-label': 'Holdings and today\'s signals' }, el('div', { class: 'track' }, one, two));
}

/* Treemap of holdings: tile size = money in it, colour = return (diverging, grey at zero). */
const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const mix = (a, b, t) => `rgb(${hex(a).map((v, i) => Math.round(v + (hex(b)[i] - v) * t)).join(',')})`;
function heatColor(ret, lim) {
  const t = Math.max(-1, Math.min(1, (ret || 0) / lim));
  return t >= 0 ? mix('#3a4256', '#56d39b', t) : mix('#3a4256', '#ff7a6b', -t);
}
function heatmap(node, rows) {
  if (!rows.length) { node.replaceChildren(el('p', { class: 'fine', text: 'Nothing held yet.' })); return; }
  const lim = Math.max(0.1, ...rows.map((r) => Math.abs(r.ret || 0)));
  const total = rows.reduce((a, r) => a + (r.market_value || 0), 0);
  const ROOT = 'All holdings';
  Plotly.react(node, [{
    type: 'treemap', branchvalues: 'total', maxdepth: 2,
    labels: [ROOT, ...rows.map((r) => r.symbol)], parents: ['', ...rows.map(() => ROOT)],
    values: [total, ...rows.map((r) => r.market_value)],
    marker: { colors: ['rgba(0,0,0,0)', ...rows.map((r) => heatColor(r.ret, lim))],
      line: { color: ['rgba(0,0,0,0)', ...rows.map(() => '#070b16')], width: [0, ...rows.map(() => 3)] },
      pad: { t: 0, l: 0, r: 0, b: 0 } },
    text: ['', ...rows.map((r) => pct(r.ret))],
    texttemplate: ['', ...rows.map(() => '<b>%{label}</b><br>%{text}')], textposition: 'middle center',
    textfont: { family: 'Ubuntu, sans-serif', color: '#ece6d6', size: 13 },
    hovertemplate: ['', ...rows.map(() => '<b>%{label}</b><br>%{text}<br>value ₹%{value:,.0f}<extra></extra>')],
    tiling: { pad: 2 }, pathbar: { visible: false },
  }], { paper_bgcolor: 'rgba(0,0,0,0)', margin: { l: 0, r: 0, t: 0, b: 0 }, hoverlabel: { bgcolor: '#141d33', bordercolor: '#1d2740', font: { color: '#ece6d6' } } },
  { displayModeBar: false, responsive: true });
}

// ---------- status line ----------
async function loadStatus() {
  const node = document.getElementById('runline');
  try {
    const s = await getJSON('/api/status');
    previewAvailable = !!s.preview_available;
    node.replaceChildren(el('span', { class: 'pulse', 'aria-hidden': 'true' }));
    if (s.last_run) {
      const lr = s.last_run;
      const state = lr.holiday ? 'not a trading day' : lr.failed.length ? `had a problem (${lr.failed.join(', ')})` : 'ran fine';
      node.append('Last evening run ', el('b', { text: fmtDate(lr.day) }), `, ${state}. `);
    }
    if (s.next_run) {
      const m = s.next_run.match(/(\d{4}-\d{2}-\d{2}) (\d{2}):(\d{2})/);
      const when = m ? `${new Date(m[1] + 'T00:00:00').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })}, ${((+m[2] + 11) % 12) + 1}:${m[3]} ${+m[2] >= 12 ? 'pm' : 'am'}` : s.next_run;
      node.append('Next run ', el('b', { text: when }), '.');
    }
  } catch { node.textContent = ''; }
}

// ---------- paper account ----------
async function pageOverview(root) {
  let d, sig;
  try {
    [d, sig] = await Promise.all([getJSON('/api/paper'), getJSON('/api/signals').catch(() => ({ rows: [] }))]);
    // the sample preview is only for before the real account has data; the real account always wins
    if (d.started && previewMode) { previewMode = false; sessionStorage.removeItem('ap-preview'); }
    if (!d.started && !d.busy && previewMode) {
      [d, sig] = await Promise.all([getJSON('/api/paper?preview=1'), getJSON('/api/signals?preview=1').catch(() => ({ rows: [] }))]);
    }
  } catch (e) { return root.replaceChildren(failNotice('the paper account', e)); }
  if (d.busy) return root.replaceChildren(busyNotice());
  if (!d.started) {
    const show = el('button', { class: 'cta', type: 'button', text: 'Show a preview with sample data',
      onclick: () => { previewMode = true; sessionStorage.setItem('ap-preview', '1'); drawnOnce.clear(); route(); } });
    return root.replaceChildren(el('div', { class: 'empty' },
      el('p', { class: 'fine', text: 'Paper account' }),
      el('h1', { class: 'lead', text: 'Paper trading starts with the next evening run.' }),
      el('p', { text: 'Each weekday at 9:30 pm, Alphaprint reads the day\'s insider filings and prices, decides what to buy or sell, and fills those orders at the next morning\'s real opening price. Nothing is sent to a broker.' }),
      el('p', { text: 'After the first run, this page shows:' }),
      el('ol', {}, el('li', { text: 'the account against Nifty, starting from ₹10 lakh' }),
        el('li', { text: 'every stock held, why it was bought, and how it has moved since' }),
        el('li', { text: 'finished trades with their profit or loss, and why they were sold' }),
        el('li', { text: 'orders waiting for the next open' })),
      previewAvailable ? show : null));
  }
  const s = d.summary;
  const beat = s.nifty_since_start == null ? null : s.since_start - s.nifty_since_start;
  const figure = el('p', { class: 'figure', text: inrFull(s.equity) });
  const hero = el('div', { class: 'hchart' });
  const buys = (sig.rows || []).filter((r) => r.kind === 'long_entry');
  const tick = ticker([
    ...buys.map((r) => [r.symbol, 'insider buy today', 'up']),
    ...d.positions.map((r) => [r.symbol, pct(r.ret), tone(r.ret)]),
  ]);
  const heat = el('div', { class: 'heat', role: 'img', 'aria-label': 'Holdings sized by value and coloured by return' });
  const queue = d.pending.length ? el('ul', { class: 'mini' }, d.pending.map((r) => el('li', {},
    el('span', { class: 'sym', text: r.symbol }), el('span', { class: `side ${r.kind === 'exit' ? 'sell' : 'buy'}`, text: r.kind === 'exit' ? 'sell' : 'buy' }),
    el('span', { class: 'what', text: r.reason || '' }))))
    : el('p', { class: 'fine', text: 'Nothing queued for tomorrow\'s open.' });

  const banner = d.preview ? el('div', { class: 'preview-bar', role: 'status' },
    el('span', {}, el('strong', { text: 'Preview with sample data. ' }), 'This account was built from real Oct–Dec 2026 signals to show the page. Your real paper account fills in after the first evening run.'),
    el('button', { class: 'link', type: 'button', text: 'Hide preview',
      onclick: () => { previewMode = false; sessionStorage.removeItem('ap-preview'); route(); } })) : null;
  root.replaceChildren(
    banner,
    el('div', { class: 'hero' },
      el('p', { class: 'kicker', text: `${d.preview ? 'Sample paper account' : 'Paper account'}, started ${fmtDate(s.started_on)} with ₹10 lakh` }),
      figure,
      el('p', { class: 'say' }, el('strong', { class: tone(s.since_start), text: pct(s.since_start) }), ' since it started',
        s.nifty_since_start == null ? '.' : [', while Nifty moved ', el('strong', { class: tone(s.nifty_since_start), text: pct(s.nifty_since_start) }), '.'],
        ' ', el('strong', { class: tone(s.day_change), text: pct(s.day_change) }), ' on the last day.'),
      el('p', { class: 'meta', text: `Prices through ${fmtDate(s.prices_through)}. Data only, not advice.` }),
      hero),
    tick,
    el('div', { class: 'duo' },
      el('section', { class: 'glass', 'aria-labelledby': 'h-heat' },
        el('div', { class: 'panel-head' }, el('h2', { id: 'h-heat', text: 'Holdings at a glance' }), el('span', { class: 'fine', text: 'Size is money in it, colour is return' })),
        heat),
      el('section', { class: 'glass', 'aria-labelledby': 'h-q' },
        el('div', { class: 'panel-head' }, el('h2', { id: 'h-q', text: 'Next open' }), el('span', { class: 'fine', text: `${d.pending.length} queued` })),
        queue)),
    el('dl', { class: 'figs glass' },
      el('div', {}, el('dt', { text: 'Ahead of Nifty' }), el('dd', { class: tone(beat), text: beat == null ? '–' : pct(beat) })),
      el('div', {}, el('dt', { text: 'Stocks held' }), el('dd', { text: s.positions }, el('small', { text: 'of 20' }))),
      el('div', {}, el('dt', { text: 'Cash' }), el('dd', { text: inr(s.cash) }, el('small', { text: pct(s.cash / s.equity, 0, false) }))),
      el('div', {}, el('dt', { text: 'Charges so far' }), el('dd', { text: inr(s.costs) })),
      el('div', {}, el('dt', { text: 'Tax so far' }), el('dd', { text: inr(s.tax) }))),
    holdingsBlock(d.positions, d.sparks || {}),
    closedBlock(d.closed, d.closed_summary),
    logBlock(d.fills));

  countUp(figure, s.equity, inrFull, 'paper');
  heroChart(hero, d.curve, [
    { key: 'nifty', name: 'Nifty 50 (same ₹10 L start)', color: C.nifty, width: 1.6 },
    { key: 'equity', name: 'Paper account', color: C.strategy, width: 2.8, main: true },
  ], { id: 'paper', label: 'Paper account value against Nifty 50 since the start', endLabels: true,
       endFmt: (v, ser) => `${ser.main ? 'Account' : 'Nifty'} ${inr(v)}` });
  heatmap(heat, d.positions);
}

function holdingsBlock(rows, sparks = {}) {
  const block = el('section', { class: 'block', 'aria-labelledby': 'h-hold' },
    el('div', { class: 'block-head' }, el('h2', { id: 'h-hold', text: 'What it holds now' }),
      el('span', { class: 'fine', text: 'Profit is after buying charges, before tax' })));
  if (!rows.length) return block.append(el('p', { class: 'sub', text: 'Nothing held right now. New buys appear here the evening after they fill.' })), block;
  block.append(el('ul', { class: 'ledger' }, rows.map((r) => el('li', {},
    el('div', {}, el('div', { class: 'sym', text: r.symbol }), el('span', { class: 'tag', text: r.signal_name || r.signal_code })),
    sparkline(sparks[r.symbol], (r.ret || 0) >= 0),
    el('div', { class: 'why' }, r.why_bought || 'Reason not recorded.',
      el('div', { class: 'facts', text: `Bought ${fmtDate(r.entry_date)} at ${px(r.entry_price)} · now ${px(r.last_price)} · ${pct(r.weight, 1, false)} of the account · sells by ${fmtDate(r.exit_due)}` })),
    el('div', { class: 'num' },
      el('div', { class: `big ${tone(r.ret)}`, text: pct(r.ret) }),
      el('div', { class: 'small', text: `${inr(r.pnl, { signed: true })} on ${inr(r.market_value)}` }))))));
  return block;
}

function pendingBlock(rows) {
  const block = el('section', { class: 'block', 'aria-labelledby': 'h-pend' },
    el('div', { class: 'block-head' }, el('h2', { id: 'h-pend', text: 'Waiting for the next open' }),
      el('span', { class: 'fine', text: 'Fills at the real opening price that morning' })));
  if (!rows.length) return block.append(el('p', { class: 'sub', text: 'Nothing queued for tomorrow.' })), block;
  block.append(el('div', { class: 'tablewrap' }, el('table', {},
    el('thead', {}, el('tr', {}, ['Order', 'Stock', 'Fills on', 'Why'].map((h) => el('th', { text: h })))),
    el('tbody', {}, rows.map((r) => el('tr', {},
      el('td', { class: r.kind === 'exit' ? 'down' : 'up', text: r.kind === 'exit' ? 'Sell' : 'Buy' }),
      el('td', { text: r.symbol }), el('td', { class: 'd', text: fmtDate(r.fill_date) }),
      el('td', { class: 'why', text: r.reason || '' })))))));
  return block;
}

function closedBlock(rows, sum) {
  const block = el('section', { class: 'block', 'aria-labelledby': 'h-closed' },
    el('div', { class: 'block-head' }, el('h2', { id: 'h-closed', text: 'Finished trades' }),
      el('span', { class: 'fine', text: 'After charges and slippage, before capital-gains tax' })));
  if (!rows.length) return block.append(el('p', { class: 'sub', text: 'No trade has finished yet. A trade finishes when its stock is sold, usually about 60 trading days after buying, or sooner if a warning sign appears.' })), block;
  block.append(el('dl', { class: 'figs glass' },
    el('div', {}, el('dt', { text: 'Trades finished' }), el('dd', { text: sum.n })),
    el('div', {}, el('dt', { text: 'Made money' }), el('dd', { text: `${sum.won} of ${sum.n}` }, el('small', { text: pct(sum.won / sum.n, 0, false) }))),
    el('div', {}, el('dt', { text: 'Total profit' }), el('dd', { class: tone(sum.pnl), text: inr(sum.pnl, { signed: true }) })),
    el('div', {}, el('dt', { text: 'Average per trade' }), el('dd', { class: tone(sum.avg_return), text: pct(sum.avg_return) }))));
  const body = el('tbody');
  for (const r of rows) {
    const more = el('tr', { class: 'more', hidden: true }, el('td', { colspan: 9 },
      el('p', {}, el('strong', { text: 'Bought because: ' }), r.why_bought || 'not recorded'),
      el('p', {}, el('strong', { text: 'Sold because: ' }), r.why_sold || '')));
    const btn = el('button', { class: 'link', type: 'button', 'aria-expanded': 'false', text: 'Why' });
    btn.addEventListener('click', () => {
      const open = more.hidden; more.hidden = !open;
      btn.setAttribute('aria-expanded', String(open)); btn.textContent = open ? 'Hide' : 'Why';
    });
    body.append(el('tr', {},
      el('td', {}, el('strong', { text: r.symbol }), el('div', { class: 'fine', text: r.signal_name || r.signal_code })),
      el('td', { class: 'd', text: fmtDate(r.bought) }), el('td', { class: 'r', text: px(r.buy_price) }),
      el('td', { class: 'd', text: fmtDate(r.sold) }), el('td', { class: 'r', text: px(r.sell_price) }),
      el('td', { class: `r ${tone(r.pnl)}`, text: inr(r.pnl, { signed: true }) }),
      el('td', { class: `r ${tone(r.return)}`, text: pct(r.return) }),
      el('td', { class: 'r', text: `${r.days_held}d` }), el('td', {}, btn)), more);
  }
  block.append(el('div', { class: 'tablewrap' }, el('table', {},
    el('thead', {}, el('tr', {}, ['Stock', 'Bought', 'Buy price', 'Sold', 'Sell price', 'Profit', 'Return', 'Held', ''].map((h, i) =>
      el('th', { class: [2, 4, 5, 6, 7].includes(i) ? 'r' : '', text: h })))), body)));
  return block;
}

function logBlock(rows) {
  if (!rows.length) return null;
  const words = { entry: 'new buy', hold_days: 'time limit', veto: 'warning sign', throttle: 'trimmed' };
  const details = el('details', {}, el('summary', { class: 'fine', text: `Every buy and sell (${rows.length})` }),
    el('div', { class: 'tablewrap' }, el('table', {},
      el('thead', {}, el('tr', {}, ['Date', 'Side', 'Stock', 'Shares', 'Price', 'Value', 'Charges', 'Reason'].map((h, i) => el('th', { class: [3, 4, 5, 6].includes(i) ? 'r' : '', text: h })))),
      el('tbody', {}, rows.map((r) => el('tr', {},
        el('td', { class: 'd', text: fmtDate(r.trade_date) }), el('td', { class: r.side === 'buy' ? 'up' : 'down', text: r.side }),
        el('td', { text: r.symbol }), el('td', { class: 'r', text: Math.round(r.quantity).toLocaleString('en-IN') }),
        el('td', { class: 'r', text: px(r.price) }), el('td', { class: 'r', text: inr(r.value) }),
        el('td', { class: 'r', text: inr(r.costs) }), el('td', { text: words[r.reason] || r.reason || '' })))))));
  return el('section', { class: 'block' }, details);
}

// ---------- today's signals ----------
async function pageSignals(root) {
  let d;
  try { d = await getJSON('/api/signals'); } catch (e) { return root.replaceChildren(failNotice('signals', e)); }
  if (d.busy) return root.replaceChildren(busyNotice());
  if (!d.rows.length) return root.replaceChildren(el('div', { class: 'empty' },
    el('h1', { class: 'lead', text: 'No signals yet.' }),
    el('p', { text: 'The first evening run writes them. This page then lists the day\'s insider buys, any stocks to sell, and stocks blocked from buying.' })));
  const by = (k) => d.rows.filter((r) => r.kind === k);
  const buys = by('long_entry'), exits = by('exit'), vetoes = by('veto');
  const list = (rows, title, sub) => rows.length ? el('section', { class: 'block glass' },
    el('div', { class: 'block-head' }, el('h2', { text: title }), el('span', { class: 'fine', text: sub })),
    el('ul', { class: 'ledger' }, rows.map((r) => el('li', {},
      el('div', {}, el('div', { class: 'sym', text: r.symbol || 'Whole market' }), el('span', { class: 'tag', text: r.signal_name || r.signal_code })),
      el('div', { class: 'why', text: r.plain || r.reason || '' }),
      el('div', { class: 'num' }, r.expires_ist ? el('div', { class: 'small', text: `until ${fmtDate(r.expires_ist)}` }) : null))))) : null;
  root.replaceChildren(
    el('div', { class: 'hero' }, el('h1', { class: 'lead' }, el('strong', { text: `${buys.length} buy ${buys.length === 1 ? 'signal' : 'signals'}` }),
      `, ${exits.length} to sell and ${vetoes.length} blocked on ${fmtDate(d.day)}.`),
      el('p', { class: 'meta', text: 'Buys fill at the next morning\'s open if there is room in the account. Blocked stocks can\'t be bought until the block ends.' })),
    list(buys, 'Buy signals', 'Insiders bought with their own money'),
    list(exits, 'Sell signals', 'Held stocks are sold at the next open'),
    vetoes.length ? el('section', { class: 'block glass' }, el('details', {},
      el('summary', { class: 'fine', text: `Blocked stocks (${vetoes.length})` }),
      el('ul', { class: 'ledger' }, vetoes.map((r) => el('li', {},
        el('div', {}, el('div', { class: 'sym', text: r.symbol || 'Whole market' }), el('span', { class: 'tag', text: r.signal_name || r.signal_code })),
        el('div', { class: 'why', text: r.plain || r.reason || '' }),
        el('div', { class: 'num' }, r.expires_ist ? el('div', { class: 'small', text: `until ${fmtDate(r.expires_ist)}` }) : null)))))) : null);
}

// ---------- backtest ----------
async function pageBacktest(root) {
  let d, st;
  try { [d, st] = await Promise.all([getJSON('/api/backtest'), getJSON('/api/stress')]); }
  catch (e) { return root.replaceChildren(failNotice('the backtest', e)); }
  if (!d.available) return root.replaceChildren(el('p', { class: 'notice', text: 'No backtest snapshot yet. Run: uv run alphaprint dashboard snapshot --store data/research/full.duckdb --signals-run full1' }));
  const m = d.metrics;
  const growth = el('div', { class: 'hchart' });
  const figure = el('p', { class: 'figure', text: pct(m.cagr, 1, false) });
  const years = el('div', { class: 'chart', role: 'img', 'aria-label': 'Return in each calendar year' });
  const luck = el('div', { class: 'chart', role: 'img', 'aria-label': 'Return a year in 2024 to 2026 under other settings and in placebo runs' });
  root.replaceChildren(
    el('div', { class: 'hero' },
      el('p', { class: 'kicker', text: 'A year, after costs and tax, 2020–2026' }),
      figure,
      el('p', { class: 'say' }, 'In 2024–26, which the rules were never tuned on, it made ', el('strong', { text: pct(d.holdout, 1, false) }),
        ' a year, against ', el('strong', { text: pct(d.nifty_holdout, 1, false) }), ' for Nifty.'),
      el('p', { class: 'meta', text: `₹10 lakh, up to 20 stocks, each bought at the next open after the filing, with Indian charges, slippage and capital-gains tax. Equal weight is every NSE stock held equally, before costs.` }),
      growth),
    el('dl', { class: 'figs glass', style: 'margin-top:26px' },
      el('div', {}, el('dt', { text: '₹10 lakh became' }), el('dd', { text: inr(m.final_equity) })),
      el('div', {}, el('dt', { text: 'Worst fall' }), el('dd', { class: 'down', text: pct(m.max_drawdown) })),
      el('div', {}, el('dt', { text: 'Trades that made money' }), el('dd', { text: pct(m.hit_rate, 0, false) })),
      el('div', {}, el('dt', { text: 'Average trade' }), el('dd', { class: tone(m.mean_trade_return), text: pct(m.mean_trade_return) })),
      el('div', {}, el('dt', { text: 'Sharpe ratio' }), el('dd', { text: (m.sharpe ?? 0).toFixed(2) }))),
    el('section', { class: 'block glass' }, el('h2', { text: 'Year by year' }),
      el('p', { class: 'sub', text: '2020–23 was a small-cap boom, when simply owning small stocks beat almost everything. The edge shows in 2024–26, when the market went flat.' }),
      legend([[NAMES.strategy, C.strategy, 1], [NAMES.nifty, C.nifty, 1], [NAMES.ew, C.ew, 1]]), years),
    el('section', { class: 'block glass' }, el('h2', { text: 'Is it luck?' }),
      el('p', { class: 'sub', text: 'Each bar is a full re-run of 2024–26 with one setting changed. The placebos keep every filter but swap each insider\'s stock for a random lookalike of the same size and liquidity on the same day. They lose money, so the edge comes from the insider buying, not from small stocks.' }),
      legend([['S1 as used', C.strategy, 1], ['One setting changed', '#56607a', 1], ['Placebo, no insider buying', C.loss, 1]]), luck),
    el('section', { class: 'block glass' }, el('h2', { text: 'Which signals made the money' }),
      el('div', { class: 'tablewrap' }, el('table', {},
        el('thead', {}, el('tr', {}, ['Signal', 'Trades', 'Made money', 'Average', 'Median', 'Profit', 'Held'].map((h, i) => el('th', { class: i ? 'r' : '', text: h })))),
        el('tbody', {}, d.attribution.map((r) => el('tr', {},
          el('td', { text: r.signal_name ? `${r.signal_code} ${r.signal_name}` : r.signal_code }), el('td', { class: 'r', text: r.trades }),
          el('td', { class: 'r', text: pct(r.hit_rate, 0, false) }), el('td', { class: `r ${tone(r.mean_return)}`, text: pct(r.mean_return) }),
          el('td', { class: `r ${tone(r.median_return)}`, text: pct(r.median_return) }),
          el('td', { class: `r ${tone(r.total_pnl)}`, text: inr(r.total_pnl, { signed: true }) }),
          el('td', { class: 'r', text: `${Math.round(r.avg_holding_days)}d` }))))))));

  countUp(figure, m.cagr, (v) => pct(v, 1, false), 'bt');
  heroChart(growth, d.curve, [
    { key: 'ew', name: NAMES.ew, color: C.ew, width: 1.4 },
    { key: 'nifty', name: NAMES.nifty, color: C.nifty, width: 1.6 },
    { key: 'strategy', name: NAMES.strategy, color: C.strategy, width: 2.8, main: true },
  ], { id: 'backtest', log: true, label: 'Growth of 10 lakh rupees, 2020 to 2026, against Nifty and an equal-weight basket',
       yTicks: [6e5, 1e6, 2e6, 3e6, 4e6, 6e6], yFmt: (v) => `₹${v / 1e5} L`, endLabels: true,
       endFmt: (v, ser) => `${ser.main ? 'Alphaprint' : ser.key === 'nifty' ? 'Nifty' : 'Equal wt'} ${inr(v)}` });

  const yr = d.yearly;
  const bars = ['strategy', 'nifty', 'ew'].map((k) => ({
    x: yr.map((r) => String(r.year)), y: yr.map((r) => r[k]), type: 'bar', name: NAMES[k], marker: { color: C[k] },
    hovertemplate: `%{y:.1%}<extra>${NAMES[k]}</extra>`,
    text: k === 'strategy' ? yr.map((r) => pct(r[k], 0)) : undefined, textposition: 'outside', textfont: { color: C.ivory, size: 11 }, cliponaxis: false,
  }));
  plot(years, bars, baseLayout({ barmode: 'group', bargap: 0.25, bargroupgap: 0.08, hovermode: 'closest',
    yaxis: { gridcolor: C.grid, zeroline: true, zerolinecolor: '#56607a', tickformat: '.0%' } }));

  const rows = [...st.rows].reverse();
  const colr = (g) => g === 'S1' ? C.strategy : g === 'Placebo' ? C.loss : '#56607a';
  plot(luck, [{ type: 'bar', orientation: 'h', y: rows.map((r) => r.variant), x: rows.map((r) => r.cagr_2024_26 / 100),
    marker: { color: rows.map((r) => colr(r.group)) }, text: rows.map((r) => pct(r.cagr_2024_26 / 100)), textposition: 'outside',
    textfont: { color: C.ivory, size: 11 }, cliponaxis: false,
    customdata: rows.map((r) => r.cagr_full / 100),
    hovertemplate: '%{y}<br>2024–26: %{x:.1%} a year<br>2020–26: %{customdata:.1%} a year<extra></extra>' }],
    baseLayout({ hovermode: 'closest', margin: { l: 190, r: 50, t: 6, b: 30 }, height: Math.max(360, rows.length * 28 + 50),
      xaxis: { gridcolor: C.grid, zeroline: true, zerolinecolor: '#56607a', tickformat: '.0%',
        range: [Math.min(0, ...rows.map((r) => r.cagr_2024_26 / 100)) - 0.04, Math.max(...rows.map((r) => r.cagr_2024_26 / 100)) + 0.03] },
      yaxis: { automargin: true, gridcolor: 'rgba(0,0,0,0)', ticklabelstandoff: 8 } }));
}

// ---------- research ----------
async function pageResearch(root) {
  let d;
  try { d = await getJSON('/api/studies'); } catch (e) { return root.replaceChildren(failNotice('the research list', e)); }
  const reader = el('article', { class: 'reader glass', hidden: true, 'aria-live': 'polite' });
  const open = async (name) => {
    reader.hidden = false; reader.replaceChildren(el('p', { class: 'fine', text: 'Loading the report…' }));
    try {
      const r = await fetch(`/api/report?name=${encodeURIComponent(name)}`);
      const html = await r.text();
      // reports are our own markdown files rendered on the server; parse them as a document
      const doc = new DOMParser().parseFromString(html, 'text/html');
      doc.querySelectorAll('script, iframe, object').forEach((n) => n.remove());
      reader.replaceChildren(...doc.body.childNodes);
      reader.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) { reader.replaceChildren(failNotice('the report', e)); }
  };
  const live = d.rows.filter((r) => r.status === 'live').length;
  root.replaceChildren(
    el('div', { class: 'hero' }, el('p', { class: 'kicker', text: 'Signal research' }),
      el('h1', { class: 'lead' }, `${d.rows.length} ideas tested. `, el('strong', { text: 'One is the engine.' })),
      el('div', { class: 'scoreline', role: 'img', 'aria-label': `${live} live, ${d.rows.length - live} not adopted` }, d.rows.map((r) => el('span', { class: r.status, title: r.study }))),
      el('p', { class: 'meta', text: 'Each idea is checked the same way: returns over the next 60 trading days against similar stocks on the same day, with rules picked on 2020–23 and tested on 2024–26. Only ideas that hold up in 2024–26 go live.' })),
    el('ul', { class: 'verdicts glass' }, d.rows.map((r) => el('li', {},
      el('span', { class: 'name', text: r.study }), el('span', { class: `v ${r.status}`, text: r.verdict }),
      el('span', { class: 'res', text: r.result_2024_26 }),
      el('button', { class: 'link', type: 'button', text: 'Read', onclick: () => open(r.report) })))),
    reader);
}

// ---------- evening reports ----------
async function pageReports(root) {
  let d;
  try { d = await getJSON('/api/daily'); } catch (e) { return root.replaceChildren(failNotice('the evening reports', e)); }
  const reader = el('article', { class: 'reader glass', hidden: true });
  const show = async (day) => {
    reader.hidden = false;
    const html = await (await fetch(`/api/daily/${encodeURIComponent(day)}`)).text();
    const doc = new DOMParser().parseFromString(html, 'text/html');
    doc.querySelectorAll('script, iframe, object').forEach((n) => n.remove());
    reader.replaceChildren(...doc.body.childNodes);
  };
  const runs = d.runs.length ? el('div', { class: 'tablewrap glass' }, el('table', {},
    el('thead', {}, el('tr', {}, ['Day', 'Ran at', 'Result', ''].map((h) => el('th', { text: h })))),
    el('tbody', {}, d.runs.map((r) => el('tr', {},
      el('td', { text: fmtDate(r.day) }), el('td', { text: r.started_at ? new Date(r.started_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '–' }),
      el('td', { class: r.result.startsWith('failed') ? 'down' : '', text: r.result }),
      el('td', {}, d.reports.includes(r.day) ? el('button', { class: 'link', type: 'button', text: 'Open', onclick: () => show(r.day) }) : null))))))
    : el('p', { class: 'sub', text: 'No evening run yet.' });
  root.replaceChildren(
    el('div', { class: 'hero' }, el('h1', { class: 'lead', text: 'Every evening run, and what it did.' }),
      el('p', { class: 'meta', text: 'Each weekday at 9:30 pm the routine downloads the day\'s data, runs the signals and updates the paper account. A missed day is caught up on the next run.' })),
    runs, reader);
}

// ---------- routing ----------
const PAGES = { overview: pageOverview, signals: pageSignals, backtest: pageBacktest, research: pageResearch, reports: pageReports };
async function route() {
  const name = PAGES[location.hash.slice(1)] ? location.hash.slice(1) : 'overview';
  document.querySelectorAll('.tabs a').forEach((a) => a.toggleAttribute('aria-current', false));
  document.querySelector(`.tabs a[data-page="${name}"]`)?.setAttribute('aria-current', 'page');
  document.querySelectorAll('.page').forEach((p) => { p.hidden = p.id !== `page-${name}`; });
  const root = document.getElementById(`page-${name}`);
  if (!root.childElementCount) root.append(el('p', { class: 'fine', text: 'Loading…' }));
  await PAGES[name](root);
}
window.addEventListener('hashchange', route);
window.addEventListener('DOMContentLoaded', () => {
  loadStatus().finally(route);  // status first: it says whether a preview exists
  // refresh live pages every minute (the evening run may have finished)
  setInterval(() => { loadStatus(); if (['', '#overview', '#signals', '#reports'].includes(location.hash)) route(); }, 60000);
});
