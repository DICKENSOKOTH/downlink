const WS_BASE   = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}`;
const IS_DESKTOP = Boolean(window.downlink?.isDesktop);

const HISTORY_KEY       = 'downlink_history';
const HISTORY_MAX       = 50;
const HISTORY_SHOWN     = 8;
const HEALTH_EVERY_MS   = 15000;
const HEALTH_TIMEOUT_MS = 3000;
const POLL_MS           = 800;
const QUEUE_STAGGER_MS  = 150;
const QUEUE_CLEAR_MS    = 6000;
const TOAST_MS          = 5000;
const TOAST_LONG_MS     = 8000;
const URL_SHORT         = 50;
const URL_SHORT_RECENT  = 55;

const QUALITIES     = ['best', '4k', '1440p', '1080p', '720p'];
const AUDIO_FORMATS = ['mp3', 'flac', 'wav', 'opus', 'aac', 'alac'];

const S = {
  history:      JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]'),
  storageData:  [],
  downloading:  false,
  mode:         'video',
  quality:      '1080p',
  audioFmt:     'mp3',
  notifEnabled: false,
};

const logSeen = new Map();

const el = (id) => document.getElementById(id);

const els = {
  urlInput:           el('urlInput'),
  clearBtn:           el('clearBtn'),
  inspectBtn:         el('inspectBtn'),
  downloadBtn:        el('downloadBtn'),
  statusPanel:        el('statusPanel'),
  statusIconWrap:     el('statusIconWrap'),
  statusTitle:        el('statusTitle'),
  statusDetail:       el('statusDetail'),
  progressWrap:       el('progressWrap'),
  progressBar:        el('progressBar'),
  progressPct:        el('progressPct'),
  speedBadge:         el('speedBadge'),
  previewPanel:       el('previewPanel'),
  previewThumb:       el('previewThumb'),
  previewTitle:       el('previewTitle'),
  previewMeta:        el('previewMeta'),
  previewClose:       el('previewClose'),
  recentList:         el('recentList'),
  clearHistoryBtn:    el('clearHistoryBtn'),
  exportCsvBtn:       el('exportCsvBtn'),
  exportJsonBtn:      el('exportJsonBtn'),
  queueList:          el('queueList'),
  filesTableBody:     el('filesTableBody'),
  folderPath:         el('folderPath'),
  fileSearch:         el('fileSearch'),
  fileCount:          el('fileCount'),
  refreshBtn:         el('refreshBtn'),
  storageBarFill:     el('storageBarFill'),
  storageLabel:       el('storageLabel'),
  summaryText:        el('summaryText'),
  serverDot:          el('serverDot'),
  serverLabel:        el('serverLabel'),
  updateBtn:          el('updateBtn'),
  updateBtnSettings:  el('updateBtnSettings'),
  notifBtn:           el('notifBtn'),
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
};

const ICON = {
  idle:    `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`,
  loading: `<svg aria-hidden="true" class="spinning" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>`,
  done:    `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>`,
  error:   `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/></svg>`,
  video:   `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="7" width="15" height="10" rx="2"/><path d="m17 9 5-2v10l-5-2V9z"/></svg>`,
  audio:   `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>`,
  file:    `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>`,
  check:   `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><path d="m9 11 3 3L22 4"/></svg>`,
  alert:   `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`,
  info:    `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/></svg>`,
  close:   `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>`,
};

const V_LABEL = { best: 'Best', '4k': '4K', '1440p': '1440p', '1080p': '1080p', '720p': '720p' };
const V_CONT  = { best: 'MP4', '4k': 'MKV', '1440p': 'MKV', '1080p': 'MP4', '720p': 'MP4' };
const A_LABEL = { mp3: 'MP3 - 320k', flac: 'FLAC', wav: 'WAV', opus: 'Opus', aac: 'AAC', alac: 'ALAC' };

const FILE_TYPES = {
  video: ['mp4', 'mkv', 'webm', 'avi', 'mov', 'flv', 'wmv'],
  audio: ['mp3', 'flac', 'wav', 'opus', 'aac', 'm4a', 'ogg', 'alac'],
  image: ['jpg', 'jpeg', 'png', 'gif', 'webp', 'svg', 'bmp'],
  doc:   ['pdf', 'docx', 'xlsx', 'pptx', 'txt', 'html', 'zip', 'rar', 'epub'],
};

function esc(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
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

function fmtSpeed(bps) {
  return !bps || bps <= 0 ? '' : `${fmtBytes(bps)}/s`;
}

function fmtDur(s) {
  if (!s) return '';
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(Math.floor(s % 60)).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
}

function fileType(ext) {
  const hit = Object.entries(FILE_TYPES).find(([, exts]) => exts.includes(ext));
  return hit ? hit[0] : 'other';
}

function toast(type, title, detail = '', ms = TOAST_MS, action = null) {
  const icons = { done: ICON.check, error: ICON.alert, info: ICON.info };
  const t = document.createElement('div');
  t.className = `toast ${type}`;
  t.innerHTML = `<span class="toast-ico">${icons[type] || ICON.info}</span>
    <div class="toast-body"><p class="toast-title">${esc(title)}</p>${detail ? `<p class="toast-detail">${esc(detail)}</p>` : ''}</div>
    ${action ? '<button class="toast-action"></button>' : ''}
    <button class="toast-x" aria-label="Dismiss">${ICON.close}</button>`;
  t.querySelector('.toast-x').addEventListener('click', () => t.remove());
  if (action) {
    const btn = t.querySelector('.toast-action');
    btn.textContent = action.label;
    btn.addEventListener('click', action.onClick);
  }
  els.toastContainer.prepend(t);
  if (ms > 0) setTimeout(() => t.remove(), ms);
}

function appendLog(text, cls) {
  els.logBody.querySelector('.log-empty')?.remove();
  const p = document.createElement('p');
  p.className = cls;
  p.textContent = text;
  els.logBody.appendChild(p);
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
    if (data.event === 'error') {
      logLine(`[WARN] Updater: ${data.message}`);
    }
  });
  els.updateInstallBtn.onclick = () => window.downlink.installUpdate();
  els.updateBarDismiss.onclick = () => els.updateBar.classList.add('hidden');
}

function initNav() {
  document.querySelectorAll('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.nav-item').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.view').forEach((v) => v.classList.remove('active'));
      btn.classList.add('active');
      el(`view-${btn.dataset.view}`)?.classList.add('active');
      if (btn.dataset.view === 'files')    loadFiles();
      if (btn.dataset.view === 'settings') { loadCookieStatus(); loadFiles(); }
    });
  });
}

function setMode(mode) {
  S.mode = mode;
  el('modeVideo').classList.toggle('active', mode === 'video');
  el('modeAudio').classList.toggle('active', mode === 'audio');
  els.blockVideo.classList.toggle('hidden', mode !== 'video');
  els.blockAudio.classList.toggle('hidden', mode !== 'audio');
  updateSummary();
}

function setQuality(value) {
  S.quality = value;
  QUALITIES.forEach((q) => el(`q-${q}`)?.classList.toggle('active', q === value));
  updateSummary();
}

function setAudioFmt(fmt) {
  S.audioFmt = fmt;
  AUDIO_FORMATS.forEach((f) => el(`a-${f}`)?.classList.toggle('active', f === fmt));
  updateSummary();
}

function updateSummary() {
  els.summaryText.textContent = S.mode === 'video'
    ? `Video - ${V_LABEL[S.quality] || S.quality} - ${V_CONT[S.quality] || 'MP4'}`
    : `Audio - ${A_LABEL[S.audioFmt] || S.audioFmt.toUpperCase()}`;
}

function initFormat() {
  el('modeVideo').onclick = () => setMode('video');
  el('modeAudio').onclick = () => setMode('audio');
  QUALITIES.forEach((q) => { el(`q-${q}`).onclick = () => setQuality(q); });
  AUDIO_FORMATS.forEach((f) => { el(`a-${f}`).onclick = () => setAudioFmt(f); });
  updateSummary();
}

function updateNotifBtn() {
  const on = S.notifEnabled && Notification.permission === 'granted';
  els.notifBtn.style.color = on ? 'var(--accent-text)' : '';
}

function initNotif() {
  updateNotifBtn();
  els.notifBtn.onclick = async () => {
    if (!('Notification' in window)) {
      toast('error', 'Notifications are not supported on this system');
      return;
    }
    if (Notification.permission === 'granted') {
      S.notifEnabled = !S.notifEnabled;
    } else if (Notification.permission !== 'denied') {
      S.notifEnabled = (await Notification.requestPermission()) === 'granted';
    }
    updateNotifBtn();
  };
}

function sendNotif(title, body) {
  if (S.notifEnabled && Notification.permission === 'granted') {
    new Notification(`Downlink: ${title}`, { body });
  }
}

function initPreview() {
  els.inspectBtn.onclick = async () => {
    const url = els.urlInput.value.trim();
    if (!url) return;
    els.inspectBtn.disabled = true;
    logLine(`Fetching preview: ${url}`);
    try {
      const res = await fetch(`/preview?url=${encodeURIComponent(url)}`);
      if (!res.ok) throw new Error('The preview could not be loaded. Check the link and retry.');
      const data = await res.json();
      els.previewThumb.src = data.thumbnail || '';
      els.previewTitle.textContent = data.title || url;
      const parts = [];
      if (data.uploader)    parts.push(data.uploader);
      if (data.duration)    parts.push(fmtDur(data.duration));
      if (data.is_playlist) parts.push(`${data.count} tracks`);
      els.previewMeta.textContent = parts.join(' - ');
      els.previewPanel.classList.remove('hidden');
      logLine(`[OK] Preview: ${data.title || 'Unknown'}`);
    } catch (err) {
      els.previewPanel.classList.add('hidden');
      toast('error', 'Preview failed', err.message);
    } finally {
      els.inspectBtn.disabled = false;
    }
  };
  els.previewClose.onclick = () => els.previewPanel.classList.add('hidden');
}

async function doUpdate(btn) {
  const original = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = 'Updating...';
  logLine('Updating yt-dlp...');
  try {
    const data = await fetch('/update-ytdlp', { method: 'POST' }).then((r) => r.json());
    if (data.status === 'ok') {
      toast('done', 'yt-dlp updated', data.message);
      logLine('[OK] yt-dlp updated');
    } else {
      toast('error', 'Update failed', data.message);
      logLine(`[FAIL] Update failed: ${data.message}`);
    }
  } catch (err) {
    toast('error', 'Update failed', 'The engine did not respond. Restart Downlink and retry.');
    logLine(`[FAIL] Update request failed: ${err.message}`);
  } finally {
    btn.innerHTML = original;
    btn.disabled = false;
  }
}

function showCookieBadge(data) {
  const b = els.cookieStatusBadge;
  if (!data.present) {
    b.textContent = 'No cookies';
    b.className = 'cookie-badge missing';
  } else if (!data.has_youtube) {
    b.textContent = `${data.cookies} cookies (no YouTube)`;
    b.className = 'cookie-badge partial';
  } else {
    b.textContent = `${data.cookies} cookies, YouTube found`;
    b.className = 'cookie-badge ok';
  }
}

async function loadCookieStatus() {
  try {
    showCookieBadge(await fetch('/cookies-status').then((r) => r.json()));
  } catch (err) {
    els.cookieStatusBadge.textContent = 'Unavailable';
    els.cookieStatusBadge.className = 'cookie-badge missing';
    logLine(`[WARN] Cookie status unavailable: ${err.message}`);
  }
}

async function uploadCookies(file) {
  if (!file) return;
  if (!file.name.endsWith('.txt')) {
    toast('error', 'Wrong file type', 'Only .txt files are accepted.');
    return;
  }
  const r = els.cookieResult;
  r.classList.remove('hidden');
  r.className = 'cookie-feedback';
  r.textContent = 'Validating...';
  try {
    const text = await file.text();
    const res = await fetch('/upload-cookies', {
      method: 'POST',
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
      body: text,
    });
    const data = await res.json();
    if (!res.ok) {
      r.className = 'cookie-feedback err';
      r.textContent = data.detail || 'Upload failed. Check the file and retry.';
      toast('error', 'Cookies rejected', data.detail || '');
      logLine(`[FAIL] Cookies: ${data.detail}`);
      return;
    }
    r.className = 'cookie-feedback ok';
    r.textContent = data.message;
    toast('done', 'Cookies saved', data.message);
    logLine(`[OK] Cookies updated: ${data.cookies} entries`);
    showCookieBadge({ present: true, cookies: data.cookies, has_youtube: data.has_youtube });
  } catch (err) {
    r.className = 'cookie-feedback err';
    r.textContent = 'Upload failed. Check that Downlink is running and retry.';
    toast('error', 'Upload failed', err.message);
  }
}

function initCookies() {
  els.cookiePickBtn.onclick = () => els.cookieFileInput.click();
  els.cookieFileInput.onchange = (e) => {
    if (e.target.files[0]) uploadCookies(e.target.files[0]);
    e.target.value = '';
  };
  const zone = els.cookieDropZone;
  zone.ondragover  = (e) => { e.preventDefault(); zone.classList.add('over'); };
  zone.ondragleave = () => zone.classList.remove('over');
  zone.ondrop = (e) => {
    e.preventDefault();
    zone.classList.remove('over');
    if (e.dataTransfer.files[0]) uploadCookies(e.dataTransfer.files[0]);
  };
  zone.onclick = (e) => {
    if (els.cookiePickBtn.contains(e.target)) return;
    els.cookieFileInput.click();
  };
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
  els.serverLabel.textContent = online ? 'Running' : 'Offline';
  return online;
}

function initUrl() {
  els.urlInput.addEventListener('input', () => {
    els.clearBtn.classList.toggle('hidden', !els.urlInput.value.trim().length);
    els.previewPanel.classList.add('hidden');
  });
  els.clearBtn.addEventListener('click', () => {
    els.urlInput.value = '';
    els.clearBtn.classList.add('hidden');
    els.previewPanel.classList.add('hidden');
    els.urlInput.focus();
  });
  els.urlInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') startDownload(); });
  els.downloadBtn.addEventListener('click', startDownload);
}

function setStatus(type, title, detail) {
  els.statusPanel.className = `status-card${type !== 'idle' ? ` is-${type}` : ''}`;
  els.statusIconWrap.innerHTML = ICON[type] || ICON.idle;
  els.statusTitle.textContent = title;
  els.statusDetail.textContent = detail;
}

function showProg(show) {
  els.progressWrap.classList.toggle('hidden', !show);
  if (!show) {
    els.progressBar.className = 'progress-fill';
    els.progressBar.style.width = '0%';
    els.progressPct.textContent = '';
    els.speedBadge.textContent = '';
  }
}

function setProg(pct, indeterminate = false) {
  els.progressWrap.classList.remove('hidden');
  if (indeterminate) {
    els.progressBar.className = 'progress-fill indet';
    els.progressBar.style.width = '';
    els.progressPct.textContent = '';
  } else {
    els.progressBar.className = 'progress-fill';
    els.progressBar.style.width = `${Math.min(pct, 100)}%`;
    els.progressPct.textContent = `${Math.round(pct)}%`;
  }
}

function releaseDownloadButton() {
  S.downloading = false;
  els.downloadBtn.disabled = false;
}

async function startDownload() {
  if (S.downloading) return;
  const raw = els.urlInput.value.trim();
  if (!raw) {
    els.urlInput.focus();
    return;
  }
  const urls = raw.split(',').map((u) => u.trim()).filter(Boolean);
  for (const u of urls) {
    if (!u.startsWith('http://') && !u.startsWith('https://')) {
      setStatus('error', 'Invalid URL', `"${u}" must start with http:// or https://`);
      toast('error', 'Invalid URL', u);
      return;
    }
  }
  S.downloading = true;
  els.downloadBtn.disabled = true;
  setStatus('loading', 'Starting...', urls.length > 1 ? `${urls.length} URLs` : urls[0]);
  setProg(0, true);
  logLine(`Download started: ${urls[0]}${urls.length > 1 ? ` (+${urls.length - 1} more)` : ''}`);
  try {
    const res = await fetch('/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: raw, mode: S.mode, quality: S.quality, audio_fmt: S.audioFmt }),
    });
    if (!res.ok) {
      const e = await res.json().catch(() => ({}));
      throw new Error(typeof e.detail === 'string' ? e.detail : `The engine rejected the request (code ${res.status}).`);
    }
    const data = await res.json();
    const jobIds = data.job_ids || [];
    if (!jobIds.length) throw new Error('The engine returned no jobs. Retry the download.');
    jobIds.forEach((jobId, i) => {
      const qId = addToQueue(urls[i] || jobId);
      setTimeout(() => connectWS(jobId, urls[i] || jobId, qId), i * QUEUE_STAGGER_MS);
    });
    if (jobIds.length > 1) {
      setStatus('loading', `Downloading ${jobIds.length} items`, 'See the Queue tab');
      releaseDownloadButton();
    }
  } catch (err) {
    setStatus('error', 'Failed to start', err.message);
    showProg(false);
    toast('error', 'Download failed', err.message);
    logLine(`[FAIL] ${err.message}`);
    releaseDownloadButton();
    checkServer();
  }
}

