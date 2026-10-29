/* Office | Dashboard | Split switcher with keyboard support and persistence. */
import { withViewTransition } from './transitions.js';

const VIEWS = ['office', 'dashboard', 'split'];

export class ViewSwitcher {
  constructor({ root, initial = 'office', onChange, onPersist }) {
    this.root = root;
    this.onChange = onChange;
    this.onPersist = onPersist;
    this.buttons = [...root.querySelectorAll('[data-view]')];
    this.pill = root.querySelector('#switch-pill');
    this.current = VIEWS.includes(initial) ? initial : 'office';
    this.attention = false;
    this._bind();
    this.applyInitial();
    window.addEventListener('resize', () => this.reflow());
  }

  _bind() {
    this.buttons.forEach((button, index) => {
      button.addEventListener('click', () => this.setView(button.dataset.view));
      button.addEventListener('keydown', (event) => {
        if (!['ArrowRight', 'ArrowLeft', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
        event.preventDefault();
        let next = index;
        if (event.key === 'ArrowRight' || event.key === 'ArrowDown') next = (index + 1) % this.buttons.length;
        if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') next = (index - 1 + this.buttons.length) % this.buttons.length;
        if (event.key === 'Home') next = 0;
        if (event.key === 'End') next = this.buttons.length - 1;
        this.buttons[next].focus();
        if (!this.buttons[next].disabled) this.setView(this.buttons[next].dataset.view);
      });
    });
    document.addEventListener('keydown', (event) => {
      if (event.defaultPrevented) return;
      const tag = (event.target?.tagName || '').toLowerCase();
      if (['input', 'textarea', 'select'].includes(tag) || event.target?.isContentEditable) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const map = { '1': 'office', '2': 'dashboard', '3': 'split' };
      if (map[event.key]) {
        event.preventDefault();
        this.setView(map[event.key]);
      }
    });
  }

  _splitAllowed() {
    return window.innerWidth > 900;
  }

  applyInitial() {
    if (this.current === 'split' && !this._splitAllowed()) this.current = 'office';
    this._paint(false);
    this.onChange?.(this.current, { initial: true });
    requestAnimationFrame(() => this._positionPill());
  }

  setView(view, { persist = true, transition = true } = {}) {
    if (!VIEWS.includes(view)) return;
    if (view === 'split' && !this._splitAllowed()) {
      view = 'office';
    }
    if (view === this.current) {
      this._positionPill();
      return;
    }
    const apply = () => {
      this.current = view;
      this._paint(true);
      this._positionPill();
      this.onChange?.(view, { initial: false });
    };
    if (transition) withViewTransition(apply, 'view');
    else apply();
    if (persist) {
      try { localStorage.setItem('dtdc.view', view); } catch { /* private mode */ }
      this.onPersist?.(view);
    }
  }

  _paint(animate = true) {
    for (const button of this.buttons) {
      const active = button.dataset.view === this.current;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-checked', String(active));
      button.tabIndex = active ? 0 : -1;
    }
    this.root.dataset.view = this.current;
    if (!animate && this.pill) this.pill.style.transition = 'none';
    if (!animate && this.pill) requestAnimationFrame(() => { this.pill.style.transition = ''; });
    this.reflow();
  }

  _positionPill() {
    const active = this.buttons.find((button) => button.dataset.view === this.current);
    if (!active || !this.pill) return;
    const rootRect = this.root.getBoundingClientRect();
    const rect = active.getBoundingClientRect();
    this.pill.style.width = `${rect.width}px`;
    this.pill.style.transform = `translateX(${rect.left - rootRect.left - 3}px)`;
  }

  reflow() {
    if (!this.buttons.find((button) => button.dataset.view === 'split')) return;
    const splitButton = this.buttons.find((button) => button.dataset.view === 'split');
    const allowed = this._splitAllowed();
    splitButton.hidden = !allowed;
    if (!allowed && this.current === 'split') {
      this.setView('office', { transition: false });
      return;
    }
    requestAnimationFrame(() => this._positionPill());
  }

  setAttention(on) {
    this.attention = Boolean(on);
    for (const button of this.buttons) {
      let dot = button.querySelector('.attention-dot');
      if (on && !dot) {
        dot = document.createElement('span');
        dot.className = 'attention-dot';
        dot.setAttribute('aria-label', 'Needs your attention');
        button.appendChild(dot);
      } else if (!on && dot) {
        dot.remove();
      }
    }
  }

  setEnabled(enabled) {
    this.root.classList.toggle('is-disabled', !enabled);
    this.root.setAttribute('aria-disabled', String(!enabled));
  }
}
