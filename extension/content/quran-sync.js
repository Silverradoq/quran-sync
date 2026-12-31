/**
 * Quran.com Auto-Scroll & Verse Highlight Content Script
 *
 * Verified live quran.com DOM selectors:
 *   1. [data-verse-key="S:A"]           (Translation View & Verse Containers)
 *   2. [data-testid="verse-S:A"]        (Secondary container attribute)
 *   3. [data-word-location^="S:A:"]     (Reading / Mushaf View word spans)
 *   4. [id="S:A"]                       (Legacy fallback)
 *
 * Features:
 * - Smooth center-scroll using Promise-aware scrollIntoViewAsync (with scrollend fallback)
 * - Clean, non-destructive highlight CSS class
 * - Respects manual user scrolling (8s cooldown + floating "Reciting S:A — Re-sync" pill)
 * - Cleanly handles Next.js SPA route transitions without duplicate listeners
 */
(() => {
  if (window.__QURAN_SYNC_QURAN_INIT__) return;
  window.__QURAN_SYNC_QURAN_INIT__ = true;

  const MANUAL_SCROLL_COOLDOWN_MS = 8000;
  const ACTIVE_VERSE_CLASS = 'qs-active-verse';
  const ACTIVE_WORD_CLASS = 'qs-active-word';

  let currentScrollId = 0;
  let activeElements = [];
  let latestVerse = null; // { surah, ayah, surahName, confidence }
  let manualPauseUntil = 0;
  let programmaticScrolling = false;
  let pillEl = null;
  let liveRegionEl = null;
  let retryTimer = null;
  let lastStartingVerseNav = { key: '', at: 0 };

  function getMountedAyahRange(surah) {
    let minAyah = Infinity;
    let maxAyah = -Infinity;

    const nodes = document.querySelectorAll('[data-verse-key], [data-word-location]');
    for (const el of nodes) {
      const raw = el.getAttribute('data-verse-key') || el.getAttribute('data-word-location') || '';
      const parts = raw.split(':');
      if (parts.length < 2) continue;
      if (Number(parts[0]) !== surah) continue;
      const a = Number(parts[1]);
      if (Number.isInteger(a) && a > 0) {
        if (a < minAyah) minAyah = a;
        if (a > maxAyah) maxAyah = a;
      }
    }
    if (minAyah === Infinity) return null;
    return { minAyah, maxAyah };
  }

  function navigateToStartingVerse(surah, ayah) {
    const key = `${surah}:${ayah}`;
    // Guard against repeat navigation loops for the same verse
    if (lastStartingVerseNav.key === key && Date.now() - lastStartingVerseNav.at < 8000) {
      return;
    }
    lastStartingVerseNav = { key, at: Date.now() };
    const url = new URL(window.location.href);
    url.searchParams.set('startingVerse', String(ayah));
    window.location.assign(url.toString());
  }

  /**
   * Promise-aware smooth scrollIntoView (Modern Web Guidance scroll-completion-effects)
   * with scrollend + idle fallback for browsers where scrollIntoView returns undefined.
   */
  function scrollIntoViewAsync(element, options, scroller = window) {
    const result = element.scrollIntoView(options);
    if (result instanceof Promise) {
      return result;
    }

    return new Promise((resolve) => {
      let timeoutId;
      const finish = () => {
        clearTimeout(timeoutId);
        scroller.removeEventListener('scrollend', finish);
        scroller.removeEventListener('scroll', onScroll);
        resolve();
      };
      const onScroll = () => {
        clearTimeout(timeoutId);
        timeoutId = setTimeout(finish, 120);
      };
      scroller.addEventListener('scrollend', finish, { once: true });
      scroller.addEventListener('scroll', onScroll, { passive: true });
      timeoutId = setTimeout(finish, 150);
    });
  }

  function findVerseTargets(surah, ayah) {
    const key = `${surah}:${ayah}`;

    // 1. Translation View: exact verse card container (has data-testid="verse-S:A")
    const translationCard = document.querySelector(`[data-testid="verse-${key}"]`);
    if (translationCard) {
      return { mode: 'verse', anchor: translationCard, elements: [translationCard] };
    }

    // 2. Reading / Mushaf View: highlight every word of the verse across all Mushaf lines
    //    without breaking line justification or bleeding into neighboring verses on shared lines
    const words = Array.from(document.querySelectorAll(`[data-word-location^="${key}:"]`));
    if (words.length > 0) {
      return { mode: 'words', anchor: words[0], elements: words };
    }

    // 3. Generic [data-verse-key] fallback (collect ALL matching line segments, not just the first)
    const verseNodes = Array.from(document.querySelectorAll(`[data-verse-key="${key}"]`));
    if (verseNodes.length === 1) {
      return { mode: 'verse', anchor: verseNodes[0], elements: verseNodes };
    }
    if (verseNodes.length > 1) {
      return { mode: 'words', anchor: verseNodes[0], elements: verseNodes };
    }

    // 4. Legacy ID fallback
    const byId = document.getElementById(key);
    if (byId) {
      return { mode: 'verse', anchor: byId, elements: [byId] };
    }

    return null;
  }

  function clearHighlight() {
    if (activeElements.length === 0) return;
    const toClear = activeElements;
    activeElements = [];
    requestAnimationFrame(() => {
      for (const el of toClear) {
        el.classList.remove(ACTIVE_VERSE_CLASS, ACTIVE_WORD_CLASS);
      }
    });
  }

  function applyHighlight(target) {
    clearHighlight();
    const cls = target.mode === 'words' ? ACTIVE_WORD_CLASS : ACTIVE_VERSE_CLASS;
    activeElements = target.elements;
    requestAnimationFrame(() => {
      for (const el of target.elements) {
        el.classList.add(cls);
      }
    });
  }

  function ensureAccessibilityLiveRegion() {
    if (liveRegionEl && document.body.contains(liveRegionEl)) return liveRegionEl;
    liveRegionEl = document.createElement('div');
    liveRegionEl.className = 'qs-sr-only';
    liveRegionEl.setAttribute('aria-live', 'polite');
    liveRegionEl.setAttribute('aria-atomic', 'true');
    document.body.appendChild(liveRegionEl);
    return liveRegionEl;
  }

  function showResyncPill(surah, ayah, surahName) {
    if (!pillEl || !document.body.contains(pillEl)) {
      pillEl = document.createElement('button');
      pillEl.type = 'button';
      pillEl.className = 'qs-resync-pill';
      pillEl.addEventListener('click', () => {
        manualPauseUntil = 0;
        hideResyncPill();
        if (latestVerse) {
          syncToVerse(latestVerse, { forceScroll: true });
        }
      });
      document.body.appendChild(pillEl);
    }
    const label = surahName ? `${surahName} ${surah}:${ayah}` : `${surah}:${ayah}`;
    pillEl.textContent = `Reciting ${label} — Re-sync`;
    pillEl.classList.add('qs-visible');
  }

  function hideResyncPill() {
    if (pillEl) {
      pillEl.classList.remove('qs-visible');
    }
  }

  function onManualUserScroll() {
    if (programmaticScrolling) return;
    if (!latestVerse) return;
    manualPauseUntil = Date.now() + MANUAL_SCROLL_COOLDOWN_MS;
    showResyncPill(latestVerse.surah, latestVerse.ayah, latestVerse.surahName);
  }

  async function syncToVerse(verse, { forceScroll = false, attempt = 0 } = {}) {
    clearTimeout(retryTimer);
    latestVerse = verse;

    const target = findVerseTargets(verse.surah, verse.ayah);
    if (!target) {
      // Check if we're on the right Surah but react-virtuoso hasn't mounted this verse yet
      const mountedRange = getMountedAyahRange(verse.surah);
      const isPaused = !forceScroll && Date.now() < manualPauseUntil;

      if (mountedRange && !isPaused) {
        const distanceBelow = verse.ayah - mountedRange.maxAyah;
        const distanceAbove = mountedRange.minAyah - verse.ayah;
        const distance = Math.max(distanceBelow, distanceAbove);

        // Large jump (> 25 verses off-screen, or explicit manual Jump > 15):
        // let quran.com jump directly via ?startingVerse=
        const reloadThreshold = forceScroll ? 15 : 25;
        if (distance > reloadThreshold && attempt >= 1) {
          navigateToStartingVerse(verse.surah, verse.ayah);
          return;
        }

        // Nearby off-screen verse (1-15 verses away): step-scroll to trigger react-virtuoso rendering
        if (distance > 0 && attempt < 8) {
          const direction = distanceBelow > 0 ? 1 : -1;
          programmaticScrolling = true;
          window.scrollBy({
            top: direction * Math.round(window.innerHeight * 0.8),
            behavior: 'auto',
          });
          retryTimer = setTimeout(() => {
            programmaticScrolling = false;
            syncToVerse(verse, { forceScroll, attempt: attempt + 1 });
          }, 220);
          return;
        }
      }

      // Page may still be hydrating after Next.js navigation — retry briefly
      if (attempt < 10) {
        retryTimer = setTimeout(() => {
          syncToVerse(verse, { forceScroll, attempt: attempt + 1 });
        }, 350);
      } else if (mountedRange && !isPaused) {
        // Final fallback if step-scrolling couldn't reach it
        navigateToStartingVerse(verse.surah, verse.ayah);
      }
      return;
    }

    // Always update the highlight so the user can see the active verse
    applyHighlight(target);

    const liveRegion = ensureAccessibilityLiveRegion();
    liveRegion.textContent = `Reciting Surah ${verse.surah}, Ayah ${verse.ayah}`;

    const isPaused = !forceScroll && Date.now() < manualPauseUntil;
    if (isPaused) {
      showResyncPill(verse.surah, verse.ayah, verse.surahName);
      return;
    }

    hideResyncPill();

    const scrollId = ++currentScrollId;
    programmaticScrolling = true;
    try {
      await scrollIntoViewAsync(target.anchor, {
        behavior: 'smooth',
        block: 'center',
        inline: 'nearest',
      });
      // If reciter reached the closing words of verse A and A+1 is completely off-screen
      // below the fold, gently nudge A+1 into view without yanking verse A off-screen.
      if (scrollId === currentScrollId && !forceScroll && verse.upcomingAyah) {
        const nextTarget = findVerseTargets(verse.surah, verse.upcomingAyah);
        if (nextTarget) {
          const nextRect = nextTarget.anchor.getBoundingClientRect();
          if (nextRect.top > window.innerHeight - 60) {
            await scrollIntoViewAsync(nextTarget.anchor, {
              behavior: 'smooth',
              block: 'nearest',
              inline: 'nearest',
            });
          }
        }
      }
    } finally {
      if (scrollId === currentScrollId) {
        // Small buffer so trailing inertia scroll events aren't mistaken for manual scroll
        setTimeout(() => {
          if (scrollId === currentScrollId) {
            programmaticScrolling = false;
          }
        }, 180);
      }
    }
  }

  // Detect manual user scroll intent without fighting programmatic smooth scroll
  window.addEventListener('wheel', onManualUserScroll, { passive: true });
  window.addEventListener('touchmove', onManualUserScroll, { passive: true });
  window.addEventListener('keydown', (e) => {
    if (['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Space', 'Home', 'End'].includes(e.code)) {
      onManualUserScroll();
    }
  });

  // Handle Next.js SPA route changes cleanly
  let lastPath = window.location.pathname;
  function handleRouteChange() {
    if (window.location.pathname === lastPath) return;
    lastPath = window.location.pathname;
    clearHighlight();
    manualPauseUntil = 0;
    hideResyncPill();
  }

  const origPushState = history.pushState;
  history.pushState = function (...args) {
    const ret = origPushState.apply(this, args);
    handleRouteChange();
    return ret;
  };
  const origReplaceState = history.replaceState;
  history.replaceState = function (...args) {
    const ret = origReplaceState.apply(this, args);
    handleRouteChange();
    return ret;
  };
  window.addEventListener('popstate', handleRouteChange);

  function getCurrentSurahFromDom() {
    const chapterEl = document.querySelector('[data-chapter-id]');
    if (chapterEl) {
      const id = Number(chapterEl.getAttribute('data-chapter-id'));
      if (id >= 1 && id <= 114) return id;
    }
    const verseEl = document.querySelector('[data-verse-key]');
    if (verseEl) {
      const key = verseEl.getAttribute('data-verse-key') || '';
      const surah = Number(key.split(':')[0]);
      if (surah >= 1 && surah <= 114) return surah;
    }
    const wordEl = document.querySelector('[data-word-location]');
    if (wordEl) {
      const loc = wordEl.getAttribute('data-word-location') || '';
      const surah = Number(loc.split(':')[0]);
      if (surah >= 1 && surah <= 114) return surah;
    }
    return null;
  }

  // Listen for sync commands from the service worker
  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || typeof msg !== 'object') return false;

    if (msg.type === 'QURAN_SYNC_GET_PAGE_INFO') {
      sendResponse({
        ok: true,
        surah: getCurrentSurahFromDom(),
        url: window.location.href,
      });
      return false;
    }

    if (msg.type === 'QURAN_SYNC_VERSE') {
      syncToVerse(
        {
          surah: msg.surah,
          ayah: msg.ayah,
          surahName: msg.surahName || '',
          confidence: msg.confidence || 0,
          upcomingAyah: msg.upcomingAyah || null,
        },
        { forceScroll: Boolean(msg.forceScroll) }
      );
      sendResponse({ ok: true });
      return false;
    }

    if (msg.type === 'QURAN_SYNC_CLEAR') {
      clearHighlight();
      hideResyncPill();
      latestVerse = null;
      sendResponse({ ok: true });
      return false;
    }

    return false;
  });
})();
