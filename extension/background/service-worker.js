/**
 * Quran Sync MV3 Service Worker
 *
 * Manages:
 * - State machine ('idle' | 'starting' | 'syncing' | 'stopping') in chrome.storage.session
 * - Tab binding (YouTube source tab & quran.com target tab)
 * - chrome.tabCapture.getMediaStreamId() + Offscreen Document lifecycle
 * - Routing ASR sync results to quran.com (auto-navigate + scroll/highlight)
 */

const OFFSCREEN_PATH = 'offscreen/offscreen.html';
const DEFAULT_SETTINGS = {
  backendHttpUrl: 'http://127.0.0.1:8765',
  backendWsUrl: 'ws://127.0.0.1:8765/ws/sync',
  autoNavigate: true,
  lockCurrentSurah: false,
};

const DEFAULT_SESSION = {
  syncState: 'idle', // 'idle' | 'starting' | 'syncing' | 'stopping'
  youtubeTabId: null,
  youtubeTabTitle: '',
  youtubeUrl: '',
  quranTabId: null,
  quranTabUrl: '',
  wsConnected: false,
  backendStatus: 'idle',
  currentSurah: null,
  currentAyah: null,
  surahName: '',
  surahNameArabic: '',
  confidence: 0,
  lastTranscript: '',
  lastError: '',
  lockedSurah: null,
  pendingVerseAfterNav: null,
  navigatingToSurah: null,
  navigatingAt: 0,
};

async function getSettings() {
  const stored = await chrome.storage.local.get(Object.keys(DEFAULT_SETTINGS));
  return { ...DEFAULT_SETTINGS, ...stored };
}

async function getSession() {
  const stored = await chrome.storage.session.get(Object.keys(DEFAULT_SESSION));
  return { ...DEFAULT_SESSION, ...stored };
}

async function updateSession(patch) {
  await chrome.storage.session.set(patch);
  const full = await getSession();
  broadcastStateToPopup(full);
  return full;
}

function broadcastStateToPopup(session) {
  chrome.runtime.sendMessage({ type: 'STATE_UPDATED', session }).catch(() => {
    // Popup is not open — ignore
  });
}

async function ensureOffscreenDocument() {
  const offscreenUrl = chrome.runtime.getURL(OFFSCREEN_PATH);
  if (chrome.runtime.getContexts) {
    const contexts = await chrome.runtime.getContexts({
      contextTypes: ['OFFSCREEN_DOCUMENT'],
      documentUrls: [offscreenUrl],
    });
    if (contexts.length > 0) return;
  }

  try {
    await chrome.offscreen.createDocument({
      url: OFFSCREEN_PATH,
      reasons: ['USER_MEDIA'],
      justification: 'Capture YouTube tab audio and stream 16kHz PCM chunks to the local Quran ASR backend.',
    });
  } catch (err) {
    if (!String(err?.message || '').includes('single offscreen document')) {
      throw err;
    }
  }
}

async function closeOffscreenDocument() {
  try {
    await chrome.offscreen.closeDocument();
  } catch {
    // Already closed
  }
}

async function findQuranTab(preferredId = null) {
  if (preferredId) {
    try {
      const tab = await chrome.tabs.get(preferredId);
      if (tab && tab.url && tab.url.startsWith('https://quran.com')) {
        return tab;
      }
    } catch {
      // Tab closed
    }
  }
  const tabs = await chrome.tabs.query({ url: 'https://quran.com/*' });
  return tabs.length > 0 ? tabs[0] : null;
}

