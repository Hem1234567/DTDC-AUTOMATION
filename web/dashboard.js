/* Dashboard view: KPIs, pipeline, companies, charts, Gantt, files, log, history. */
import {
  renderDonut, renderBar, renderHorizontalBar, renderLine, renderGantt, sparkline,
} from './charts.js';
import { previewImageUrl } from './browser_preview.js';
import { drawAgentPortrait } from './sprites.js';
import { animateNumber, flashRow, prefersReducedMotion } from './transitions.js';
import {
  escapeHTML, humanStatus, statusClass, formatBytes, formatDuration,
  shortDate, clockTime, truncate, downloadUrl, safeArray,
} from './utils.js';

const CHART_COLORS = ['var(--accent)', '#6CA6C1', 'var(--success)', '#E9B44C', 'var(--violet)'];
const AGENT_LABELS = {
  manager: 'Manager', intake_clerk: 'Intake Clerk', sheet_builder: 'Sheet Builder',
  gatekeeper: 'Gatekeeper', desk_assistant: 'Desk Assistant', tracker: 'Tracker',
  courier: 'Courier', formatter: 'Formatter', inspector: 'Inspector',
  dispatcher: 'Dispatcher', watchdog: 'Watchdog',
};

const STATUS_FILTERS = [
  ['all', 'All'], ['done', 'Done'], ['warnings', 'Warnings'], ['failed', 'Failed'], ['queued', 'Queued'],
];

export class DashboardView {
  constructor({ root, compactRoot, api, onCompany, onOpenRun, onControl, onOpenFolder, onToast, onRetryCompany }) {
    this.root = root;
    this.compactRoot = compactRoot;
    this.api = api;
    this.onCompany = onCompany;
    this.onOpenRun = onOpenRun;
    this.onControl = onControl;
    this.onOpenFolder = onOpenFolder;
    this.onToast = onToast;
    this.onRetryCompany = onRetryCompany;
    this.runId = null;
    this.run = null;
    this.stats = null;
    this.events = [];
    this.shellBuilt = false;
    this.filters = { status: 'all', agent: 'all', logLevel: 'all', logSearch: '', companySearch: '' };
    this.expandedCompany = null;
    this.browserTab = 'live';
    this.screenshots = [];
    this.screenshotsRun = null;
    this.loadingScreenshots = false;
    this.chartSigs = {};
    this.autoScroll = true;
    this.prevKpis = {};
    this.compactHtml = '';
    this._bindRoot();
  }

  _bindRoot() {
    if (!this.root) return;
    this.root.addEventListener('click', (event) => this._onClick(event));
    this.root.addEventListener('input', (event) => this._onInput(event));
    this.root.addEventListener('change', (event) => this._onInput(event));
    document.addEventListener('click', (event) => {
      const menu = this.root?.querySelector('#dash-export-popover');
      if (!menu || menu.hidden) return;
      if (!event.target.closest('.export-menu')) menu.hidden = true;
    });
  }