function connectWS(jobId, url, qId) {
  let ws;
  try {
    ws = new WebSocket(`${WS_BASE}/ws/${jobId}`);
  } catch {
    poll(jobId, url, qId);
    return;
  }
  ws.onmessage = (e) => {
    try {
      onJob(JSON.parse(e.data), url, qId);
    } catch (err) {
      logLine(`[WARN] Unreadable progress update: ${err.message}`);
    }
  };
  ws.onerror = () => {
    ws.close();
    poll(jobId, url, qId);
  };
}

function poll(jobId, url, qId) {
  const iv = setInterval(async () => {
    try {
      const r = await fetch(`/job/${jobId}`);
      if (!r.ok) {
        clearInterval(iv);
        return;
      }
      const job = await r.json();
      onJob(job, url, qId);
      if (job.status === 'done' || job.status === 'error') clearInterval(iv);
    } catch (err) {
      clearInterval(iv);
      logLine(`[WARN] Lost contact with the engine: ${err.message}`);
    }
  }, POLL_MS);
}

function showNewJobLog(job, qId) {
  if (!Array.isArray(job.log)) return;
  const seen = logSeen.get(qId) || 0;
  job.log.slice(seen).forEach((entry) => appendLog(entry, logClass(entry)));
  logSeen.set(qId, job.log.length);
}