async function findYouTubeTab(preferredId = null) {
  if (preferredId) {
    try {
      const tab = await chrome.tabs.get(preferredId);
      if (tab && tab.url && tab.url.startsWith('https://www.youtube.com')) {
        return tab;
      }
    } catch {
      // Tab closed
    }
  }
  const [activeTab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (activeTab && activeTab.url && activeTab.url.startsWith('https://www.youtube.com')) {
    return activeTab;
  }
  const ytTabs = await chrome.tabs.query({ url: 'https://www.youtube.com/*' });
  return ytTabs.length > 0 ? ytTabs[0] : null;
}

function cleanYouTubeTitle(rawTitle = '') {
  return rawTitle
    .replace(/^\(\d+\)\s*/, '')
    .replace(/\s*-\s*YouTube\s*$/i, '')
    .trim();
}

// All 114 Quran.com chapter slugs (index 0 = Surah 1, index 113 = Surah 114)
const QURAN_COM_SLUGS = [
  'al-fatihah', 'al-baqarah', 'ali-imran', 'an-nisa', 'al-maidah', 'al-anam',
  'al-araf', 'al-anfal', 'at-tawbah', 'yunus', 'hud', 'yusuf', 'ar-rad',
  'ibrahim', 'al-hijr', 'an-nahl', 'al-isra', 'al-kahf', 'maryam', 'taha',
  'al-anbya', 'al-hajj', 'al-muminun', 'an-nur', 'al-furqan', 'ash-shuara',
  'an-naml', 'al-qasas', 'al-ankabut', 'ar-rum', 'luqman', 'as-sajdah',
  'al-ahzab', 'saba', 'fatir', 'ya-sin', 'as-saffat', 'sad', 'az-zumar',
  'ghafir', 'fussilat', 'ash-shuraa', 'az-zukhruf', 'ad-dukhan', 'al-jathiyah',
  'al-ahqaf', 'muhammad', 'al-fath', 'al-hujurat', 'qaf', 'adh-dhariyat',
  'at-tur', 'an-najm', 'al-qamar', 'ar-rahman', 'al-waqiah', 'al-hadid',
  'al-mujadila', 'al-hashr', 'al-mumtahanah', 'as-saf', 'al-jumuah',
  'al-munafiqun', 'at-taghabun', 'at-talaq', 'at-tahrim', 'al-mulk',
  'al-qalam', 'al-haqqah', 'al-maarij', 'nuh', 'al-jinn', 'al-muzzammil',
  'al-muddaththir', 'al-qiyamah', 'al-insan', 'al-mursalat', 'an-naba',
  'an-naziat', 'abasa', 'at-takwir', 'al-infitar', 'al-mutaffifin',
  'al-inshiqaq', 'al-buruj', 'at-tariq', 'al-ala', 'al-ghashiyah', 'al-fajr',
  'al-balad', 'ash-shams', 'al-layl', 'ad-duhaa', 'ash-sharh', 'at-tin',
  'al-alaq', 'al-qadr', 'al-bayyinah', 'az-zalzalah', 'al-adiyat', 'al-qariah',
  'at-takathur', 'al-asr', 'al-humazah', 'al-fil', 'quraysh', 'al-maun',
  'al-kawthar', 'al-kafirun', 'an-nasr', 'al-masad', 'al-ikhlas', 'al-falaq',
  'an-nas',
];

const SLUG_TO_SURAH = new Map(
  QURAN_COM_SLUGS.map((slug, idx) => [slug, idx + 1])
);
// Common alternate spellings/slugs used by quran.com
SLUG_TO_SURAH.set('yasin', 36);
SLUG_TO_SURAH.set('al-fatiha', 1);
SLUG_TO_SURAH.set('aal-imran', 3);
SLUG_TO_SURAH.set('al-imran', 3);
SLUG_TO_SURAH.set('al-anbiya', 21);
SLUG_TO_SURAH.set('ash-shura', 42);
SLUG_TO_SURAH.set('ad-duha', 93);

function extractSurahFromQuranUrl(url = '') {
  try {
    const u = new URL(url);
    if (u.hostname !== 'quran.com') return null;
    const segments = u.pathname.split('/').filter(Boolean);
    if (segments.length === 0) return null;
    // Check numeric segments (/18, /18/10, /en/18) and slug segments (/al-baqarah, /en/al-kahf)
    for (const rawSeg of segments) {
      const seg = decodeURIComponent(rawSeg).toLowerCase();
      if (/^\d+$/.test(seg)) {
        const num = Number(seg);
        if (num >= 1 && num <= 114) return num;
      }
      if (SLUG_TO_SURAH.has(seg)) {
        return SLUG_TO_SURAH.get(seg);
      }
    }
    return null;
  } catch {
    return null;
  }
}

async function getQuranTabSurah(quranTab) {
  const fromUrl = extractSurahFromQuranUrl(quranTab?.url || '');
  if (fromUrl !== null) return fromUrl;

  if (quranTab?.id) {
    try {
      const resp = await chrome.tabs.sendMessage(quranTab.id, {
        type: 'QURAN_SYNC_GET_PAGE_INFO',
      });
      if (resp?.ok && Number.isInteger(resp.surah)) {
        return resp.surah;
      }
    } catch {
      // Content script not ready yet
    }
  }
  return null;
}

async function startSync(requestedYoutubeTabId = null) {
  const session = await getSession();
  if (session.syncState === 'starting' || session.syncState === 'stopping') {
    return { ok: false, error: 'Sync transition already in progress.' };
  }
  if (session.syncState === 'syncing') {
    return { ok: true, session };
  }

  await updateSession({ syncState: 'starting', lastError: '' });

  try {
    const ytTab = await findYouTubeTab(requestedYoutubeTabId || session.youtubeTabId);
    if (!ytTab || !ytTab.id) {
      throw new Error('No YouTube tab found. Open a YouTube Quran recitation tab first.');
    }

    let quranTab = await findQuranTab(session.quranTabId);
    if (!quranTab) {
      quranTab = await chrome.tabs.create({ url: 'https://quran.com/1', active: false });
    }

    const settings = await getSettings();
    const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: ytTab.id });
    if (!streamId) {
      throw new Error('Could not obtain tab audio stream ID.');
    }

    await ensureOffscreenDocument();

    const cleanTitle = cleanYouTubeTitle(ytTab.title || '');
    const startResp = await chrome.runtime.sendMessage({
      target: 'offscreen',
      type: 'OFFSCREEN_START',
      streamId,
      wsUrl: settings.backendWsUrl,
      surahHint: cleanTitle,
      lockedSurah: settings.lockCurrentSurah ? session.currentSurah : null,
    });

    if (!startResp?.ok) {
      throw new Error(startResp?.error || 'Offscreen audio capture failed to start.');
    }

    await chrome.action.setBadgeText({ text: 'LIVE' });
    await chrome.action.setBadgeBackgroundColor({ color: '#10b981' });

    const updated = await updateSession({
      syncState: 'syncing',
      youtubeTabId: ytTab.id,
      youtubeTabTitle: cleanTitle,
      youtubeUrl: ytTab.url || '',
      quranTabId: quranTab.id,
      quranTabUrl: quranTab.url || '',
      lastError: '',
    });
    return { ok: true, session: updated };
  } catch (err) {
    console.error('[QuranSync] Failed to start sync:', err);
    await closeOffscreenDocument();
    await chrome.action.setBadgeText({ text: '' });
    await updateSession({
      syncState: 'idle',
      wsConnected: false,
      lastError: err?.message || String(err),
    });
    return { ok: false, error: err?.message || String(err) };
  }
}

