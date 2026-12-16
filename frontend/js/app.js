'use strict';

const WS_BASE    = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}`;
const IS_DESKTOP = Boolean(window.downlink?.isDesktop);
const SVG_NS     = 'http://www.w3.org/2000/svg';

const HISTORY_KEY         = 'downlink_history';
const NOTIF_KEY           = 'downlink_notifications';
const HISTORY_MAX         = 50;
const HEALTH_EVERY_MS     = 15000;
const HEALTH_TIMEOUT_MS   = 3000;
const POLL_MS             = 800;
const QUEUE_STAGGER_MS    = 150;
const PREVIEW_DEBOUNCE_MS = 500;
const TOAST_MS            = 5000;
const TOAST_LONG_MS       = 8000;
const URL_SHORT           = 70;

const QUALITIES     = ['best', '4k', '1440p', '1080p', '720p'];
const AUDIO_FORMATS = ['mp3', 'flac', 'wav', 'opus', 'aac', 'alac'];
const THEMES        = ['system', 'light', 'dark'];
const VIEWS         = ['downloads', 'library', 'settings'];
const OPENABLE      = ['mp4', 'mkv', 'webm', 'mov', 'avi', 'mp3', 'flac', 'wav', 'opus', 'm4a', 'aac', 'ogg', 'jpg', 'jpeg', 'png', 'gif', 'webp', 'pdf'];
const FILE_TYPES = {
  video: ['mp4', 'mkv', 'webm', 'avi', 'mov', 'flv', 'wmv'],
  audio: ['mp3', 'flac', 'wav', 'opus', 'aac', 'm4a', 'ogg', 'alac'],
  image: ['jpg', 'jpeg', 'png', 'gif', 'webp', 'svg', 'bmp'],
  doc:   ['pdf', 'docx', 'xlsx', 'pptx', 'txt', 'html', 'zip', 'rar', 'epub'],
};

const ENGINE_OFFLINE = 'Downlink did not get a response from its engine. Restart Downlink and retry.';
const KIND_LABEL     = { error: 'Error', warning: 'Warning', success: 'Success' };
const TOAST_ICON     = { success: 'circle-check', error: 'circle-alert', info: 'info' };

const S = {
  storageData:  [],
  mode:         'video',
  quality:      '1080p',
  audioFmt:     'mp3',
  notifEnabled: false,
  starting:     false,
  view:         'downloads',
};

const items        = [];
const previewCache = new Map();
let nextItemId     = 0;
let noticeKey      = '';
let previewTimer   = 0;
let previewAbort   = null;
let engineOnline   = null;

const el = (id) => document.getElementById(id);

const els = {
  urlInput:           el('urlInput'),
  urlField:           document.querySelector('.url-field'),
  urlError:           el('urlError'),
  clearBtn:           el('clearBtn'),
  downloadBtn:        el('downloadBtn'),
  downloadLabel:      el('downloadLabel'),
  previewPanel:       el('previewPanel'),
  previewThumb:       el('previewThumb'),
  previewTitle:       el('previewTitle'),
  previewMeta:        el('previewMeta'),
  notice:             el('notice'),
  downloadList:       el('downloadList'),
  emptyDownloads:     el('emptyDownloads'),
  clearFinishedBtn:   el('clearFinishedBtn'),
  clearHistoryBtn:    el('clearHistoryBtn'),
  exportCsvBtn:       el('exportCsvBtn'),
  exportJsonBtn:      el('exportJsonBtn'),
  filesTableBody:     el('filesTableBody'),
  folderPath:         el('folderPath'),
  openFolderBtn:      el('openFolderBtn'),
  fileSearch:         el('fileSearch'),
  fileCount:          el('fileCount'),
  refreshBtn:         el('refreshBtn'),
  storageBarFill:     el('storageBarFill'),
  storageLabel:       el('storageLabel'),
  serverDot:          el('serverDot'),
  serverLabel:        el('serverLabel'),
  updateBtnSettings:  el('updateBtnSettings'),
  notifSwitch:        el('notifSwitch'),
  blockVideo:         el('blockVideo'),
  blockAudio:         el('blockAudio'),
  logBody:            el('logBody'),
  logClearBtn:        el('logClearBtn'),
  toastContainer:     el('toastContainer'),
  updateBar:          el('updateBar'),
  updateBarText:      el('updateBarText'),
  updateInstallBtn:   el('updateInstallBtn'),
  updateBarDismiss:   el('updateBarDismiss'),
  cookieDropZone:     el('cookieDropZone'),
  cookieFileInput:    el('cookieFileInput'),
  cookiePickBtn:      el('cookiePickBtn'),
  cookieResult:       el('cookieResult'),
  cookieStatusBadge:  el('cookieStatusBadge'),
  settingsFolderPath: el('settingsFolderPath'),
  aboutText:          el('aboutText'),
  supportBtn:         el('supportBtn'),
  supportBtnSettings: el('supportBtnSettings'),
  supportCard:        el('supportCard'),
  confirmDialog:      el('confirmDialog'),
  confirmTitle:       el('confirmTitle'),
  confirmBody:        el('confirmBody'),
  confirmOk:          el('confirmOk'),
  srStatus:           el('srStatus'),
};

class ApiError extends Error {
  constructor(message, requestId = '') {
    super(message);
    this.requestId = requestId;
  }
}

async function api(path, options) {
  let res;
  try {
    res = await fetch(path, options);
  } catch (err) {
    if (err.name === 'AbortError') throw err;
    throw new ApiError(ENGINE_OFFLINE);
  }
  const requestId = res.headers.get('x-request-id') || '';
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = typeof body.detail === 'string' ? body.detail : `The engine returned an error (code ${res.status}). Retry in a moment.`;
    throw new ApiError(detail, requestId);
  }
  return res;
}

function h(tag, className = '', text = '') {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function icon(name, extraClass = '') {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('class', `icon ${extraClass}`.trim());
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(SVG_NS, 'use');
  use.setAttribute('href', `#i-${name}`);
  svg.append(use);
  return svg;
}