function onJob(job, url, qId) {
  showNewJobLog(job, qId);
  if (job.status === 'downloading' || job.status === 'queued') {
    setStatus('loading', 'Downloading...', job.message || '');
    els.speedBadge.textContent = fmtSpeed(job.speed);
    if (job.percent > 0) setProg(job.percent); else setProg(0, true);
    updateQueueProgress(qId, job.percent || 0, job.message || '', job.speed || 0, job.track_info || '');
  } else if (job.status === 'done') {
    const title = job.title || url;
    setStatus('done', 'Download complete', title);
    els.speedBadge.textContent = '';
    setProg(100);
    setTimeout(() => showProg(false), 1800);
    addHistory({ url, title, status: 'done', type: job.type || S.mode });
    finishQueueItem(qId, true, title);
    toast('done', 'Complete', title, TOAST_MS, IS_DESKTOP
      ? { label: 'Open folder', onClick: () => window.downlink.openDownloadsFolder() }
      : null);
    sendNotif('Download complete', title);
    releaseDownloadButton();
  } else if (job.status === 'error') {
    const msg = job.message || 'The download failed. Check the activity log and retry.';
    setStatus('error', 'Download failed', msg);
    els.speedBadge.textContent = '';
    els.progressBar.style.background = 'var(--err)';
    setProg(100);
    setTimeout(() => {
      showProg(false);
      els.progressBar.style.background = '';
    }, 2500);
    addHistory({ url, title: url, status: 'error', type: 'error' });
    finishQueueItem(qId, false, msg);
    toast('error', 'Failed', msg, TOAST_LONG_MS);
    sendNotif('Failed', msg);
    releaseDownloadButton();
  }
}

