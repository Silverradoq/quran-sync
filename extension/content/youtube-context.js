/**
 * YouTube Context Extractor Content Script
 *
 * Watches YouTube SPA navigation & title updates and reports the current video title
 * to the service worker as an optional surah_hint (never hard-locked).
 */
(() => {
  if (window.__QURAN_SYNC_YT_INIT__) return;
  window.__QURAN_SYNC_YT_INIT__ = true;

  let lastSentKey = '';

  function readVideoTitle() {
    const h1 = document.querySelector(
      'ytd-watch-metadata h1 yt-formatted-string, h1.ytd-video-primary-info-renderer'
    );
    const raw = (h1?.textContent || document.title || '').trim();
    return raw
      .replace(/^\(\d+\)\s*/, '')
      .replace(/\s*-\s*YouTube\s*$/i, '')
      .trim();
  }

  function emitContext() {
    const url = window.location.href;
    const title = readVideoTitle();
    if (!title) return;

    const key = `${url}|${title}`;
    if (key === lastSentKey) return;
    lastSentKey = key;

    chrome.runtime
      .sendMessage({
        type: 'YOUTUBE_CONTEXT_UPDATE',
        title,
        url,
      })
      .catch(() => {});
  }

  // YouTube SPA navigation events
  window.addEventListener('yt-navigate-finish', () => {
    setTimeout(emitContext, 350);
  });
  window.addEventListener('popstate', () => {
    setTimeout(emitContext, 350);
  });

  // Observe <title> changes (covers playlist auto-advance cleanly)
  const titleEl = document.querySelector('title');
  if (titleEl) {
    const observer = new MutationObserver(() => emitContext());
    observer.observe(titleEl, { childList: true, characterData: true, subtree: true });
  }

  emitContext();
})();