function shorten(text, max) {
  return text.length > max ? `${text.slice(0, max)}...` : text;
}

function fmtBytes(b) {
  if (!b || b < 0) return '-';
  if (b < 1024)      return `${b} B`;
  if (b < 1024 ** 2) return `${(b / 1024).toFixed(1)} KB`;
  if (b < 1024 ** 3) return `${(b / 1024 ** 2).toFixed(1)} MB`;
  return `${(b / 1024 ** 3).toFixed(2)} GB`;
}

function fmtDur(s) {
  if (!s) return '';
  const hours = Math.floor(s / 3600);
  const min = Math.floor((s % 3600) / 60);
  const sec = String(Math.floor(s % 60)).padStart(2, '0');
  return hours ? `${hours}:${String(min).padStart(2, '0')}:${sec}` : `${min}:${sec}`;
}

function fmtWhen(ts) {
  return new Date(ts).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
}

function extOf(name) {
  const parts = name.split('.');
  return parts.length > 1 ? parts.pop().toLowerCase() : '';
}

function fileType(ext) {
  const hit = Object.entries(FILE_TYPES).find(([, exts]) => exts.includes(ext));
  return hit ? hit[0] : 'other';
}

function isHttpUrl(text) {
  try {
    return ['http:', 'https:'].includes(new URL(text).protocol);
  } catch {
    return false;
  }
}

function isEditable(node) {
  return node instanceof HTMLElement && (node.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(node.tagName));
}

function announce(text) {
  els.srStatus.textContent = '';
  els.srStatus.textContent = text;
}

function buildNotice({ kind, title, cause, requestId = '', actions = [], compact = false }) {
  const box = h('div', `notice ${kind}${compact ? ' compact' : ''}`);
  box.setAttribute('role', kind === 'error' ? 'alert' : 'status');
  const body = h('div', 'notice-body');
  body.append(h('p', 'notice-label', KIND_LABEL[kind]), h('p', 'notice-title', title));
  if (cause) body.append(h('p', 'notice-cause', cause));
  if (requestId) body.append(h('p', 'notice-ref', `Request ID: ${requestId}`));
  if (actions.length) {
    const row = h('div', 'notice-actions');
    actions.slice(0, 2).forEach((action, i) => {
      const btn = h('button', `btn btn-sm ${i === 0 ? 'btn-primary' : 'btn-secondary'}`, action.label);
      btn.type = 'button';
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          await action.onClick();
        } finally {
          btn.disabled = false;
        }
      });
      row.append(btn);
    });
    body.append(row);
  }
  box.append(body);
  return box;
}

function showNotice(key, options) {
  noticeKey = key;
  els.notice.replaceChildren(buildNotice(options));
}

function clearNotice(key) {
  if (key && key !== noticeKey) return;
  noticeKey = '';
  els.notice.replaceChildren();
}

function toast(type, title, detail = '', ms = TOAST_MS, action = null) {
  const t = h('div', `toast ${type}`);
  const ico = icon(TOAST_ICON[type] || 'info');
  ico.classList.add('toast-ico');
  const body = h('div', 'toast-body');
  body.append(h('p', 'toast-title', title));
  if (detail) body.append(h('p', 'toast-detail', detail));
  t.append(ico, body);
  if (action) {
    const btn = h('button', 'btn btn-secondary btn-sm', action.label);
    btn.type = 'button';
    btn.addEventListener('click', action.onClick);
    t.append(btn);
  }
  const close = h('button', 'btn btn-ghost btn-icon btn-sm');
  close.type = 'button';
  close.setAttribute('aria-label', 'Dismiss notification');
  close.append(icon('x'));
  close.addEventListener('click', () => t.remove());
  t.append(close);
  els.toastContainer.prepend(t);
  if (ms > 0) setTimeout(() => t.remove(), ms);
}

function confirmAction({ title, body, okLabel, danger = false }) {
  els.confirmTitle.textContent = title;
  els.confirmBody.textContent = body;
  els.confirmOk.textContent = okLabel;
  els.confirmDialog.classList.toggle('danger', danger);
  return new Promise((resolve) => {
    els.confirmDialog.addEventListener('close', () => resolve(els.confirmDialog.returnValue === 'confirm'), { once: true });
    els.confirmDialog.showModal();
  });
}

function appendLog(text, cls) {
  els.logBody.querySelector('.log-empty')?.remove();
  els.logBody.append(h('p', cls, text));
  els.logBody.scrollTop = els.logBody.scrollHeight;
}