async function stopSync() {
  const session = await getSession();
  if (session.syncState === 'stopping' || session.syncState === 'idle') {
    return { ok: true, session };
  }

  await updateSession({ syncState: 'stopping' });
  try {
    await chrome.runtime
      .sendMessage({ target: 'offscreen', type: 'OFFSCREEN_STOP' })
      .catch(() => {});
    await closeOffscreenDocument();
  } finally {
    await chrome.action.setBadgeText({ text: '' });
    const updated = await updateSession({
      syncState: 'idle',
      wsConnected: false,
      backendStatus: 'idle',
      pendingVerseAfterNav: null,
      navigatingToSurah: null,
      navigatingAt: 0,
    });
    return { ok: true, session: updated };
  }
}

async function sendVerseToQuranTab(quranTabId, payload) {
  try {
    await chrome.tabs.sendMessage(quranTabId, {
      type: 'QURAN_SYNC_VERSE',
      ...payload,
    });
    return true;
  } catch {
    // Content script may not be injected yet (e.g. tab opened before extension installed)
    try {
      await chrome.scripting.insertCSS({
        target: { tabId: quranTabId },
        files: ['content/quran-sync.css'],
      });
      await chrome.scripting.executeScript({
        target: { tabId: quranTabId },
        files: ['content/quran-sync.js'],
      });
      await chrome.tabs.sendMessage(quranTabId, {
        type: 'QURAN_SYNC_VERSE',
        ...payload,
      });
      return true;
    } catch (injectErr) {
      console.warn('[QuranSync] Could not deliver verse to quran.com tab:', injectErr);
      return false;
    }
  }
}

