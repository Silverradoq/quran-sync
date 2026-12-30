/**
 * Quran Sync Popup Controller
 * Uses async/await + addEventListener (MV3 CSP compliant, no inline handlers).
 */

const els = {
  statusDot: document.getElementById('statusDot'),
  backendBadge: document.getElementById('backendBadge'),
  confidenceBadge: document.getElementById('confidenceBadge'),
  verseKey: document.getElementById('verseKey'),
  surahName: document.getElementById('surahName'),
  transcriptPreview: document.getElementById('transcriptPreview'),
  youtubeTabInfo: document.getElementById('youtubeTabInfo'),
  switchYoutubeBtn: document.getElementById('switchYoutubeBtn'),
  quranTabInfo: document.getElementById('quranTabInfo'),
  openQuranBtn: document.getElementById('openQuranBtn'),
  jumpForm: document.getElementById('jumpForm'),
  jumpSurahInput: document.getElementById('jumpSurahInput'),
  jumpAyahInput: document.getElementById('jumpAyahInput'),
  jumpBtn: document.getElementById('jumpBtn'),
  resetMatcherBtn: document.getElementById('resetMatcherBtn'),
  autoNavigateToggle: document.getElementById('autoNavigateToggle'),
  lockSurahToggle: document.getElementById('lockSurahToggle'),
  backendHostPreview: document.getElementById('backendHostPreview'),
  backendUrlForm: document.getElementById('backendUrlForm'),
  backendUrlInput: document.getElementById('backendUrlInput'),
  saveBackendBtn: document.getElementById('saveBackendBtn'),
  resetBackendBtn: document.getElementById('resetBackendBtn'),
  errorBanner: document.getElementById('errorBanner'),
  syncToggleBtn: document.getElementById('syncToggleBtn'),
};

const DEFAULT_BACKEND_HTTP = 'http://127.0.0.1:8765';

function normalizeBackendUrls(raw) {
  let trimmed = (raw || '').trim();
  if (!trimmed) throw new Error('Enter a backend URL (e.g. http://127.0.0.1:8765).');
  if (!/^https?:\/\//i.test(trimmed)) {
    trimmed = `http://${trimmed}`;
  }
  const u = new URL(trimmed);
  if (u.protocol !== 'http:' && u.protocol !== 'https:') {
    throw new Error('Backend URL must start with http:// or https://');
  }
  const basePath = u.pathname.replace(/\/+$/, '');
  const httpUrl = `${u.protocol}//${u.host}${basePath}`;
  const wsProto = u.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${wsProto}//${u.host}${basePath}/ws/sync`;
  return { backendHttpUrl: httpUrl, backendWsUrl: wsUrl, hostLabel: u.host };
}

let currentSession = null;
let currentSettings = null;
let detectedYoutubeTab = null;
let activeYoutubeTab = null;

async function checkBackendHealth(httpUrl) {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 2500);
    const resp = await fetch(`${httpUrl}/health`, { signal: controller.signal });
    clearTimeout(timer);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    if (data.status === 'ok') {
      els.backendBadge.textContent = data.model_loaded ? 'ASR Ready' : 'Backend Online';
      els.backendBadge.className = 'badge badge-ok';
      return true;
    }
  } catch {
    els.backendBadge.textContent = 'Backend Offline';
    els.backendBadge.className = 'badge badge-err';
  }
  return false;
}