function logClass(raw) {
  if (/\[(ERROR|FAIL)\]/.test(raw)) return 'log-line err';
  if (/\[WARN\]/.test(raw))         return 'log-line warn';
  if (/\[OK\]/.test(raw))           return 'log-line ok';
  return 'log-line';
}

function logLine(msg) {
  const raw = String(msg).trim();
  const tagged = /^\[[A-Z]+\]/.test(raw) ? raw : `[INFO] ${raw}`;
  const ts = new Date().toLocaleTimeString('en-GB', { hour12: false });
  appendLog(`${ts}  ${tagged}`, logClass(tagged));
}

function showView(name) {
  S.view = name;
  VIEWS.forEach((v) => {
    el(`view-${v}`).hidden = v !== name;
  });
  document.querySelectorAll('.nav-item').forEach((btn) => {
    if (btn.dataset.view === name) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  });
  el('main').scrollTop = 0;
  el(`title-${name}`).focus({ preventScroll: true });
  if (name === 'library')  loadFiles();
  if (name === 'settings') { loadCookieStatus(); loadFiles(); }
}

function initNav() {
  document.querySelectorAll('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => showView(btn.dataset.view));
  });
}

function initUpdater() {
  if (!IS_DESKTOP) return;
  window.downlink.onUpdater((data) => {
    if (data.event === 'available') {
      toast('info', `Update available: v${data.version}`, 'Downloading in the background.', TOAST_LONG_MS);
      logLine(`[INFO] Update available: v${data.version}`);
    }
    if (data.event === 'downloaded') {
      els.updateBarText.textContent = `Downlink v${data.version} is ready to install.`;
      els.updateBar.classList.remove('hidden');
      logLine(`[OK] Update downloaded: v${data.version}. Restart to install.`);
    }
    if (data.event === 'error') logLine(`[WARN] Updater: ${data.message}`);
  });
  els.updateInstallBtn.addEventListener('click', () => window.downlink.installUpdate());
  els.updateBarDismiss.addEventListener('click', () => els.updateBar.classList.add('hidden'));
}

async function initSupport() {
  if (!IS_DESKTOP || !(await window.downlink.supportAvailable())) return;
  [els.supportBtn, els.supportCard].forEach((node) => node.classList.remove('hidden'));
  [els.supportBtn, els.supportBtnSettings].forEach((btn) => btn.addEventListener('click', () => window.downlink.openSupport()));
}

function initTheme() {
  const refresh = () => THEMES.forEach((t) => el(`theme-${t}`).setAttribute('aria-pressed', String(window.themePreference.get() === t)));
  THEMES.forEach((t) => el(`theme-${t}`).addEventListener('click', () => {
    window.themePreference.set(t);
    refresh();
  }));
  refresh();
}

function setPressed(id, pressed) {
  el(id)?.setAttribute('aria-pressed', String(pressed));
}

function setMode(mode) {
  S.mode = mode;
  setPressed('modeVideo', mode === 'video');
  setPressed('modeAudio', mode === 'audio');
  els.blockVideo.classList.toggle('hidden', mode !== 'video');
  els.blockAudio.classList.toggle('hidden', mode !== 'audio');
}

function setQuality(value) {
  S.quality = value;
  QUALITIES.forEach((q) => setPressed(`q-${q}`, q === value));
}

function setAudioFmt(fmt) {
  S.audioFmt = fmt;
  AUDIO_FORMATS.forEach((f) => setPressed(`a-${f}`, f === fmt));
}

function initFormat() {
  el('modeVideo').addEventListener('click', () => setMode('video'));
  el('modeAudio').addEventListener('click', () => setMode('audio'));
  QUALITIES.forEach((q) => el(`q-${q}`).addEventListener('click', () => setQuality(q)));
  AUDIO_FORMATS.forEach((f) => el(`a-${f}`).addEventListener('click', () => setAudioFmt(f)));
  setQuality(S.quality);
}

function renderNotifSwitch() {
  els.notifSwitch.setAttribute('aria-checked', String(S.notifEnabled));
}

function initNotif() {
  S.notifEnabled = 'Notification' in window && Notification.permission === 'granted' && localStorage.getItem(NOTIF_KEY) === '1';
  renderNotifSwitch();
  els.notifSwitch.addEventListener('click', async () => {
    if (!('Notification' in window)) {
      toast('info', 'Notifications are not supported', 'This system does not offer desktop notifications.');
      return;
    }
    if (S.notifEnabled) {
      S.notifEnabled = false;
    } else {
      const permission = Notification.permission === 'default' ? await Notification.requestPermission() : Notification.permission;
      S.notifEnabled = permission === 'granted';
      if (!S.notifEnabled) toast('info', 'Notifications are blocked', 'Allow notifications for Downlink in your system settings, then try again.', TOAST_LONG_MS);
    }
    localStorage.setItem(NOTIF_KEY, S.notifEnabled ? '1' : '0');
    renderNotifSwitch();
  });
}

function sendNotif(title, body) {
  if (S.notifEnabled && Notification.permission === 'granted') new Notification(`Downlink: ${title}`, { body });
}

function hidePreview() {
  els.previewPanel.classList.add('hidden');
  els.previewPanel.classList.remove('loading');
}

