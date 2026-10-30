/* DTDC Office application controller. */
import { OfficeEngine } from './office.js';
import { DashboardView } from './dashboard.js';
import { ViewSwitcher } from './viewswitch.js';
import { ClarityLayer, OnboardingTour } from './clarity.js';
import { BrowserPreview, previewImageUrl } from './browser_preview.js';
import { drawAgentPortrait, drawBrandMark, drawIdleBanner } from './sprites.js';
import { withViewTransition, prefersReducedMotion, animateNumber } from './transitions.js';
import {
  escapeHTML, humanStatus, statusClass, formatDuration, formatBytes, shortDate,
  clockTime, timeAgo, truncate, downloadUrl, debounce, clamp,
} from './utils.js';

const TOKEN = document.querySelector('meta[name="office-token"]')?.content || '';
const SAMPLE_TEXT = `ABC Traders
D1234567890,D1234567891,D1234567892
XYZ Exports
7000012345,7000012346
7000012347
ABC Traders
D1234567899
Northwind Logistics
D9876543210,D9876543211,BAD!!`;

const REQUIRED_SOURCES = ['CnNo', 'Last Milestone', 'Destination City', 'Destination Pincode', 'Booking Date', 'Weight', 'No. of Pieces', 'EDD Date'];
const OUTPUT_COLUMNS = ['S.No', 'CnNo', 'Last Milestone', 'Destination City', 'Destination Pincode', 'Booking Date', 'Weight', 'NEW WEIGHT', 'AMOUNT', 'No. of Pieces', 'EDD Date'];
const ALL_AGENT_NAMES = {
  manager: 'Office Manager', intake_clerk: 'Intake Clerk', sheet_builder: 'Sheet Builder',
  gatekeeper: 'Gatekeeper', desk_assistant: 'Desk Assistant', tracker: 'Tracker',
  courier: 'Courier', formatter: 'Formatter', inspector: 'Inspector',
  dispatcher: 'Dispatcher', watchdog: 'Watchdog',
};

function apiPath(path) {
  return path.startsWith('/') ? path : `/${path}`;
}

class OfficeApp {
  constructor() {
    this.state = {
      screen: 'home',
      view: 'office',
      run: null,
      stats: null,
      events: [],
      settings: {},
      uiState: {},
      stepRail: [],
      agents: [],
      requiredColumns: [],
      preview: null,
      previewText: '',
      resolutions: {},
      ambiguitiesAcknowledged: false,
      unfinishedRuns: [],
      connection: 'connecting',
      busy: false,
      historical: false,
      resultRun: null,
      resultStats: null,
      replay: null,
      modalType: null,
      activityFilter: null,
      activityCollapsed: false,
      splitWidth: 50,
      theme: 'system',
      motion: 'system',
      tourDone: false,
    };
    this.dom = {};
    this.eventKeys = new Set();
    this.feedRendered = new Set();
    this.humanTimer = null;
    this.pollTimer = null;
    this.statsTimer = null;
    this.statsRequest = null;
    this.ws = null;
    this.wsRetry = null;
    this.reconnectAttempts = 0;
    this.currentRunId = null;
    this.replayTimers = [];
    this.replayIndex = 0;
    this.replayStartedAt = 0;
    this._statsScheduled = debounce(() => this.refreshStats(), 300);
    this._saveUi = debounce(() => this.persistUiState(), 450);
    this._bindGlobalKeys();
  }

  cacheDom() {
    const ids = [
      'screen-home', 'screen-preview', 'screen-run', 'screen-results', 'screen-history', 'screen-settings',
      'consignment-input', 'parse-button', 'load-example', 'input-count', 'input-error', 'dropzone', 'file-input',
      'preview-back', 'preview-back-2', 'preview-list', 'preview-summary', 'parse-notices', 'preview-lede',
      'start-office-btn', 'preview-start-note', 'resume-card', 'resume-title', 'resume-detail', 'resume-run-btn',
      'status-pill', 'pause-btn', 'resume-btn', 'cancel-btn', 'theme-btn', 'theme-btn-side', 'help-btn',
      'view-switcher', 'switch-pill', 'now-banner', 'step-rail', 'company-queue', 'event-ticker',
      'view-office', 'view-dashboard', 'view-split', 'office-host-office', 'office-host-split',
      'activity-panel', 'activity-feed', 'activity-count', 'activity-filter', 'activity-filter-label',
      'activity-filter-clear', 'activity-collapse', 'activity-toggle', 'autoscroll-feed',
      'dashboard-root', 'split-dashboard-root', 'split-divider', 'split-left', 'split-activity', 'live-preview-office',
      'live-preview-split', 'results-wrap', 'history-list', 'settings-root', 'modal-root', 'toast-region',
      'tour-root', 'drawer-root', 'boot-splash', 'office-tooltip', 'sidebar-note', 'sidebar-status-dot',
      'sidebar-status-title', 'sidebar-status-text', 'replay-bar', 'replay-progress', 'stop-replay',
      'home-office', 'brand-canvas', 'mobile-menu', 'mobile-backdrop', 'sidebar', 'main', 'canvas-alt',
      'demo-toggle', 'follow-toggle', 'spotlight-toggle', 'explain-toggle', 'legend-btn',
    ];
    for (const id of ids) this.dom[id] = document.getElementById(id);
    this.screens = {
      home: this.dom['screen-home'],
      preview: this.dom['screen-preview'],
      run: this.dom['screen-run'],
      results: this.dom['screen-results'],
      history: this.dom['screen-history'],
      settings: this.dom['screen-settings'],
    };
    this.feedLive = document.createElement('div');
    this.feedLive.className = 'sr-only';
    this.feedLive.setAttribute('aria-live', 'polite');
    document.body.appendChild(this.feedLive);
  }

  async init() {
    this.cacheDom();
    this.restoreLocalPreferences();
    this.bindStaticUI();
    drawBrandMark(this.dom['brand-canvas']);
    drawIdleBanner(this.dom['home-office']);
    this.setupBootSplash();
    try {
      const data = await this.api('/api/bootstrap');
      this.state.settings = data.settings || {};
      this.state.uiState = data.ui_state || {};
      this.state.stepRail = data.step_rail || [];
      this.state.agents = data.agents || [];
      this.state.requiredColumns = data.required_columns || OUTPUT_COLUMNS;
      this.state.run = data.current?.run_id ? data.current : null;
      this.state.unfinishedRuns = data.unfinished_runs || [];
      this.currentRunId = this.state.run?.run_id || null;
      this.applyPreferences();
      this.setupModules();
      this.bindTopBar();
      await this.restoreScreen();
      this.connectWebSocket();
      this.startPolling();
      if (this.state.run && !this.state.events.length) await this.fetchRunEvents(this.state.run.run_id);
      this.maybeStartTour();
      this.updateDraftCount();
      if (this.dom['consignment-input'] && !this.dom['consignment-input'].value) {
        const draft = localStorage.getItem('dtdc.draft');
        if (draft) this.dom['consignment-input'].value = draft;
      }
      this.dom['boot-splash']?.classList.add('is-gone');
    } catch (error) {
      console.error(error);
      this.dom['boot-splash']?.classList.add('is-gone');
      this.toast(`Could not reach the local office server. ${error.message || ''}`, 'error');
      this.setupModules();
      this.showScreen('home');
    }
  }

  setupBootSplash() {
    setTimeout(() => this.dom['boot-splash']?.classList.add('is-gone'), 4500);
  }