async function handleAsrSyncMessage(msg) {
  const session = await getSession();
  if (session.syncState !== 'syncing') return;

  const patch = {
    backendStatus: msg.status || 'listening',
    lastTranscript: msg.transcript || session.lastTranscript,
  };

  if (msg.status === 'matched' && msg.surah && msg.ayah) {
    patch.currentSurah = msg.surah;
    patch.currentAyah = msg.ayah;
    patch.surahName = msg.surah_name || '';
    patch.surahNameArabic = msg.surah_name_arabic || '';
    patch.confidence = msg.confidence || 0;

    await chrome.action.setBadgeText({ text: `${msg.surah}:${msg.ayah}`.slice(0, 4) });
    await chrome.action.setBadgeBackgroundColor({ color: '#059669' });

    const settings = await getSettings();
    let quranTab = await findQuranTab(session.quranTabId);
    if (!quranTab && settings.autoNavigate) {
      const targetUrl =
        msg.ayah > 1
          ? `https://quran.com/${msg.surah}?startingVerse=${msg.ayah}`
          : `https://quran.com/${msg.surah}`;
      quranTab = await chrome.tabs.create({
        url: targetUrl,
        active: false,
      });
      patch.quranTabId = quranTab.id;
      patch.quranTabUrl = quranTab.url || targetUrl;
      patch.pendingVerseAfterNav = {
        surah: msg.surah,
        ayah: msg.ayah,
        surahName: msg.surah_name || '',
        confidence: msg.confidence || 0,
      };
      patch.navigatingToSurah = msg.surah;
      patch.navigatingAt = Date.now();
      await updateSession(patch);
      return;
    }

    if (quranTab && quranTab.id) {
      patch.quranTabId = quranTab.id;
      patch.quranTabUrl = quranTab.url || '';
      const tabSurah = await getQuranTabSurah(quranTab);
      const isCurrentlyNavigatingToSameSurah =
        session.navigatingToSurah === msg.surah &&
        Date.now() - (session.navigatingAt || 0) < 8000;

      if (tabSurah !== msg.surah && settings.autoNavigate) {
        patch.pendingVerseAfterNav = {
          surah: msg.surah,
          ayah: msg.ayah,
          surahName: msg.surah_name || '',
          confidence: msg.confidence || 0,
        };
        if (isCurrentlyNavigatingToSameSurah) {
          // Already navigating/redirecting to this Surah; don't trigger a reload loop
          await updateSession(patch);
          return;
        }
        const targetUrl =
          msg.ayah > 1
            ? `https://quran.com/${msg.surah}?startingVerse=${msg.ayah}`
            : `https://quran.com/${msg.surah}`;
        patch.navigatingToSurah = msg.surah;
        patch.navigatingAt = Date.now();
        await updateSession(patch);
        await chrome.tabs.update(quranTab.id, { url: targetUrl });
        return;
      }

      if (tabSurah === msg.surah) {
        patch.navigatingToSurah = null;
        patch.pendingVerseAfterNav = null;
        await sendVerseToQuranTab(quranTab.id, {
          surah: msg.surah,
          ayah: msg.ayah,
          surahName: msg.surah_name || '',
          confidence: msg.confidence || 0,
          upcomingAyah: msg.upcoming_ayah || null,
        });
      }
    }
  }

  await updateSession(patch);
}

// Re-apply pending verse scroll after quran.com tab finishes navigating to a new Surah
chrome.tabs.onUpdated.addListener(async (tabId, changeInfo, tab) => {
  const session = await getSession();

  // Deliver pending verse scroll once quran.com finishes loading
  if (tabId === session.quranTabId && changeInfo.status === 'complete') {
    await updateSession({ quranTabUrl: tab.url || '' });
    if (session.pendingVerseAfterNav) {
      const pending = session.pendingVerseAfterNav;
      const tabSurah = await getQuranTabSurah(tab);
      if (tabSurah === pending.surah || session.navigatingToSurah === pending.surah) {
        await updateSession({ pendingVerseAfterNav: null, navigatingToSurah: null });
        await sendVerseToQuranTab(tabId, pending);
      }
    }
  }

  // Forward YouTube title/URL changes as optional surah_hint
  if (
    tabId === session.youtubeTabId &&
    session.syncState === 'syncing' &&
    (changeInfo.title || changeInfo.url)
  ) {
    const cleanTitle = cleanYouTubeTitle(changeInfo.title || tab.title || '');
    const newUrl = changeInfo.url || tab.url || '';
    if (cleanTitle && (cleanTitle !== session.youtubeTabTitle || newUrl !== session.youtubeUrl)) {
      await updateSession({ youtubeTabTitle: cleanTitle, youtubeUrl: newUrl });
      chrome.runtime
        .sendMessage({
          target: 'offscreen',
          type: 'OFFSCREEN_CONFIG',
          surahHint: cleanTitle,
        })
        .catch(() => {});
    }
  }
});