function addHistory(entry) {
  entry.timestamp = Date.now();
  S.history.unshift(entry);
  S.history = S.history.slice(0, HISTORY_MAX);
  localStorage.setItem(HISTORY_KEY, JSON.stringify(S.history));
  renderHistory();
}

function renderHistory() {
  if (!S.history.length) {
    els.recentList.innerHTML = '<li class="empty-hint">No downloads yet</li>';
    return;
  }
  els.recentList.innerHTML = S.history.slice(0, HISTORY_SHOWN).map((e) => {
    const isVideo = e.type === 'video';
    const isAudio = e.type === 'audio';
    const isError = e.status === 'error';
    const cls = isVideo ? 'type-video' : isAudio ? 'type-audio' : isError ? 'type-error' : 'type-file';
    const ico = isVideo ? ICON.video : isAudio ? ICON.audio : isError ? ICON.error : ICON.file;
    const badge = e.status === 'done'
      ? '<span class="ri-badge done">Done</span>'
      : '<span class="ri-badge error">Failed</span>';
    return `<li class="recent-item"><div class="ri-icon ${cls}">${ico}</div>
      <div class="ri-info"><p class="ri-title">${esc(e.title)}</p><p class="ri-url">${esc(shorten(e.url, URL_SHORT_RECENT))}</p></div>${badge}</li>`;
  }).join('');
}