function renderPreview(data, url) {
  els.previewPanel.classList.remove('loading');
  if (data.thumbnail && data.thumbnail.startsWith('https://')) els.previewThumb.src = data.thumbnail;
  else els.previewThumb.removeAttribute('src');
  els.previewTitle.textContent = data.title || url;
  const parts = [];
  if (data.uploader)    parts.push(data.uploader);
  if (data.duration)    parts.push(fmtDur(data.duration));
  if (data.is_playlist) parts.push(`Playlist, ${data.count} items`);
  els.previewMeta.textContent = parts.join(' - ');
}

async function loadPreview(url) {
  previewAbort = new AbortController();
  els.previewThumb.removeAttribute('src');
  els.previewTitle.textContent = 'Loading';
  els.previewMeta.textContent = 'Loading';
  els.previewPanel.classList.add('loading');
  els.previewPanel.classList.remove('hidden');
  try {
    const cached = previewCache.get(url);
    const data = cached || await (await api(`/preview?url=${encodeURIComponent(url)}`, { signal: previewAbort.signal })).json();
    previewCache.set(url, data);
    renderPreview(data, url);
  } catch (err) {
    if (err.name === 'AbortError') return;
    hidePreview();
    logLine(`[WARN] Preview unavailable: ${err.message}`);
  }
}

function setFieldError(message) {
  els.urlError.textContent = message;
  els.urlError.classList.toggle('hidden', !message);
  els.urlField.classList.toggle('invalid', Boolean(message));
  els.urlInput.setAttribute('aria-invalid', String(Boolean(message)));
}

function onUrlInput() {
  setFieldError('');
  clearNotice('start');
  els.clearBtn.classList.toggle('hidden', !els.urlInput.value.trim());
  clearTimeout(previewTimer);
  previewAbort?.abort();
  hidePreview();
  const value = els.urlInput.value.trim();
  if (value && !value.includes(',') && isHttpUrl(value)) previewTimer = setTimeout(() => loadPreview(value), PREVIEW_DEBOUNCE_MS);
}

function setUrl(text) {
  els.urlInput.value = text;
  onUrlInput();
}

function initUrl() {
  els.urlInput.addEventListener('input', onUrlInput);
  els.urlInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') startDownload();
  });
  els.clearBtn.addEventListener('click', () => {
    setUrl('');
    els.urlInput.focus();
  });
  els.downloadBtn.addEventListener('click', startDownload);
  document.addEventListener('paste', (e) => {
    if (isEditable(e.target)) return;
    const text = (e.clipboardData?.getData('text') || '').trim();
    if (!text) return;
    showView('downloads');
    setUrl(text);
    els.urlInput.focus();
  });
}

function parseUrls(raw) {
  const urls = raw.split(',').map((u) => u.trim()).filter(Boolean);
  if (!urls.length) return { error: 'Paste a link to download.' };
  const bad = urls.find((u) => !isHttpUrl(u));
  if (bad) return { error: `"${shorten(bad, URL_SHORT)}" is not a valid link. Links must start with http:// or https://.` };
  return { urls };
}

function setStarting(starting) {
  S.starting = starting;
  els.downloadBtn.disabled = starting;
  els.downloadLabel.textContent = starting ? 'Starting' : 'Download';
}

async function submitDownloads(urls, mode, quality, audioFmt) {
  const res = await api('/download', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url: urls.join(','), mode, quality, audio_fmt: audioFmt }),
  });
  const jobIds = (await res.json()).job_ids || [];
  if (!jobIds.length) throw new ApiError('The engine returned no downloads. Retry in a moment.');
  jobIds.forEach((jobId, i) => {
    const url = urls[i] || jobId;
    const item = addItem({ jobId, url, mode, quality, audioFmt, status: 'queued', title: previewCache.get(url)?.title || shorten(url, URL_SHORT), thumbnail: previewCache.get(url)?.thumbnail || '' });
    setTimeout(() => track(item), i * QUEUE_STAGGER_MS);
  });
  logLine(`Download started: ${urls[0]}${urls.length > 1 ? ` (+${urls.length - 1} more)` : ''}`);
}

async function startDownload() {
  if (S.starting) return;
  const parsed = parseUrls(els.urlInput.value);
  if (parsed.error) {
    setFieldError(parsed.error);
    els.urlInput.focus();
    return;
  }
  setStarting(true);
  clearNotice('start');
  try {
    await submitDownloads(parsed.urls, S.mode, S.quality, S.audioFmt);
    setUrl('');
  } catch (err) {
    logLine(`[FAIL] ${err.message}`);
    showNotice('start', {
      kind: 'error',
      title: 'Could not start the download',
      cause: err.message,
      requestId: err.requestId,
      actions: [{ label: 'Retry', onClick: startDownload }, { label: 'Dismiss', onClick: () => clearNotice('start') }],
    });
    checkServer();
  } finally {
    setStarting(false);
  }
}

function readHistory() {
  try {
    const parsed = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]');
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    logLine('[WARN] Saved history was unreadable and has been reset');
    return [];
  }
}

function saveHistory() {
  const finished = items.filter((i) => i.finished).slice(0, HISTORY_MAX);
  items.filter((i) => i.finished && !finished.includes(i)).forEach(removeNode);
  localStorage.setItem(HISTORY_KEY, JSON.stringify(finished.map((i) => ({
    url: i.url, title: i.title, status: i.status, type: i.type, mode: i.mode, quality: i.quality,
    audioFmt: i.audioFmt, files: i.files, message: i.message, timestamp: i.timestamp,
  }))));
}

