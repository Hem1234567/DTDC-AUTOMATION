/* Throttled live browser thumbnail cards. */
import { escapeHTML } from './utils.js';

export function previewImageUrl(runId, version) {
  const params = new URLSearchParams();
  if (runId) params.set('run_id', runId);
  if (version) params.set('v', String(version));
  return `/api/preview/latest${params.toString() ? `?${params.toString()}` : ''}`;
}

export class BrowserPreview {
  constructor({ hosts, onExpand }) {
    this.hosts = hosts.filter(Boolean);
    this.onExpand = onExpand;
    this.lastVersion = null;
    this.lastPayload = null;
    this._bind();
  }

  _bind() {
    this.hosts.forEach((host) => {
      host.querySelector('[data-preview-expand]')?.addEventListener('click', () => {
        host.classList.toggle('expanded');
        if (host.classList.contains('expanded')) this.onExpand?.(this.lastPayload);
      });
    });
  }

  update(run, preview) {
    const payload = preview || run?.preview || {};
    this.lastPayload = { run, preview: payload };
    const version = payload?.version || Date.now();
    if (!payload?.available && this.lastVersion === null) {
      this._renderUnavailable(run, payload);
      return;
    }
    this.lastVersion = version;
    const url = previewImageUrl(run?.run_id, version);
    for (const host of this.hosts) {
      const img = host.querySelector('[data-preview-image]');
      const title = host.querySelector('[data-preview-title]');
      const privateOverlay = host.querySelector('[data-preview-private]');
      const hostLabel = host.querySelector('[data-preview-host-label]');
      const timeLabel = host.querySelector('[data-preview-time]');
      const wrap = host.querySelector('.preview-image-wrap');
      if (title) title.textContent = payload?.private ? 'Login page hidden' : (payload?.title || 'Browser preview');
      if (hostLabel) hostLabel.textContent = payload?.host || 'Waiting for the browser';
      if (timeLabel && payload?.updated_at) {
        timeLabel.textContent = new Date(payload.updated_at).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' });
      }
      if (wrap) wrap.classList.toggle('is-private', Boolean(payload?.private));
      if (privateOverlay) privateOverlay.hidden = !payload?.private;
      if (img) {
        if (payload?.available) {
          const target = url;
          if (img.dataset.src !== target) {
            img.dataset.src = target;
            const loader = new Image();
            loader.onload = () => {
              img.src = target;
              img.classList.add('is-loaded');
            };
            loader.onerror = () => {
              img.classList.remove('is-loaded');
            };
            loader.src = target;
          }
          img.alt = payload?.private ? 'Login page hidden for privacy' : `Live view of ${payload?.title || 'the automated browser'}`;
        } else {
          img.removeAttribute('src');
          img.classList.remove('is-loaded');
        }
      }
    }
  }

  _renderUnavailable(run, preview) {
    for (const host of this.hosts) {
      const img = host.querySelector('[data-preview-image]');
      if (img) {
        img.src = previewImageUrl(run?.run_id || '');
        img.alt = 'Browser preview starts with a run';
        img.classList.remove('is-loaded');
      }
      const title = host.querySelector('[data-preview-title]');
      if (title) title.textContent = preview?.private ? 'Login page hidden' : 'Browser preview';
      const wrap = host.querySelector('.preview-image-wrap');
      if (wrap) wrap.classList.toggle('is-private', Boolean(preview?.private));
    }
  }

  openLarge() {
    if (!this.lastPayload) return;
    const { run, preview } = this.lastPayload;
    const overlay = document.createElement('div');
    overlay.className = 'preview-large-overlay';
    overlay.innerHTML = `
      <div class="preview-large" role="dialog" aria-modal="true" aria-label="Live browser preview">
        <div class="preview-large-head">
          <div><span class="live-badge"><span class="live-dot"></span>Live browser</span><strong>${escapeHTML(preview?.private ? 'Login page hidden for privacy' : (preview?.title || 'Automated browser'))}</strong><span class="muted">${escapeHTML(preview?.host || '')}</span></div>
          <button class="ghost-icon" type="button" data-close-preview aria-label="Close preview">×</button>
        </div>
        <div class="preview-large-image ${preview?.private ? 'is-private' : ''}">
          <img src="${previewImageUrl(run?.run_id, preview?.version || Date.now())}" alt="Live view of the automated DTDC browser">
          ${preview?.private ? '<div class="preview-private">This page contains a login form, so the preview is blurred and never stored.</div>' : ''}
        </div>
        <p class="preview-large-note">Updates about every 2 seconds. Screenshots of login pages are blurred by the server.</p>
      </div>`;
    document.body.appendChild(overlay);
    document.body.classList.add('modal-open');
    const close = () => { overlay.remove(); document.body.classList.remove('modal-open'); document.removeEventListener('keydown', key); };
    const key = (event) => { if (event.key === 'Escape') close(); };
    document.addEventListener('keydown', key);
    overlay.querySelector('[data-close-preview]')?.addEventListener('click', close);
    overlay.addEventListener('click', (event) => { if (event.target === overlay) close(); });
    overlay.querySelector('[data-close-preview]')?.focus();
  }
}