function csvCell(value) {
  const text = String(value ?? '');
  const guarded = /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
  return `"${guarded.replace(/"/g, '""')}"`;
}

function exportHistory(fmt) {
  if (!S.history.length) {
    toast('info', 'No history to export');
    return;
  }
  let content;
  let mime;
  if (fmt === 'csv') {
    const rows = [['Title', 'URL', 'Status', 'Type', 'Date']];
    S.history.forEach((e) => rows.push([e.title, e.url, e.status, e.type, new Date(e.timestamp || 0).toISOString()]));
    content = rows.map((r) => r.map(csvCell).join(',')).join('\n');
    mime = 'text/csv';
  } else {
    content = JSON.stringify(S.history, null, 2);
    mime = 'application/json';
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([content], { type: mime }));
  a.download = `downlink-history.${fmt}`;
  a.click();
  URL.revokeObjectURL(a.href);
}

let queueCounter = 0;

function addToQueue(url) {
  const id = ++queueCounter;
  els.queueList.querySelector('.empty-block')?.remove();
  const d = document.createElement('div');
  d.className = 'queue-item';
  d.id = `qi-${id}`;
  d.innerHTML = `<div class="qi-head"><span class="qi-name">${esc(shorten(url, URL_SHORT))}</span><span class="qi-pct" id="qp-${id}">Queued</span></div>
    <div class="qi-meta"><span class="qi-track" id="qt-${id}"></span><span class="qi-speed" id="qs-${id}"></span></div>
    <div class="qi-msg" id="qm-${id}"></div>
    <div class="qi-bar-wrap"><div class="qi-bar indet" id="qb-${id}"></div></div>`;
  els.queueList.prepend(d);
  return id;
}