function removeNode(item) {
  item.stop?.();
  item.ui?.li.remove();
  const at = items.indexOf(item);
  if (at >= 0) items.splice(at, 1);
}

function syncListChrome() {
  els.emptyDownloads.classList.toggle('hidden', items.length > 0);
  els.clearFinishedBtn.classList.toggle('hidden', !items.some((i) => i.finished));
}

function addItem(fields, { atEnd = false } = {}) {
  const item = {
    id: ++nextItemId, jobId: '', url: '', title: '', thumbnail: '', mode: 'video', quality: 'best', audioFmt: 'mp3',
    status: 'queued', percent: 0, message: '', trackInfo: '', type: '', files: [], finished: false, cancelling: false,
    timestamp: Date.now(), logSeen: 0, stop: null, ui: null, ...fields,
  };
  buildItemNode(item);
  if (atEnd) {
    items.push(item);
    els.downloadList.append(item.ui.li);
  } else {
    items.unshift(item);
    els.downloadList.prepend(item.ui.li);
  }
  refreshItem(item);
  syncListChrome();
  return item;
}

function loadSavedItems() {
  readHistory().forEach((rec) => addItem({
    url: String(rec.url || ''), title: String(rec.title || rec.url || ''), status: rec.status || 'done', type: rec.type || '',
    mode: rec.mode || 'video', quality: rec.quality || 'best', audioFmt: rec.audioFmt || 'mp3',
    files: Array.isArray(rec.files) ? rec.files : [], message: String(rec.message || ''),
    timestamp: rec.timestamp || Date.now(), finished: true,
  }, { atEnd: true }));
  syncListChrome();
}

function buildItemNode(item) {
  const li = h('li', 'dl-item');
  const thumb = h('div', 'dl-thumb');
  const main = h('div', 'dl-main');
  const title = h('p', 'dl-title');
  const status = h('p', 'dl-status');
  const bar = h('div', 'dl-bar');
  const fill = h('div', 'dl-bar-fill');
  bar.append(fill);
  main.append(title, status, bar);
  const actions = h('div', 'dl-actions');
  li.append(thumb, main, actions);
  item.ui = { li, thumb, title, status, bar, fill, actions, notice: null, shape: '', thumbSrc: null };
}

function statusText(item) {
  if (item.status === 'queued')    return 'Waiting to start';
  if (item.cancelling)             return 'Cancelling';
  if (item.status === 'cancelled') return 'Cancelled';
  if (item.status === 'done') {
    const count = item.files.length > 1 ? ` - ${item.files.length} files` : '';
    return `Saved${count} - ${fmtWhen(item.timestamp)}`;
  }
  const pct = item.percent > 0 ? `${Math.round(item.percent)}%` : '';
  return [item.trackInfo, pct, item.message].filter(Boolean).join(' - ') || 'Downloading';
}

function actionButton(label, onClick, { iconName = '', cls = 'btn-secondary', ariaLabel = '' } = {}) {
  const btn = h('button', `btn btn-sm ${cls}`);
  btn.type = 'button';
  if (iconName) btn.append(icon(iconName));
  if (label) btn.append(document.createTextNode(label));
  if (ariaLabel) btn.setAttribute('aria-label', ariaLabel);
  btn.addEventListener('click', onClick);
  return btn;
}

function itemActions(item) {
  const removeBtn = actionButton('', () => removeItem(item), { iconName: 'x', cls: 'btn-ghost btn-icon', ariaLabel: 'Remove from list' });
  const firstFile = item.files.length === 1 ? item.files[0] : '';
  if (!item.finished) {
    const cancel = actionButton('Cancel', () => cancelItem(item), { cls: 'btn-secondary' });
    cancel.disabled = item.cancelling;
    return [cancel];
  }
  if (item.status === 'done') {
    const list = [];
    if (IS_DESKTOP && firstFile && OPENABLE.includes(extOf(firstFile))) list.push(actionButton('Open', () => window.downlink.openFile(firstFile), { iconName: 'external-link' }));
    if (IS_DESKTOP && item.files.length) list.push(actionButton('Show in folder', () => window.downlink.showInFolder(item.files[0]), { iconName: 'folder' }));
    return [...list, removeBtn];
  }
  if (item.status === 'cancelled') return [actionButton('Retry', () => retryItem(item), { iconName: 'rotate-cw' }), removeBtn];
  return [];
}

function refreshItem(item) {
  const ui = item.ui;
  const failed = item.status === 'error';
  ui.title.textContent = item.title || item.url;
  ui.title.title = item.url;
  ui.status.textContent = statusText(item);
  ui.status.classList.toggle('done', item.status === 'done');
  ui.status.hidden = failed;
  ui.bar.hidden = item.finished;
  ui.fill.classList.toggle('indet', !item.finished && item.percent <= 0);
  ui.fill.style.width = !item.finished && item.percent > 0 ? `${Math.min(item.percent, 100)}%` : '';

  const thumbSrc = item.thumbnail && item.thumbnail.startsWith('https://') ? item.thumbnail : '';
  if (ui.thumbSrc !== thumbSrc || !ui.thumb.firstChild) {
    ui.thumbSrc = thumbSrc;
    if (thumbSrc) {
      const img = h('img');
      img.alt = '';
      img.referrerPolicy = 'no-referrer';
      img.src = thumbSrc;
      ui.thumb.replaceChildren(img);
    } else {
      ui.thumb.replaceChildren(icon(item.mode === 'audio' ? 'music' : 'film'));
    }
  }

  const shape = `${item.status}|${item.cancelling}|${item.files.length}`;
  if (ui.shape !== shape) {
    ui.shape = shape;
    ui.actions.replaceChildren(...itemActions(item));
    ui.notice?.remove();
    ui.notice = null;
    if (failed) {
      ui.notice = buildNotice({
        kind: 'error',
        title: 'Download failed',
        cause: item.message || 'The download failed. Check the activity log and retry.',
        compact: true,
        actions: [{ label: 'Retry', onClick: () => retryItem(item) }, { label: 'Remove', onClick: () => removeItem(item) }],
      });
      ui.li.append(ui.notice);
    }
  }
}

