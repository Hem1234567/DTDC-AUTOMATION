/* Small shared helpers. */

export const escapeHTML = (value) =>
  String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');

export const escapeAttr = escapeHTML;

export function icon(name) {
  const icons = {
    download: '↓',
    folder: '▱',
    open: '↗',
    retry: '↻',
    close: '×',
    check: '✓',
    warning: '!',
    play: '▶',
    pause: 'Ⅱ',
    refresh: '↻',
    replay: '◷',
    filter: '≡',
    search: '⌕',
    spark: '✳',
    chevron: '›',
  };
  return icons[name] || '';
}

export function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDuration(seconds) {
  const value = Math.max(0, Math.round(Number(seconds) || 0));
  if (value < 60) return `${value}s`;
  const minutes = Math.floor(value / 60);
  const sec = value % 60;
  if (minutes < 60) return `${minutes}m ${String(sec).padStart(2, '0')}s`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${String(minutes % 60).padStart(2, '0')}m`;
}

export function timeAgo(iso) {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const diff = Math.max(0, (Date.now() - date.getTime()) / 1000);
  if (diff < 3) return 'just now';
  if (diff < 60) return `${Math.round(diff)}s ago`;
  if (diff < 3600) return `${Math.round(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)}h ago`;
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

export function clockTime(iso) {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function shortDate(iso) {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString(undefined, {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  });
}

export function humanStatus(status) {
  const labels = {
    idle: 'Idle',
    parsing: 'Parsing',
    awaiting_confirmation: 'Needs you',
    preparing_sheets: 'Building sheets',
    launching_browser: 'Opening browser',
    awaiting_human_login: 'Waiting for login',
    navigating: 'Navigating',
    processing_company: 'Working',
    finalizing: 'Finalizing',
    completed: 'Complete',
    completed_with_warnings: 'Complete with warnings',
    failed: 'Failed',
    cancelled: 'Cancelled',
    paused: 'Paused',
    queued: 'Queued',
    sheet_ready: 'Sheet ready',
    uploading: 'Uploading',
    tracking: 'Tracking',
    downloading: 'Downloading',
    formatting: 'Formatting',
    inspecting: 'Inspecting',
    done: 'Done',
    done_with_warnings: 'Done with warnings',
    skipped: 'Skipped',
  };
  return labels[status] || String(status || '').replaceAll('_', ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

export function statusClass(status) {
  if (['completed', 'done', 'success'].includes(status)) return 'success';
  if (['completed_with_warnings', 'done_with_warnings', 'warning', 'paused'].includes(status)) return 'warning';
  if (['failed', 'cancelled', 'error'].includes(status)) return 'error';
  if (['processing_company', 'parsing', 'preparing_sheets', 'launching_browser', 'navigating', 'uploading', 'tracking', 'downloading', 'formatting', 'inspecting'].includes(status)) return 'working';
  if (['awaiting_human_login', 'awaiting_confirmation'].includes(status)) return 'waiting';
  return 'idle';
}

export function debounce(fn, wait = 200) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

export function rafThrottle(fn) {
  let queued = false;
  let latestArgs = [];
  return (...args) => {
    latestArgs = args;
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      fn(...latestArgs);
    });
  };
}

export function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

export function initials(name) {
  return String(name || '')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('');
}

export function safeArray(value) {
  return Array.isArray(value) ? value : [];
}

export function companyStatusChip(status) {
  const cls = statusClass(status);
  return `<span class="chip chip-${cls === 'idle' ? '' : cls}"><span class="chip-dot"></span>${escapeHTML(humanStatus(status))}</span>`;
}

export function truncate(text, max = 64) {
  const value = String(text ?? '');
  return value.length > max ? `${value.slice(0, max - 1)}…` : value;
}

export function downloadUrl(runId, filename) {
  return `/api/files/${encodeURIComponent(runId)}/${encodeURIComponent(filename)}`;
}

export function asPercent(value) {
  const number = Number(value) || 0;
  return `${Math.round(number * 10) / 10}%`;
}
