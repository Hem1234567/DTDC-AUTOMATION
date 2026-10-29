/* Dependency-free SVG charts with native animation and hidden data tables. */
import { escapeHTML } from './utils.js';

const PALETTE = [
  'var(--accent)', '#6CA6C1', 'var(--success)', '#E9B44C', 'var(--violet)',
  '#A05A4A', '#B8B5B9', 'var(--danger)', '#7FB07E', '#C6A15B',
];
const CATEGORY_COLORS = {
  Sheet: '#E9B44C',
  'Login/Navigate': '#6CA6C1',
  Upload: '#D97757',
  'Track/Download': '#A05A4A',
  Format: '#7A6E9E',
  Inspect: '#5B8C5A',
  Deliver: '#B8B5B9',
  Setup: '#D8D3C5',
};

function empty(container, message = 'Nothing to chart yet.') {
  container.innerHTML = `<div class="dash-empty"><strong>Waiting for data</strong>${escapeHTML(message)}</div>`;
}

function hiddenTable(labels, values, heading = 'Chart data') {
  return `<table class="sr-only"><caption>${escapeHTML(heading)}</caption><thead><tr><th scope="col">Label</th><th scope="col">Value</th></tr></thead><tbody>${labels
    .map((label, i) => `<tr><th scope="row">${escapeHTML(label)}</th><td>${Number(values[i]) || 0}</td></tr>`)
    .join('')}</tbody></table>`;
}