  async api(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (TOKEN) headers['X-Office-Token'] = TOKEN;
    let body = options.body;
    if (body && typeof body === 'object' && !(body instanceof FormData)) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(body);
    }
    const response = await fetch(apiPath(path), {
      ...options,
      headers,
      body,
      credentials: 'same-origin',
      cache: 'no-store',
    });
    if (response.status === 401) {
      throw new Error('The local session token expired. Refresh this page.');
    }
    const text = await response.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    if (!response.ok) {
      const detail = data && typeof data === 'object' ? (data.detail || data.message) : data;
      throw new Error(detail || `Request failed (${response.status})`);
    }
    return data;
  }

  restoreLocalPreferences() {
    try {
      const theme = localStorage.getItem('dtdc.theme');
      const motion = localStorage.getItem('dtdc.motion');
      if (theme) this.state.theme = theme;
      if (motion) this.state.motion = motion;
      if (localStorage.getItem('dtdc.activityCollapsed') === '1') this.state.activityCollapsed = true;
      const width = Number(localStorage.getItem('dtdc.splitWidth'));
      if (width >= 30 && width <= 70) this.state.splitWidth = width;
    } catch { /* private mode */ }
    if (this.state.theme === 'system') this.state.theme = 'system';
    this.applyTheme(this.state.theme, false);
    this.applyMotion(this.state.motion, false);
  }

  applyPreferences() {
    const settings = this.state.settings || {};
    const ui = settings.ui || {};
    const storedTheme = localStorage.getItem('dtdc.theme');
    const storedMotion = localStorage.getItem('dtdc.motion');
    const theme = storedTheme || this.state.uiState.theme || ui.theme || 'system';
    const motion = storedMotion || this.state.uiState.motion || ui.reduced_motion || 'system';
    this.applyTheme(theme, false);
    this.applyMotion(motion, false);
    if (this.state.uiState.split_width) this.state.splitWidth = clamp(Number(this.state.uiState.split_width) || 50, 30, 70);
    if (typeof this.state.uiState.activity_collapsed === 'boolean') this.state.activityCollapsed = this.state.uiState.activity_collapsed;
    if (typeof this.state.uiState.tour_done === 'boolean') this.state.tourDone = this.state.uiState.tour_done;
    if (this.state.uiState.last_view && (ui.remember_last_view !== false)) this.state.view = this.state.uiState.last_view;
    else this.state.view = ui.default_view || 'office';
    try {
      const localView = localStorage.getItem('dtdc.view');
      if (localView && ui.remember_last_view !== false) this.state.view = localView;
    } catch { /* private mode */ }
    if (this.state.view === 'split' && window.innerWidth <= 900) this.state.view = 'office';
    if (!['office', 'dashboard', 'split'].includes(this.state.view)) this.state.view = 'office';
    // On a typical laptop, keeping the activity feed open would force the
    // pixel office to 1x. Start collapsed so the office stays legible; the
    // toolbar can open it at any time.
    if (window.innerWidth < 1500 && localStorage.getItem('dtdc.activityCollapsed') === null && this.state.uiState.activity_collapsed === undefined) {
      this.state.activityCollapsed = true;
    }
  }

  setupModules() {
    this.office = new OfficeEngine({
      onAgentClick: (agentId) => this.filterActivityByAgent(agentId),
      onRoomClick: (roomId) => this.focusRoom(roomId),
      onHover: (agent, room, event) => this.showOfficeTooltip(agent, room, event),
    });
    this.clarity = new ClarityLayer({
      banner: this.dom['now-banner'],
      stepRail: this.dom['step-rail'],
      companyQueue: this.dom['company-queue'],
      ticker: this.dom['event-ticker'],
      onStageClick: (stage, step) => this.onStageClick(stage, step),
      onCompanyClick: (company) => this.openCompanyDrawer(company),
      onViewResults: () => this.openResultsScreen(),
    });
    this.clarity.setStepRailData(this.state.stepRail);
    this.dashboard = new DashboardView({
      root: this.dom['dashboard-root'],
      compactRoot: this.dom['split-dashboard-root'],
      api: (path, options) => this.api(path, options),
      onCompany: (company) => this.openCompanyDrawer(company),
      onOpenRun: (runId) => this.openHistoricalRun(runId),
      onControl: (action) => this.handleDashboardControl(action),
      onOpenFolder: () => this.openOutputFolder(),
      onToast: (message, tone) => this.toast(message, tone),
      onRetryCompany: (company) => this.retryCompany(company),
    });
    this.preview = new BrowserPreview({
      hosts: [this.dom['live-preview-office']],
      onExpand: () => this.preview.openLarge(),
    });
    this.tour = new OnboardingTour({
      root: this.dom['tour-root'],
      onDone: ({ skipped }) => this.finishTour(skipped),
      onDontShow: () => this.saveUiState({ tour_done: true }),
    });
    // The switcher must exist last: its constructor publishes the initial
    // view and the handler needs the office and dashboard renderers.
    this.switcher = new ViewSwitcher({
      root: this.dom['view-switcher'],
      initial: this.state.view,
      onChange: (view, meta) => this.handleViewChange(view, meta),
      onPersist: (view) => this.saveUiState({ last_view: view }),
    });
    this.office.setSpeed(Number(this.state.settings.ui?.office_speed) || 1);
    this.office.setDemo(Boolean(this.state.settings.ui?.demo_mode));
    this.office.setSpotlight(this.state.settings.ui?.spotlight_active_room !== false);
    this.office.setFollow(this.state.settings.ui?.follow_action !== false);
    this.clarity.setExplain(Boolean(this.state.settings.ui?.explain_mode));
    this.updateToolbarState();
    this.bindToolbar();
  }

  bindStaticUI() {
    document.querySelectorAll('[data-nav]').forEach((button) => {
      button.addEventListener('click', () => this.navigate(button.dataset.nav));
    });
    this.dom['mobile-menu']?.addEventListener('click', () => this.toggleMobileNav(true));
    this.dom['mobile-backdrop']?.addEventListener('click', () => this.toggleMobileNav(false));
    this.dom['theme-btn']?.addEventListener('click', () => this.cycleTheme());
    this.dom['theme-btn-side']?.addEventListener('click', () => this.cycleTheme());
    this.dom['help-btn']?.addEventListener('click', () => this.startTour());
    this.dom['consignment-input']?.addEventListener('input', () => {
      this.updateDraftCount();
      try { localStorage.setItem('dtdc.draft', this.dom['consignment-input'].value); } catch { /* ignore */ }
    });
    this.dom['load-example']?.addEventListener('click', () => {
      this.dom['consignment-input'].value = SAMPLE_TEXT;
      this.state.resolutions = {};
      this.updateDraftCount();
      this.dom['consignment-input'].focus();
    });
    this.dom['parse-button']?.addEventListener('click', () => this.parseInput());
    this.dom['preview-back']?.addEventListener('click', () => this.navigate('home'));
    this.dom['preview-back-2']?.addEventListener('click', () => this.navigate('home'));
    this.dom['start-office-btn']?.addEventListener('click', () => this.startOffice());
    // The resume card's click handler is assigned in renderHomeMeta so it can
    // distinguish "return to active run" from "view completed results".
    const dropzone = this.dom['dropzone'];
    const fileInput = this.dom['file-input'];
    dropzone?.addEventListener('click', () => fileInput?.click());
    dropzone?.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); fileInput?.click(); }
    });
    dropzone?.addEventListener('dragover', (event) => { event.preventDefault(); dropzone.classList.add('is-drag'); });
    dropzone?.addEventListener('dragleave', () => dropzone.classList.remove('is-drag'));
    dropzone?.addEventListener('drop', async (event) => {
      event.preventDefault();
      dropzone.classList.remove('is-drag');
      const file = event.dataTransfer?.files?.[0];
      if (file) await this.loadTextFile(file);
    });
    fileInput?.addEventListener('change', async () => {
      const file = fileInput.files?.[0];
      if (file) await this.loadTextFile(file);
      fileInput.value = '';
    });
    this.dom['activity-toggle']?.addEventListener('click', () => this.toggleActivity());
    this.dom['activity-collapse']?.addEventListener('click', () => this.toggleActivity(true));
    this.dom['activity-filter-clear']?.addEventListener('click', () => this.filterActivityByAgent(null));
    this.dom['autoscroll-feed']?.addEventListener('change', (event) => { this.autoScrollFeed = event.target.checked; });
    this.autoScrollFeed = true;
    this.bindSplitDivider();
    this.dom['stop-replay']?.addEventListener('click', () => this.stopReplay());
    document.querySelectorAll('[data-replay-speed]').forEach((button) => {
      button.addEventListener('click', () => this.setReplaySpeed(Number(button.dataset.replaySpeed)));
    });
  }

  bindTopBar() {
    this.dom['pause-btn']?.addEventListener('click', () => this.controlRun('pause'));
    this.dom['resume-btn']?.addEventListener('click', () => this.controlRun('resume'));
    this.dom['cancel-btn']?.addEventListener('click', () => this.confirmCancel());
    this.dom['status-pill']?.addEventListener('click', () => {
      if (this.state.run) this.navigate('run');
    });
  }

  bindToolbar() {
    document.querySelectorAll('[data-speed]').forEach((button) => {
      button.addEventListener('click', () => {
        const speed = Number(button.dataset.speed);
        this.office.setSpeed(speed);
        document.querySelectorAll('[data-speed]').forEach((b) => b.classList.toggle('is-active', b === button));
        this.saveUiState({ office_speed: speed });
      });
    });
    this.dom['demo-toggle']?.addEventListener('click', () => {
      const on = !this.dom['demo-toggle'].classList.contains('is-active');
      this.dom['demo-toggle'].classList.toggle('is-active', on);
      this.office.setDemo(on);
    });
    this.dom['follow-toggle']?.addEventListener('click', () => {
      const on = !this.dom['follow-toggle'].classList.contains('is-active');
      this.dom['follow-toggle'].classList.toggle('is-active', on);
      this.office.setFollow(on);
      this.saveUiState({ follow_action: on });
    });
    this.dom['spotlight-toggle']?.addEventListener('click', () => {
      const on = !this.dom['spotlight-toggle'].classList.contains('is-active');
      this.dom['spotlight-toggle'].classList.toggle('is-active', on);
      this.office.setSpotlight(on);
      this.saveUiState({ spotlight_active_room: on });
    });
    this.dom['explain-toggle']?.addEventListener('click', () => {
      const on = !this.dom['explain-toggle'].classList.contains('is-active');
      this.dom['explain-toggle'].classList.toggle('is-active', on);
      this.clarity.setExplain(on);
      this.saveUiState({ explain_mode: on });
    });
    this.dom['legend-btn']?.addEventListener('click', () => this.clarity.openLegend());
  }

  updateToolbarState() {
    const ui = this.state.settings.ui || {};
    document.querySelectorAll('[data-speed]').forEach((button) => {
      button.classList.toggle('is-active', Number(button.dataset.speed) === (Number(ui.office_speed) || 1));
    });
    this.dom['demo-toggle']?.classList.toggle('is-active', Boolean(ui.demo_mode));
    this.dom['follow-toggle']?.classList.toggle('is-active', ui.follow_action !== false);
    this.dom['spotlight-toggle']?.classList.toggle('is-active', ui.spotlight_active_room !== false);
    this.dom['explain-toggle']?.classList.toggle('is-active', Boolean(ui.explain_mode));
  }

  bindSplitDivider() {
    const divider = this.dom['split-divider'];
    const left = this.dom['split-left'];
    if (!divider || !left) return;
    let dragging = false;
    const onMove = (event) => {
      if (!dragging) return;
      const container = this.dom['view-split'].getBoundingClientRect();
      const percent = clamp(((event.clientX - container.left) / container.width) * 100, 30, 70);
      this.state.splitWidth = percent;
      left.style.flexBasis = `${percent}%`;
    };
    const stop = () => {
      if (!dragging) return;
      dragging = false;
      document.removeEventListener('pointermove', onMove);
      document.removeEventListener('pointerup', stop);
      this.saveUiState({ split_width: this.state.splitWidth });
    };
    divider.addEventListener('pointerdown', (event) => {
      event.preventDefault();
      dragging = true;
      divider.setPointerCapture?.(event.pointerId);
      document.addEventListener('pointermove', onMove);
      document.addEventListener('pointerup', stop);
    });
    divider.addEventListener('dblclick', () => {
      this.state.splitWidth = 50;
      left.style.flexBasis = '50%';
      this.saveUiState({ split_width: 50 });
    });
  }

  _bindGlobalKeys() {
    document.addEventListener('keydown', (event) => {
      const tag = (event.target?.tagName || '').toLowerCase();
      const typing = ['input', 'textarea', 'select'].includes(tag) || event.target?.isContentEditable;
      if (!typing && !event.metaKey && !event.ctrlKey && !event.altKey && event.key.toLowerCase() === 't') {
        event.preventDefault();
        this.cycleTheme?.();
      }
    });
  }

  async restoreScreen() {
    if (this.state.run) {
      this.currentRunId = this.state.run.run_id;
      if (!this.state.events.length) await this.fetchRunEvents(this.state.run.run_id);
      const active = ['idle', 'completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(this.state.run.status) === false;
      if (active) {
        this.showScreen('run', { initial: true });
        this.renderRunScreen(true);
        if (this.state.run.awaiting_human || this.state.run.mapping_request) this.ensureHumanModal();
        await this.refreshStats(true);
        return;
      }
    }
    this.showScreen('home', { initial: true });
    this.renderHomeMeta();
    this.scheduleStatsRefresh();
  }

  showScreen(name, { initial = false } = {}) {
    if (!this.screens[name]) return;
    const previous = this.state.screen;
    this.state.screen = name;
    const apply = () => {
      for (const [key, screen] of Object.entries(this.screens)) screen.hidden = key !== name;
      this.dom['main'].scrollTop = 0;
      window.scrollTo({ top: 0, behavior: initial ? 'auto' : 'smooth' });
      document.querySelectorAll('[data-nav]').forEach((button) => {
        const isActive = (name === 'home' && button.dataset.nav === 'home')
          || (name === 'history' && button.dataset.nav === 'history')
          || (name === 'settings' && button.dataset.nav === 'settings');
        button.classList.toggle('is-active', isActive);
        if (isActive) button.setAttribute('aria-current', 'page');
        else button.removeAttribute('aria-current');
      });
      this.toggleMobileNav(false);
      this.updateTopbar();
      this.updateViewSwitchState();
      if (name === 'home') this.renderHomeMeta();
    };
    if (initial || previous === name) apply();
    else withViewTransition(apply, 'screen');
  }

  navigate(name) {
    if (name === 'run' && !this.state.run) {
      this.toast('Start a run first.', 'warning');
      return;
    }
    if (!this.screens[name]) return;
    if (name === 'history') this.showScreen('history');
    if (name === 'settings') this.showScreen('settings');
    if (name === 'home') this.showScreen('home');
    if (name === 'preview') {
      this.showScreen('preview');
      return;
    }
    if (name === 'results') {
      this.openResultsScreen();
      return;
    }
    if (name === 'run') {
      this.showScreen('run');
      this.renderRunScreen(true);
      this.scheduleStatsRefresh();
      return;
    }
    if (name === 'history') {
      this.loadHistory();
      return;
    }
    if (name === 'settings') {
      this.loadSettingsScreen();
    }
  }

  async loadTextFile(file) {
    if (!file) return;
    const name = (file.name || '').toLowerCase();
    if (name.endsWith('.xls')) {
      this.toast('Older .xls files are not supported. Save the workbook as .xlsx first.', 'error');
      return;
    }
    if (name.endsWith('.xlsx') || name.endsWith('.xlsm')) {
      try {
        const form = new FormData();
        form.append('file', file);
        const result = await this.api('/api/parse-xlsx', { method: 'POST', body: form });
        this.dom['consignment-input'].value = result.text || '';
        this.state.preview = result.preview;
        this.state.previewText = result.text || '';
        this.state.resolutions = result.resolutions || {};
        this.state.ambiguitiesAcknowledged = !((result.preview?.ambiguities || []).length);
        this.updateDraftCount();
        const sheetCount = (result.sheets || []).filter((sheet) => !sheet.skipped).length;
        if (!result.preview?.companies?.length) {
          this.toast('No company with valid dockets was found in that workbook.', 'error');
          return;
        }
        this.renderPreview();
        this.navigate('preview');
        this.toast(`Imported ${sheetCount} sheet${sheetCount === 1 ? '' : 's'} from ${file.name}.`, 'success');
      } catch (error) {
        this.toast(error.message, 'error');
      }
      return;
    }
    try {
      const text = await file.text();
      this.dom['consignment-input'].value = text;
      this.updateDraftCount();
      this.toast(`Loaded ${file.name}.`, 'success');
    } catch {
      this.toast('Could not read that text file.', 'error');
    }
  }

  updateDraftCount() {
    const input = this.dom['consignment-input'];
    if (!input || !this.dom['input-count']) return;
    const text = input.value;
    const lines = text.split(/\r?\n/).filter((line) => line.trim());
    let companies = 0;
    let dockets = 0;
    const tokenRe = /^[A-Za-z0-9]{6,20}$/;
    for (const line of lines) {
      const tokens = line.trim().split(/[,;\s]+/).filter(Boolean);
      const docketTokens = tokens.filter((token) => {
        const clean = token.replace(/^["'[\]().]+|["'[\]().]+$/g, '');
        return tokenRe.test(clean) && /\d/.test(clean);
      });
      if (docketTokens.length) dockets += docketTokens.length;
      else companies += 1;
    }
    this.dom['input-count'].textContent = `${companies} companies · ${dockets} dockets`;
  }

  async parseInput() {
    const text = this.dom['consignment-input']?.value?.trim() || '';
    if (!text) {
      this.setInputError('Paste at least one company and one consignment number.');
      return;
    }
    this.setInputError('');
    this.state.resolutions = {};
    this.state.ambiguitiesAcknowledged = true;
    const button = this.dom['parse-button'];
    button.disabled = true;
    button.innerHTML = '<span class="spark-thinking">Reading</span>';
    this.state.busy = true;
    try {
      const preview = await this.api('/api/parse', { method: 'POST', body: { text, resolutions: this.state.resolutions } });
      this.state.preview = preview;
      this.state.previewText = text;
      this.state.ambiguitiesAcknowledged = !(preview.ambiguities || []).length;
      this.renderPreview();
      this.navigate('preview');
    } catch (error) {
      this.setInputError(error.message || 'Could not parse the text.');
      this.toast(error.message || 'Could not parse the text.', 'error');
    } finally {
      button.disabled = false;
      button.textContent = 'Parse consignments';
      this.state.busy = false;
    }
  }

  setInputError(message) {
    const el = this.dom['input-error'];
    if (!el) return;
    el.hidden = !message;
    el.textContent = message || '';
  }

  renderPreview() {
    const preview = this.state.preview;
    if (!preview) return;
    const companies = preview.companies || [];
    this.dom['preview-lede'].textContent = `${companies.length} companies · ${preview.unique_docket_count || 0} unique dockets. Check the groups before waking up the office.`;
    const notices = [];
    if (preview.errors?.length) {
      notices.push(`<div class="notice error"><span class="notice-icon">!</span><div><strong>Fix before starting.</strong> ${preview.errors.map(escapeHTML).join(' ')}</div></div>`);
    }
    for (const warning of preview.warnings || []) {
      notices.push(`<div class="notice"><span class="notice-icon">⚠</span><div><strong>Intake note.</strong> ${escapeHTML(warning)}</div></div>`);
    }
    this.dom['parse-notices'].innerHTML = notices.join('');
    this.dom['preview-summary'].innerHTML = `
      <span class="summary-stat"><strong>${companies.length}</strong> companies</span>
      <span class="summary-stat"><strong>${preview.unique_docket_count || 0}</strong> unique dockets</span>
      <span class="summary-stat"><strong>${preview.total_duplicates_removed || 0}</strong> duplicates removed</span>
      <span class="summary-stat"><strong>${preview.total_rejected || 0}</strong> rejected tokens</span>`;
    const cards = companies.map((company, index) => {
      const ambiguity = (preview.ambiguities || []).find((a) => (company.source_lines || []).includes(a.line));
      const rejected = company.rejected_tokens || [];
      return `<article class="preview-card card" style="--i:${index}">
        <div class="preview-card-top">
          <div style="min-width:0;flex:1">
            <label class="sr-only" for="company-name-${escapeHTML(company.id)}">Company name</label>
            <input class="company-name-field" id="company-name-${escapeHTML(company.id)}" data-company-id="${escapeHTML(company.id)}" value="${escapeHTML(company.name)}" spellcheck="false">
            <div class="preview-card-meta">${company.dockets?.length || 0} dockets${company.duplicates_removed ? ` · ${company.duplicates_removed} duplicate${company.duplicates_removed === 1 ? '' : 's'} removed` : ''}${rejected.length ? ` · ${rejected.length} rejected` : ''}</div>
          </div>
          <span class="chip ${rejected.length ? 'chip-warning' : 'chip-success'}"><span class="chip-dot"></span>${rejected.length ? 'Review' : 'Ready'}</span>
        </div>
        ${ambiguity ? `<div class="ambiguity-box"><strong>Line ${ambiguity.line} can be read two ways.</strong><p>${escapeHTML(ambiguity.reason)}</p><div class="ambiguity-actions"><button class="btn btn-secondary btn-compact" type="button" data-ambiguity="company" data-line="${ambiguity.line}">Keep as company</button><button class="btn btn-ghost btn-compact" type="button" data-ambiguity="dockets" data-line="${ambiguity.line}">Treat as dockets</button></div></div>` : ''}
        ${rejected.length ? `<div class="rejected-list">${rejected.map((r) => `<div>✕ <span class="mono">${escapeHTML(r.token)}</span> on line ${r.line}: ${escapeHTML(r.reason)}</div>`).join('')}</div>` : ''}
        <details class="docket-details"><summary>Show docket numbers</summary><div class="docket-list">${(company.dockets || []).map((d) => `<span class="docket-token">${escapeHTML(d)}</span>`).join('')}</div></details>
      </article>`;
    }).join('');
    this.dom['preview-list'].innerHTML = cards || '<div class="dash-empty"><strong>No valid companies</strong>Go back and fix the pasted text.</div>';
    this.dom['preview-list'].querySelectorAll('[data-company-id]').forEach((input) => {
      input.addEventListener('input', () => {
        const company = this.state.preview.companies.find((c) => c.id === input.dataset.companyId);
        if (company) company.name = input.value;
      });
    });
    this.dom['preview-list'].querySelectorAll('[data-ambiguity]').forEach((button) => {
      button.addEventListener('click', () => this.resolveAmbiguity(Number(button.dataset.line), button.dataset.ambiguity));
    });
    const blocked = Boolean(preview.errors?.length) || (preview.ambiguities || []).length > 0 && !this.state.ambiguitiesAcknowledged;
    this.dom['start-office-btn'].disabled = blocked;
    this.dom['preview-start-note'].textContent = blocked
      ? 'Resolve the intake notes above before starting.'
      : 'The office will process companies one at a time.';
  }

  async resolveAmbiguity(line, role) {
    if (role === 'dockets') {
      this.state.resolutions[String(line)] = 'dockets';
      const button = this.dom['start-office-btn'];
      button.disabled = true;
      button.textContent = 'Re-reading…';
      try {
        const preview = await this.api('/api/parse', { method: 'POST', body: { text: this.state.previewText, resolutions: this.state.resolutions } });
        this.state.preview = preview;
        this.state.ambiguitiesAcknowledged = true;
        this.renderPreview();
      } catch (error) {
        this.toast(error.message, 'error');
      } finally {
        button.disabled = false;
        button.textContent = 'Start Office →';
      }
    } else {
      this.state.ambiguitiesAcknowledged = true;
      this.renderPreview();
    }
  }

  async startOffice() {
    if (!this.state.preview || this.state.busy) return;
    if ((this.state.preview.ambiguities || []).length && !this.state.ambiguitiesAcknowledged) {
      this.toast('Confirm the ambiguous line first.', 'warning');
      return;
    }
    const button = this.dom['start-office-btn'];
    button.disabled = true;
    button.innerHTML = '<span class="spark-thinking">Waking the office</span>';
    this.state.busy = true;
    const companies = (this.state.preview.companies || []).map((company) => ({ id: company.id, name: company.name, dockets: company.dockets }));
    try {
      const run = await this.api('/api/run/start', { method: 'POST', body: { text: this.state.previewText, companies, resolutions: this.state.resolutions } });
      this.startRunView(run);
    } catch (error) {
      this.toast(error.message || 'Could not start the run.', 'error');
      button.disabled = false;
      button.textContent = 'Start Office →';
    } finally {
      this.state.busy = false;
    }
  }

  startRunView(run) {
    this.state.run = run;
    this.currentRunId = run.run_id;
    this.state.stats = null;
    this.state.events = [];
    this.state.historical = false;
    this.state.resultRun = null;
    this.state.resultStats = null;
    this.state.activityFilter = null;
    this.state.replay = null;
    this.eventKeys.clear();
    this.feedRendered.clear();
    this.dashboard.runId = null;
    this.dashboard.shellBuilt = false;
    this.clarity.lastEvent = null;
    this.office.setRun(run);
    this.showScreen('run');
    this.renderRunScreen(true);
    this.refreshStats(true);
    this.startPolling();
    this.toast('The office is awake. Watch the first agent.', 'success');
  }

  async resumeRun() {
    if (!this.state.run) {
      const candidate = this.state.unfinishedRuns?.[0];
      if (!candidate) { this.toast('No unfinished run was found.', 'warning'); return; }
      try {
        const run = await this.api('/api/run/start', { method: 'POST', body: { resume_run_id: candidate.run_id } });
        this.startRunView(run);
      } catch (error) {
        this.toast(error.message, 'error');
      }
      return;
    }
    try {
      const run = await this.api('/api/run/start', { method: 'POST', body: { resume_run_id: this.state.run.run_id } });
      this.startRunView(run);
    } catch (error) {
      this.toast(error.message, 'error');
    }
  }

  async controlRun(action) {
    if (!this.state.run) return;
    try {
      if (action === 'pause') {
        const updated = await this.api('/api/run/pause', { method: 'POST' });
        if (updated?.run_id) this.state.run = updated;
        this.toast('Run paused.', 'info');
      } else if (action === 'resume') {
        const updated = await this.api('/api/run/resume', { method: 'POST' });
        if (updated?.run_id) this.state.run = updated;
        this.toast('Run resumed.', 'success');
      } else if (action === 'cancel') {
        const updated = await this.api('/api/run/cancel', { method: 'POST' });
        if (updated?.run_id) this.state.run = updated;
        this.toast('Cancelling safely…', 'warning');
      }
      this.updateTopbar();
      this.clarity.update(this.state.run, this.state.events);
      this.dashboard.update({ run: this.state.run, stats: this.state.stats, events: this.state.events });
    } catch (error) {
      this.toast(error.message, 'error');
    }
  }

  confirmCancel() {
    this.openGenericModal({
      title: 'Cancel this run?',
      body: 'The office will stop at the next safe checkpoint. Files already delivered stay in the output folder, and any partial raw download is kept.',
      confirmLabel: 'Cancel run',
      danger: true,
      onConfirm: () => this.controlRun('cancel'),
    });
  }

  handleDashboardControl(action) {
    if (action === 'download-all') {
      if (this.state.run?.run_id) window.location.href = `/api/export/${encodeURIComponent(this.state.run.run_id)}/zip`;
      return;
    }
    if (['pause', 'resume', 'cancel'].includes(action)) {
      if (action === 'cancel') this.confirmCancel();
      else this.controlRun(action);
    }
  }

  /* ---------------- realtime ---------------- */
  connectWebSocket() {
    if (this.state.replay) return;
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const url = `${protocol}//${location.host}/ws`;
    try {
      this.ws = new WebSocket(url);
    } catch (error) {
      this.scheduleReconnect();
      return;
    }
    this.ws.addEventListener('open', () => {
      this.state.connection = 'online';
      this.reconnectAttempts = 0;
    });
    this.ws.addEventListener('message', (message) => {
      try {
        const data = JSON.parse(message.data);
        if (data.type === 'snapshot') this.handleSnapshot(data.data, data.events || []);
        else this.handleEvent(data);
      } catch (error) {
        console.error('Bad event', error);
      }
    });
    this.ws.addEventListener('close', () => {
      this.state.connection = 'offline';
      this.updateConnectionHint();
      this.scheduleReconnect();
    });
    this.ws.addEventListener('error', () => {
      this.state.connection = 'offline';
    });
  }

  scheduleReconnect() {
    clearTimeout(this.wsRetry);
    this.reconnectAttempts += 1;
    const delay = Math.min(8000, 900 + this.reconnectAttempts * 700);
    this.wsRetry = setTimeout(() => this.connectWebSocket(), delay);
    this.updateConnectionHint();
  }

  handleSnapshot(run, events) {
    if (this.state.replay) return;
    const previousId = this.state.run?.run_id;
    this.state.run = run && run.run_id ? run : null;
    this.currentRunId = this.state.run?.run_id || null;
    this.state.events = (events || []).filter(Boolean).slice(-800);
    this.eventKeys = new Set(this.state.events.map((event) => this.eventKey(event)));
    if (this.state.run && this.state.run.run_id !== previousId) {
      this.dashboard.runId = null;
      this.dashboard.shellBuilt = false;
      this.clarity.lastEvent = null;
      this.office.setRun(this.state.run);
    } else if (this.state.run) {
      this.office.setRun(this.state.run);
    }
    this.updateTopbar();
    this.updateViewSwitchState();
    if (this.state.screen === 'run') {
      this.renderRunScreen(false);
      this.renderActivity(true);
    } else if (this.state.run && this.state.run.status === 'awaiting_human_login') {
      this.ensureHumanModal();
    }
    if (this.state.run?.awaiting_human || this.state.run?.mapping_request) this.ensureHumanModal();
    this.scheduleStatsRefresh();
  }

  handleEvent(event) {
    if (this.state.replay) return;
    if (!event || !event.type) return;
    if (this.state.run && event.run_id && event.run_id !== this.state.run.run_id) {
      this.refreshCurrentSnapshot();
      return;
    }
    if (!this.state.run) {
      this.refreshCurrentSnapshot();
      return;
    }
    const key = this.eventKey(event);
    if (this.eventKeys.has(key)) return;
    this.eventKeys.add(key);
    this.applyEventToRun(event);
    this.state.events.push(event);
    if (this.state.events.length > 800) this.state.events = this.state.events.slice(-650);
    try { this.office.applyEvent(event); } catch (error) { console.warn('Office event skipped', error); }
    this.dashboard.mount({ run: this.state.run, stats: this.state.stats, events: this.state.events, settings: this.state.settings });
    this.clarity.update(this.state.run, this.state.events);
    this.preview.update(this.state.run, this.state.run.preview);
    this.renderSplitActivity();
    if (!this.state.activityFilter || this.state.activityFilter === event.agent || this.state.activityFilter === event.to_agent) {
      this.appendActivityEvent(event);
    }
    this.updateTopbar();
    this.updateCanvasAlt();
    this.updateHumanModalState();
    this.scheduleStatsRefresh();
    if (event.type === 'file_ready') {
      this.toast(`${event.payload?.filename || 'A file'} is ready.`, 'success');
    }
    if (event.type === 'summary') {
      this.toast('Run summary ready. Open Results when you are ready.', 'success');
      this.refreshStats(true);
    }
    if (event.type === 'run_state' && ['completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(event.payload?.status || this.state.run.status)) {
      this.refreshStats(true);
    }
  }

  applyEventToRun(event) {
    const run = this.state.run;
    if (!run) return;
    if (event.type === 'step_changed') {
      run.step = event.step || run.step;
      run.step_name = event.step_name || run.step_name;
      run.current_company = event.company || run.current_company;
      const index = (run.companies || []).findIndex((company) => company.name === event.company);
      if (index >= 0) run.current_company_index = index + 1;
    } else if (event.type === 'agent_state' || event.type === 'agent_message') {
      if (event.agent) {
        const agent = run.agents?.[event.agent] || {};
        run.agents[event.agent] = { ...agent, state: event.state || agent.state, task: event.task || agent.task, detail: event.detail ?? agent.detail, progress: event.progress ?? agent.progress, last_event_at: event.ts };
      }
    } else if (event.type === 'run_state') {
      if (event.payload?.status) run.status = event.payload.status;
      if (event.task === 'Run paused') run.paused = true;
      if (event.task === 'Run resumed') run.paused = false;
    } else if (event.type === 'human_required') {
      run.awaiting_human = event.payload || { kind: 'login' };
      if (event.payload?.kind === 'mapping') run.mapping_request = event.payload;
    } else if (event.type === 'human_resolved') {
      run.awaiting_human = null;
      if (!run.mapping_request) run.mapping_request = null;
    } else if (event.type === 'company_progress' && event.payload?.company) {
      const updated = event.payload.company;
      const index = (run.companies || []).findIndex((company) => company.name === updated.name);
      if (index >= 0) run.companies[index] = { ...run.companies[index], ...updated };
    } else if (event.type === 'queue_update' && Array.isArray(event.payload?.companies)) {
      for (const info of event.payload.companies) {
        const company = (run.companies || []).find((c) => c.name === info.name);
        if (company) Object.assign(company, info);
      }
    } else if (event.type === 'file_ready') {
      if (event.payload?.filename) {
        const company = (run.companies || []).find((c) => c.name === event.company);
        if (company) company.output_name = event.payload.filename;
      }
    } else if (event.type === 'summary') {
      run.summary = event.payload || {};
    } else if (event.type === 'preview_updated') {
      run.preview = event.payload || {};
    } else if (event.type === 'warning') {
      if (event.detail && !(run.warnings || []).includes(event.detail)) (run.warnings ||= []).push(event.detail);
    } else if (event.type === 'error') {
      if (event.detail && !(run.errors || []).includes(event.detail)) (run.errors ||= []).push(event.detail);
    }
    if (event.type === 'handoff' && event.to_agent && run.agents?.[event.to_agent]) {
      run.agents[event.to_agent].state = 'walking';
      run.agents[event.to_agent].task = event.task || run.agents[event.to_agent].task;
    }
    if (event.agent && run.agents?.[event.agent] && event.state) {
      run.agents[event.agent].state = event.state;
      run.agents[event.agent].last_event_at = event.ts;
      if (event.task) run.agents[event.agent].task = event.task;
    }
  }

  eventKey(event) {
    return `${event.ts}|${event.type}|${event.agent}|${event.company}|${event.step}|${event.task}|${event.plain_english}`;
  }

  async refreshCurrentSnapshot() {
    try {
      const current = await this.api('/api/current');
      this.handleSnapshot(current, this.state.events);
    } catch { /* reconnect will retry */ }
  }

  async fetchRunEvents(runId) {
    try {
      const data = await this.api(`/api/runs/${encodeURIComponent(runId)}/events`);
      this.state.events = (data.events || []).slice(-800);
      this.eventKeys = new Set(this.state.events.map((event) => this.eventKey(event)));
      if (this.state.screen === 'run') this.renderActivity(true);
    } catch { /* no events yet */ }
  }

  scheduleStatsRefresh(delay = 350) {
    clearTimeout(this.statsTimer);
    this.statsTimer = setTimeout(() => this.refreshStats(), delay);
  }

  async refreshStats(force = false) {
    if (this.state.replay) return;
    const run = this.state.run;
    if (!run?.run_id) return;
    if (this.statsRequest) return;
    try {
      this.statsRequest = true;
      const stats = await this.api(`/api/stats/${encodeURIComponent(run.run_id)}`);
      if (this.state.run?.run_id !== run.run_id) return;
      this.state.stats = stats;
      if (this.state.screen === 'run') {
        this.dashboard.mount({ run: this.state.run, stats, events: this.state.events, settings: this.state.settings });
        this.clarity.update(this.state.run, this.state.events);
        this.preview.update(this.state.run, stats.preview || this.state.run.preview);
      }
      if (this.state.screen === 'results' && !this.state.historical) this.renderResults();
    } catch (error) {
      if (force) this.toast(`Could not refresh the dashboard: ${error.message}`, 'warning');
    } finally {
      this.statsRequest = false;
    }
  }

  startPolling() {
    if (this.pollTimer) clearInterval(this.pollTimer);
    this.pollTimer = setInterval(() => {
      if (!this.state.run || this.state.replay) return;
      const terminal = ['completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(this.state.run.status);
      if (!terminal) {
        this.refreshStats();
        this.updateElapsedLabels();
      }
    }, 2400);
  }

  updateElapsedLabels() {
    const run = this.state.run;
    if (!run?.started_at) return;
    const seconds = Math.max(0, (Date.now() - new Date(run.started_at).getTime()) / 1000);
    const elapsed = document.querySelector('[data-dash-elapsed]');
    if (elapsed && !this.state.stats) elapsed.textContent = formatDuration(seconds);
  }

  updateConnectionHint() {
    if (!this.state.connection || this.state.connection === 'online') {
      this.dom['sidebar-status-title']?.classList.remove('shimmer-text');
      return;
    }
    const title = this.dom['sidebar-status-title'];
    if (title && !this.state.run) {
      title.textContent = 'Reconnecting to the office';
      title.classList.add('shimmer-text');
    }
  }

  /* ---------------- top bar / nav ---------------- */
  updateTopbar() {
    const run = this.state.run;
    const status = run?.status || 'idle';
    const human = run?.awaiting_human;
    const replay = Boolean(this.state.replay);
    const pill = this.dom['status-pill'];
    if (pill) {
      let label = replay ? 'Replay' : human ? 'Needs you' : humanStatus(status);
      let cls = replay ? 'paused' : human ? 'waiting' : statusClass(status);
      if (this.state.connection === 'offline') { label = 'Reconnecting'; cls = 'warning'; }
      pill.className = `status-pill status-${cls}`;
      pill.innerHTML = this.state.connection === 'offline' ? '<span class="shimmer-text">Reconnecting</span>' : escapeHTML(label);
      pill.title = run ? `Run ${run.run_id} · ${replay ? 'replay' : humanStatus(status)}` : 'No active run';
    }
    const active = run && !replay && !['completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(status);
    if (this.dom['pause-btn']) this.dom['pause-btn'].hidden = !active || run.paused;
    if (this.dom['resume-btn']) this.dom['resume-btn'].hidden = !active || !run.paused;
    if (this.dom['cancel-btn']) this.dom['cancel-btn'].hidden = !active;
    this.updateSidebar();
    this.updateViewSwitchState();
    document.title = replay
      ? 'Replay · DTDC Office'
      : run
        ? `${human ? 'Your turn · ' : ''}${humanStatus(status)} · DTDC Office`
        : 'DTDC Office — consignment studio';
  }

  updateSidebar() {
    const run = this.state.run;
    const dot = this.dom['sidebar-status-dot'];
    const title = this.dom['sidebar-status-title'];
    const text = this.dom['sidebar-status-text'];
    if (!run) {
      dot.className = 'sidebar-note-dot';
      title.textContent = 'The office is quiet';
      text.textContent = 'Paste consignments to wake it up.';
      return;
    }
    const human = run.awaiting_human;
    const cls = human ? 'warning' : statusClass(run.status);
    dot.className = `sidebar-note-dot ${cls === 'working' ? 'live' : cls}`;
    title.textContent = human ? 'The office needs you' : humanStatus(run.status);
    text.textContent = human
      ? (run.awaiting_human?.kind === 'login' ? 'Finish ADFS/MFA in the browser.' : 'Open the office to respond.')
      : `${run.companies?.length || 0} companies · ${run.current_company || run.step_name || 'ready'}`;
  }

  updateViewSwitchState() {
    if (!this.switcher) return;
    this.switcher.setEnabled(Boolean(this.state.run));
    this.switcher.setAttention(Boolean(this.state.run?.awaiting_human || this.state.run?.mapping_request));
  }

  handleViewChange(view, { initial = false, persist = true } = {}) {
    if (!this.state.run) {
      this.state.view = view;
      return;
    }
    this.state.view = view;
    this.applyViewLayout();
    if (persist && !initial) {
      this.saveUiState({ last_view: view });
      try { localStorage.setItem('dtdc.view', view); } catch { /* private mode */ }
    }
    if (!initial && this.state.screen !== 'run') {
      this.showScreen('run');
      this.renderRunScreen(false);
    }
  }

  applyViewLayout(initial = false) {
    const view = this.state.view;
    document.body.dataset.view = view;
    document.querySelectorAll('.view-panel').forEach((panel) => panel.classList.remove('is-active'));
    const active = view === 'office' ? this.dom['view-office'] : view === 'dashboard' ? this.dom['view-dashboard'] : this.dom['view-split'];
    active?.classList.add('is-active');
    if (this.dom['activity-panel']) {
      const showActivity = view === 'office';
      this.dom['activity-panel'].hidden = !showActivity;
      this.dom['activity-panel'].classList.toggle('is-collapsed', this.state.activityCollapsed);
    }
    if (this.dom['view-split']) {
      this.dom['split-left'].style.flexBasis = `${this.state.splitWidth}%`;
    }
    if (view === 'office' || view === 'split') {
      const host = view === 'office' ? this.dom['office-host-office'] : this.dom['office-host-split'];
      requestAnimationFrame(() => { if (host) this.office.attach(host); });
    }
    if (view === 'split') {
      this.dashboard.renderCompact({ run: this.state.run, stats: this.state.stats, events: this.state.events });
      this.renderSplitActivity();
    }
    this.updateViewSwitchState();
  }

  toggleActivity(forceCollapsed = null) {
    this.state.activityCollapsed = forceCollapsed === null ? !this.state.activityCollapsed : Boolean(forceCollapsed);
    this.dom['activity-panel']?.classList.toggle('is-collapsed', this.state.activityCollapsed);
    try { localStorage.setItem('dtdc.activityCollapsed', this.state.activityCollapsed ? '1' : '0'); } catch { /* ignore */ }
    this.saveUiState({ activity_collapsed: this.state.activityCollapsed });
    requestAnimationFrame(() => this.office?.attach(this.dom['office-host-office']));
  }

  toggleMobileNav(open) {
    this.dom['sidebar']?.classList.toggle('is-open', Boolean(open));
    if (this.dom['mobile-backdrop']) this.dom['mobile-backdrop'].hidden = !open;
    this.dom['mobile-menu']?.setAttribute('aria-expanded', String(Boolean(open)));
  }

  cycleTheme() {
    const order = ['light', 'dark', 'system'];
    const current = this.state.theme || 'system';
    const next = order[(order.indexOf(current) + 1) % order.length];
    this.applyTheme(next, true);
    this.toast(`Theme: ${next}.`, 'info');
  }

  applyTheme(theme, persist = true) {
    this.state.theme = theme;
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem('dtdc.theme', theme); } catch { /* ignore */ }
    const label = theme === 'system' ? 'Follow system theme' : `Switch theme (current: ${theme})`;
    for (const id of ['theme-btn', 'theme-btn-side']) {
      const button = document.getElementById(id);
      if (button) {
        button.textContent = theme === 'dark' ? '☾' : theme === 'light' ? '☀' : '◐';
        button.title = label;
        button.setAttribute('aria-label', label);
      }
    }
    if (persist) this.saveUiState({ theme });
  }

  applyMotion(mode, persist = true) {
    this.state.motion = mode;
    document.documentElement.dataset.motion = mode;
    try { localStorage.setItem('dtdc.motion', mode); } catch { /* ignore */ }
    if (persist) this.saveUiState({ motion: mode });
  }

  saveUiState(patch) {
    this.state.uiState = { ...(this.state.uiState || {}), ...(patch || {}) };
    this._saveUi();
  }

  async persistUiState() {
    try {
      await this.api('/api/ui-state', { method: 'PUT', body: this.state.uiState });
    } catch { /* offline is fine; local storage still has the preference */ }
  }

  /* ---------------- run screen ---------------- */
  renderRunScreen(refreshAll = false) {
    if (!this.state.run) return;
    this.showScreen('run');
    const run = this.state.run;
    if (refreshAll) {
      this.dashboard.runId = null;
      this.dashboard.shellBuilt = false;
    }
    this.clarity.setStepRailData(this.state.stepRail);
    this.clarity.update(run, this.state.events);
    this.applyViewLayout(true);
    this.dashboard.mount({ run, stats: this.state.stats, events: this.state.events, settings: this.state.settings });
    this.preview.update(run, run.preview || this.state.stats?.preview);
    this.renderSplitActivity();
    this.office.setRun(run);
    for (const event of this.state.events.slice(-45)) {
      try { this.office.applyEvent(event); } catch (error) { console.warn('Office event skipped', error); }
    }
    this.renderActivity(refreshAll || !this.feedRendered.size);
    this.updateTopbar();
    this.updateReplayBar();
    this.updateCanvasAlt();
    const replay = Boolean(this.state.replay);
    this.dom['replay-bar'].hidden = !replay;
    this.dom['view-office'].classList.toggle('is-replay', replay);
    this.dom['view-switcher'].classList.toggle('is-replay', replay);
    if (this.dom['live-preview-office']) this.dom['live-preview-office'].hidden = replay;
    if (this.dom['live-preview-split']) this.dom['live-preview-split'].hidden = replay;
    if (run.awaiting_human || run.mapping_request) this.ensureHumanModal();
  }

  updateReplayBar() {
    const bar = this.dom['replay-bar'];
    if (!bar) return;
    if (!this.state.replay) { bar.hidden = true; return; }
    bar.hidden = false;
    const percent = this.state.replay.events.length ? Math.round((this.replayIndex / this.state.replay.events.length) * 100) : 0;
    this.dom['replay-progress'].textContent = `${Math.min(100, percent)}%`;
    bar.querySelectorAll('[data-replay-speed]').forEach((button) => {
      button.classList.toggle('is-active', Number(button.dataset.replaySpeed) === this.state.replay.speed);
    });
  }

  updateCanvasAlt() {
    const el = this.dom['canvas-alt'];
    if (!el) return;
    const run = this.state.run;
    if (!run) { el.textContent = 'The office is idle.'; return; }
    const parts = (run.companies || []).length
      ? Object.entries(run.agents || {}).map(([id, a]) => `${a.name || ALL_AGENT_NAMES[id] || id}: ${humanStatus(a.state)}, ${a.task || 'waiting'}.`)
      : [];
    el.textContent = `Pixel office. ${parts.join(' ')}`;
  }

  renderSplitActivity() {
    const root = this.dom['split-activity'];
    if (!root) return;
    const events = this.filteredFeedEvents().slice(-6).reverse();
    root.innerHTML = `<div class="split-activity-head"><span class="eyebrow">Latest activity</span><span class="muted">${this.state.events.length} events</span></div>
      ${events.length ? `<div class="split-activity-list">${events.map((event) => {
        const agent = event.agent || event.to_agent || 'manager';
        return `<div class="split-event" data-level="${event.type === 'error' ? 'error' : event.type === 'warning' ? 'warning' : 'info'}">
          <canvas width="18" height="18" data-split-avatar="${escapeHTML(agent)}" aria-hidden="true"></canvas>
          <span class="split-event-body"><strong>${escapeHTML(ALL_AGENT_NAMES[agent] || agent)}</strong><span>${escapeHTML(timeAgo(event.ts))}</span><p>${escapeHTML(truncate(event.plain_english || event.task || event.detail || '', 150))}</p></span>
        </div>`;
      }).join('')}</div>` : '<div class="split-activity-empty">The next event will appear here.</div>'}`;
    root.querySelectorAll('[data-split-avatar]').forEach((canvas) => drawAgentPortrait(canvas, canvas.dataset.splitAvatar, 18));
  }

  onStageClick(stage, step) {
    const feed = this.dom['activity-feed'];
    if (!feed) return;
    const event = [...this.state.events].reverse().find((item) => Number(item.step) === step);
    if (!event) return;
    const target = [...feed.querySelectorAll('[data-event-key]')].find((el) => el.dataset.eventKey === this.eventKey(event));
    target?.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'center' });
    target?.classList.add('row-active');
    setTimeout(() => target?.classList.remove('row-active'), 1200);
  }

  filterActivityByAgent(agentId) {
    this.state.activityFilter = agentId || null;
    this.renderActivity(true);
    if (agentId) {
      this.dom['activity-panel']?.classList.remove('is-collapsed');
      this.state.activityCollapsed = false;
      this.dom['activity-filter'].hidden = false;
      this.dom['activity-filter-label'].textContent = `Showing ${ALL_AGENT_NAMES[agentId] || agentId}`;
      this.dom['activity-panel']?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } else {
      this.dom['activity-filter'].hidden = true;
    }
  }

  focusRoom(roomId) {
    const room = this.office.roomInfo(roomId);
    if (!room) return;
    this.toast(`${room.label} · ${ALL_AGENT_NAMES[room.agent] || 'Office'} works here.`, 'info');
  }

  showOfficeTooltip(agent, room, event) {
    const tip = this.dom['office-tooltip'];
    if (!tip) return;
    if (!agent && !room) { tip.hidden = true; return; }
    if (agent) {
      const info = this.state.run?.agents?.[agent.id] || {};
      const events = (this.state.events || []).filter((e) => e.agent === agent.id).slice(-3).reverse();
      tip.innerHTML = `<strong>${escapeHTML(agent.name)}</strong><div class="tip-task">${escapeHTML(info.task || agent.lastEvent || 'Waiting')}</div><div class="tip-events">${events.map((e) => `<div>${escapeHTML(clockTime(e.ts))} · ${escapeHTML(truncate(e.plain_english || e.task || '', 70))}</div>`).join('') || 'No events yet.'}</div>`;
    } else {
      tip.innerHTML = `<strong>${escapeHTML(room.label)}</strong><div class="tip-task">${escapeHTML(ALL_AGENT_NAMES[room.agent] || '')}</div><div class="tip-events">Click to zoom in. Click again to reset.</div>`;
    }
    tip.hidden = false;
    const x = Math.min(window.innerWidth - 255, event.clientX + 14);
    const y = Math.min(window.innerHeight - 120, event.clientY + 12);
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
  }

  /* ---------------- activity feed ---------------- */
  renderActivity(rebuild = false) {
    const feed = this.dom['activity-feed'];
    if (!feed) return;
    if (rebuild) {
      feed.innerHTML = '';
      this.feedRendered.clear();
      const events = this.filteredFeedEvents().slice(-120);
      if (!events.length) {
        feed.innerHTML = '<div class="feed-empty">The office is quiet.<br>Start a run to see each agent’s work.</div>';
      } else {
        for (const event of events) this.appendActivityEvent(event, false);
      }
    } else {
      const events = this.filteredFeedEvents();
      for (const event of events) {
        if (!this.feedRendered.has(this.eventKey(event))) this.appendActivityEvent(event, true);
      }
    }
    const count = document.querySelectorAll('#activity-feed .feed-item').length;
    if (this.dom['activity-count']) this.dom['activity-count'].textContent = count ? `${count} event${count === 1 ? '' : 's'}` : 'Waiting for the run';
    this.dom['activity-filter'].hidden = !this.state.activityFilter;
    if (this.state.activityFilter) this.dom['activity-filter-label'].textContent = `Showing ${ALL_AGENT_NAMES[this.state.activityFilter] || this.state.activityFilter}`;
    if (this.autoScrollFeed) feed.scrollTop = feed.scrollHeight;
  }

  filteredFeedEvents() {
    return (this.state.events || []).filter((event) => {
      if (['preview_updated', 'queue_update', 'eta_update'].includes(event.type)) return false;
      if (this.state.activityFilter && event.agent !== this.state.activityFilter && event.to_agent !== this.state.activityFilter) return false;
      return true;
    });
  }

  appendActivityEvent(event, animate = true) {
    const feed = this.dom['activity-feed'];
    if (!feed) return;
    const key = this.eventKey(event);
    if (this.feedRendered.has(key)) return;
    this.feedRendered.add(key);
    feed.querySelector('.feed-empty')?.remove();
    const item = document.createElement('div');
    const level = event.type === 'error' ? 'error' : ['warning', 'human_required'].includes(event.type) ? 'warning' : 'info';
    item.className = 'feed-item';
    item.dataset.level = level;
    item.dataset.eventKey = key;
    const avatarId = event.agent || event.to_agent || 'manager';
    const text = event.plain_english || event.task || event.detail || event.type;
    item.innerHTML = `<span class="feed-avatar"><canvas width="22" height="22" aria-hidden="true"></canvas></span><span class="feed-body"><span class="feed-meta"><strong>${escapeHTML(ALL_AGENT_NAMES[avatarId] || avatarId)}</strong><span>${escapeHTML(timeAgo(event.ts))}</span>${event.company ? `<span>· ${escapeHTML(truncate(event.company, 22))}</span>` : ''}</span><span class="feed-text"></span></span>`;
    drawAgentPortrait(item.querySelector('canvas'), avatarId, 22);
    feed.appendChild(item);
    this.feedLive.textContent = `${ALL_AGENT_NAMES[avatarId] || avatarId}: ${text}`;
    const textEl = item.querySelector('.feed-text');
    if (animate && !prefersReducedMotion()) this.streamWords(textEl, String(text));
    else textEl.textContent = String(text);
    while (feed.children.length > 220) feed.removeChild(feed.firstElementChild);
    this.updateActivityCount();
    if (this.autoScrollFeed && animate) {
      requestAnimationFrame(() => { feed.scrollTop = feed.scrollHeight; });
    }
  }

  updateActivityCount() {
    const count = this.dom['activity-feed']?.querySelectorAll('.feed-item').length || 0;
    if (this.dom['activity-count']) {
      this.dom['activity-count'].textContent = count ? `${count} event${count === 1 ? '' : 's'}` : 'Waiting for the run';
    }
  }

  streamWords(element, text) {
    if (!element) return;
    if (prefersReducedMotion()) { element.textContent = text; return; }
    element.classList.add('typing');
    const words = String(text).split(/\s+/);
    let index = 0;
    element.textContent = '';
    const timer = setInterval(() => {
      if (!element.isConnected || index >= words.length) {
        element.classList.remove('typing');
        clearInterval(timer);
        return;
      }
      element.textContent += `${index ? ' ' : ''}${words[index]}`;
      index += 1;
    }, 25);
    setTimeout(() => { element.classList.remove('typing'); clearInterval(timer); element.textContent = text; }, Math.min(6000, words.length * 26 + 600));
  }

  /* ---------------- human modal + mapping ---------------- */
  ensureHumanModal() {
    const run = this.state.run;
    if (!run) return;
    if (run.mapping_request) {
      if (this.state.modalType !== 'mapping') this.openMappingModal(run.mapping_request);
      return;
    }
    if (run.awaiting_human) {
      if (this.state.modalType !== 'human') this.openHumanModal(run.awaiting_human);
      return;
    }
    if (['human', 'mapping'].includes(this.state.modalType)) this.closeModal();
  }

  updateHumanModalState() {
    const run = this.state.run;
    if (!run) return;
    if (run.mapping_request) this.ensureHumanModal();
    else if (run.awaiting_human) this.ensureHumanModal();
    else if (['human', 'mapping'].includes(this.state.modalType)) this.closeModal();
  }

  openHumanModal(request) {
    if (this.state.modalType === 'human' && document.querySelector('[data-human-modal]')) {
      const timer = document.querySelector('[data-human-timer]');
      if (timer) timer.textContent = this.humanTimerText(request);
      return;
    }
    this.closeModal();
    this.state.modalType = 'human';
    const kind = request.kind || 'login';
    const title = request.title || (kind === 'login' ? 'Your turn to log in' : 'The office needs you');
    const message = request.message || (kind === 'login'
      ? 'Please complete ADFS and MFA in the browser window. This office never reads or stores your password.'
      : 'Open the browser and finish the step, then continue.');
    const modal = document.createElement('div');
    modal.className = 'modal-backdrop';
    modal.innerHTML = `<div class="modal" data-human-modal role="dialog" aria-modal="true" aria-labelledby="human-title" aria-describedby="human-desc" tabindex="-1">
      <div class="modal-head"><div class="modal-icon">${kind === 'login' ? '◈' : kind === 'browser_closed' ? '▣' : '!'}</div><div><h2 id="human-title">${escapeHTML(title)}</h2><p>${escapeHTML(message)}</p></div></div>
      <div class="human-ring-wrap"><div class="human-ring"><span>${kind === 'login' ? '◈' : '!'}</span></div><div class="human-explain"><p>${escapeHTML(kind === 'login' ? 'The Gatekeeper is watching for the dashboard. The office resumes automatically when ADFS is complete.' : 'This run is paused at a human step. Nothing is lost.')}</p><div class="human-timer" data-human-timer>${escapeHTML(this.humanTimerText(request))}</div></div></div>
      <div class="human-callout">${escapeHTML(kind === 'login' ? 'MFA is never automated. If the browser window asks you to choose an account, use your own DTDC organization account.' : 'Use the open browser window, then click the button below.')}</div>
      <div class="modal-actions"><button class="btn btn-ghost" data-human-cancel type="button">Cancel run</button><button class="btn btn-primary" data-human-continue type="button">${kind === 'login' ? 'I finished logging in' : 'Continue'}</button></div>
    </div>`;
    this.mountModal(modal, { escapable: false });
    modal.querySelector('[data-human-continue]')?.addEventListener('click', () => this.continueHuman(modal));
    modal.querySelector('[data-human-cancel]')?.addEventListener('click', () => this.confirmCancel());
    clearInterval(this.humanTimer);
    this.humanTimer = setInterval(() => {
      const timer = modal.querySelector('[data-human-timer]');
      if (timer) timer.textContent = this.humanTimerText(request);
    }, 1000);
  }

  humanTimerText(request) {
    if (!request?.started_at) return 'Waiting for you';
    const elapsed = Math.max(0, Math.floor((Date.now() - new Date(request.started_at).getTime()) / 1000));
    const timeout = Number(request.timeout_seconds) || 600;
    const remaining = Math.max(0, timeout - elapsed);
    return `${Math.floor(elapsed / 60)}m ${String(elapsed % 60).padStart(2, '0')}s elapsed · ${Math.floor(remaining / 60)}m ${String(remaining % 60).padStart(2, '0')}s remaining`;
  }

  async continueHuman(modal) {
    const button = modal?.querySelector('[data-human-continue]');
    if (button) {
      button.disabled = true;
      button.innerHTML = '<span class="spark-thinking">Checking</span>';
    }
    try {
      await this.api('/api/human/continue', { method: 'POST' });
      this.toast('Checking the browser for the dashboard…', 'info');
      setTimeout(() => {
        if (this.state.modalType === 'human' && this.state.run?.awaiting_human) {
          if (button) {
            button.disabled = false;
            button.textContent = this.state.run?.awaiting_human?.kind === 'login' ? 'I finished logging in' : 'Continue';
          }
        }
      }, 4000);
    } catch (error) {
      this.toast(error.message, 'error');
      if (button) { button.disabled = false; button.textContent = 'I finished logging in'; }
    }
  }

  openMappingModal(request) {
    if (this.state.modalType === 'mapping' && document.querySelector('[data-mapping-modal]')) return;
    this.closeModal();
    this.state.modalType = 'mapping';
    const rawHeaders = request.raw_headers || [];
    const proposed = request.proposed || {};
    const previewRows = request.preview_rows || [];
    const targets = this.state.requiredColumns?.length ? this.state.requiredColumns.filter((c) => REQUIRED_SOURCES.includes(c)) : REQUIRED_SOURCES;
    const headerSet = previewRows.length ? null : null;
    const rows = rawHeaders.map((header) => `<div class="mapping-row"><label>${escapeHTML(header)}</label><select data-mapping-header="${escapeHTML(header)}"><option value="">— not used —</option>${targets.map((target) => `<option value="${escapeHTML(target)}" ${proposed[header] === target ? 'selected' : ''}>${escapeHTML(target)}</option>`).join('')}</select></div>`).join('');
    const preview = previewRows.length ? `<div class="preview-table-wrap"><table class="preview-table"><thead><tr>${rawHeaders.map((h) => `<th scope="col">${escapeHTML(h)}</th>`).join('')}</tr></thead><tbody>${previewRows.slice(0, 5).map((row) => `<tr>${rawHeaders.map((_, i) => `<td>${escapeHTML(row[i] ?? '')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : '';
    const modal = document.createElement('div');
    modal.className = 'modal-backdrop';
    modal.innerHTML = `<div class="modal wide" data-mapping-modal role="dialog" aria-modal="true" aria-labelledby="mapping-title" tabindex="-1">
      <div class="modal-head"><div class="modal-icon">⇄</div><div><h2 id="mapping-title">Confirm the DTDC columns</h2><p>The first real download needs a one-time column match. Your answer is remembered in <code>config.yaml</code>.</p></div></div>
      <div class="mapping-grid"><div class="mapping-header">Downloaded column</div><div class="mapping-header">Use it for</div>${rows}</div>
      ${request.missing?.length ? `<p class="mapping-note">Missing output columns: ${escapeHTML(request.missing.join(', '))}. Map a source for each.</p>` : ''}
      ${request.ambiguous?.length ? `<p class="mapping-note">${escapeHTML(request.ambiguous.map((a) => a.reason).join(' '))}</p>` : ''}
      ${preview}
      <div class="modal-actions"><button class="btn btn-ghost" data-mapping-cancel type="button">Cancel run</button><button class="btn btn-primary" data-mapping-confirm type="button">Confirm mapping</button></div>
    </div>`;
    this.mountModal(modal, { escapable: false });
    modal.querySelector('[data-mapping-cancel]')?.addEventListener('click', () => this.confirmCancel());
    modal.querySelector('[data-mapping-confirm]')?.addEventListener('click', () => this.confirmMapping(modal));
  }

  async confirmMapping(modal) {
    const mapping = {};
    const seen = new Set();
    let duplicate = false;
    modal.querySelectorAll('[data-mapping-header]').forEach((select) => {
      const target = select.value;
      if (target) {
        if (seen.has(target)) duplicate = true;
        seen.add(target);
        mapping[select.dataset.mappingHeader] = target;
      }
    });
    const missing = REQUIRED_SOURCES.filter((target) => ![...Object.values(mapping)].includes(target));
    if (missing.length) {
      this.toast(`Map a source for: ${missing.join(', ')}`, 'warning');
      return;
    }
    if (duplicate) {
      this.toast('One source column is mapped twice. Each output column needs exactly one source.', 'warning');
      return;
    }
    const button = modal.querySelector('[data-mapping-confirm]');
    button.disabled = true;
    button.innerHTML = '<span class="spark-thinking">Remembering</span>';
    try {
      await this.api('/api/mapping/confirm', { method: 'POST', body: { mapping } });
      this.state.run.mapping_request = null;
      this.state.run.awaiting_human = null;
      this.closeModal();
      this.toast('Column mapping confirmed and remembered.', 'success');
      this.refreshStats(true);
    } catch (error) {
      this.toast(error.message, 'error');
      button.disabled = false;
      button.textContent = 'Confirm mapping';
    }
  }

  mountModal(content, { escapable = true } = {}) {
    this.closeModal();
    this.dom['modal-root'].innerHTML = '';
    this.dom['modal-root'].appendChild(content);
    document.body.classList.add('modal-open');
    this.previousFocus = document.activeElement;
    const dialog = content.querySelector('.modal');
    setTimeout(() => dialog?.focus(), 30);
    this.modalKeyHandler = (event) => {
      if (event.key === 'Tab') {
        const focusables = [...dialog.querySelectorAll('button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled])')].filter((el) => el.offsetParent !== null);
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }
      if (event.key === 'Escape' && escapable) {
        event.preventDefault();
        this.closeModal();
      }
    };
    document.addEventListener('keydown', this.modalKeyHandler);
    if (escapable) {
      content.addEventListener('click', (event) => {
        if (event.target === content) this.closeModal();
      });
    }
  }

  closeModal() {
    clearInterval(this.humanTimer);
    if (this.modalKeyHandler) document.removeEventListener('keydown', this.modalKeyHandler);
    this.modalKeyHandler = null;
    if (this.dom['modal-root']) this.dom['modal-root'].innerHTML = '';
    document.body.classList.remove('modal-open');
    this.state.modalType = null;
    this.previousFocus?.focus?.();
  }

  openGenericModal({ title, body, confirmLabel = 'Confirm', danger = false, onConfirm, onCancel }) {
    const modal = document.createElement('div');
    modal.className = 'modal-backdrop';
    modal.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="generic-modal-title"><div class="modal-head"><div><h2 id="generic-modal-title">${escapeHTML(title)}</h2><p>${escapeHTML(body)}</p></div></div><div class="modal-actions"><button class="btn btn-ghost" data-close type="button">Keep going</button><button class="btn ${danger ? 'btn-primary' : 'btn-primary'}" data-confirm type="button">${escapeHTML(confirmLabel)}</button></div></div>`;
    this.mountModal(modal, { escapable: false });
    modal.querySelector('[data-close]')?.addEventListener('click', () => {
      this.closeModal();
      onCancel?.();
      this.ensureHumanModal();
    });
    modal.querySelector('[data-confirm]')?.addEventListener('click', () => {
      this.closeModal();
      onConfirm?.();
    });
  }

  /* ---------------- results / history ---------------- */
  openResultsScreen() {
    if (!this.state.run) { this.toast('There is no run to show yet.', 'warning'); return; }
    this.state.historical = false;
    this.state.resultRun = null;
    this.state.resultStats = null;
    this.showScreen('results');
    this.renderResults();
    if (!this.state.stats) this.refreshStats(true);
  }

  async openHistoricalRun(runId) {
    if (this.state.run && !['completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(this.state.run.status)) {
      this.toast('Finish or cancel the live run before opening history.', 'warning');
      return;
    }
    try {
      const [run, stats] = await Promise.all([
        this.api(`/api/runs/${encodeURIComponent(runId)}`),
        this.api(`/api/stats/${encodeURIComponent(runId)}`),
      ]);
      this.state.historical = true;
      this.state.resultRun = run;
      this.state.resultStats = stats;
      this.showScreen('results');
      this.renderResults();
    } catch (error) {
      this.toast(error.message, 'error');
    }
  }

  renderResults() {
    const wrap = this.dom['results-wrap'];
    if (!wrap) return;
    const run = this.state.historical ? this.state.resultRun : this.state.run;
    const stats = this.state.historical ? this.state.resultStats : this.state.stats;
    if (!run) return;
    const companies = stats?.companies || run.companies || [];
    const files = stats?.files || companies.filter((c) => c.file_name).map((c) => ({ name: c.file_name, company: c.name, rows: c.rows, size: c.file_size, inspection_passed: c.inspection_passed }));
    const done = companies.filter((c) => ['done', 'done_with_warnings'].includes(c.status)).length;
    const warnings = companies.filter((c) => c.status === 'done_with_warnings').length;
    const failed = companies.filter((c) => c.status === 'failed').length;
    const dockets = stats?.kpis?.dockets?.total ?? (run.companies || []).reduce((sum, c) => sum + (c.dockets?.length || 0), 0);
    const found = stats?.kpis?.found?.count ?? companies.reduce((sum, c) => sum + (c.found || 0), 0);
    const missing = stats?.kpis?.found?.missing ?? companies.reduce((sum, c) => sum + (c.missing || 0), 0);
    const duration = stats?.elapsed || run.summary?.duration || '—';
    const isCurrent = this.state.run?.run_id === run.run_id && !this.state.historical;
    const timeline = stats?.charts?.timeline || [];
    const resultCards = companies.map((company, index) => {
      const file = files.find((f) => f.company === company.name) || (company.file_name ? { name: company.file_name, rows: company.rows, size: company.file_size, inspection_passed: company.inspection_passed } : null);
      const passed = company.inspection_passed ?? company.inspection?.passed;
      return `<article class="result-card" style="--i:${index}">
        <span class="file-glyph">XLS</span>
        <div class="result-card-main"><strong>${escapeHTML(company.name)}</strong><span>${company.found ?? 0} found${company.missing ? ` · ${company.missing} missing` : ''}${file ? ` · ${file.rows || 0} rows · ${formatBytes(file.size || 0)}` : ' · file not ready'}</span></div>
        <span class="chip ${passed === true ? 'chip-success' : passed === false ? 'chip-warning' : 'chip-danger'}"><span class="chip-dot"></span>${passed === true ? 'QA passed' : passed === false ? 'Review QA' : 'No file'}</span>
        <div class="result-card-actions">${file ? `<a class="btn btn-primary btn-compact" href="${downloadUrl(run.run_id, file.name)}" download>Download</a>` : ''}<button class="btn btn-ghost btn-compact" type="button" data-company-detail="${escapeHTML(company.name)}">Details</button></div>
      </article>
      <details class="result-details"><summary>What happened for ${escapeHTML(company.name)}</summary><div class="mini-timeline">${(timeline.find((t) => t.company === company.name)?.segments || []).map((s) => `<span>${s.step}. ${escapeHTML(s.step_name)} · ${formatDuration(s.seconds || 0)}</span>`).join('') || '<span>No timeline recorded.</span>'}${company.error ? `<span style="color:var(--danger)">${escapeHTML(company.error)}</span>` : ''}</div></details>`;
    }).join('');
    const resultCardsCombined = companies.map((company, index) => {
      const file = files.find((f) => f.company === company.name) || (company.file_name ? { name: company.file_name, rows: company.rows, size: company.file_size, inspection_passed: company.inspection_passed } : null);
      const passed = company.inspection_passed ?? company.inspection?.passed;
      return `<div class="result-group"><article class="result-card" style="--i:${index}">
        <span class="file-glyph">${file ? 'XLS' : '—'}</span>
        <div class="result-card-main"><strong>${escapeHTML(company.name)}</strong><span>${company.found ?? 0} found${company.missing ? ` · ${company.missing} missing` : ''}${file ? ` · ${file.rows || 0} rows · ${formatBytes(file.size || 0)}` : ' · file not ready'}</span></div>
        <span class="chip ${passed === true ? 'chip-success' : passed === false ? 'chip-warning' : 'chip-danger'}"><span class="chip-dot"></span>${passed === true ? 'QA passed' : passed === false ? 'Review QA' : 'No file'}</span>
        <div class="result-card-actions">${file ? `<a class="btn btn-primary btn-compact" href="${downloadUrl(run.run_id, file.name)}" download>Download</a>` : ''}<button class="btn btn-ghost btn-compact" type="button" data-company-detail="${escapeHTML(company.name)}">Details</button></div>
      </article><details class="result-details"><summary>What happened for ${escapeHTML(company.name)}</summary><div class="mini-timeline">${(timeline.find((t) => t.company === company.name)?.segments || []).map((s) => `<span>${s.step}. ${escapeHTML(s.step_name)} · ${formatDuration(s.seconds || 0)}</span>`).join('') || '<span>No timeline recorded.</span>'}${company.error ? `<span style="color:var(--danger)">${escapeHTML(company.error)}</span>` : ''}</div></details></div>`;
    }).join('');
    const status = run.status;
    const title = status === 'completed' ? 'All done.' : status === 'completed_with_warnings' ? 'Done, with a few notes.' : status === 'cancelled' ? 'Run cancelled.' : 'The run needs attention.';
    const subtitle = status === 'completed'
      ? `${done} of ${companies.length} companies delivered. Every workbook passed the Inspector.`
      : status === 'completed_with_warnings'
        ? `${done} of ${companies.length} companies delivered. ${warnings} warning${warnings === 1 ? '' : 's'}${failed ? ` and ${failed} failed` : ''} are listed below.`
        : status === 'cancelled' ? 'Completed files are still available. Partial work is labelled clearly.'
          : 'The report has the exact reason and screenshots.';
    wrap.innerHTML = `
      <div class="results-hero card">
        <span class="completion-mark">${status === 'completed' ? '✓' : status === 'cancelled' ? '×' : '!'}</span>
        <div><span class="eyebrow">${this.state.historical ? 'Past run' : 'Run complete'}</span><h1>${escapeHTML(title)}</h1><p>${escapeHTML(subtitle)}</p></div>
        <div class="results-actions">
          <button class="btn btn-secondary btn-compact" type="button" data-results-home>New run</button>
          ${isCurrent ? '<button class="btn btn-secondary btn-compact" type="button" data-results-dashboard>Open dashboard</button>' : '<button class="btn btn-secondary btn-compact" type="button" data-results-history>History</button>'}
          <button class="btn btn-ghost btn-compact" type="button" data-results-office>Watch office</button>
          <button class="btn btn-primary btn-compact" type="button" data-results-replay>Replay in office</button>
        </div>
      </div>
      <div class="result-summary-grid">
        <div class="result-stat"><span>Companies</span><strong>${done} / ${companies.length}</strong></div>
        <div class="result-stat"><span>Unique dockets</span><strong>${dockets}</strong></div>
        <div class="result-stat"><span>Found</span><strong>${found}</strong></div>
        <div class="result-stat"><span>Missing</span><strong>${missing}</strong></div>
        <div class="result-stat"><span>Warnings</span><strong>${warnings}</strong></div>
        <div class="result-stat"><span>Duration</span><strong>${escapeHTML(duration)}</strong></div>
      </div>
      <div class="result-cards">${resultCardsCombined || '<div class="dash-empty"><strong>No companies</strong></div>'}</div>
      <div class="results-footer">
        <div class="btn-group">
          <button class="btn btn-secondary" type="button" data-results-report>Download report (.md)</button>
          <button class="btn btn-secondary" type="button" data-results-summary>Download summary (.xlsx)</button>
          <button class="btn btn-primary" type="button" data-results-zip>Download all (ZIP)</button>
          <button class="btn btn-ghost" type="button" data-open-folder>Open output folder</button>
        </div>
        <span class="muted">Files live in <code>${escapeHTML(run.output_dir || 'runs/')}</code></span>
      </div>`;
    wrap.querySelector('[data-results-home]')?.addEventListener('click', () => this.navigate('home'));
    wrap.querySelector('[data-results-dashboard]')?.addEventListener('click', () => {
      this.switcher.setView('dashboard');
    });
    wrap.querySelector('[data-results-history]')?.addEventListener('click', () => this.navigate('history'));
    wrap.querySelector('[data-results-office]')?.addEventListener('click', () => {
      this.switcher.setView('office');
    });
    wrap.querySelectorAll('[data-company-detail]').forEach((button) => button.addEventListener('click', () => this.openCompanyDrawer(button.dataset.companyDetail)));
    wrap.querySelector('[data-results-replay]')?.addEventListener('click', () => this.startReplay(run.run_id, run, stats));
    wrap.querySelector('[data-results-report]')?.addEventListener('click', () => { window.location.href = `/api/export/${encodeURIComponent(run.run_id)}/report`; });
    wrap.querySelector('[data-results-summary]')?.addEventListener('click', () => { window.location.href = `/api/export/${encodeURIComponent(run.run_id)}/summary`; });
    wrap.querySelector('[data-results-zip]')?.addEventListener('click', () => { window.location.href = `/api/export/${encodeURIComponent(run.run_id)}/zip`; });
    wrap.querySelector('[data-open-folder]')?.addEventListener('click', () => this.openOutputFolder(run.run_id));
  }

  async openOutputFolder(runId = null) {
    const id = runId || this.state.run?.run_id;
    if (!id) return;
    try {
      const result = await this.api('/api/open-folder', { method: 'POST', body: { run_id: id } });
      this.toast(`Opened ${result.path}`, 'success');
    } catch (error) {
      this.toast(error.message, 'error');
    }
  }

  async retryCompany(company) {
    const runId = this.state.run?.run_id;
    if (!runId || !company) return;
    if (this.state.run && !['completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(this.state.run.status)) {
      this.toast('Wait for the current run to finish before retrying a company.', 'warning');
      return;
    }
    try {
      const run = await this.api('/api/run/retry-company', { method: 'POST', body: { run_id: runId, company } });
      this.startRunView(run);
      this.toast(`Retrying ${company} in a fresh run.`, 'info');
    } catch (error) {
      this.toast(error.message, 'error');
    }
  }

  async loadHistory() {
    const container = this.dom['history-list'];
    if (!container) return;
    container.innerHTML = '<div class="history-grid">' + Array.from({ length: 4 }, () => '<div class="skeleton history-skeleton"></div>').join('') + '</div>';
    try {
      const data = await this.api('/api/runs');
      const runs = data.runs || [];
      if (!runs.length) {
        container.innerHTML = '<div class="dash-empty"><strong>No runs yet</strong>Your first completed run will appear here with its report and files.</div>';
        return;
      }
      container.innerHTML = `<div class="history-grid">${runs.map((run) => `<div class="history-row">
        <div class="history-run"><strong>${escapeHTML(run.run_id)}</strong><span>${escapeHTML(shortDate(run.started_at))}</span></div>
        <div class="history-cell"><span>Status</span>${this.statusChip(run.status)}</div>
        <div class="history-cell"><span>Companies</span><strong>${run.companies}</strong></div>
        <div class="history-cell"><span>Dockets</span><strong>${run.dockets}</strong></div>
        <div class="history-cell"><span>Found</span><strong>${run.found_percent}%</strong></div>
        <div class="history-actions"><button class="btn btn-secondary btn-compact" type="button" data-history-open="${escapeHTML(run.run_id)}">Open</button></div>
      </div>`).join('')}</div>`;
      container.querySelectorAll('[data-history-open]').forEach((button) => button.addEventListener('click', () => this.openHistoricalRun(button.dataset.historyOpen)));
    } catch (error) {
      container.innerHTML = `<div class="notice error"><span class="notice-icon">!</span><div>${escapeHTML(error.message)}</div></div>`;
    }
  }

  statusChip(status) {
    const cls = statusClass(status);
    const map = { success: 'success', warning: 'warning', error: 'danger', working: 'accent', waiting: 'warning', idle: '' };
    return `<span class="chip chip-${map[cls] || ''}"><span class="chip-dot"></span>${escapeHTML(humanStatus(status))}</span>`;
  }

  /* ---------------- company drawer ---------------- */
  openCompanyDrawer(name) {
    const run = this.state.historical ? this.state.resultRun : this.state.run;
    if (!run) return;
    const stats = this.state.historical ? this.state.resultStats : this.state.stats;
    const row = (stats?.companies || []).find((c) => c.name === name) || (run.companies || []).find((c) => c.name === name);
    if (!row) return;
    const timeline = (stats?.charts?.timeline || []).find((t) => t.company === name);
    const root = this.dom['drawer-root'];
    root.innerHTML = `<div class="drawer-backdrop" data-drawer-close></div><aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title">
      <div class="drawer-head"><div><span class="eyebrow">Company details</span><h2 id="drawer-title">${escapeHTML(name)}</h2><p class="muted">${escapeHTML(humanStatus(row.status || 'queued'))}</p></div><button class="ghost-icon" type="button" data-drawer-close aria-label="Close details">×</button></div>
      <div class="drawer-section"><h3>Counts</h3><dl class="drawer-kv"><dt>Input dockets</dt><dd>${row.dockets ?? 0}</dd><dt>Found in DTDC</dt><dd>${row.found ?? 0}</dd><dt>Missing</dt><dd>${row.missing ?? 0}</dd><dt>Rejected tokens</dt><dd>${row.rejected ?? 0}</dd><dt>Rows in file</dt><dd>${row.rows ?? 0}</dd><dt>QA</dt><dd>${row.inspection_passed === true ? 'Passed' : row.inspection_passed === false ? 'Issues found' : 'Not run yet'}</dd></dl></div>
      <div class="drawer-section"><h3>Timeline</h3><div class="mini-timeline">${(timeline?.segments || []).map((s) => `<div style="display:flex;justify-content:space-between;gap:8px;font-size:10.5px;color:var(--muted)"><span>${s.step}. ${escapeHTML(s.step_name)}</span><span>${formatDuration(s.seconds || 0)}</span></div>`).join('') || '<span class="muted">No timeline yet.</span>'}</div></div>
      ${row.missing_dockets?.length ? `<div class="drawer-section"><h3>Missing dockets</h3><div class="docket-list">${row.missing_dockets.map((d) => `<span class="docket-token">${escapeHTML(d)}</span>`).join('')}</div></div>` : ''}
      ${row.error ? `<div class="drawer-section"><h3>Error</h3><div class="notice error"><span class="notice-icon">!</span><div>${escapeHTML(row.error)}</div></div></div>` : ''}
      <div class="drawer-section"><h3>File</h3>${row.file_name ? `<div class="file-row"><span class="file-icon">XLS</span><span class="file-meta"><strong>${escapeHTML(row.file_name)}</strong><span>${row.rows || 0} rows · ${formatBytes(row.file_size || 0)}</span></span><span class="file-actions"><a class="icon-btn" href="${downloadUrl(run.run_id, row.file_name)}" download>↓</a></span></div>` : '<span class="muted">The file is not ready yet.</span>'}</div>
      <div class="drawer-section"><button class="btn btn-secondary btn-block" type="button" data-drawer-folder>Open output folder</button></div>
    </aside>`;
    root.querySelectorAll('[data-drawer-close]').forEach((el) => el.addEventListener('click', () => this.closeDrawer()));
    root.querySelector('[data-drawer-folder]')?.addEventListener('click', () => this.openOutputFolder(run.run_id));
    document.body.classList.add('modal-open');
    this.drawerKey = (event) => { if (event.key === 'Escape') this.closeDrawer(); };
    document.addEventListener('keydown', this.drawerKey);
    root.querySelector('.drawer')?.focus?.();
  }

  closeDrawer() {
    this.dom['drawer-root'].innerHTML = '';
    document.body.classList.remove('modal-open');
    if (this.drawerKey) document.removeEventListener('keydown', this.drawerKey);
    this.drawerKey = null;
  }

  /* ---------------- settings ---------------- */
  async loadSettingsScreen() {
    const root = this.dom['settings-root'];
    if (!root) return;
    root.innerHTML = '<div class="settings-grid"><div></div><div class="settings-sections"><div class="skeleton history-skeleton"></div><div class="skeleton history-skeleton"></div></div></div>';
    try {
      const [settings, selectors, credentials] = await Promise.all([
        this.api('/api/settings'),
        this.api('/api/selectors').catch(() => ({ learned: {}, steps: {} })),
        this.api('/api/credentials').catch(() => ({ configured: false, username: '', auto_login: false })),
      ]);
      this.state.settings = settings;
      this.state.selectors = selectors;
      this.state.credentials = credentials;
      this.renderSettings(settings, selectors, credentials);
    } catch (error) {
      root.innerHTML = `<div class="notice error"><span class="notice-icon">!</span><div>${escapeHTML(error.message)}</div></div>`;
    }
  }

  renderSettings(settings, selectors, credentials = {}) {
    const root = this.dom['settings-root'];
    const ui = settings.ui || {};
    const t = settings.timeouts_seconds || {};
    const retries = settings.retries || {};
    const sourceMapping = settings.source_mapping || {};
    const aliases = JSON.stringify(settings.column_aliases || {}, null, 2);
    const milestones = JSON.stringify(settings.milestone_groups || {}, null, 2);
    const learned = selectors.learned || {};
    const mappingRows = Object.entries(sourceMapping).map(([raw, target]) => `<tr><td class="mono">${escapeHTML(raw)}</td><td><select data-source-map="${escapeHTML(raw)}"><option value="">— not used —</option>${OUTPUT_COLUMNS.map((col) => `<option ${col === target ? 'selected' : ''}>${escapeHTML(col)}</option>`).join('')}</select></td></tr>`).join('');
    root.innerHTML = `
      <form id="settings-form">
        <div class="settings-grid">
          <nav class="settings-nav" aria-label="Settings sections">
            <button type="button" data-settings-nav="settings-credentials">DTDC credentials</button>
            <button type="button" data-settings-nav="settings-run">Run behavior</button>
            <button type="button" data-settings-nav="settings-browser">Browser &amp; login</button>
            <button type="button" data-settings-nav="settings-interface">Interface</button>
            <button type="button" data-settings-nav="settings-mapping">Column mapping</button>
            <button type="button" data-settings-nav="settings-selectors">Selectors</button>
          </nav>
          <div class="settings-sections">
            <section class="settings-card card" id="settings-credentials"><h2>🔑 DTDC Credentials</h2>
              <div class="settings-flow-banner">
                <span class="flow-step">workspace.dtdc.com</span><span class="flow-arrow">→</span>
                <span class="flow-step">OneAccess</span><span class="flow-arrow">→</span>
                <span class="flow-step">ADFS Login</span><span class="flow-arrow">→</span>
                <span class="flow-step">Web Applications</span><span class="flow-arrow">→</span>
                <span class="flow-step">Limitless</span><span class="flow-arrow">→</span>
                <span class="flow-step">Bulk Tracking</span>
              </div>
              <p>Store your DTDC sign-in credentials locally. When <strong>Auto-login</strong> is on, the office fills the OneAccess username/password and the ADFS fields automatically — MFA and CAPTCHA always remain yours. The password is encrypted with <strong>Windows DPAPI</strong> and never written to <code>config.yaml</code>, logs, or event history.</p>
              <div class="credential-status ${credentials.configured ? 'is-on' : ''}" id="cred-status">${credentials.configured ? `✓ Credentials saved${credentials.updated_at ? ` · updated ${escapeHTML(new Date(credentials.updated_at).toLocaleString())}` : ''}` : '⚠ No credentials saved — the browser will pause at each login screen.'}</div>
              <div class="form-grid">
                <div class="form-field"><label for="cred-username">DTDC username</label><input id="cred-username" type="text" autocomplete="username" value="${escapeHTML(credentials.username || '')}" placeholder="Dtdcexp\\username"><small>Format: <code>DOMAIN\\username</code> — the ADFS / OneAccess account shown in the portal.</small></div>
                <div class="form-field"><label for="cred-password">Password</label><div class="password-wrap"><input id="cred-password" type="password" autocomplete="current-password" placeholder="${credentials.configured ? 'Saved — leave blank to keep current password' : 'Enter your DTDC password'}"><button class="ghost-icon" type="button" data-cred-show aria-label="Show password">◉</button></div><small>Leaving blank when saving keeps the existing password.</small></div>
              </div>
              <div class="toggle-row"><div class="toggle-copy"><strong>Use saved credentials automatically</strong><span>Fills the OneAccess &amp; ADFS sign-in fields. MFA and CAPTCHA remain yours to complete.</span></div><label class="toggle"><input id="cred-auto" type="checkbox" ${credentials.auto_login ? 'checked' : ''}><span></span></label></div>
              <div class="credential-actions"><button class="btn btn-primary btn-compact" type="button" data-cred-save>Save credentials</button><button class="btn btn-ghost btn-compact" type="button" data-cred-clear ${credentials.configured ? '' : 'disabled'}>Clear saved credentials</button></div>
              <p class="security-note">🔒 The API only reports whether credentials are configured — it never returns the saved password. The browser profile may also hold a DTDC session cookie; use the portal's Logout link to clear it when needed.</p>
            </section>

            <section class="settings-card card" id="settings-run"><h2>Run behavior</h2><p>These are the defaults for every new run.</p>
              <div class="form-grid">
                <div class="form-field"><label for="settings-chunk">Chunk size</label><input id="settings-chunk" name="chunk_size" type="number" min="1" value="${settings.chunk_size || 100}"><small>Only used if the site rejects an upload for size.</small></div>
                <div class="form-field"><label for="settings-missing">Missing docket policy</label><select id="settings-missing" name="missing_row_policy"><option value="append_row" ${settings.missing_row_policy === 'append_row' ? 'selected' : ''}>Append a labelled row</option><option value="skip" ${settings.missing_row_policy === 'skip' ? 'selected' : ''}>Skip the row</option></select></div>
                <div class="form-field full"><label for="settings-output">Preferred output folder</label><input id="settings-output" name="output_folder" type="text" value="${escapeHTML(settings.output_folder || '')}" placeholder="Leave blank to use runs/{run_id}/output/"><small>A copy is placed here after delivery. The run keeps its own output folder too.</small></div>
                <div class="form-field"><label for="settings-date-format">Date format override</label><input id="settings-date-format" name="date_format" type="text" value="${escapeHTML(settings.date_format || '')}" placeholder="blank keeps DTDC text"><small>Blank is recommended. DTDC dates are never reinterpreted.</small></div>
                <div class="form-field"><label for="settings-portal">DTDC workspace URL</label><input id="settings-portal" name="portal_url" type="url" value="${escapeHTML(settings.portal_url || 'https://workspace.dtdc.com')}"></div>
              </div>
              <div style="margin-top:12px">
                <div class="toggle-row"><div class="toggle-copy"><strong>Order like input</strong><span>Sort final rows by the order of your pasted dockets.</span></div><label class="toggle"><input type="checkbox" name="order_like_input" ${settings.order_like_input ? 'checked' : ''}><span></span></label></div>
                <div class="toggle-row"><div class="toggle-copy"><strong>ZIP all outputs</strong><span>Create a ZIP after the run.</span></div><label class="toggle"><input type="checkbox" name="zip_outputs" ${settings.zip_outputs !== false ? 'checked' : ''}><span></span></label></div>
              </div>
            </section>
            <section class="settings-card card" id="settings-browser"><h2>Browser &amp; login</h2><p>The local browser profile is reused. Credentials are never stored by the app.</p>
              <div class="form-grid">
                <div class="form-field"><label for="settings-headless">Browser mode</label><select id="settings-headless" name="headless"><option value="false" ${settings.headless !== true ? 'selected' : ''}>Visible window</option><option value="true" ${settings.headless === true ? 'selected' : ''}>Headless (tests only)</option></select><small>A visible window lets you complete ADFS and MFA yourself.</small></div>
                <div class="form-field"><label for="settings-t-action">Action timeout (seconds)</label><input id="settings-t-action" name="t_action" type="number" min="1" value="${t.action || 20}"></div>
                <div class="form-field"><label for="settings-t-nav">Navigation timeout</label><input id="settings-t-nav" name="t_navigation" type="number" min="1" value="${t.navigation || 60}"></div>
                <div class="form-field"><label for="settings-t-download">Download timeout</label><input id="settings-t-download" name="t_download" type="number" min="1" value="${t.download || 180}"></div>
                <div class="form-field"><label for="settings-t-login">Manual login timeout</label><input id="settings-t-login" name="t_login" type="number" min="1" value="${t.manual_login || 600}"></div>
                <div class="form-field"><label for="settings-retry-step">Retries per step</label><input id="settings-retry-step" name="retry_step" type="number" min="0" value="${retries.per_step ?? 2}"></div>
                <div class="form-field"><label for="settings-retry-company">Retries per company</label><input id="settings-retry-company" name="retry_company" type="number" min="0" value="${retries.per_company ?? 1}"></div>
                <div class="form-field full"><small>Server port and browser profile are startup settings. Change <code>server_port</code> or <code>browser_profile_dir</code> in <code>config.yaml</code> and restart.</small></div>
              </div>
            </section>
            <section class="settings-card card" id="settings-interface"><h2>Interface</h2><p>Theme and motion preferences apply instantly. Saving updates the defaults.</p>
              <div class="form-grid">
                <div class="form-field"><label for="settings-theme">Theme</label><select id="settings-theme" name="theme">${['system', 'light', 'dark'].map((v) => `<option ${this.state.theme === v ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
                <div class="form-field"><label for="settings-motion">Reduced motion</label><select id="settings-motion" name="reduced_motion">${['system', 'reduce', 'no-preference'].map((v) => `<option ${this.state.motion === v ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
                <div class="form-field"><label for="settings-speed">Office speed</label><select id="settings-speed" name="office_speed">${[0.5, 1, 2].map((v) => `<option value="${v}" ${Number(ui.office_speed) === v ? 'selected' : ''}>${v}×</option>`).join('')}</select></div>
                <div class="form-field"><label for="settings-default-view">Default view</label><select id="settings-default-view" name="default_view">${['office', 'dashboard', 'split'].map((v) => `<option ${(ui.default_view || 'office') === v ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
                <div class="form-field"><label for="settings-preview-interval">Live preview interval (ms)</label><input id="settings-preview-interval" name="browser_preview_interval_ms" type="number" min="500" step="500" value="${ui.browser_preview_interval_ms || 2000}"></div>
                <div class="form-field"><label for="settings-demo-ms">Demo minimum state (ms)</label><input id="settings-demo-ms" name="demo_state_min_ms" type="number" min="0" step="100" value="${ui.demo_state_min_ms || 600}"></div>
              </div>
              <div style="margin-top:12px">
                ${this._toggle('settings-remember', 'remember_last_view', 'Remember last view', 'Restore the last Office/Dashboard/Split choice.', ui.remember_last_view !== false)}
                ${this._toggle('settings-tour', 'show_onboarding_tour', 'Show onboarding tour', 'Four short steps on first open.', ui.show_onboarding_tour !== false)}
                ${this._toggle('settings-explain', 'explain_mode', 'Explain mode', 'Add a plain-language explanation under the banner.', Boolean(ui.explain_mode))}
                ${this._toggle('settings-spotlight', 'spotlight_active_room', 'Spotlight the active room', 'Dim inactive rooms in the office.', ui.spotlight_active_room !== false)}
                ${this._toggle('settings-live-preview', 'live_browser_preview', 'Live browser preview', 'Throttled, privacy-safe thumbnail of the automated browser.', ui.live_browser_preview !== false)}
              </div>
              <div style="margin-top:14px"><button class="btn btn-secondary btn-compact" type="button" data-settings-tour>Open onboarding tour</button></div>
            </section>
            <section class="settings-card card" id="settings-mapping"><h2>Column mapping</h2><p>Confirmed once from the first real DTDC download. The dashboard numbers always come from the delivered files.</p>
              ${mappingRows ? `<table class="mapping-table"><thead><tr><th scope="col">Downloaded column</th><th scope="col">Output column</th></tr></thead><tbody>${mappingRows}</tbody></table>` : '<div class="dash-empty" style="padding:16px"><strong>No mapping yet</strong>The confirmation modal appears on the first real download.</div>'}
              <div class="form-grid" style="margin-top:14px"><div class="form-field full"><label for="settings-aliases">Header aliases (JSON)</label><textarea id="settings-aliases" name="column_aliases" spellcheck="false">${escapeHTML(aliases)}</textarea><small>Normalized lowercase aliases. Add variants from your real downloads here.</small></div><div class="form-field full"><label for="settings-milestones">Milestone groups (JSON)</label><textarea id="settings-milestones" name="milestone_groups" spellcheck="false">${escapeHTML(milestones)}</textarea><small>Used only for dashboard charts, never for the Excel output.</small></div></div>
            </section>
            <section class="settings-card card" id="settings-selectors"><h2>Selectors</h2><p>The site can change. Learned selectors are tried first, then text-derived candidates.</p>
              <div class="selector-list">${Object.entries(learned).length ? Object.entries(learned).map(([step, info]) => `<div class="selector-row"><strong>${escapeHTML(step)}</strong><span class="mono">${escapeHTML(info.selector)}</span><span class="chip">${escapeHTML(info.kind)}</span></div>`).join('') : '<div class="muted" style="font-size:10.5px">No learned selectors yet. The next run will discover them.</div>'}</div>
              <div style="display:flex;gap:7px;margin-top:14px"><button class="btn btn-secondary btn-compact" type="button" data-settings-relearn>Re-learn selectors</button><span class="muted" style="font-size:10px;align-self:center">Clears only the learned overrides.</span></div>
              <div class="teach-row">
                <select id="teach-step" aria-label="Selector step">${Object.keys(selectors.steps || {}).map((step) => `<option>${escapeHTML(step)}</option>`).join('')}</select>
                <input id="teach-selector" type="text" placeholder="CSS selector or exact text" aria-label="Selector value">
                <select id="teach-kind" aria-label="Selector kind"><option value="css">CSS</option><option value="text">Text</option></select>
                <button class="btn btn-secondary btn-compact" type="button" data-settings-teach>Teach selector</button>
              </div>
            </section>
            <div class="settings-savebar"><button class="btn btn-primary" type="submit">Save settings</button><span class="muted">Changes are written to <code>config.yaml</code>.</span><span class="spacer"></span><span class="muted" id="settings-save-state"></span></div>
          </div>
        </div>
      </form>`;
    root.querySelectorAll('[data-settings-nav]').forEach((button) => button.addEventListener('click', () => {
      root.querySelectorAll('[data-settings-nav]').forEach((b) => b.classList.toggle('is-active', b === button));
      document.getElementById(button.dataset.settingsNav)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }));
    root.querySelector('[data-settings-tour]')?.addEventListener('click', () => this.startTour(true));
    root.querySelector('[data-settings-relearn]')?.addEventListener('click', async () => {
      try {
        await this.api('/api/selectors/relearn', { method: 'POST' });
        this.toast('Learned selectors cleared. The next run will rediscover them.', 'success');
        await this.loadSettingsScreen();
      } catch (error) { this.toast(error.message, 'error'); }
    });
    root.querySelector('[data-settings-teach]')?.addEventListener('click', async () => {
      const step = root.querySelector('#teach-step')?.value;
      const selector = root.querySelector('#teach-selector')?.value?.trim();
      const kind = root.querySelector('#teach-kind')?.value || 'css';
      if (!step || !selector) { this.toast('Choose a step and enter a selector.', 'warning'); return; }
      try {
        await this.api('/api/selectors/learn', { method: 'POST', body: { step, selector, kind } });
        this.toast('Selector taught. It will be tried first on the next run.', 'success');
        await this.loadSettingsScreen();
      } catch (error) { this.toast(error.message, 'error'); }
    });
    root.querySelector('#settings-theme')?.addEventListener('change', (event) => this.applyTheme(event.target.value, true));
    root.querySelector('#settings-motion')?.addEventListener('change', (event) => this.applyMotion(event.target.value, true));
    root.querySelector('[data-cred-show]')?.addEventListener('click', () => {
      const input = root.querySelector('#cred-password');
      if (!input) return;
      input.type = input.type === 'password' ? 'text' : 'password';
    });
    root.querySelector('[data-cred-save]')?.addEventListener('click', () => this.saveCredentials());
    root.querySelector('[data-cred-clear]')?.addEventListener('click', () => {
      this.openGenericModal({
        title: 'Clear saved DTDC credentials?',
        body: 'The saved username and password will be removed from this computer. The browser session itself is not logged out.',
        confirmLabel: 'Clear credentials',
        danger: true,
        onConfirm: () => this.clearCredentials(),
      });
    });
    root.querySelector('#settings-form')?.addEventListener('submit', (event) => this.saveSettings(event));
  }

  async saveCredentials() {
    const root = this.dom['settings-root'];
    const username = root.querySelector('#cred-username')?.value?.trim() || '';
    const password = root.querySelector('#cred-password')?.value || '';
    const autoLogin = Boolean(root.querySelector('#cred-auto')?.checked);
    if (!username) { this.toast('Enter the DTDC username.', 'warning'); return; }
    if (!password && !this.state.credentials?.configured) {
      this.toast('Enter the DTDC password for the first save.', 'warning');
      return;
    }
    const button = root.querySelector('[data-cred-save]');
    if (button) { button.disabled = true; button.innerHTML = '<span class="spark-thinking">Saving</span>'; }
    try {
      const status = await this.api('/api/credentials', { method: 'PUT', body: { username, password, auto_login: autoLogin } });
      this.state.credentials = status;
      const passwordInput = root.querySelector('#cred-password');
      if (passwordInput) { passwordInput.value = ''; passwordInput.placeholder = 'Saved — leave blank to keep it'; }
      const statusEl = root.querySelector('#cred-status');
      if (statusEl) {
        statusEl.classList.add('is-on');
        statusEl.textContent = `Saved${status.updated_at ? ` · updated ${new Date(status.updated_at).toLocaleString()}` : ''}`;
      }
      const clearButton = root.querySelector('[data-cred-clear]');
      if (clearButton) clearButton.disabled = false;
      this.toast('DTDC credentials saved locally with Windows DPAPI protection.', 'success');
    } catch (error) {
      this.toast(error.message, 'error');
    } finally {
      if (button) { button.disabled = false; button.textContent = 'Save credentials'; }
    }
  }

  async clearCredentials() {
    try {
      const status = await this.api('/api/credentials', { method: 'DELETE' });
      this.state.credentials = status;
      const root = this.dom['settings-root'];
      const statusEl = root.querySelector('#cred-status');
      if (statusEl) {
        statusEl.classList.remove('is-on');
        statusEl.textContent = 'No credentials saved — the browser will wait for you to sign in.';
      }
      const user = root.querySelector('#cred-username');
      if (user) user.value = '';
      const password = root.querySelector('#cred-password');
      if (password) { password.value = ''; password.placeholder = 'Enter password'; }
      const clearButton = root.querySelector('[data-cred-clear]');
      if (clearButton) clearButton.disabled = true;
      this.toast('Saved DTDC credentials cleared.', 'success');
    } catch (error) {
      this.toast(error.message, 'error');
    }
  }

  _toggle(id, name, title, detail, checked) {
    return `<div class="toggle-row"><div class="toggle-copy"><strong>${escapeHTML(title)}</strong><span>${escapeHTML(detail)}</span></div><label class="toggle"><input id="${id}" type="checkbox" name="${name}" ${checked ? 'checked' : ''}><span></span></label></div>`;
  }

  async saveSettings(event) {
    event.preventDefault();
    const form = event.target;
    const data = new FormData(form);
    const number = (name, fallback) => {
      const value = Number(data.get(name));
      return Number.isFinite(value) ? value : fallback;
    };
    let aliases;
    let milestones;
    try {
      aliases = JSON.parse(String(data.get('column_aliases') || '{}'));
      milestones = JSON.parse(String(data.get('milestone_groups') || '{}'));
    } catch (error) {
      this.toast('Column aliases and milestone groups must be valid JSON.', 'error');
      return;
    }
    const sourceMapping = {};
    this.dom['settings-root'].querySelectorAll('[data-source-map]').forEach((select) => {
      if (select.value) sourceMapping[select.dataset.sourceMap] = select.value;
    });
    const payload = {
      portal_url: String(data.get('portal_url') || ''),
      headless: data.get('headless') === 'true',
      chunk_size: number('chunk_size', 100),
      missing_row_policy: String(data.get('missing_row_policy') || 'append_row'),
      output_folder: String(data.get('output_folder') || '').trim(),
      date_format: String(data.get('date_format') || '').trim(),
      order_like_input: form.elements.order_like_input?.checked || false,
      zip_outputs: form.elements.zip_outputs?.checked || false,
      timeouts_seconds: {
        action: number('t_action', 20),
        navigation: number('t_navigation', 60),
        download: number('t_download', 180),
        manual_login: number('t_login', 600),
      },
      retries: {
        per_step: number('retry_step', 2),
        per_company: number('retry_company', 1),
        backoff_seconds: this.state.settings.retries?.backoff_seconds || [2, 5],
      },
      ui: {
        ...(this.state.settings.ui || {}),
        theme: String(data.get('theme') || 'system'),
        reduced_motion: String(data.get('reduced_motion') || 'system'),
        office_speed: Number(data.get('office_speed')) || 1,
        default_view: String(data.get('default_view') || 'office'),
        remember_last_view: form.elements.remember_last_view?.checked || false,
        show_onboarding_tour: form.elements.show_onboarding_tour?.checked || false,
        explain_mode: form.elements.explain_mode?.checked || false,
        spotlight_active_room: form.elements.spotlight_active_room?.checked || false,
        live_browser_preview: form.elements.live_browser_preview?.checked || false,
        browser_preview_interval_ms: number('browser_preview_interval_ms', 2000),
        demo_state_min_ms: number('demo_state_min_ms', 600),
      },
      column_aliases: aliases,
      milestone_groups: milestones,
      source_mapping: sourceMapping,
      mapping_confirmed: Object.keys(sourceMapping).length > 0,
    };
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    button.innerHTML = '<span class="spark-thinking">Saving</span>';
    try {
      const saved = await this.api('/api/settings', { method: 'PUT', body: payload });
      this.state.settings = saved;
      this.applyTheme(this.state.settings.ui?.theme || 'system', true);
      this.applyMotion(this.state.settings.ui?.reduced_motion || 'system', true);
      this.updateToolbarState();
      this.toast('Settings saved to config.yaml.', 'success');
      this.dom['settings-save-state'].textContent = `Saved ${new Date().toLocaleTimeString()}`;
    } catch (error) {
      this.toast(error.message, 'error');
    } finally {
      button.disabled = false;
      button.textContent = 'Save settings';
    }
  }

  /* ---------------- home / meta ---------------- */
  renderHomeMeta() {
    if (!this.dom['home-office']) return;
    drawIdleBanner(this.dom['home-office']);
    const card = this.dom['resume-card'];
    if (!card) return;
    const run = this.state.run;
    const active = run && !['completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(run.status);
    let title = '';
    let detail = '';
    let label = '';
    if (active) {
      title = 'The office is still working';
      detail = `${run.companies?.length || 0} companies · ${run.step_name || 'in progress'} · ${run.current_company || 'between companies'}`;
      label = 'Return to the office';
    } else if (this.state.unfinishedRuns?.length) {
      const candidate = this.state.unfinishedRuns[0];
      title = 'Continue an unfinished run';
      detail = `${candidate.run_id} · ${candidate.company_count || 0} companies · ${candidate.docket_count || 0} dockets`;
      label = 'Resume previous run';
    } else if (run && ['completed', 'completed_with_warnings'].includes(run.status)) {
      title = 'Your last run is ready';
      detail = `${run.companies?.length || 0} companies · ${run.summary?.files?.length || 0} files ready`;
      label = 'View results';
    } else if (run?.status === 'failed' || run?.status === 'cancelled') {
      title = 'Your last run needs a look';
      detail = `${humanStatus(run.status)} · open the report for the exact reason.`;
      label = 'View results';
    }
    card.hidden = !title;
    if (!title) return;
    this.dom['resume-title'].textContent = title;
    this.dom['resume-detail'].textContent = detail;
    const button = this.dom['resume-run-btn'];
    button.textContent = label;
    button.onclick = () => {
      if (active) { this.navigate('run'); return; }
      if (this.state.unfinishedRuns?.length && !run) { this.resumeRun(); return; }
      this.openResultsScreen();
    };
  }

  /* ---------------- replay ---------------- */
  async startReplay(runId, baseRun = null, baseStats = null) {
    if (this.state.run && !['completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(this.state.run.status)) {
      this.toast('Stop or finish the live run before replaying.', 'warning');
      return;
    }
    try {
      const [run, events, stats] = await Promise.all([
        baseRun || this.api(`/api/runs/${encodeURIComponent(runId)}`),
        this.api(`/api/runs/${encodeURIComponent(runId)}/events`),
        baseStats || this.api(`/api/stats/${encodeURIComponent(runId)}`),
      ]);
      const clone = JSON.parse(JSON.stringify(run));
      clone.status = 'processing_company';
      clone.paused = false;
      clone.awaiting_human = null;
      clone.mapping_request = null;
      clone.step = 0;
      clone.current_company = null;
      clone.current_company_index = 0;
      for (const agent of Object.values(clone.agents || {})) {
        agent.state = 'idle';
        agent.task = 'Waiting for the replay';
        agent.progress = null;
      }
      this.state.replay = {
        runId, events: events.events || [], speed: 1, baseRun: run, baseStats: stats,
        status: 'playing',
      };
      this.replayIndex = 0;
      this.state.run = clone;
      this.state.stats = stats;
      this.state.events = [];
      this.state.historical = true;
      this.state.resultRun = run;
      this.state.resultStats = stats;
      this.eventKeys.clear();
      this.feedRendered.clear();
      this.showScreen('run');
      this.switcher?.setView('office', { persist: false, transition: false });
      this.renderRunScreen(true);
      this.clarity.setExplain(Boolean(this.state.settings.ui?.explain_mode));
      this.startReplaySchedule();
      this.toast('Replaying the saved event log. This is a visual replay only.', 'info');
    } catch (error) {
      this.toast(error.message, 'error');
    }
  }

  startReplaySchedule() {
    this.clearReplayTimers();
    const replay = this.state.replay;
    if (!replay) return;
    this.replayStartedAt = performance.now();
    const events = replay.events;
    const speed = replay.speed || 1;
    const startIndex = this.replayIndex || 0;
    let previousTs = null;
    for (let index = startIndex; index < events.length; index += 1) {
      const event = events[index];
      const ts = event.ts ? new Date(event.ts).getTime() : null;
      let delay = 320 / speed;
      if (previousTs && ts) delay = clamp((ts - previousTs) / speed, 80, 1100);
      previousTs = ts || previousTs;
      const timer = setTimeout(() => {
        if (!this.state.replay) return;
        this.replayIndex = index + 1;
        this.applyReplayEvent(event);
        this.updateReplayBar();
        if (index === events.length - 1) {
          setTimeout(() => this.finishReplay(), 700 / speed);
        }
      }, delay * (index - startIndex + 1));
      this.replayTimers.push(timer);
    }
    this.updateReplayBar();
  }

  applyReplayEvent(event) {
    this.state.events.push(event);
    this.applyEventToRun(event);
    this.office.applyEvent(event);
    this.clarity.update(this.state.run, this.state.events);
    this.dashboard.mount({ run: this.state.run, stats: this.state.stats, events: this.state.events, settings: this.state.settings });
    this.preview.update(this.state.run, this.state.run.preview);
    this.renderSplitActivity();
    this.appendActivityEvent(event, false);
    this.updateTopbar();
    this.updateReplayBar();
    this.updateCanvasAlt();
    this.updateHumanModalState();
  }

  finishReplay() {
    if (!this.state.replay) return;
    this.state.replay.status = 'finished';
    this.state.run.status = this.state.replay.baseRun.status;
    this.state.run.ended_at = this.state.replay.baseRun.ended_at;
    this.state.run.summary = this.state.replay.baseRun.summary;
    this.state.historical = true;
    this.clarity.update(this.state.run, this.state.events);
    this.updateTopbar();
    this.updateReplayBar();
    this.toast('Replay finished.', 'success');
  }

  setReplaySpeed(speed) {
    if (!this.state.replay) return;
    this.state.replay.speed = speed;
    this.state.replay.events = this.state.replay.events.slice(this.replayIndex);
    this.replayIndex = 0;
    this.state.events = [];
    this.feedRendered.clear();
    this.dom['activity-feed'].innerHTML = '';
    this.office.setRun(this.state.run);
    this.startReplaySchedule();
    this.updateReplayBar();
  }

  clearReplayTimers() {
    for (const timer of this.replayTimers) clearTimeout(timer);
    this.replayTimers = [];
  }

  stopReplay() {
    if (!this.state.replay) return;
    this.clearReplayTimers();
    const base = this.state.replay.baseRun;
    const stats = this.state.replay.baseStats;
    this.state.replay = null;
    this.replayIndex = 0;
    this.state.historical = true;
    this.state.run = base;
    this.state.stats = stats;
    this.state.events = [];
    this.showScreen('results');
    this.renderResults();
    this.toast('Replay stopped.', 'info');
  }

  /* ---------------- modals / tour ---------------- */
  maybeStartTour() {
    if (this.state.uiState.tour_done) return;
    if (this.state.settings.ui?.show_onboarding_tour === false) return;
    setTimeout(() => {
      if (this.state.screen === 'home') this.tour.open();
    }, 850);
  }

  startTour(force = false) {
    if (this.state.screen !== 'home') {
      this.showScreen('home');
      setTimeout(() => this.tour.open(), 350);
    } else {
      this.tour.open();
    }
  }

  finishTour(skipped) {
    this.state.tourDone = true;
    this.state.uiState.tour_done = true;
    this.saveUiState({ tour_done: true });
    if (skipped) this.toast('You can reopen the tour from Settings.', 'info');
  }

  toast(message, tone = 'info') {
    if (!message) return;
    const region = this.dom['toast-region'];
    if (!region) return;
    const el = document.createElement('div');
    el.className = `toast ${tone === 'success' ? 'is-success' : tone === 'error' ? 'is-error' : tone === 'warning' ? 'is-warning' : ''}`;
    el.innerHTML = `<span class="toast-icon">${tone === 'success' ? '✓' : tone === 'error' ? '!' : tone === 'warning' ? '!' : 'i'}</span><span>${escapeHTML(message)}</span><button type="button" aria-label="Dismiss">×</button>`;
    region.appendChild(el);
    const close = () => el.remove();
    el.querySelector('button')?.addEventListener('click', close);
    let timer = setTimeout(close, 4300);
    el.addEventListener('mouseenter', () => clearTimeout(timer));
    el.addEventListener('mouseleave', () => { timer = setTimeout(close, 2200); });
  }
}

const app = new OfficeApp();
window.officeApp = app;
app.init();