function updateQueueProgress(id, pct, msg, speed, track) {
  const p = el(`qp-${id}`);
  if (!p) return;
  const bar = el(`qb-${id}`);
  p.textContent = pct > 0 ? `${Math.round(pct)}%` : 'Downloading';
  el(`qm-${id}`).textContent = msg || '';
  el(`qt-${id}`).textContent = track || '';
  el(`qs-${id}`).textContent = fmtSpeed(speed);
  if (pct > 0) {
    bar.className = 'qi-bar';
    bar.style.width = `${Math.min(pct, 100)}%`;
  } else {
    bar.className = 'qi-bar indet';
  }
}

function finishQueueItem(id, ok, label) {
  const p = el(`qp-${id}`);
  if (!p) return;
  const color = `var(--${ok ? 'ok' : 'err'})`;
  const bar = el(`qb-${id}`);
  p.textContent = ok ? 'Done' : 'Failed';
  p.style.color = color;
  bar.className = 'qi-bar';
  bar.style.width = '100%';
  bar.style.background = color;
  el(`qm-${id}`).textContent = label || '';
  el(`qt-${id}`).textContent = '';
  el(`qs-${id}`).textContent = '';
  logSeen.delete(id);
  setTimeout(() => {
    el(`qi-${id}`)?.remove();
    if (!els.queueList.querySelector('.queue-item')) {
      els.queueList.innerHTML = `<div class="empty-block"><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/></svg><p>Queue is empty</p></div>`;
    }
  }, QUEUE_CLEAR_MS);
}

