/* Now Happening banner, step rail, company queue, ticker, legend, tour. */
import { drawAgentPortrait } from './sprites.js';
import { escapeHTML, clockTime, truncate, humanStatus } from './utils.js';

const AGENT_NAMES = {
  manager: 'Office Manager', intake_clerk: 'Intake Clerk', sheet_builder: 'Sheet Builder',
  gatekeeper: 'Gatekeeper', desk_assistant: 'Desk Assistant', tracker: 'Tracker',
  courier: 'Courier', formatter: 'Formatter', inspector: 'Inspector',
  dispatcher: 'Dispatcher', watchdog: 'Watchdog',
};

const STEP_EXPLANATIONS = {
  1: 'The Intake Clerk checks every token and groups dockets by company so nothing malformed reaches DTDC.',
  2: 'The Manager creates a run folder, a state file and an event log so the work can resume after a crash.',
  3: 'The Sheet Builder makes one upload workbook per company, with each consignment number stored as text.',
  4: 'The Gatekeeper opens the local browser with the saved profile. No password is ever read by the office.',
  5: 'ADFS and MFA are always done by you. The office only watches for the dashboard to appear.',
  6: 'The Desk Assistant handles the optional announcement, then opens Tracking → Bulk Tracking.',
  7: 'Detailed Format adds milestone, city, pincode, booking date, weight and EDD to the report. Nothing else is changed.',
  8: 'The company sheet is handed to the site’s file input. The docket count is checked before tracking.',
  9: 'Track Consignment sends the batch to DTDC. The office never edits the request after this point.',
  10: 'The Courier captures the original download untouched. Raw files are kept exactly as DTDC produced them.',
  11: 'The Formatter keeps the eight data fields, regenerates S.No, and adds blank NEW WEIGHT and AMOUNT columns.',
  12: 'The Inspector checks all 13 rules: headers, dockets, text identifiers, blank columns and row structure.',
  13: 'The Dispatcher puts the final workbook in the Outbox and makes it available as a result card.',
  14: 'The Manager resets Bulk Tracking so the next company starts cleanly and Detailed Format is selected again.',
  15: 'The browser is closed, the profile is kept, and the report, summary workbook and ZIP are generated.',
  16: 'Results are ready. Download each workbook, open the folder, or export the run report.',
};

const STATE_LABELS = {
  idle: 'Idle', walking: 'Walking', working: 'Working', thinking: 'Thinking',
  waiting_human: 'Waiting for you', success: 'Success', warning: 'Warning', error: 'Error',
};

export class ClarityLayer {
  constructor({ banner, stepRail, companyQueue, ticker, onStageClick, onCompanyClick, onViewResults }) {
    this.banner = banner;
    this.stepRail = stepRail;
    this.companyQueue = companyQueue;
    this.ticker = ticker;
    this.onStageClick = onStageClick;
    this.onCompanyClick = onCompanyClick;
    this.onViewResults = onViewResults;
    this.stepRailData = [];
    this.lastEvent = null;
    this.explain = false;
    this.run = null;
    this.events = [];
  }

  setStepRailData(steps) {
    this.stepRailData = Array.isArray(steps) ? steps : [];
  }

  setExplain(on) { this.explain = Boolean(on); this.render(); }

  update(run, events = []) {
    this.run = run;
    this.events = events;
    this.lastEvent = this._currentEvent() || this.lastEvent;
    this.render();
  }

  _currentEvent() {
    if (!this.events?.length) return null;
    const runStep = this.run?.step;
    for (let i = this.events.length - 1; i >= 0; i -= 1) {
      const event = this.events[i];
      if (['agent_state', 'step_changed', 'human_required', 'handoff', 'company_progress', 'run_state'].includes(event.type)
        && !['preview_updated', 'queue_update', 'eta_update'].includes(event.type)) {
        if (event.step === runStep || !runStep) return event;
      }
    }
    return this.events[this.events.length - 1] || null;
  }

  _human() {
    return this.run?.awaiting_human || (this.run?.status === 'awaiting_human_login' ? { kind: 'login' } : null);
  }

  _terminal() {
    return this.run && ['completed', 'completed_with_warnings', 'failed', 'cancelled'].includes(this.run.status);
  }

  _activeAgent() {
    if (this._human()) return this.run?.awaiting_human?.agent || 'gatekeeper';
    if (this.lastEvent?.agent) return this.lastEvent.agent;
    const stage = this._activeStage();
    return stage?.owner || 'manager';
  }