  _onClick(event) {
    const target = event.target.closest('[data-action], [data-agent-filter], [data-company-status], [data-open-run], [data-file-preview]');
    if (!target) return;
    if (target.dataset.openRun) {
      this.onOpenRun?.(target.dataset.openRun);
      return;
    }
    if (target.dataset.agentFilter) {
      this.filters.agent = target.dataset.agentFilter;
      this._updateFilters();
      this._renderLog();
      document.getElementById('dash-log')?.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'center' });
      return;
    }
    if (target.dataset.companyStatus) {
      this.filters.status = target.dataset.companyStatus;
      this._updateFilters();
      this._renderCompanies();
      return;
    }
    if (target.dataset.filePreview) {
      this._previewFile(target.dataset.filePreview);
      return;
    }
    const action = target.dataset.action;
    if (!action) return;
    if (action === 'toggle-export') {
      const menu = this.root.querySelector('#dash-export-popover');
      if (menu) menu.hidden = !menu.hidden;
      event.stopPropagation();
      return;
    }
    if (action === 'company-drawer') {
      const name = target.dataset.company;
      this.onCompany?.(name);
      return;
    }
    if (action === 'company-expand') {
      const name = target.dataset.company;
      this.expandedCompany = this.expandedCompany === name ? null : name;
      this._renderCompanies();
      return;
    }
    if (action === 'open-folder') {
      this.onOpenFolder?.();
      return;
    }
    if (action === 'retry-company') {
      this.onRetryCompany?.(target.dataset.company);
      return;
    }
    if (action === 'download-all') {
      this.onControl?.('download-all');
      return;
    }
    if (action === 'pause') this.onControl?.('pause');
    if (action === 'resume') this.onControl?.('resume');
    if (action === 'cancel') this.onControl?.('cancel');
    if (action === 'refresh-screenshots') this._loadScreenshots(true);
    if (action === 'browser-tab') {
      this.browserTab = target.dataset.tab;
      this._renderBrowser();
      if (this.browserTab === 'screenshots') this._loadScreenshots();
      return;
    }
    if (action === 'copy-log') {
      const text = this._filteredEvents().map((e) => `${clockTime(e.ts)} ${e.agent || ''} ${e.task || ''} ${e.detail || ''}`).join('\n');
      navigator.clipboard?.writeText(text).then(() => this.onToast?.('Log copied to the clipboard.', 'success')).catch(() => this.onToast?.('Could not copy the log.', 'error'));
      return;
    }
    if (action === 'export-log') {
      const blob = new Blob([JSON.stringify(this.events, null, 2)], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `DTDC_Office_${this.runId || 'run'}_events.json`;
      a.click();
      URL.revokeObjectURL(a.href);
      return;
    }
    if (action === 'screenshot') {
      this._openScreenshot(target.dataset.url, target.dataset.name);
    }
  }

  _onInput(event) {
    const target = event.target;
    if (target.id === 'dash-company-search') {
      this.filters.companySearch = target.value;
      this._renderCompanies();
    } else if (target.id === 'dash-log-search') {
      this.filters.logSearch = target.value;
      this._renderLog();
    } else if (target.id === 'dash-log-level') {
      this.filters.logLevel = target.value;
      this._renderLog();
    } else if (target.id === 'dash-log-agent') {
      this.filters.agent = target.value;
      this._updateFilters();
      this._renderLog();
    } else if (target.id === 'dash-autoscroll') {
      this.autoScroll = target.checked;
    }
  }

  mount({ run, stats, events, settings }) {
    this.run = run;
    this.stats = stats;
    this.events = safeArray(events);
    this.settings = settings;
    if (run?.run_id !== this.runId) {
      this.runId = run?.run_id || null;
      this.shellBuilt = false;
      this.expandedCompany = null;
      this.screenshots = [];
      this.screenshotsRun = null;
      this.chartSigs = {};
      this.prevKpis = {};
    }
    if (!this.shellBuilt) {
      this._buildShell();
      this.shellBuilt = true;
    }
    this.update({ run, stats, events });
    this.renderCompact({ run, stats, events, settings });
  }

  update({ run, stats, events }) {
    if (!run && !stats) {
      return;
    }
    this.run = run;
    this.stats = stats || this.stats;
    this.events = safeArray(events);
    this._renderHeader();
    this._renderKpis();
    this._renderPipeline();
    this._renderCompanies();
    this._renderCharts();
    this._renderGantt();
    this._renderFiles();
    this._renderBrowser();
    this._renderLog();
    this._renderIssues();
    this._renderHistory();
    this._paintAvatars(this.root);
    if (this.compactRoot) this.renderCompact({ run, stats, events, settings: this.settings });
  }

  _buildShell() {
    this.root.innerHTML = `
      <div class="dash" id="dash-shell">
        <div class="dash-header" id="dash-header"></div>
        <div class="kpi-grid" id="dash-kpis"></div>
        <div class="dash-two">
          <section class="dash-card pipeline-card" aria-labelledby="pipeline-title">
            <div class="dash-card-head"><div><h3 id="pipeline-title">Office pipeline</h3><p>Every agent, one job each</p></div><div class="spacer"></div><span class="chip chip-accent">11 agents</span></div>
            <div class="dash-card-body flush" id="dash-pipeline"></div>
          </section>
          <section class="dash-card company-card" aria-labelledby="companies-title">
            <div class="dash-card-head"><div><h3 id="companies-title">Companies</h3><p>The queue, one company at a time</p></div><div class="spacer"></div><div class="filter-chips" id="dash-status-filters"></div></div>
            <div class="log-tools"><input class="input-sm" id="dash-company-search" type="search" placeholder="Search companies…" aria-label="Search companies"></div>
            <div class="dash-card-body flush" id="dash-companies"></div>
          </section>
        </div>
        <div class="dash-charts">
          <section class="dash-card" aria-labelledby="milestone-title"><div class="dash-card-head"><div><h3 id="milestone-title">Last Milestone</h3><p>Where the parcels are</p></div></div><div class="dash-card-body" id="chart-milestones"></div></section>
          <section class="dash-card" aria-labelledby="edd-title"><div class="dash-card-head"><div><h3 id="edd-title">EDD outlook</h3><p>Next 14 days</p></div></div><div class="dash-card-body" id="chart-edd"></div></section>
          <section class="dash-card" aria-labelledby="cities-title"><div class="dash-card-head"><div><h3 id="cities-title">Top cities</h3><p>Destination concentration</p></div></div><div class="dash-card-body" id="chart-cities"></div></section>
        </div>
        <section class="dash-card gantt-card" aria-labelledby="gantt-title">
          <div class="dash-card-head"><div><h3 id="gantt-title">Run timeline</h3><p>One row per company · live segments grow as the office works</p></div><div class="spacer"></div><span class="chip">seconds</span></div>
          <div class="dash-card-body" id="dash-gantt"></div>
        </section>
        <section class="dash-card" aria-labelledby="files-title">
          <div class="dash-card-head"><div><h3 id="files-title">Output files</h3><p>Exactly 11 columns per workbook</p></div><div class="spacer"></div><button class="btn btn-secondary btn-compact" data-action="download-all" type="button">Download all (ZIP)</button></div>
          <div class="dash-card-body" id="dash-files"></div>
        </section>
        <div class="dash-two">
          <section class="dash-card browser-card" aria-labelledby="browser-title">
            <div class="dash-card-head"><div><h3 id="browser-title">Browser view</h3><p>What the real browser is doing</p></div><div class="spacer"></div><button class="mini-btn" data-action="refresh-screenshots" type="button" title="Refresh screenshots">↻</button></div>
            <div class="tab-strip" role="tablist"><button class="tab-btn is-active" role="tab" aria-selected="true" data-action="browser-tab" data-tab="live" type="button">Live preview</button><button class="tab-btn" role="tab" aria-selected="false" data-action="browser-tab" data-tab="screenshots" type="button">Screenshots</button></div>
            <div class="tab-panel" id="dash-browser"></div>
          </section>
          <section class="dash-card log-card" aria-labelledby="log-title">
            <div class="dash-card-head"><div><h3 id="log-title">Live log</h3><p>Every event, with filters</p></div><div class="spacer"></div><span class="chip" id="dash-log-count">0</span></div>
            <div class="log-tools">
              <input class="input-sm" id="dash-log-search" type="search" placeholder="Search log…" aria-label="Search live log">
              <select class="select-sm" id="dash-log-level" aria-label="Filter by level"><option value="all">All levels</option><option value="info">Info</option><option value="warning">Warning</option><option value="error">Error</option></select>
              <select class="select-sm" id="dash-log-agent" aria-label="Filter by agent"><option value="all">All agents</option></select>
              <label class="switch-label" style="margin-left:auto;font-size:9.5px"><input type="checkbox" id="dash-autoscroll" checked> Auto-scroll</label>
              <button class="icon-btn" data-action="copy-log" type="button" title="Copy log">⧉</button>
              <button class="icon-btn" data-action="export-log" type="button" title="Export events JSON">↓</button>
            </div>
            <div class="live-log" id="dash-log"></div>
          </section>
        </div>
        <div class="dash-two">
          <section class="dash-card" aria-labelledby="issues-title"><div class="dash-card-head"><div><h3 id="issues-title">Issues and warnings</h3><p>Nothing hidden</p></div><div class="spacer"></div><span class="chip chip-warning" id="dash-issue-count">0</span></div><div class="dash-card-body" id="dash-issues"></div></section>
          <section class="dash-card history-card" aria-labelledby="history-title"><div class="dash-card-head"><div><h3 id="history-title">History and trends</h3><p>This run and the runs before it</p></div></div><div class="dash-card-body" id="dash-history"></div></section>
        </div>
        <div class="sr-only" aria-live="polite" id="dash-live"></div>
      </div>`;
  }

  _renderHeader() {
    const el = this.root.querySelector('#dash-header');
    if (!el) return;
    const run = this.run;
    const stats = this.stats || {};
    if (!run) {
      el.innerHTML = '<div class="dash-title"><span class="eyebrow">Dashboard</span><h2>No run selected</h2></div>';
      return;
    }
    const status = run.status;
    const classOf = statusClass(status);
    el.innerHTML = `
      <div class="dash-title"><span class="eyebrow">Run dashboard</span><h2>${escapeHTML(run.run_id)}</h2><span class="mono">${escapeHTML(run.step_name || '')}</span></div>
      <div class="dash-header-meta">
        <div class="meta-cell"><span>Status</span><strong><span class="status-pill status-${classOf}">${escapeHTML(humanStatus(status))}</span></strong></div>
        <div class="meta-cell"><span>Started</span><strong>${escapeHTML(shortDate(run.started_at))}</strong></div>
        <div class="meta-cell"><span>Elapsed</span><strong data-dash-elapsed>${escapeHTML(stats.elapsed || formatDuration(run.elapsed_seconds))}</strong></div>
        <div class="meta-cell"><span>ETA</span><strong>${escapeHTML(stats.eta || 'calculating')}</strong></div>
        <div class="export-menu"><button class="btn btn-secondary btn-compact" data-action="toggle-export" type="button">Export ▾</button>
          <div class="export-popover" id="dash-export-popover" hidden>
            <button type="button" data-action="download-all">ZIP of final files</button>
            <a href="/api/export/${encodeURIComponent(run.run_id)}/report" download><button type="button">Run report (.md)</button></a>
            <a href="/api/export/${encodeURIComponent(run.run_id)}/summary" download><button type="button">Summary (.xlsx)</button></a>
            <button type="button" data-action="open-folder">Open output folder</button>
          </div>
        </div>
      </div>`;
    this.root.querySelector('[data-action="download-all"]')?.addEventListener('click', (e) => { e.stopPropagation(); });
  }

  _renderKpis() {
    const el = this.root.querySelector('#dash-kpis');
    if (!el) return;
    const k = this.stats?.kpis || {};
    const companies = k.companies || {};
    const dockets = k.dockets || {};
    const found = k.found || {};
    const delivered = k.delivered || {};
    const overdue = k.overdue_edd || {};
    const time = k.time || {};
    const rows = this.stats?.companies || [];
    const sparkFor = (field) => rows.map((row) => Number(row[field]) || 0).slice(-12);
    const cards = [
      { id: 'companies', label: 'Companies', value: companies.done || 0, denominator: companies.total || 0, sub: `${companies.warning || 0} warnings · ${companies.failed || 0} failed`, spark: sparkFor('dockets'), color: 'var(--accent)' },
      { id: 'dockets', label: 'Dockets', value: dockets.total || 0, sub: `${dockets.duplicates_removed || 0} duplicates · ${dockets.rejected || 0} rejected`, spark: sparkFor('dockets'), color: '#6CA6C1' },
      { id: 'found', label: 'Found in DTDC', value: found.count || 0, suffix: `${found.percent || 0}%`, sub: `${found.missing || 0} missing`, spark: sparkFor('found'), color: 'var(--success)' },
      { id: 'delivered', label: 'Delivered', value: delivered.count || 0, suffix: `${delivered.percent || 0}%`, sub: 'of found', spark: rows.map((r) => (r.inspection_passed === false ? 1 : 0)), color: 'var(--success)' },
      { id: 'overdue', label: 'Overdue EDD', value: overdue.available ? (overdue.count || 0) : 'n/a', sub: overdue.available ? 'before today, not delivered' : 'EDD not parsed', spark: [], color: 'var(--warning)' },
      { id: 'time', label: 'Time', value: time.elapsed || '0s', sub: `${time.avg_company || '—'} avg · ${time.eta || 'calculating'}`, spark: rows.map((r) => Math.round(r.duration_seconds || 0)), color: 'var(--violet)' },
    ];
    el.innerHTML = cards.map((card) => {
      const display = card.denominator ? `${card.value}<small> / ${card.denominator}</small>` : `${card.value}${card.suffix ? `<small> ${escapeHTML(card.suffix)}</small>` : ''}`;
      return `<article class="kpi-card" aria-label="${escapeHTML(card.label)}">
        <div class="kpi-label">${escapeHTML(card.label)}</div>
        <div class="kpi-value" data-kpi="${card.id}" data-prev="${escapeHTML(this.prevKpis[card.id] ?? '')}">${display}</div>
        <div class="kpi-sub">${escapeHTML(card.sub)}</div>
        ${card.spark && card.spark.length > 1 ? `<div class="kpi-spark">${sparkline(card.spark, { width: 58, height: 20, color: card.color })}</div>` : ''}
      </article>`;
    }).join('');
    // Count up only numeric values that changed.
    for (const card of cards) {
      if (typeof card.value !== 'number') {
        this.prevKpis[card.id] = card.value;
        continue;
      }
      const node = el.querySelector(`[data-kpi="${card.id}"]`);
      const previous = this.prevKpis[card.id];
      if (node && previous !== card.value) {
        const suffix = card.denominator ? `<small> / ${card.denominator}</small>` : card.suffix ? `<small> ${escapeHTML(card.suffix)}</small>` : '';
        node.innerHTML = `<span data-kpi-number>0</span>${suffix}`;
        animateNumber(node.querySelector('[data-kpi-number]'), Number(previous) || 0, card.value, 600);
      }
      this.prevKpis[card.id] = card.value;
    }
  }

  _renderPipeline() {
    const el = this.root.querySelector('#dash-pipeline');
    if (!el) return;
    const pipeline = this.stats?.pipeline || [];
    if (!pipeline.length) {
      el.innerHTML = '<div class="dash-empty"><strong>The office is quiet</strong>Paste consignments to see each agent at work.</div>';
      return;
    }
    el.innerHTML = `<div class="data-table-wrap"><table class="data-table"><thead><tr><th scope="col">Agent</th><th scope="col">State</th><th scope="col">Current task</th><th scope="col" class="num">Done</th><th scope="col" class="num">Avg</th></tr></thead><tbody>
      ${pipeline.map((agent) => `<tr data-agent-filter="${escapeHTML(agent.id)}" tabindex="0" role="button" aria-label="Filter log to ${escapeHTML(agent.name)}" class="${this.filters.agent === agent.id ? 'row-active' : ''}">
        <td><div class="agent-cell"><span class="agent-avatar" data-agent-avatar="${escapeHTML(agent.id)}"></span><span><span class="agent-name">${escapeHTML(agent.name)}</span><span class="agent-role">${escapeHTML(agent.role || '')}</span></span></div></td>
        <td><span class="chip chip-${agent.state === 'success' ? 'success' : agent.state === 'error' ? 'danger' : agent.state === 'waiting_human' ? 'warning' : 'accent'}"><span class="state-dot ${escapeHTML(agent.state)}"></span>${escapeHTML(humanStatus(agent.state))}</span></td>
        <td>${escapeHTML(truncate(agent.task || '—', 52))}</td>
        <td class="num">${Number(agent.tasks_completed) || 0}</td>
        <td class="num">${escapeHTML(agent.average_task || '—')}</td>
      </tr>`).join('')}</tbody></table></div>`;
    this._paintAvatars(el);
  }

  _filteredCompanies() {
    const rows = this.stats?.companies || [];
    return rows.filter((row) => {
      if (this.filters.status === 'done' && !['done', 'done_with_warnings'].includes(row.status)) return false;
      if (this.filters.status === 'warnings' && row.status !== 'done_with_warnings') return false;
      if (this.filters.status === 'failed' && row.status !== 'failed') return false;
      if (this.filters.status === 'queued' && !['queued', 'sheet_ready', 'uploading', 'tracking', 'downloading', 'formatting', 'inspecting'].includes(row.status)) return false;
      if (this.filters.companySearch && !String(row.name).toLowerCase().includes(this.filters.companySearch.toLowerCase())) return false;
      return true;
    });
  }

  _renderCompanies() {
    const el = this.root.querySelector('#dash-companies');
    if (!el) return;
    const statuses = this.root.querySelector('#dash-status-filters');
    if (statuses) {
      statuses.innerHTML = STATUS_FILTERS.map(([value, label]) => `<button type="button" class="filter-chip ${this.filters.status === value ? 'is-active' : ''}" data-company-status="${value}">${label}</button>`).join('');
    }
    const rows = this._filteredCompanies();
    if (!rows.length) {
      el.innerHTML = '<div class="dash-empty"><strong>No companies match</strong>Clear a filter or paste consignments to start.</div>';
      return;
    }
    const runId = this.run?.run_id;
    el.innerHTML = `<div class="data-table-wrap" style="max-height:390px;overflow:auto"><table class="data-table"><thead><tr><th scope="col">#</th><th scope="col">Company</th><th scope="col">Status</th><th scope="col" class="num">Dockets</th><th scope="col" class="num">Found</th><th scope="col" class="num">Missing</th><th scope="col">QA</th><th scope="col">File</th><th scope="col"></th></tr></thead><tbody>
      ${rows.map((row) => {
        const qa = row.inspection_passed === true ? '<span class="chip chip-success">passed</span>' : row.inspection_passed === false ? '<span class="chip chip-warning">issues</span>' : '<span class="muted">—</span>';
        const file = row.file_name ? `<button class="icon-btn file-btn" type="button" data-file-preview="${escapeHTML(row.file_name)}" title="${escapeHTML(row.file_name)}">XLS</button>` : '<span class="muted">—</span>';
        return `<tr class="${row.status === 'done_with_warnings' ? 'row-warning' : ''}">
          <td class="num">${row.index}</td>
          <td><button class="link-btn company-name-link" type="button" data-action="company-drawer" data-company="${escapeHTML(row.name)}" title="${escapeHTML(row.name)}">${escapeHTML(row.name)}</button></td>
          <td>${this._statusChip(row.status)}</td>
          <td class="num">${row.dockets}</td>
          <td class="num">${row.found}</td>
          <td class="num">${row.missing}</td>
          <td>${qa}</td>
          <td>${file}</td>
          <td class="actions">${row.status === 'failed' ? `<button class="icon-btn" type="button" data-action="retry-company" data-company="${escapeHTML(row.name)}" title="Retry this company">↻</button>` : ''}<button class="icon-btn" type="button" data-action="company-expand" data-company="${escapeHTML(row.name)}" title="Details">⋯</button></td>
        </tr>${this.expandedCompany === row.name ? this._companyDetailRow(row) : ''}`;
      }).join('')}</tbody></table></div>`;
  }

  _companyDetailRow(row) {
    return `<tr class="table-expand"><td colspan="9"><div class="detail-grid">
      <div><dl><dt>Duration</dt><dd>${escapeHTML(row.duration || '—')}</dd><dt>Rows in file</dt><dd>${row.rows || 0}</dd><dt>Input dockets</dt><dd>${row.dockets}</dd></dl></div>
      <div><dl><dt>File</dt><dd>${escapeHTML(row.file_name || 'Not ready')}</dd><dt>Inspection</dt><dd>${row.inspection_passed === true ? 'Passed' : row.inspection_passed === false ? 'Issues found' : 'Not run yet'}</dd><dt>Rejected tokens</dt><dd>${row.rejected || 0}</dd></dl></div>
      <div style="grid-column:1/-1">${row.error ? `<div class="notice error"><span class="notice-icon">!</span><div><strong>Error:</strong> ${escapeHTML(row.error)}</div></div>` : ''}${safeArray(row.missing_dockets).length ? `<div class="notice"><span class="notice-icon">!</span><div><strong>Missing dockets:</strong> ${escapeHTML(row.missing_dockets.join(', '))}</div></div>` : ''}${row.file_name ? `<div style="display:flex;gap:6px;margin-top:6px"><a class="btn btn-secondary btn-compact" href="${downloadUrl(this.runId, row.file_name)}" download>Download</a><button class="btn btn-ghost btn-compact" type="button" data-action="open-folder">Open folder</button></div>` : ''}</div>
    </div></td></tr>`;
  }

  _statusChip(status) {
    const cls = statusClass(status);
    const map = { success: 'success', warning: 'warning', error: 'danger', working: 'accent', waiting: 'warning', idle: '' };
    return `<span class="chip chip-${map[cls] || ''}"><span class="chip-dot"></span>${escapeHTML(humanStatus(status))}</span>`;
  }

  _renderCharts() {
    const charts = this.stats?.charts;
    if (!charts) return;
    const signatures = {
      milestones: JSON.stringify(charts.milestones),
      edd: JSON.stringify(charts.edd?.values),
      cities: JSON.stringify(charts.cities),
    };
    if (signatures.milestones !== this.chartSigs.milestones) {
      const el = this.root.querySelector('#chart-milestones');
      if (el) renderDonut(el, charts.milestones?.labels || [], charts.milestones?.values || [], { title: 'Last milestone breakdown', centerLabel: 'dockets' });
      this.chartSigs.milestones = signatures.milestones;
    }
    if (signatures.edd !== this.chartSigs.edd) {
      const el = this.root.querySelector('#chart-edd');
      if (el) renderBar(el, charts.edd?.labels || [], charts.edd?.values || [], { title: 'EDD outlook', color: 'var(--accent)' });
      this.chartSigs.edd = signatures.edd;
    }
    if (signatures.cities !== this.chartSigs.cities) {
      const el = this.root.querySelector('#chart-cities');
      if (el) renderHorizontalBar(el, charts.cities?.labels || [], charts.cities?.values || [], { title: 'Top destination cities' });
      this.chartSigs.cities = signatures.cities;
    }
  }

  _renderGantt() {
    const el = this.root.querySelector('#dash-gantt');
    if (!el) return;
    const timeline = this.stats?.charts?.timeline || [];
    const sig = JSON.stringify(timeline.map((r) => [r.company, r.segments.map((s) => [s.category, Math.round(s.seconds || 0), s.active])]));
    if (sig === this.chartSigs.gantt) return;
    renderGantt(el, timeline);
    this.chartSigs.gantt = sig;
  }

  _renderFiles() {
    const el = this.root.querySelector('#dash-files');
    if (!el) return;
    const files = this.stats?.files || [];
    if (!files.length) {
      el.innerHTML = '<div class="dash-empty"><strong>No files yet</strong>Each finished company gets one <code>{company}_tracked.xlsx</code>.</div>';
      return;
    }
    el.innerHTML = `<div>${files.map((file) => `<div class="file-row">
      <span class="file-icon">XLS</span>
      <span class="file-meta"><strong>${escapeHTML(file.name)}</strong><span>${file.rows} rows · ${escapeHTML(file.company)} · ${formatBytes(file.size)} ${file.inspection_passed === true ? '· QA passed' : ''}</span></span>
      <span class="file-actions"><a class="icon-btn" href="${downloadUrl(this.runId, file.name)}" download title="Download ${escapeHTML(file.name)}">↓</a><button class="icon-btn" type="button" data-file-preview="${escapeHTML(file.name)}" title="Preview first 20 rows">◫</button></span>
    </div>`).join('')}</div>`;
  }

  _renderBrowser() {
    const el = this.root.querySelector('#dash-browser');
    if (!el) return;
    const tabs = this.root.querySelectorAll('[data-action="browser-tab"]');
    tabs.forEach((tab) => {
      const active = tab.dataset.tab === this.browserTab;
      tab.classList.toggle('is-active', active);
      tab.setAttribute('aria-selected', String(active));
    });
    if (this.browserTab === 'live') {
      const preview = this.stats?.preview || this.run?.preview || {};
      const version = preview.version || Date.now();
      const privatePage = preview.private;
      el.innerHTML = `<div class="browser-large"><div class="preview-image-wrap ${privatePage ? 'is-private' : ''}"><img src="${previewImageUrl(this.runId, version)}" alt="Live view of the automated browser">${privatePage ? '<div class="preview-private">Login page hidden for privacy</div>' : ''}</div><div class="preview-meta"><span>${escapeHTML(preview.title || 'Waiting for the browser')}</span><span>${escapeHTML(preview.host || '')}</span></div></div>`;
    } else {
      if (this.loadingScreenshots) {
        el.innerHTML = '<div class="dash-empty"><strong>Loading screenshots…</strong><span class="spark-thinking">Reading the run folder</span></div>';
      } else if (!this.screenshots.length) {
        el.innerHTML = '<div class="dash-empty"><strong>No screenshots yet</strong>The office captures each step and every failure.</div>';
      } else {
        el.innerHTML = `<div class="screenshot-grid">${this.screenshots.slice(0, 24).map((shot) => `<button type="button" class="screenshot-thumb ${shot.error ? 'is-error' : ''}" data-action="screenshot" data-url="${escapeHTML(shot.url)}" data-name="${escapeHTML(shot.name)}"><img loading="lazy" src="${shot.url}" alt="${escapeHTML(shot.name)}"><span>${escapeHTML(shot.name)}</span></button>`).join('')}</div>`;
      }
    }
  }

  async _loadScreenshots(force = false) {
    if (!this.runId || (this.loadingScreenshots && !force)) return;
    if (!force && this.screenshotsRun === this.runId && this.screenshots.length) return;
    this.loadingScreenshots = true;
    this._renderBrowser();
    try {
      const data = await this.api(`/api/runs/${encodeURIComponent(this.runId)}/screenshots`);
      this.screenshots = data.screenshots || [];
      this.screenshotsRun = this.runId;
    } catch {
      this.screenshots = [];
    } finally {
      this.loadingScreenshots = false;
      this._renderBrowser();
    }
  }

  _filteredEvents() {
    let events = this.events || [];
    if (this.filters.agent !== 'all') events = events.filter((e) => e.agent === this.filters.agent);
    if (this.filters.logLevel !== 'all') {
      events = events.filter((e) => {
        const level = e.type === 'error' ? 'error' : ['warning', 'human_required'].includes(e.type) ? 'warning' : 'info';
        return level === this.filters.logLevel;
      });
    }
    if (this.filters.logSearch) {
      const q = this.filters.logSearch.toLowerCase();
      events = events.filter((e) => `${e.task || ''} ${e.detail || ''} ${e.plain_english || ''} ${e.company || ''}`.toLowerCase().includes(q));
    }
    return events;
  }

  _renderLog() {
    const el = this.root.querySelector('#dash-log');
    if (!el) return;
    const agentSelect = this.root.querySelector('#dash-log-agent');
    if (agentSelect && agentSelect.options.length <= 1) {
      const agents = this.stats?.pipeline || [];
      agentSelect.innerHTML = '<option value="all">All agents</option>' + agents.map((a) => `<option value="${escapeHTML(a.id)}">${escapeHTML(a.name)}</option>`).join('');
      agentSelect.value = this.filters.agent;
    } else if (agentSelect) {
      agentSelect.value = this.filters.agent;
    }
    const events = this._filteredEvents().slice(-220);
    const count = this.root.querySelector('#dash-log-count');
    if (count) count.textContent = String(events.length);
    if (!events.length) {
      el.innerHTML = '<div class="dash-empty"><strong>No events match</strong>Clear the filters or wait for the office to start.</div>';
      return;
    }
    const stick = this.autoScroll;
    el.innerHTML = events.map((event) => {
      const level = event.type === 'error' ? 'error' : ['warning', 'human_required'].includes(event.type) ? 'warning' : event.type === 'file_ready' || event.type === 'summary' ? 'success' : 'info';
      return `<div class="log-row" data-level="${level}"><span class="log-time">${escapeHTML(clockTime(event.ts))}</span><span class="log-agent" title="${escapeHTML(event.agent || 'office')}">${escapeHTML(AGENT_LABELS[event.agent] || event.agent || 'office')}</span><span class="log-msg">${escapeHTML(event.plain_english || event.task || event.detail || event.type)}</span></div>`;
    }).join('');
    if (stick) el.scrollTop = el.scrollHeight;
  }

  _renderIssues() {
    const el = this.root.querySelector('#dash-issues');
    const count = this.root.querySelector('#dash-issue-count');
    if (!el) return;
    const issues = this.stats?.issues || [];
    if (count) count.textContent = String(issues.length);
    if (!issues.length) {
      el.innerHTML = '<div class="dash-empty"><strong>No issues</strong>When something needs attention it appears here with a plain explanation.</div>';
      return;
    }
    el.innerHTML = `<div class="issue-list">${issues.slice(0, 40).map((issue) => `<div class="issue-item" data-sev="${escapeHTML(issue.severity || 'warning')}">
      <span class="issue-icon">${issue.severity === 'error' ? '!' : '⚠'}</span>
      <div><span class="issue-company">${escapeHTML(issue.company || 'Run')}</span><strong>${escapeHTML(issue.title)}</strong><p>${escapeHTML(issue.plain)}</p>${issue.company ? `<button class="issue-action" type="button" data-action="company-drawer" data-company="${escapeHTML(issue.company)}">View company →</button>` : ''}</div>
    </div>`).join('')}</div>`;
  }

  _renderHistory() {
    const el = this.root.querySelector('#dash-history');
    if (!el) return;
    const history = this.stats?.history || [];
    const trends = this.stats?.trends || [];
    if (!history.length) {
      el.innerHTML = '<div class="dash-empty"><strong>No runs yet</strong>Your first completed run will appear here.</div>';
      return;
    }
    const trendHtml = trends.length > 1
      ? `<div id="dash-trend" style="margin-bottom:10px"></div>`
      : '';
    el.innerHTML = `${trendHtml}<div class="data-table-wrap"><table class="data-table"><thead><tr><th scope="col">Run</th><th scope="col">Status</th><th scope="col" class="num">Companies</th><th scope="col" class="num">Dockets</th><th scope="col" class="num">Found</th><th scope="col" class="num">Time</th></tr></thead><tbody>${history.slice(0, 8).map((run) => `<tr data-open-run="${escapeHTML(run.run_id)}" tabindex="0" role="button"><td class="mono">${escapeHTML(run.run_id)}</td><td>${this._statusChip(run.status)}</td><td class="num">${run.companies}</td><td class="num">${run.dockets}</td><td class="num">${run.found_percent}%</td><td class="num">${formatDuration(run.duration_seconds)}</td></tr>`).join('')}</tbody></table></div>`;
    if (trends.length > 1) {
      const chart = this.root.querySelector('#dash-trend');
      if (chart) renderLine(chart, trends.map((t) => t.run_id.slice(-5)), trends.map((t) => t.dockets), { title: 'Dockets per run', color: 'var(--accent)' });
    }
  }

  _updateFilters() {
    this.root.querySelectorAll('[data-agent-filter]').forEach((row) => row.classList.toggle('row-active', row.dataset.agentFilter === this.filters.agent));
    const logAgent = this.root.querySelector('#dash-log-agent');
    if (logAgent) logAgent.value = this.filters.agent;
  }

  _paintAvatars(container) {
    container?.querySelectorAll('[data-agent-avatar]').forEach((span) => {
      if (!span.querySelector('canvas')) {
        const canvas = document.createElement('canvas');
        canvas.width = 24;
        canvas.height = 24;
        span.appendChild(canvas);
        drawAgentPortrait(canvas, span.dataset.agentAvatar, 22);
      }
    });
  }

  async _previewFile(filename) {
    if (!this.runId) return;
    const overlay = document.createElement('div');
    overlay.className = 'modal-backdrop';
    overlay.innerHTML = `<div class="modal wide" role="dialog" aria-modal="true" aria-label="Preview ${escapeHTML(filename)}"><div class="modal-head"><div><h2>${escapeHTML(filename)}</h2><p>First 20 rows of the delivered workbook</p></div><button class="mini-btn modal-close" data-close type="button">×</button></div><div id="file-preview-body"><span class="spark-thinking">Reading the workbook</span></div></div>`;
    document.body.appendChild(overlay);
    document.body.classList.add('modal-open');
    const close = () => { overlay.remove(); document.body.classList.remove('modal-open'); document.removeEventListener('keydown', key); };
    const key = (event) => { if (event.key === 'Escape') close(); };
    document.addEventListener('keydown', key);
    overlay.querySelector('[data-close]')?.addEventListener('click', close);
    overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });
    try {
      const data = await this.api(`/api/file-preview/${encodeURIComponent(this.runId)}/${encodeURIComponent(filename)}`);
      const body = overlay.querySelector('#file-preview-body');
      if (!data.rows?.length) {
        body.innerHTML = '<div class="dash-empty"><strong>No rows</strong>The workbook preview is empty.</div>';
        return;
      }
      const head = data.headers || data.rows[0];
      const rows = data.rows;
      body.innerHTML = `<div class="preview-table-wrap"><table class="preview-table"><thead><tr>${head.map((h) => `<th scope="col">${escapeHTML(h)}</th>`).join('')}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((cell) => `<td>${escapeHTML(cell ?? '')}</td>`).join('')}</tr>`).join('')}</tbody></table></div><p class="muted" style="font-size:10px;margin-top:8px">${data.total_rows || rows.length} data rows in the workbook.</p>`;
    } catch (error) {
      overlay.querySelector('#file-preview-body').innerHTML = '<div class="notice error"><span class="notice-icon">!</span><div>Could not read the workbook preview.</div></div>';
    }
  }

  _openScreenshot(url, name) {
    const overlay = document.createElement('div');
    overlay.className = 'modal-backdrop';
    overlay.innerHTML = `<div class="modal wide" role="dialog" aria-modal="true" aria-label="Screenshot ${escapeHTML(name)}"><div class="modal-head"><div><h2>${escapeHTML(name)}</h2><p>Saved in this run's screenshots folder</p></div><button class="mini-btn modal-close" data-close type="button">×</button></div><img src="${url}" alt="${escapeHTML(name)}" style="width:100%;border-radius:10px;border:1px solid var(--border)"></div>`;
    document.body.appendChild(overlay);
    document.body.classList.add('modal-open');
    const close = () => { overlay.remove(); document.body.classList.remove('modal-open'); document.removeEventListener('keydown', key); };
    const key = (event) => { if (event.key === 'Escape') close(); };
    document.addEventListener('keydown', key);
    overlay.querySelector('[data-close]')?.addEventListener('click', close);
    overlay.addEventListener('click', (event) => { if (event.target === overlay) close(); });
  }

  renderCompact({ run, stats, events }) {
    if (!this.compactRoot) return;
    const k = stats?.kpis || {};
    const companies = stats?.companies || [];
    const rows = companies.slice(0, 8);
    const log = (events || []).slice(-24);
    const html = `<div class="dash compact-dash">
      <div class="dash-header"><div class="dash-title"><span class="eyebrow">Live dashboard</span><h2>${escapeHTML(run?.run_id || 'No run')}</h2></div><div class="dash-header-meta"><div class="meta-cell"><span>Elapsed</span><strong>${escapeHTML(stats?.elapsed || '0s')}</strong></div><div class="meta-cell"><span>ETA</span><strong>${escapeHTML(stats?.eta || '—')}</strong></div></div></div>
      <div class="kpi-grid">
        <article class="kpi-card"><div class="kpi-label">Companies</div><div class="kpi-value">${k.companies?.done || 0}<small> / ${k.companies?.total || 0}</small></div></article>
        <article class="kpi-card"><div class="kpi-label">Dockets</div><div class="kpi-value">${k.dockets?.total || 0}</div></article>
        <article class="kpi-card"><div class="kpi-label">Found</div><div class="kpi-value">${k.found?.count || 0}<small> ${k.found?.percent || 0}%</small></div></article>
        <article class="kpi-card"><div class="kpi-label">Delivered</div><div class="kpi-value">${k.delivered?.count || 0}</div></article>
        <article class="kpi-card"><div class="kpi-label">Missing</div><div class="kpi-value">${k.found?.missing || 0}</div></article>
        <article class="kpi-card"><div class="kpi-label">Overdue EDD</div><div class="kpi-value">${k.overdue_edd?.available ? (k.overdue_edd?.count || 0) : 'n/a'}</div></article>
      </div>
      <div class="dash-card"><div class="dash-card-head"><div><h3>Companies</h3><p>Live queue</p></div></div><div class="dash-card-body flush"><div class="data-table-wrap"><table class="data-table"><thead><tr><th scope="col">Company</th><th scope="col">Status</th><th scope="col" class="num">Found</th></tr></thead><tbody>${rows.map((row) => `<tr data-open-company="${escapeHTML(row.name)}"><td class="company-cell">${escapeHTML(row.name)}</td><td>${this._statusChip(row.status)}</td><td class="num">${row.found}</td></tr>`).join('') || '<tr><td colspan="3"><div class="dash-empty">No companies yet</div></td></tr>'}</tbody></table></div></div></div>
      <div class="dash-card"><div class="dash-card-head"><div><h3>Live log</h3><p>Latest events</p></div></div><div class="tab-panel" style="padding-top:0">${log.map((event) => `<div class="log-row" data-level="${event.type === 'error' ? 'error' : event.type === 'warning' ? 'warning' : 'info'}"><span class="log-time">${escapeHTML(clockTime(event.ts))}</span><span class="log-agent" title="${escapeHTML(event.agent || 'office')}">${escapeHTML(AGENT_LABELS[event.agent] || event.agent || 'office')}</span><span class="log-msg">${escapeHTML(truncate(event.plain_english || event.task || '', 82))}</span></div>`).join('') || '<div class="dash-empty">Waiting for events</div>'}</div></div>
    </div>`;
    if (html !== this.compactHtml) {
      this.compactRoot.innerHTML = html;
      this.compactHtml = html;
      this.compactRoot.querySelectorAll('[data-open-company]').forEach((row) => row.addEventListener('click', () => this.onCompany?.(row.dataset.openCompany)));
    }
  }
}