function removeItem(item) {
  removeNode(item);
  saveHistory();
  syncListChrome();
}

async function retryItem(item) {
  try {
    await submitDownloads([item.url], item.mode, item.quality, item.audioFmt);
    removeItem(item);
  } catch (err) {
    toast('error', 'Retry failed', err.message, TOAST_LONG_MS);
    logLine(`[FAIL] Retry failed: ${err.message}`);
  }
}

async function cancelItem(item) {
  item.cancelling = true;
  refreshItem(item);
  try {
    await api(`/job/${item.jobId}/cancel`, { method: 'POST' });
  } catch (err) {
    item.cancelling = false;
    refreshItem(item);
    toast('error', 'Could not cancel', err.message);
  }
}

function track(item) {
  if (item.finished) return;
  let pollTimer = 0;
  let socket = null;
  item.stop = () => {
    clearInterval(pollTimer);
    socket?.close();
  };
  const startPolling = () => {
    if (pollTimer || item.finished) return;
    pollTimer = setInterval(async () => {
      try {
        onJob(item, await (await api(`/job/${item.jobId}`)).json());
      } catch (err) {
        if (err.requestId) failLostItem(item);
        else logLine(`[WARN] Lost contact with the engine: ${err.message}`);
      }
    }, POLL_MS);
  };
  try {
    socket = new WebSocket(`${WS_BASE}/ws/${item.jobId}`);
  } catch {
    startPolling();
    return;
  }
  socket.onmessage = (e) => {
    try {
      onJob(item, JSON.parse(e.data));
    } catch (err) {
      logLine(`[WARN] Unreadable progress update: ${err.message}`);
    }
  };
  socket.onerror = startPolling;
  socket.onclose = startPolling;
}

function failLostItem(item) {
  finishItem(item, 'error', { message: 'The engine no longer has this download. Retry it.' });
}

function showNewJobLog(item, job) {
  if (!Array.isArray(job.log)) return;
  job.log.slice(item.logSeen).forEach((entry) => appendLog(entry, logClass(entry)));
  item.logSeen = job.log.length;
}

function onJob(item, job) {
  if (item.finished) return;
  showNewJobLog(item, job);
  if (job.title && job.title !== item.url) item.title = job.title;
  if (job.status === 'queued' || job.status === 'downloading') {
    Object.assign(item, { status: job.status, percent: job.percent || 0, message: job.message || '', trackInfo: job.track_info || '' });
    refreshItem(item);
  } else if (job.status === 'done') {
    finishItem(item, 'done', { files: job.files || [], type: job.type || item.mode, message: job.message || '' });
  } else if (job.status === 'error') {
    finishItem(item, 'error', { message: job.message || 'The download failed. Check the activity log and retry.' });
  } else if (job.status === 'cancelled') {
    finishItem(item, 'cancelled', {});
  }
}

function finishItem(item, status, fields) {
  item.stop?.();
  Object.assign(item, fields, { status, finished: true, cancelling: false, percent: status === 'done' ? 100 : 0, timestamp: Date.now() });
  refreshItem(item);
  saveHistory();
  syncListChrome();
  if (status === 'done') {
    toast('success', 'Download complete', item.title, TOAST_MS, IS_DESKTOP ? { label: 'Open folder', onClick: () => window.downlink.openDownloadsFolder() } : null);
    sendNotif('Download complete', item.title);
    announce(`Download complete: ${item.title}`);
    logLine(`[OK] Complete: ${item.title}`);
  } else if (status === 'error') {
    toast('error', 'Download failed', item.message, TOAST_LONG_MS);
    sendNotif('Download failed', item.message);
    announce(`Download failed: ${item.message}`);
  } else {
    logLine(`[INFO] Cancelled: ${item.title}`);
    announce(`Download cancelled: ${item.title}`);
  }
}

function initList() {
  els.clearFinishedBtn.addEventListener('click', () => {
    items.filter((i) => i.finished).forEach((i) => removeNode(i));
    saveHistory();
    syncListChrome();
  });
}

function csvCell(value) {
  const text = String(value ?? '');
  const guarded = /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
  return `"${guarded.replace(/"/g, '""')}"`;
}