export function sparkline(values, { width = 64, height = 22, color = 'var(--accent)' } = {}) {
  const data = (values || []).map((v) => Number(v) || 0);
  if (data.length < 2) return '';
  const max = Math.max(...data, 1);
  const min = Math.min(...data, 0);
  const span = max - min || 1;
  const points = data.map((value, index) => {
    const x = 2 + (index / (data.length - 1)) * (width - 4);
    const y = height - 3 - ((value - min) / span) * (height - 6);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  return `<svg class="sparkline" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true"><polyline points="${points.join(' ')}" fill="none" stroke="${color}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" opacity=".9"/></svg>`;
}

export function renderDonut(container, labels, values, { title = 'Breakdown', centerLabel = 'Total' } = {}) {
  const pairs = (labels || [])
    .map((label, i) => [label, Number(values?.[i]) || 0])
    .filter(([, value]) => value > 0);
  if (!pairs.length) {
    empty(container, 'The milestone breakdown appears when the first company is formatted.');
    return;
  }
  const total = pairs.reduce((sum, [, value]) => sum + value, 0);
  const radius = 44;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;
  const circles = pairs.map(([label, value], i) => {
    const fraction = value / total;
    const dash = fraction * circumference;
    const el = `<circle cx="80" cy="76" r="${radius}" fill="none" stroke="${PALETTE[i % PALETTE.length]}" stroke-width="17" stroke-dasharray="0 ${circumference}" stroke-dashoffset="${-offset}" transform="rotate(-90 80 76)" style="transition: stroke-dasharray .7s cubic-bezier(.2,0,0,1)"><animate attributeName="stroke-dasharray" from="0 ${circumference}" to="${dash} ${circumference}" dur="0.7s" fill="freeze"/><title>${escapeHTML(label)}: ${value}</title></circle>`;
    offset += dash;
    return el;
  }).join('');
  const legend = pairs.map(([label, value], i) => `<span><i class="legend-swatch" style="background:${PALETTE[i % PALETTE.length]}"></i>${escapeHTML(label)} <strong>${value}</strong></span>`).join('');
  container.innerHTML = `
    <div class="chart-wrap">
      <svg viewBox="0 0 160 150" role="img" aria-label="${escapeHTML(title)}. ${escapeHTML(pairs.map(([l, v]) => `${l}: ${v}`).join(', '))}">
        <circle cx="80" cy="76" r="${radius}" fill="none" stroke="var(--surface-alt)" stroke-width="17"/>
        ${circles}
        <text x="80" y="72" text-anchor="middle" class="chart-center-label">${total}</text>
        <text x="80" y="84" text-anchor="middle" class="chart-center-sub">${escapeHTML(centerLabel)}</text>
      </svg>
      <div class="chart-legend">${legend}</div>
      ${hiddenTable(pairs.map((p) => p[0]), pairs.map((p) => p[1]), title)}
    </div>`;
}

export function renderBar(container, labels, values, { title = 'Bars', color = 'var(--accent)', showValues = true } = {}) {
  const items = (labels || []).map((label, i) => [label, Number(values?.[i]) || 0]);
  if (!items.length || items.every(([, value]) => value === 0)) {
    empty(container, 'There is no data for this chart yet.');
    return;
  }
  const width = 460;
  const height = 190;
  const left = 8;
  const right = 8;
  const top = 12;
  const bottom = 38;
  const plotW = width - left - right;
  const plotH = height - top - bottom;
  const max = Math.max(...items.map(([, v]) => v), 1);
  const barW = plotW / items.length;
  const bars = items.map(([label, value], i) => {
    const h = (value / max) * plotH;
    const x = left + i * barW + barW * 0.18;
    const y = top + plotH - h;
    const labelX = x + barW * 0.32;
    const labelY = height - 17;
    const rotate = items.length > 9 ? `transform="rotate(-32 ${labelX.toFixed(1)} ${labelY.toFixed(1)})"` : '';
    return `
      <g>
        <rect x="${x.toFixed(1)}" y="${(top + plotH).toFixed(1)}" width="${(barW * 0.64).toFixed(1)}" height="0" rx="3" fill="${color}" opacity=".9">
          <animate attributeName="height" from="0" to="${h.toFixed(1)}" dur="0.6s" fill="freeze" calcMode="spline" keySplines=".2 0 0 1"/>
          <animate attributeName="y" from="${(top + plotH).toFixed(1)}" to="${y.toFixed(1)}" dur="0.6s" fill="freeze" calcMode="spline" keySplines=".2 0 0 1"/>
          <title>${escapeHTML(label)}: ${value}</title>
        </rect>
        ${showValues && value ? `<text x="${(x + barW * 0.32).toFixed(1)}" y="${(y - 4).toFixed(1)}" text-anchor="middle" font-size="8" fill="var(--muted)">${value}</text>` : ''}
        <text x="${labelX.toFixed(1)}" y="${labelY.toFixed(1)}" text-anchor="${items.length > 9 ? 'end' : 'middle'}" font-size="7.5" fill="var(--muted)" ${rotate}>${escapeHTML(label)}</text>
      </g>`;
  }).join('');
  const grid = [0, 0.25, 0.5, 0.75, 1].map((f) => {
    const y = top + plotH * f;
    return `<line x1="${left}" y1="${y}" x2="${width - right}" y2="${y}" stroke="var(--border)" stroke-width=".6" opacity=".7"/>`;
  }).join('');
  container.innerHTML = `
    <div class="chart-wrap">
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHTML(title)}. ${escapeHTML(items.map(([l, v]) => `${l}: ${v}`).join(', '))}">
        ${grid}${bars}
      </svg>
      ${hiddenTable(items.map((p) => p[0]), items.map((p) => p[1]), title)}
    </div>`;
}

export function renderHorizontalBar(container, labels, values, { title = 'Top items' } = {}) {
  const items = (labels || []).map((label, i) => [label, Number(values?.[i]) || 0]).slice(0, 10);
  if (!items.length) {
    empty(container, 'Destination cities appear as soon as a company is formatted.');
    return;
  }
  const width = 460;
  const rowH = 22;
  const height = Math.max(80, items.length * rowH + 12);
  const left = 104;
  const right = 25;
  const max = Math.max(...items.map(([, v]) => v), 1);
  const bars = items.map(([label, value], i) => {
    const y = 8 + i * rowH;
    const barW = (value / max) * (width - left - right);
    return `<g>
      <text x="0" y="${y + 11}" font-size="8.5" fill="var(--muted)">${escapeHTML(String(label).slice(0, 19))}</text>
      <rect x="${left}" y="${y + 2}" width="${width - left - right}" height="10" rx="3" fill="var(--surface-alt)"/>
      <rect x="${left}" y="${y + 2}" width="0" height="10" rx="3" fill="${PALETTE[i % PALETTE.length]}" opacity=".9">
        <animate attributeName="width" from="0" to="${barW.toFixed(1)}" dur="0.6s" fill="freeze" calcMode="spline" keySplines=".2 0 0 1"/>
        <title>${escapeHTML(label)}: ${value}</title>
      </rect>
      <text x="${width - 2}" y="${y + 11}" text-anchor="end" font-size="8" font-family="var(--mono)" fill="var(--muted)">${value}</text>
    </g>`;
  }).join('');
  container.innerHTML = `
    <div class="chart-wrap">
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHTML(title)}. ${escapeHTML(items.map(([l, v]) => `${l}: ${v}`).join(', '))}">
        ${bars}
      </svg>
      ${hiddenTable(items.map((p) => p[0]), items.map((p) => p[1]), title)}
    </div>`;
}

export function renderLine(container, labels, values, { title = 'Trend', color = 'var(--accent)' } = {}) {
  const items = (labels || []).map((label, i) => [label, Number(values?.[i]) || 0]);
  if (items.length < 2) {
    empty(container, 'At least two runs are needed to draw a trend.');
    return;
  }
  const width = 460;
  const height = 150;
  const pad = 18;
  const max = Math.max(...items.map(([, v]) => v), 1);
  const points = items.map(([, value], i) => {
    const x = pad + (i / (items.length - 1)) * (width - pad * 2);
    const y = height - pad - (value / max) * (height - pad * 2);
    return [x, y, value, items[i][0]];
  });
  const path = points.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  const area = `${path} L${points[points.length - 1][0].toFixed(1)},${height - pad} L${points[0][0].toFixed(1)},${height - pad} Z`;
  const dots = points.map(([x, y, value, label]) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.5" fill="${color}"><title>${escapeHTML(label)}: ${value}</title></circle>`).join('');
  const labelsSvg = points.map(([x, , , label], i) => i % Math.ceil(points.length / 5) === 0 ? `<text x="${x.toFixed(1)}" y="${height - 3}" text-anchor="middle" font-size="8" fill="var(--muted)">${escapeHTML(String(label).slice(0, 8))}</text>` : '').join('');
  container.innerHTML = `
    <div class="chart-wrap">
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHTML(title)}. ${escapeHTML(items.map(([l, v]) => `${l}: ${v}`).join(', '))}">
        <path d="${area}" fill="${color}" opacity=".08"/>
        <path d="${path}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="1000" stroke-dashoffset="1000">
          <animate attributeName="stroke-dashoffset" from="1000" to="0" dur="0.8s" fill="freeze"/>
        </path>
        ${dots}${labelsSvg}
      </svg>
      ${hiddenTable(items.map((p) => p[0]), items.map((p) => p[1]), title)}
    </div>`;
}

export function renderGantt(container, rows, { title = 'Run timeline' } = {}) {
  const data = (rows || []).filter((row) => row.segments && row.segments.length);
  if (!data.length) {
    empty(container, 'The timeline draws itself as each stage completes.');
    return;
  }
  const maxTotal = Math.max(...data.map((row) => row.total_seconds || 1), 1);
  const categories = [...new Set(data.flatMap((row) => row.segments.map((s) => s.category)))];
  const rowsHtml = data.map((row) => {
    const total = row.total_seconds || row.segments.reduce((sum, s) => sum + (s.seconds || 0), 0) || 1;
    const segments = row.segments.map((segment) => {
      const width = Math.max(0.6, (Number(segment.seconds) || 0) / maxTotal * 100);
      return `<span class="gantt-seg ${segment.active ? 'active' : ''}" data-cat="${escapeHTML(segment.category)}" style="width:${width.toFixed(2)}%" title="${escapeHTML(segment.step_name)} · ${Math.round(segment.seconds || 0)}s" aria-label="${escapeHTML(segment.step_name)}, ${Math.round(segment.seconds || 0)} seconds"></span>`;
    }).join('');
    return `<div class="gantt-row">
      <span class="gantt-label" title="${escapeHTML(row.company)}">${escapeHTML(row.company)}</span>
      <div class="gantt-track" role="img" aria-label="${escapeHTML(row.company)} timeline">${segments}</div>
      <span class="gantt-time">${Math.round(total)}s</span>
    </div>`;
  }).join('');
  const legend = categories.map((cat) => `<span><i class="legend-swatch" style="background:${CATEGORY_COLORS[cat] || '#B8B5B9'}"></i>${escapeHTML(cat)}</span>`).join('');
  container.innerHTML = `<div class="gantt" role="group" aria-label="${escapeHTML(title)}">${rowsHtml}</div><div class="gantt-legend">${legend}</div>`;
}

export function renderSparkForKpi(container, values, color = 'var(--accent)') {
  if (!container) return;
  container.innerHTML = sparkline(values, { color });
}