// Clean up if bound YouTube tab is closed
chrome.tabs.onRemoved.addListener(async (tabId) => {
  const session = await getSession();
  if (tabId === session.youtubeTabId && session.syncState === 'syncing') {
    await stopSync();
  } else if (tabId === session.quranTabId) {
    await updateSession({ quranTabId: null, quranTabUrl: '' });
  }
});

// Unified message router (Popup <-> Service Worker <-> Offscreen <-> Content Scripts)
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg !== 'object') return false;
  if (msg.target === 'offscreen') return false; // Intended for offscreen document

  (async () => {
    try {
      switch (msg.type) {
        case 'GET_STATE': {
          const [session, settings] = await Promise.all([getSession(), getSettings()]);
          const [activeTab] = await chrome.tabs.query({ active: true, currentWindow: true });
          const activeYt =
            activeTab && activeTab.url && activeTab.url.startsWith('https://www.youtube.com')
              ? {
                  id: activeTab.id,
                  title: cleanYouTubeTitle(activeTab.title || ''),
                  url: activeTab.url || '',
                }
              : null;
          // When idle, prefer the currently active YouTube tab over an old bound tab
          const ytTab =
            session.syncState === 'syncing'
              ? await findYouTubeTab(session.youtubeTabId)
              : await findYouTubeTab(activeYt?.id || session.youtubeTabId);
          const quranTab = await findQuranTab(session.quranTabId);
          sendResponse({
            ok: true,
            session,
            settings,
            activeYoutubeTab: activeYt,
            detectedYoutubeTab: ytTab
              ? { id: ytTab.id, title: cleanYouTubeTitle(ytTab.title || ''), url: ytTab.url || '' }
              : null,
            detectedQuranTab: quranTab
              ? { id: quranTab.id, title: quranTab.title || 'Quran.com', url: quranTab.url || '' }
              : null,
          });
          break;
        }

        case 'START_SYNC': {
          const result = await startSync(msg.youtubeTabId || null);
          sendResponse(result);
          break;
        }

        case 'STOP_SYNC': {
          const result = await stopSync();
          sendResponse(result);
          break;
        }

        case 'SWITCH_YOUTUBE_TAB': {
          const targetId = msg.youtubeTabId;
          if (!targetId) {
            sendResponse({ ok: false, error: 'No target YouTube tab specified.' });
            break;
          }
          await stopSync();
          await updateSession({
            currentSurah: null,
            currentAyah: null,
            surahName: '',
            surahNameArabic: '',
            confidence: 0,
            lastTranscript: '',
            lockedSurah: null,
            pendingVerseAfterNav: null,
            navigatingToSurah: null,
            navigatingAt: 0,
          });
          const result = await startSync(targetId);
          sendResponse(result);
          break;
        }

        case 'UPDATE_SETTINGS': {
          const current = await getSettings();
          const next = { ...current, ...(msg.settings || {}) };
          await chrome.storage.local.set(next);

          const session = await getSession();
          let lockedSurah = null;
          if (next.lockCurrentSurah && session.currentSurah) {
            lockedSurah = session.currentSurah;
          }
          await updateSession({ lockedSurah });

          if (session.syncState === 'syncing') {
            chrome.runtime
              .sendMessage({
                target: 'offscreen',
                type: 'OFFSCREEN_CONFIG',
                lockedSurah,
              })
              .catch(() => {});

            if (next.backendWsUrl && next.backendWsUrl !== current.backendWsUrl) {
              chrome.runtime
                .sendMessage({
                  target: 'offscreen',
                  type: 'OFFSCREEN_SET_WS_URL',
                  wsUrl: next.backendWsUrl,
                })
                .catch(() => {});
            }
          }
          sendResponse({ ok: true, settings: next, lockedSurah });
          break;
        }

        case 'OPEN_QURAN_TAB': {
          const session = await getSession();
          const surah = session.currentSurah || 1;
          const tab = await chrome.tabs.create({ url: `https://quran.com/${surah}`, active: true });
          await updateSession({ quranTabId: tab.id, quranTabUrl: tab.url || '' });
          sendResponse({ ok: true, tabId: tab.id });
          break;
        }

        case 'MANUAL_JUMP': {
          const surah = Number(msg.surah);
          const ayah = Number(msg.ayah || 1);
          if (!Number.isInteger(surah) || surah < 1 || surah > 114) {
            sendResponse({ ok: false, error: 'Surah must be a number between 1 and 114.' });
            break;
          }
          if (!Number.isInteger(ayah) || ayah < 1 || ayah > 286) {
            sendResponse({ ok: false, error: 'Ayah must be a valid verse number (1–286).' });
            break;
          }

          const [session, settings] = await Promise.all([getSession(), getSettings()]);
          const patch = {
            currentSurah: surah,
            currentAyah: ayah,
            surahName: `Surah ${surah}`,
            surahNameArabic: '',
            confidence: 1.0,
            lastError: '',
          };
          if (settings.lockCurrentSurah) {
            patch.lockedSurah = surah;
          }

          // Re-anchor live backend matcher if syncing
          if (session.syncState === 'syncing') {
            chrome.runtime
              .sendMessage({
                target: 'offscreen',
                type: 'OFFSCREEN_ANCHOR',
                surah,
                ayah,
              })
              .catch(() => {});
            await chrome.action.setBadgeText({ text: `${surah}:${ayah}`.slice(0, 4) });
            await chrome.action.setBadgeBackgroundColor({ color: '#059669' });
          }

          // Navigate or scroll quran.com tab immediately
          const jumpUrl =
            ayah > 1
              ? `https://quran.com/${surah}?startingVerse=${ayah}`
              : `https://quran.com/${surah}`;
          let quranTab = await findQuranTab(session.quranTabId);
          if (!quranTab) {
            quranTab = await chrome.tabs.create({
              url: jumpUrl,
              active: false,
            });
            patch.quranTabId = quranTab.id;
            patch.quranTabUrl = quranTab.url || jumpUrl;
            patch.pendingVerseAfterNav = { surah, ayah, surahName: '', confidence: 1.0 };
            patch.navigatingToSurah = surah;
            patch.navigatingAt = Date.now();
            await updateSession(patch);
            sendResponse({ ok: true });
            break;
          }

          patch.quranTabId = quranTab.id;
          patch.quranTabUrl = quranTab.url || '';
          const tabSurah = await getQuranTabSurah(quranTab);
          if (tabSurah !== surah) {
            patch.pendingVerseAfterNav = { surah, ayah, surahName: '', confidence: 1.0 };
            patch.navigatingToSurah = surah;
            patch.navigatingAt = Date.now();
            await updateSession(patch);
            await chrome.tabs.update(quranTab.id, { url: jumpUrl });
          } else {
            patch.pendingVerseAfterNav = null;
            patch.navigatingToSurah = null;
            await updateSession(patch);
            await sendVerseToQuranTab(quranTab.id, {
              surah,
              ayah,
              surahName: '',
              confidence: 1.0,
              forceScroll: true,
            });
          }

          sendResponse({ ok: true });
          break;
        }

        case 'RESET_MATCHER': {
          const session = await getSession();
          if (session.syncState === 'syncing') {
            chrome.runtime
              .sendMessage({ target: 'offscreen', type: 'OFFSCREEN_RESET' })
              .catch(() => {});
            await chrome.action.setBadgeText({ text: 'LIVE' });
            await chrome.action.setBadgeBackgroundColor({ color: '#10b981' });
          } else {
            await chrome.action.setBadgeText({ text: '' });
          }

          const quranTab = await findQuranTab(session.quranTabId);
          if (quranTab?.id) {
            chrome.tabs.sendMessage(quranTab.id, { type: 'QURAN_SYNC_CLEAR' }).catch(() => {});
          }

          await updateSession({
            currentSurah: null,
            currentAyah: null,
            surahName: '',
            surahNameArabic: '',
            confidence: 0,
            lastTranscript: '',
            lastError: '',
            pendingVerseAfterNav: null,
            navigatingToSurah: null,
            navigatingAt: 0,
          });
          sendResponse({ ok: true });
          break;
        }

        case 'YOUTUBE_CONTEXT_UPDATE': {
          const session = await getSession();
          if (
            session.syncState === 'syncing' &&
            sender.tab?.id &&
            sender.tab.id === session.youtubeTabId
          ) {
            const cleanTitle = cleanYouTubeTitle(msg.title || '');
            if (cleanTitle && (cleanTitle !== session.youtubeTabTitle || msg.url !== session.youtubeUrl)) {
              await updateSession({ youtubeTabTitle: cleanTitle, youtubeUrl: msg.url || '' });
              chrome.runtime
                .sendMessage({
                  target: 'offscreen',
                  type: 'OFFSCREEN_CONFIG',
                  surahHint: cleanTitle,
                })
                .catch(() => {});
            }
          }
          sendResponse({ ok: true });
          break;
        }

        case 'OFFSCREEN_WS_STATUS': {
          await updateSession({
            wsConnected: Boolean(msg.connected),
            backendStatus: msg.status || (msg.connected ? 'listening' : 'disconnected'),
            lastError: msg.error || '',
          });
          sendResponse({ ok: true });
          break;
        }

        case 'OFFSCREEN_ASR_EVENT': {
          await handleAsrSyncMessage(msg.payload || {});
          sendResponse({ ok: true });
          break;
        }

        case 'OFFSCREEN_ANCHOR_ACK': {
          const p = msg.payload || {};
          if (p.surah && p.ayah) {
            await updateSession({
              currentSurah: p.surah,
              currentAyah: p.ayah,
              surahName: p.surah_name || '',
              surahNameArabic: p.surah_name_arabic || '',
              confidence: p.confidence || 1.0,
              lastError: '',
            });
          }
          sendResponse({ ok: true });
          break;
        }

        default:
          sendResponse({ ok: false, error: `Unknown message type: ${msg.type}` });
      }
    } catch (err) {
      console.error('[QuranSync] Message handler error:', err);
      sendResponse({ ok: false, error: err?.message || String(err) });
    }
  })();

  return true;
});