function exportHistory(fmt) {
  const finished = items.filter((i) => i.finished);
  if (!finished.length) {
    toast('info', 'Nothing to export', 'Finished downloads appear here once you have some.');
    return;
  }
  let content;
  let mime;
  if (fmt === 'csv') {
    const rows = [['Title', 'URL', 'Status', 'Type', 'Date']];
    finished.forEach((i) => rows.push([i.title, i.url, i.status, i.type, new Date(i.timestamp).toISOString()]));
    content = rows.map((r) => r.map(csvCell).join(',')).join('\n');
    mime = 'text/csv';
  } else {
    content = JSON.stringify(finished.map((i) => ({ title: i.title, url: i.url, status: i.status, type: i.type, timestamp: i.timestamp })), null, 2);
    mime = 'application/json';
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([content], { type: mime }));
  a.download = `downlink-history.${fmt}`;
  a.click();
  URL.revokeObjectURL(a.href);
}

async function clearHistory() {
  const ok = await confirmAction({
    title: 'Clear history?',
    body: 'This removes the finished downloads from the list. The files stay in your Downloads folder.',
    okLabel: 'Clear history',
    danger: true,
  });
  if (!ok) return;
  items.filter((i) => i.finished).forEach((i) => removeNode(i));
  saveHistory();
  syncListChrome();
  toast('success', 'History cleared');
}

function tableMessage(text) {
  const row = h('tr');
  const cell = h('td', '', text);
  cell.colSpan = 4;
  cell.style.textAlign = 'center';
  cell.style.color = 'var(--text-3)';
  row.append(cell);
  return row;
}

function tableNotice(options) {
  const row = h('tr');
  const cell = h('td');
  cell.colSpan = 4;
  cell.append(buildNotice(options));
  cell.style.textAlign = 'left';
  row.append(cell);
  return row;
}

async function loadFiles() {
  els.filesTableBody.replaceChildren(tableMessage('Loading'));
  try {
    const data = await (await api('/storage')).json();
    S.storageData = data.files || [];
    els.folderPath.textContent = data.folder || '';
    els.settingsFolderPath.textContent = data.folder || '';
    const used = data.total_bytes || 0;
    const pct = Math.min((used / (data.disk_total || 1)) * 100, 100);
    els.storageBarFill.style.width = `${pct}%`;
    els.storageBarFill.style.background = pct > 85 ? 'var(--err)' : pct > 65 ? 'var(--warn)' : '';
    els.storageLabel.textContent = `${fmtBytes(used)} used, ${fmtBytes(data.disk_free || 0)} free on this drive`;
    renderFiles();
  } catch (err) {
    els.filesTableBody.replaceChildren(tableNotice({
      kind: 'error',
      title: 'Could not load your files',
      cause: err.message,
      requestId: err.requestId,
      compact: true,
      actions: [{ label: 'Retry', onClick: loadFiles }],
    }));
    logLine(`[WARN] File list unavailable: ${err.message}`);
  }
}

function renderFiles() {
  const query = els.fileSearch.value.trim().toLowerCase();
  const files = S.storageData.filter((f) => f.name.toLowerCase().includes(query));
  els.fileCount.textContent = `${files.length} file${files.length === 1 ? '' : 's'}`;
  if (!files.length) {
    els.filesTableBody.replaceChildren(tableMessage(query ? 'No files match your search.' : 'No files yet. Downloads will appear here.'));
    return;
  }
  els.filesTableBody.replaceChildren(...files.map((f) => {
    const ext = extOf(f.name);
    const row = h('tr');
    const name = h('td', 'fn', f.name);
    name.title = f.name;
    const actions = h('td');
    if (IS_DESKTOP && OPENABLE.includes(ext)) actions.append(fileButton('Open', 'open', f.name));
    if (IS_DESKTOP) actions.append(fileButton('Show', 'reveal', f.name));
    actions.append(fileButton('Delete', 'delete', f.name, 'btn-danger-ghost'));
    row.append(name, h('td', 'type-badge', fileType(ext)), h('td', 'sz', f.size != null ? fmtBytes(f.size) : ''), actions);
    return row;
  }));
}

function fileButton(label, action, name, cls = 'btn-secondary') {
  const btn = h('button', `btn btn-sm ${cls}`, label);
  btn.type = 'button';
  btn.dataset.action = action;
  btn.dataset.name = name;
  btn.setAttribute('aria-label', `${label} ${name}`);
  return btn;
}

async function deleteFile(name) {
  const ok = await confirmAction({ title: 'Delete this file?', body: name, okLabel: 'Delete', danger: true });
  if (!ok) return;
  try {
    await api(`/files/${encodeURIComponent(name)}`, { method: 'DELETE' });
    toast('success', 'File deleted', name);
    loadFiles();
  } catch (err) {
    toast('error', 'Could not delete the file', err.requestId ? `${err.message} (Request ID: ${err.requestId})` : err.message, TOAST_LONG_MS);
  }
}

function initFiles() {
  els.openFolderBtn.classList.toggle('hidden', !IS_DESKTOP);
  els.openFolderBtn.addEventListener('click', () => window.downlink.openDownloadsFolder());
  els.refreshBtn.addEventListener('click', loadFiles);
  els.fileSearch.addEventListener('input', renderFiles);
  els.filesTableBody.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-action]');
    if (!btn) return;
    const { action, name } = btn.dataset;
    if (action === 'open')   window.downlink.openFile(name);
    if (action === 'reveal') window.downlink.showInFolder(name);
    if (action === 'delete') deleteFile(name);
  });
}