  _state() {
    if (this._human()) return 'waiting';
    if (this.run?.status === 'failed') return 'error';
    if (this.run && ['completed', 'completed_with_warnings'].includes(this.run.status)) return 'success';
    if (this.run?.paused) return 'waiting';
    return 'working';
  }

  _message() {
    if (this._human()) {
      const h = this._human();
      if (h.kind === 'login') return 'Your turn: please log in with ADFS and complete MFA in the browser window.';
      if (h.kind === 'mapping') return 'Your turn: confirm the DTDC column mapping so the workbook is accurate.';
      if (h.kind === 'browser_closed') return 'Your turn: relaunch the browser to continue this company.';
      return h.message || 'The office needs you.';
    }
    if (!this.run) return 'The office is quiet. Paste your consignments to wake it up.';
    if (this.run.status === 'completed') {
      const files = this.run.summary?.files?.length ?? this.run.companies?.filter((c) => c.output_name).length ?? 0;
      return `All done: ${files} file${files === 1 ? '' : 's'} ready for ${this.run.companies?.length || 0} companies.`;
    }
    if (this.run.status === 'completed_with_warnings') {
      return 'The run is complete. A few items need your attention in the dashboard.';
    }
    if (this.run.status === 'failed') return 'The run could not finish. The report has the exact reason and screenshots.';
    if (this.run.status === 'cancelled') return 'The run was cancelled. Any completed files are still available.';
    if (this.run.paused) return 'The run is paused. Resume when you are ready.';
    const event = this.lastEvent;
    if (event?.plain_english) return event.plain_english;
    if (event?.task) return `${AGENT_NAMES[event.agent] || 'The office'} is ${event.task.toLowerCase()}.`;
    return this.run.step_name ? `The office is at ${this.run.step_name}.` : 'Warming up the office.';
  }

  _kicker() {
    if (this._human()) return 'YOUR TURN';
    if (this.run?.paused) return 'PAUSED';
    const agent = this._activeAgent();
    const state = this.run?.agents?.[agent]?.state || this._state();
    return `${(AGENT_NAMES[agent] || 'Office').toUpperCase()} · ${STATE_LABELS[state] || humanStatus(state).toUpperCase()}`;
  }

  render() {
    this._renderBanner();
    this._renderRail();
    this._renderQueue();
    this._renderTicker();
  }

  _renderBanner() {
    if (!this.banner) return;
    const run = this.run;
    const agent = this._activeAgent();
    const state = this._state();
    const human = this._human();
    const company = this.lastEvent?.company || run?.current_company;
    const message = this._message();
    const companyIndex = run?.current_company_index || 0;
    const total = run?.company_count || run?.companies?.length || 0;
    const step = run?.step || 0;
    const totalSteps = run?.step_total || 16;
    const plain = this.lastEvent?.plain_english || '';
    const explanation = this.explain ? (STEP_EXPLANATIONS[step] || '') : '';
    const avatarId = agent || 'manager';
    this.banner.dataset.state = human ? 'waiting' : state;
    this.banner.classList.toggle('banner-human', Boolean(human));
    this.banner.innerHTML = `
      <div class="banner-avatar"><canvas width="32" height="32" data-avatar="${escapeHTML(avatarId)}"></canvas></div>
      <div class="banner-copy">
        <div class="banner-kicker"><span>${escapeHTML(this._kicker())}</span>${company ? `<span class="chip chip-accent">${escapeHTML(truncate(company, 34))}</span>` : ''}</div>
        <div class="banner-message">${escapeHTML(message)}</div>
        ${explanation ? `<div class="banner-extra">${escapeHTML(explanation)}</div>` : (plain && this.explain ? `<div class="banner-extra">${escapeHTML(plain)}</div>` : '')}
      </div>
      <div class="banner-meta">
        ${total ? `<span class="banner-counter">Company <strong>${Math.max(1, companyIndex)}</strong> of ${total}</span>` : ''}
        ${step ? `<span class="banner-counter">Step <strong>${step}</strong> of ${totalSteps}</span>` : ''}
        ${this._terminal() && this.onViewResults ? '<button class="btn btn-secondary btn-compact" data-view-results type="button">View results</button>' : ''}
      </div>`;
    this.banner.classList.remove('banner-swap');
    void this.banner.offsetWidth;
    this.banner.classList.add('banner-swap');
    const canvas = this.banner.querySelector('[data-avatar]');
    if (canvas) drawAgentPortrait(canvas, avatarId, 32);
    this.banner.querySelector('[data-view-results]')?.addEventListener('click', () => this.onViewResults?.());
  }