async function resyncQuranTab() {
  const session = await getSession();
  if (!session.currentSurah || !session.currentAyah) return;

  const surah = session.currentSurah;
  const ayah = session.currentAyah;
  const targetUrl =
    ayah > 1
      ? `https://quran.com/${surah}?startingVerse=${ayah}`
      : `https://quran.com/${surah}`;

  let quranTab = await findQuranTab(session.quranTabId);
  if (!quranTab) {
    quranTab = await chrome.tabs.create({ url: targetUrl, active: false });
    await updateSession({
      quranTabId: quranTab.id,
      quranTabUrl: quranTab.url || targetUrl,
      pendingVerseAfterNav: {
        surah,
        ayah,
        surahName: session.surahName || '',
        confidence: session.confidence || 1.0,
      },
      navigatingToSurah: surah,
      navigatingAt: Date.now(),
    });
    return;
  }

  const tabSurah = await getQuranTabSurah(quranTab);
  if (tabSurah !== surah) {
    await updateSession({
      quranTabId: quranTab.id,
      quranTabUrl: quranTab.url || '',
      pendingVerseAfterNav: {
        surah,
        ayah,
        surahName: session.surahName || '',
        confidence: session.confidence || 1.0,
      },
      navigatingToSurah: surah,
      navigatingAt: Date.now(),
    });
    await chrome.tabs.update(quranTab.id, { url: targetUrl });
    return;
  }

  await sendVerseToQuranTab(quranTab.id, {
    surah,
    ayah,
    surahName: session.surahName || '',
    confidence: session.confidence || 1.0,
    forceScroll: true,
  });
}

// Global keyboard shortcuts (configurable in chrome://extensions/shortcuts or edge://extensions/shortcuts)
chrome.commands.onCommand.addListener(async (command) => {
  try {
    if (command === 'toggle-sync') {
      const session = await getSession();
      if (session.syncState === 'syncing') {
        await stopSync();
      } else if (session.syncState === 'idle') {
        await startSync();
      }
    } else if (command === 'resync-quran') {
      await resyncQuranTab();
    }
  } catch (err) {
    console.error(`[QuranSync] Command '${command}' failed:`, err);
  }
});