function renderState(session, settings, ytTab, quranTab) {
  if (!session) return;
  currentSession = session;
  if (settings) currentSettings = settings;
  if (ytTab !== undefined) detectedYoutubeTab = ytTab;

  const isSyncing = session.syncState === 'syncing';
  const isTransitioning = session.syncState === 'starting' || session.syncState === 'stopping';

  // Status indicator dot
  els.statusDot.className = 'brand-dot';
  if (isSyncing && session.wsConnected) {
    els.statusDot.classList.add('live');
  } else if (isSyncing) {
    els.statusDot.classList.add('warn');
  }

  // Detected verse display
  if (session.currentSurah && session.currentAyah) {
    els.verseKey.textContent = `${session.currentSurah}:${session.currentAyah}`;
    const nameParts = [session.surahName, session.surahNameArabic].filter(Boolean);
    els.surahName.textContent = nameParts.join(' • ') || `Surah ${session.currentSurah}`;
    const pct = Math.round((session.confidence || 0) * 100);
    els.confidenceBadge.textContent = `${pct}% match`;
    els.confidenceBadge.className =
      pct >= 75 ? 'badge badge-ok' : pct >= 55 ? 'badge badge-warn' : 'badge badge-muted';
  } else {
    els.verseKey.textContent = '— : —';
    els.surahName.textContent = isSyncing ? 'Listening for recitation…' : 'Waiting to start…';
    els.confidenceBadge.textContent = '--';
    els.confidenceBadge.className = 'badge badge-muted';
  }

  els.transcriptPreview.textContent = session.lastTranscript || '';

  // Bound tabs
  const ytTitle = isSyncing
    ? session.youtubeTabTitle || ytTab?.title || ''
    : activeYoutubeTab?.title || ytTab?.title || session.youtubeTabTitle || '';
  els.youtubeTabInfo.textContent = ytTitle || 'Open a YouTube tab';

  // Show one-click "Switch" button when syncing a different YouTube tab than the active one
  const canSwitch =
    isSyncing &&
    activeYoutubeTab &&
    activeYoutubeTab.id &&
    activeYoutubeTab.id !== session.youtubeTabId;
  els.switchYoutubeBtn.hidden = !canSwitch;
  if (canSwitch) {
    els.switchYoutubeBtn.title = `Switch capture to: ${activeYoutubeTab.title}`;
  }

  const qUrl = session.quranTabUrl || quranTab?.url || '';
  if (qUrl) {
    try {
      const u = new URL(qUrl);
      els.quranTabInfo.textContent = `${u.hostname}${u.pathname}`;
    } catch {
      els.quranTabInfo.textContent = qUrl;
    }
    els.openQuranBtn.hidden = true;
  } else {
    els.quranTabInfo.textContent = 'Not open';
    els.openQuranBtn.hidden = false;
  }

  // Toggles & backend URL
  if (currentSettings) {
    els.autoNavigateToggle.checked = Boolean(currentSettings.autoNavigate);
    els.lockSurahToggle.checked = Boolean(currentSettings.lockCurrentSurah);
    const httpUrl = currentSettings.backendHttpUrl || DEFAULT_BACKEND_HTTP;
    if (document.activeElement !== els.backendUrlInput) {
      els.backendUrlInput.value = httpUrl;
    }
    try {
      els.backendHostPreview.textContent = new URL(httpUrl).host;
    } catch {
      els.backendHostPreview.textContent = httpUrl;
    }
  }

  // Error banner
  if (session.lastError) {
    els.errorBanner.textContent = session.lastError;
    els.errorBanner.hidden = false;
  } else {
    els.errorBanner.hidden = true;
  }

  // Start / Pause Sync button
  els.syncToggleBtn.disabled = isTransitioning;
  if (session.syncState === 'starting') {
    els.syncToggleBtn.textContent = 'Starting…';
    els.syncToggleBtn.className = 'primary-btn';
  } else if (session.syncState === 'stopping') {
    els.syncToggleBtn.textContent = 'Stopping…';
    els.syncToggleBtn.className = 'primary-btn stop';
  } else if (isSyncing) {
    els.syncToggleBtn.textContent = 'Pause Sync';
    els.syncToggleBtn.className = 'primary-btn stop';
  } else {
    els.syncToggleBtn.textContent = 'Start Sync';
    els.syncToggleBtn.className = 'primary-btn';
  }
}

async function refreshState() {
  const resp = await chrome.runtime.sendMessage({ type: 'GET_STATE' });
  if (!resp?.ok) return;
  activeYoutubeTab = resp.activeYoutubeTab || null;
  renderState(resp.session, resp.settings, resp.detectedYoutubeTab, resp.detectedQuranTab);
  await checkBackendHealth(resp.settings.backendHttpUrl);
}

els.switchYoutubeBtn.addEventListener('click', async () => {
  if (!activeYoutubeTab?.id) return;
  els.switchYoutubeBtn.disabled = true;
  els.switchYoutubeBtn.textContent = 'Switching…';
  try {
    const resp = await chrome.runtime.sendMessage({
      type: 'SWITCH_YOUTUBE_TAB',
      youtubeTabId: activeYoutubeTab.id,
    });
    if (!resp?.ok && resp?.error) {
      els.errorBanner.textContent = resp.error;
      els.errorBanner.hidden = false;
    } else {
      els.errorBanner.hidden = true;
    }
  } finally {
    els.switchYoutubeBtn.disabled = false;
    els.switchYoutubeBtn.textContent = 'Switch';
    await refreshState();
  }
});