  _activeStage() {
    if (!this.run) return this.stepRailData[0] || null;
    const step = this.run.step || 0;
    if (step >= 15) {
      return this.stepRailData[this.stepRailData.length - 1] || null;
    }
    if (step === 14) {
      return this.stepRailData.find((stage) => stage.key === 'deliver') || null;
    }
    return this.stepRailData.find((stage) => (stage.steps || []).includes(step)) || null;
  }

  _renderRail() {
    if (!this.stepRail) return;
    if (!this.stepRailData.length) {
      this.stepRail.innerHTML = '';
      return;
    }
    const active = this._activeStage();
    const activeIndex = active ? this.stepRailData.indexOf(active) : -1;
    const isTerminal = this._terminal() && this.run?.status !== 'failed' && this.run?.status !== 'cancelled';
    this.stepRail.innerHTML = this.stepRailData.map((stage, index) => {
      const done = isTerminal || (activeIndex >= 0 && index < activeIndex);
      const isActive = activeIndex === index && !isTerminal;
      const owner = AGENT_NAMES[stage.owner] || stage.owner;
      return `<span class="rail-item">
        <button class="rail-node ${done ? 'is-done' : ''} ${isActive ? 'is-active' : ''}" type="button"
          data-stage="${escapeHTML(stage.key)}" data-step="${(stage.steps || [1])[0]}"
          aria-label="${escapeHTML(stage.label)}. Owned by ${escapeHTML(owner)}.${done ? ' Done.' : isActive ? ' Current stage.' : ' Upcoming.'}"
          title="${escapeHTML(stage.label)} · ${escapeHTML(owner)}">
          <span class="rail-bullet"><span>${done ? '' : index + 1}</span></span>
          <span class="rail-label">${escapeHTML(stage.label)}</span>
        </button>
        ${index < this.stepRailData.length - 1 ? '<i class="rail-line"></i>' : ''}
      </span>`;
    }).join('');
    this.stepRail.querySelectorAll('[data-stage]').forEach((button) => {
      button.addEventListener('click', () => this.onStageClick?.(button.dataset.stage, Number(button.dataset.step)));
    });
  }

  _renderQueue() {
    if (!this.companyQueue) return;
    const companies = this.run?.companies || [];
    if (!companies.length) {
      this.companyQueue.innerHTML = '';
      return;
    }
    const done = companies.filter((c) => ['done', 'done_with_warnings'].includes(c.status)).length;
    const activeName = this.lastEvent?.company || this.run?.current_company;
    const chips = companies.slice(0, 30).map((company) => {
      const active = company.name === activeName;
      const cls = active ? 'is-active' : company.status === 'done' ? 'is-done' : company.status === 'done_with_warnings' ? 'is-warning' : company.status === 'failed' ? 'is-failed' : '';
      const dot = company.status === 'failed' ? '!' : company.status === 'done_with_warnings' ? '!' : company.status === 'done' ? '✓' : '';
      return `<button type="button" class="company-chip ${cls}" data-company="${escapeHTML(company.name)}" title="${escapeHTML(company.name)} · ${escapeHTML(humanStatus(company.status))}">
        <span class="company-chip-dot"></span>${escapeHTML(truncate(company.name, 18))}${dot ? `<span aria-hidden="true">${dot}</span>` : ''}
      </button>`;
    }).join('');
    this.companyQueue.innerHTML = `<span class="queue-lead">Companies</span>${chips}<span class="queue-count">${done}/${companies.length}</span>`;
    this.companyQueue.querySelectorAll('[data-company]').forEach((button) => {
      button.addEventListener('click', () => this.onCompanyClick?.(button.dataset.company));
    });
  }

  _renderTicker() {
    if (!this.ticker) return;
    const recent = (this.events || []).filter((e) => e.plain_english || e.task).slice(-5);
    if (!recent.length) {
      this.ticker.innerHTML = '<span class="ticker-label">Ticker</span><span class="ticker-content">Waiting for the office to start.</span>';
      return;
    }
    const html = recent.map((event) => `<span class="ticker-item"><strong>${escapeHTML(AGENT_NAMES[event.agent] || 'Office')}:</strong> ${escapeHTML(truncate(event.plain_english || event.task || '', 100))}</span>`).join('');
    this.ticker.innerHTML = `<span class="ticker-label">Ticker</span><span class="ticker-content"><span class="ticker-track">${html}${html}</span></span>`;
  }