async function loadFiles() {
  els.filesTableBody.innerHTML = '<tr><td colspan="4" class="empty-hint">Loading...</td></tr>';
  try {
    const data = await fetch('/storage').then((r) => r.json());
    S.storageData = data.files || [];
    els.folderPath.textContent = data.folder || '';
    els.settingsFolderPath.textContent = data.folder || '';
    const used = data.total_bytes || 0;
    const total = data.disk_total || 1;
    const free = data.disk_free || 0;
    const pct = Math.min((used / total) * 100, 100);
    els.storageBarFill.style.width = `${pct}%`;
    els.storageLabel.textContent = `${fmtBytes(used)} used, ${fmtBytes(free)} free`;
    els.storageBarFill.style.background = pct > 85 ? 'var(--err)' : pct > 65 ? 'var(--warn)' : '';
    renderFiles(S.storageData);
  } catch (err) {
    els.filesTableBody.innerHTML = '<tr><td colspan="4" class="empty-hint">Could not reach the engine. Restart Downlink and refresh.</td></tr>';
    logLine(`[WARN] File list unavailable: ${err.message}`);
  }
}

function renderFiles(files) {
  els.fileCount.textContent = `${files.length} file${files.length !== 1 ? 's' : ''}`;
  if (!files.length) {
    els.filesTableBody.innerHTML = '<tr><td colspan="4" class="empty-hint">No files yet</td></tr>';
    return;
  }
  els.filesTableBody.innerHTML = files.map((f) => {
    const name = f.name;
    const size = f.size != null ? fmtBytes(f.size) : '';
    const parts = name.split('.');
    const ext = parts.length > 1 ? parts.pop().toLowerCase() : '';
    const type = fileType(ext);
    const reveal = IS_DESKTOP ? `<button class="save-lnk" data-reveal="${esc(name)}">Show</button>` : '';
    return `<tr><td class="fn">${esc(name)}</td><td><span class="type-badge ${type}">${type}</span></td>
      <td class="sz">${size}</td>
      <td>${reveal}<button class="del-btn" data-delete="${esc(name)}">Delete</button></td></tr>`;
  }).join('');
}

async function deleteFile(name) {
  if (!confirm(`Delete "${name}"?`)) return;
  try {
    const res = await fetch(`/files/${encodeURIComponent(name)}`, { method: 'DELETE' });
    if (res.ok) {
      loadFiles();
      toast('done', 'Deleted', name);
    } else {
      const e = await res.json().catch(() => ({}));
      toast('error', 'Delete failed', e.detail || 'Close any program using the file and retry.');
    }
  } catch {
    toast('error', 'Could not reach the engine', 'Restart Downlink and retry.');
  }
}

function initFiles() {
  els.refreshBtn.addEventListener('click', loadFiles);
  els.fileSearch.addEventListener('input', () => {
    const q = els.fileSearch.value.toLowerCase();
    renderFiles(S.storageData.filter((f) => f.name.toLowerCase().includes(q)));
  });
  els.filesTableBody.addEventListener('click', (e) => {
    const reveal = e.target.closest('[data-reveal]')?.dataset.reveal;
    if (reveal) window.downlink.showInFolder(reveal);
    const remove = e.target.closest('[data-delete]')?.dataset.delete;
    if (remove) deleteFile(remove);
  });
}

function init() {
  initNav();
  initUrl();
  initFormat();
  initPreview();
  initNotif();
  initCookies();
  initUpdater();
  initFiles();

  els.updateBtn.onclick = () => doUpdate(els.updateBtn);
  els.updateBtnSettings.onclick = () => doUpdate(els.updateBtnSettings);
  els.logClearBtn.onclick = () => { els.logBody.innerHTML = '<p class="log-empty">No activity yet</p>'; };
  els.clearHistoryBtn.addEventListener('click', () => {
    if (!confirm('Clear all history?')) return;
    S.history = [];
    localStorage.removeItem(HISTORY_KEY);
    renderHistory();
    toast('done', 'History cleared');
  });
  els.exportCsvBtn.addEventListener('click', () => exportHistory('csv'));
  els.exportJsonBtn.addEventListener('click', () => exportHistory('json'));

  renderHistory();
  checkServer();
  setInterval(checkServer, HEALTH_EVERY_MS);
  setStatus('idle', 'Ready', 'Paste a link above to get started');
  logLine('Downlink started. Ready to download.');
}

document.addEventListener('DOMContentLoaded', init);