els.syncToggleBtn.addEventListener('click', async () => {
  if (!currentSession) return;
  els.syncToggleBtn.disabled = true;
  try {
    if (currentSession.syncState === 'syncing') {
      await chrome.runtime.sendMessage({ type: 'STOP_SYNC' });
    } else {
      const resp = await chrome.runtime.sendMessage({
        type: 'START_SYNC',
        youtubeTabId: detectedYoutubeTab?.id || null,
      });
      if (!resp?.ok && resp?.error) {
        els.errorBanner.textContent = resp.error;
        els.errorBanner.hidden = false;
      }
    }
  } finally {
    await refreshState();
  }
});

els.autoNavigateToggle.addEventListener('change', async () => {
  await chrome.runtime.sendMessage({
    type: 'UPDATE_SETTINGS',
    settings: { autoNavigate: els.autoNavigateToggle.checked },
  });
});

els.lockSurahToggle.addEventListener('change', async () => {
  await chrome.runtime.sendMessage({
    type: 'UPDATE_SETTINGS',
    settings: { lockCurrentSurah: els.lockSurahToggle.checked },
  });
});

els.openQuranBtn.addEventListener('click', async () => {
  await chrome.runtime.sendMessage({ type: 'OPEN_QURAN_TAB' });
  await refreshState();
});

els.jumpForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const surah = Number(els.jumpSurahInput.value);
  const ayah = Number(els.jumpAyahInput.value || 1);
  if (!Number.isInteger(surah) || surah < 1 || surah > 114) {
    els.errorBanner.textContent = 'Enter a valid Surah number (1–114).';
    els.errorBanner.hidden = false;
    return;
  }

  els.jumpBtn.disabled = true;
  try {
    const resp = await chrome.runtime.sendMessage({
      type: 'MANUAL_JUMP',
      surah,
      ayah: Number.isInteger(ayah) && ayah >= 1 ? ayah : 1,
    });
    if (!resp?.ok && resp?.error) {
      els.errorBanner.textContent = resp.error;
      els.errorBanner.hidden = false;
    } else {
      els.errorBanner.hidden = true;
    }
  } finally {
    els.jumpBtn.disabled = false;
    await refreshState();
  }
});

els.resetMatcherBtn.addEventListener('click', async () => {
  els.resetMatcherBtn.disabled = true;
  try {
    await chrome.runtime.sendMessage({ type: 'RESET_MATCHER' });
    els.jumpSurahInput.value = '';
    els.jumpAyahInput.value = '1';
  } finally {
    els.resetMatcherBtn.disabled = false;
    await refreshState();
  }
});

els.backendUrlForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  let parsed;
  try {
    parsed = normalizeBackendUrls(els.backendUrlInput.value);
  } catch (err) {
    els.errorBanner.textContent = err.message;
    els.errorBanner.hidden = false;
    return;
  }

  els.saveBackendBtn.disabled = true;
  try {
    els.errorBanner.hidden = true;
    await chrome.runtime.sendMessage({
      type: 'UPDATE_SETTINGS',
      settings: {
        backendHttpUrl: parsed.backendHttpUrl,
        backendWsUrl: parsed.backendWsUrl,
      },
    });
    els.backendHostPreview.textContent = parsed.hostLabel;
    await checkBackendHealth(parsed.backendHttpUrl);
  } finally {
    els.saveBackendBtn.disabled = false;
    await refreshState();
  }
});

els.resetBackendBtn.addEventListener('click', async () => {
  const parsed = normalizeBackendUrls(DEFAULT_BACKEND_HTTP);
  els.backendUrlInput.value = parsed.backendHttpUrl;
  els.errorBanner.hidden = true;
  await chrome.runtime.sendMessage({
    type: 'UPDATE_SETTINGS',
    settings: {
      backendHttpUrl: parsed.backendHttpUrl,
      backendWsUrl: parsed.backendWsUrl,
    },
  });
  await refreshState();
});

chrome.runtime.onMessage.addListener((msg) => {
  if (msg?.type === 'STATE_UPDATED' && msg.session) {
    renderState(msg.session, currentSettings, detectedYoutubeTab, undefined);
  }
});

refreshState();