  openLegend() {
    this.closeLegend();
    const overlay = document.createElement('div');
    overlay.className = 'legend-overlay';
    overlay.id = 'legend-overlay';
    overlay.innerHTML = `
      <div class="legend-card card" role="dialog" aria-modal="true" aria-labelledby="legend-title">
        <div class="legend-head"><div><span class="eyebrow">Legend</span><h2 id="legend-title">Reading the office</h2></div><button class="mini-btn" data-legend-close aria-label="Close legend">×</button></div>
        <div class="legend-grid">
          <div>
            <h3>Agent states</h3>
            <div class="legend-state"><i class="legend-swatch" style="background:#8F8A82"></i><span><strong>Idle</strong> at the desk, breathing</span></div>
            <div class="legend-state"><i class="legend-swatch" style="background:#D97757"></i><span><strong>Working</strong> typing or carrying</span></div>
            <div class="legend-state"><i class="legend-swatch" style="background:#B0A3D6"></i><span><strong>Thinking</strong> waiting on a page</span></div>
            <div class="legend-state"><i class="legend-swatch" style="background:#DDAA55"></i><span><strong>Waiting for you</strong> login or a decision</span></div>
            <div class="legend-state"><i class="legend-swatch" style="background:#7FB07E"></i><span><strong>Success</strong> finished cleanly</span></div>
            <div class="legend-state"><i class="legend-swatch" style="background:#D8695B"></i><span><strong>Error</strong> needs attention</span></div>
          </div>
          <div>
            <h3>Symbols on the floor</h3>
            <div class="legend-state"><span class="legend-symbol">▤</span><span><strong>Paper</strong> an input or stamped workbook</span></div>
            <div class="legend-state"><span class="legend-symbol">▣</span><span><strong>Box</strong> a raw download or parcel</span></div>
            <div class="legend-state"><span class="legend-symbol">✳</span><span><strong>Spark</strong> an agent is thinking</span></div>
            <div class="legend-state"><span class="legend-symbol">↗</span><span><strong>Dotted route</strong> a live handoff</span></div>
            <div class="legend-state"><span class="legend-symbol">zzz</span><span><strong>Zzz</strong> the office is asleep</span></div>
          </div>
        </div>
        <h3>Rooms</h3>
        <div class="legend-rooms">
          <span><strong>Portal Gate</strong> login / ADFS</span>
          <span><strong>Front Office</strong> Tracking menu</span>
          <span><strong>Tracking Room</strong> format + upload</span>
          <span><strong>Download Bay</strong> raw files</span>
          <span><strong>Finishing Studio</strong> 11 columns</span>
          <span><strong>QA Desk</strong> 13 checks</span>
          <span><strong>Outbox</strong> ready files</span>
          <span><strong>Security Room</strong> watchdog</span>
        </div>
        <div class="legend-foot"><span class="muted">Click an agent to filter Activity. Click a room to zoom.</span><button class="btn btn-secondary btn-compact" data-legend-close>Close</button></div>
      </div>`;
    document.body.appendChild(overlay);
    document.body.classList.add('modal-open');
    const close = () => this.closeLegend();
    overlay.querySelectorAll('[data-legend-close]').forEach((button) => button.addEventListener('click', close));
    overlay.addEventListener('click', (event) => { if (event.target === overlay) close(); });
    const key = (event) => { if (event.key === 'Escape') { event.preventDefault(); close(); } };
    document.addEventListener('keydown', key, { once: true });
    overlay.querySelector('[data-legend-close]')?.focus();
    this._legendKey = key;
    this._legendOverlay = overlay;
  }

  closeLegend() {
    if (this._legendKey) document.removeEventListener('keydown', this._legendKey);
    this._legendOverlay?.remove();
    this._legendOverlay = null;
    document.body.classList.remove('modal-open');
  }
}