function showCookieBadge(data) {
  const b = els.cookieStatusBadge;
  if (!data.present) {
    b.textContent = 'No cookies';
    b.className = 'cookie-badge missing';
  } else if (!data.has_youtube) {
    b.textContent = `${data.cookies} cookies, no YouTube`;
    b.className = 'cookie-badge partial';
  } else {
    b.textContent = `${data.cookies} cookies, YouTube found`;
    b.className = 'cookie-badge ok';
  }
}

async function loadCookieStatus() {
  try {
    showCookieBadge(await (await api('/cookies-status')).json());
  } catch (err) {
    els.cookieStatusBadge.textContent = 'Unavailable';
    els.cookieStatusBadge.className = 'cookie-badge missing';
    logLine(`[WARN] Cookie status unavailable: ${err.message}`);
  }
}

function cookieFeedback(kind, text) {
  els.cookieResult.classList.remove('hidden');
  els.cookieResult.className = `cookie-feedback${kind ? ` ${kind}` : ''}`;
  els.cookieResult.textContent = text;
}

async function uploadCookies(file) {
  if (!file) return;
  if (!file.name.endsWith('.txt')) {
    cookieFeedback('err', 'Only .txt files are accepted. Export your cookies as cookies.txt and try again.');
    return;
  }
  cookieFeedback('', 'Validating');
  try {
    const res = await api('/upload-cookies', {
      method: 'POST',
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
      body: await file.text(),
    });
    const data = await res.json();
    cookieFeedback('ok', data.message);
    toast('success', 'Cookies saved', data.message);
    logLine(`[OK] Cookies updated: ${data.cookies} entries`);
    showCookieBadge({ present: true, cookies: data.cookies, has_youtube: data.has_youtube });
  } catch (err) {
    cookieFeedback('err', err.message);
    logLine(`[FAIL] Cookies: ${err.message}`);
  }
}

function initCookies() {
  els.cookiePickBtn.addEventListener('click', () => els.cookieFileInput.click());
  els.cookieFileInput.addEventListener('change', (e) => {
    uploadCookies(e.target.files[0]);
    e.target.value = '';
  });
  const zone = els.cookieDropZone;
  zone.addEventListener('dragover', (e) => {
    e.preventDefault();
    zone.classList.add('over');
  });
  zone.addEventListener('dragleave', () => zone.classList.remove('over'));
  zone.addEventListener('drop', (e) => {
    e.preventDefault();
    zone.classList.remove('over');
    uploadCookies(e.dataTransfer.files[0]);
  });
  zone.addEventListener('click', (e) => {
    if (!els.cookiePickBtn.contains(e.target)) els.cookieFileInput.click();
  });
}

async function doUpdate(btn) {
  const original = btn.replaceChildren.bind(btn, ...btn.childNodes);
  btn.disabled = true;
  btn.textContent = 'Updating';
  logLine('Updating yt-dlp...');
  try {
    const data = await (await api('/update-ytdlp', { method: 'POST' })).json();
    if (data.status === 'ok') {
      toast('success', 'yt-dlp updated', data.message);
      logLine('[OK] yt-dlp updated');
    } else {
      toast('error', 'Update failed', data.message, TOAST_LONG_MS);
      logLine(`[FAIL] Update failed: ${data.message}`);
    }
  } catch (err) {
    toast('error', 'Update failed', err.message, TOAST_LONG_MS);
    logLine(`[FAIL] Update request failed: ${err.message}`);
  } finally {
    original();
    btn.disabled = false;
  }
}

function applyHealth(health) {
  document.querySelectorAll('[data-engine-update]').forEach((node) => node.classList.toggle('hidden', !health.can_update));
  els.aboutText.textContent = `Downlink ${health.version}, yt-dlp ${health.ytdlp}`;
}

async function checkServer() {
  let online = false;
  try {
    const res = await fetch('/health', { signal: AbortSignal.timeout(HEALTH_TIMEOUT_MS) });
    online = res.ok;
    if (online) applyHealth(await res.json());
  } catch {
    online = false;
  }
  els.serverDot.className = `server-dot ${online ? 'online' : 'offline'}`;
  els.serverLabel.textContent = online ? 'Engine running' : 'Engine offline';
  if (online) {
    clearNotice('engine');
  } else if (engineOnline !== false) {
    showNotice('engine', {
      kind: 'error',
      title: 'The Downlink engine is not responding',
      cause: 'Downloads cannot start until it is back. If this continues, close and reopen Downlink.',
      actions: [{ label: 'Retry', onClick: checkServer }],
    });
    logLine('[ERROR] Engine is not responding');
  }
  engineOnline = online;
  return online;
}

function init() {
  initNav();
  initTheme();
  initUrl();
  initFormat();
  initNotif();
  initCookies();
  initUpdater();
  initFiles();
  initList();
  initSupport();

  els.updateBtnSettings.addEventListener('click', () => doUpdate(els.updateBtnSettings));
  els.logClearBtn.addEventListener('click', () => els.logBody.replaceChildren(h('p', 'log-empty', 'No activity yet')));
  els.clearHistoryBtn.addEventListener('click', clearHistory);
  els.exportCsvBtn.addEventListener('click', () => exportHistory('csv'));
  els.exportJsonBtn.addEventListener('click', () => exportHistory('json'));

  loadSavedItems();
  checkServer();
  setInterval(checkServer, HEALTH_EVERY_MS);
  logLine('Downlink started. Ready to download.');
}

document.addEventListener('DOMContentLoaded', init);