export class OnboardingTour {
  constructor({ root, onDone, onDontShow }) {
    this.root = root;
    this.onDone = onDone;
    this.onDontShow = onDontShow;
    this.current = 0;
    this.active = false;
    this.steps = [
      {
        target: '#consignment-input',
        title: 'Paste your consignments',
        body: 'Put a company name on its own line, then its comma-separated DTDC docket numbers. The Intake Clerk checks every token before anything is sent.',
        position: 'bottom',
      },
      {
        target: '#home-office-card',
        title: 'This is the office',
        body: 'Eleven agents, one job each. When a run starts, they wake up and you can watch every handoff in the Pixel Office.',
        position: 'left',
      },
      {
        target: '#view-switcher',
        title: 'Switch views any time',
        body: 'Office, Dashboard and Split all read the same live state. Use keys 1, 2 and 3. Nothing is lost when you switch.',
        position: 'bottom',
      },
      {
        target: '#sidebar-note',
        title: 'Results land here',
        body: 'Finished files appear as result cards after the run, and every past run stays in Run history with its report and screenshots.',
        position: 'right',
      },
    ];
    this._key = (event) => {
      if (!this.active) return;
      if (event.key === 'Escape') { event.preventDefault(); this.close(true); }
      if (event.key === 'ArrowRight') this.next();
      if (event.key === 'ArrowLeft') this.prev();
    };
    document.addEventListener('keydown', this._key);
  }

  open() {
    if (this.active) return;
    this.active = true;
    this.current = 0;
    this.root.innerHTML = `<div class="tour-layer"><div class="tour-spotlight"></div><div class="tour-card" role="dialog" aria-modal="false" aria-labelledby="tour-title"></div></div>`;
    this._render();
  }

  close(skip = false) {
    this.active = false;
    this.root.innerHTML = '';
    if (skip) this.onDone?.({ skipped: true });
  }

  next() {
    if (this.current >= this.steps.length - 1) {
      this.close(false);
      this.onDone?.({ skipped: false });
      return;
    }
    this.current += 1;
    this._render();
  }

  prev() {
    if (this.current > 0) {
      this.current -= 1;
      this._render();
    }
  }

  _render() {
    if (!this.active) return;
    const step = this.steps[this.current];
    const target = document.querySelector(step.target);
    const rect = target?.getBoundingClientRect();
    const spot = this.root.querySelector('.tour-spotlight');
    const card = this.root.querySelector('.tour-card');
    if (!spot || !card) return;
    const pad = 8;
    if (rect && rect.width > 0 && rect.height > 0) {
      spot.style.display = 'block';
      spot.style.left = `${Math.max(6, rect.left - pad)}px`;
      spot.style.top = `${Math.max(6, rect.top - pad)}px`;
      spot.style.width = `${Math.min(window.innerWidth - 12, rect.width + pad * 2)}px`;
      spot.style.height = `${Math.min(window.innerHeight - 12, rect.height + pad * 2)}px`;
    } else {
      spot.style.display = 'none';
    }
    const cardWidth = Math.min(360, window.innerWidth - 32);
    let left = rect ? rect.left + rect.width / 2 - cardWidth / 2 : window.innerWidth / 2 - cardWidth / 2;
    let top = rect ? rect.bottom + 18 : window.innerHeight / 2 - 100;
    if (step.position === 'left' && rect) { left = rect.left - cardWidth - 20; top = rect.top + 20; }
    if (step.position === 'right' && rect) { left = rect.right + 20; top = rect.top; }
    if (step.position === 'bottom' && rect) { top = rect.bottom + 18; }
    left = Math.max(16, Math.min(window.innerWidth - cardWidth - 16, left));
    top = Math.max(16, Math.min(window.innerHeight - 250, top));
    card.style.left = `${left}px`;
    card.style.top = `${top}px`;
    card.innerHTML = `
      <span class="tour-step">STEP ${this.current + 1} OF ${this.steps.length}</span>
      <h3 id="tour-title">${escapeHTML(step.title)}</h3>
      <p id="tour-body">${escapeHTML(step.body)}</p>
      <div class="tour-actions">
        <button class="btn btn-ghost btn-compact" data-tour-skip type="button">Skip</button>
        <span class="spacer"></span>
        ${this.current > 0 ? '<button class="btn btn-secondary btn-compact" data-tour-prev type="button">Back</button>' : ''}
        <button class="btn btn-primary btn-compact" data-tour-next type="button">${this.current === this.steps.length - 1 ? 'Finish' : 'Next'}</button>
      </div>
      <label class="tour-dont"><input type="checkbox" data-tour-dont> Do not show this again</label>`;
    card.querySelector('[data-tour-next]')?.addEventListener('click', () => this.next());
    card.querySelector('[data-tour-prev]')?.addEventListener('click', () => this.prev());
    card.querySelector('[data-tour-skip]')?.addEventListener('click', () => this.close(true));
    card.querySelector('[data-tour-dont]')?.addEventListener('change', (event) => {
      if (event.target.checked) this.onDontShow?.();
    });
    card.querySelector('[data-tour-next]')?.focus({ preventScroll: true });
  }
}
