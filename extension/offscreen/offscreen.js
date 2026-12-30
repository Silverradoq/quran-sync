/**
 * Quran Sync MV3 Offscreen Document
 *
 * Strictly uses only Web APIs + chrome.runtime messaging (no chrome.tabs/action/downloads).
 * - Captures YouTube tab audio via getUserMedia(chromeMediaSource: 'tab')
 * - Routes stream directly to audioContext.destination so user keeps hearing YouTube normally
 * - Streams 16 kHz mono Int16 PCM sliding windows (4s window, 1.5s stride) to local ASR WebSocket
 */

let mediaStream = null;
let audioContext = null;
let sourceNode = null;
let workletNode = null;
let ws = null;
let wsUrl = 'ws://127.0.0.1:8765/ws/sync';
let isRunning = false;
let reconnectTimer = null;
let pendingConfig = { surahHint: null, lockedSurah: null };

function notifyServiceWorker(message) {
  chrome.runtime.sendMessage(message).catch(() => {});
}

function sendWsJson(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(obj));
  }
}

function connectWebSocket() {
  if (!isRunning) return;
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    return;
  }

  try {
    ws = new WebSocket(wsUrl);
    ws.binaryType = 'arraybuffer';
  } catch (err) {
    notifyServiceWorker({
      type: 'OFFSCREEN_WS_STATUS',
      connected: false,
      status: 'error',
      error: `Invalid WebSocket URL: ${err.message}`,
    });
    return;
  }

  ws.addEventListener('open', () => {
    notifyServiceWorker({
      type: 'OFFSCREEN_WS_STATUS',
      connected: true,
      status: 'listening',
      error: '',
    });
    // Send initial config (surah_hint / locked_surah)
    if (pendingConfig.surahHint || pendingConfig.lockedSurah) {
      sendWsJson({
        type: 'config',
        surah_hint: pendingConfig.surahHint,
        locked_surah: pendingConfig.lockedSurah,
      });
    }
  });

  ws.addEventListener('message', (event) => {
    if (typeof event.data !== 'string') return;
    try {
      const payload = JSON.parse(event.data);
      if (payload.type === 'sync' || payload.type === 'status') {
        notifyServiceWorker({ type: 'OFFSCREEN_ASR_EVENT', payload });
      } else if (payload.type === 'anchor_ack') {
        notifyServiceWorker({ type: 'OFFSCREEN_ANCHOR_ACK', payload });
      } else if (payload.type === 'error') {
        notifyServiceWorker({
          type: 'OFFSCREEN_WS_STATUS',
          connected: true,
          status: 'error',
          error: payload.message || 'ASR backend error',
        });
      }
    } catch {
      // Ignore malformed frame
    }
  });

  ws.addEventListener('close', () => {
    notifyServiceWorker({
      type: 'OFFSCREEN_WS_STATUS',
      connected: false,
      status: 'reconnecting',
      error: 'Disconnected from local ASR backend. Retrying...',
    });
    if (isRunning) {
      clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connectWebSocket, 2500);
    }
  });

  ws.addEventListener('error', () => {
    // 'close' event follows and schedules reconnect
  });
}

async function startCapture({ streamId, wsUrl: url, surahHint, lockedSurah }) {
  await stopCapture();

  wsUrl = url || wsUrl;
  pendingConfig = { surahHint: surahHint || null, lockedSurah: lockedSurah || null };
  isRunning = true;

  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: 'tab',
        chromeMediaSourceId: streamId,
      },
    },
    video: false,
  });

  audioContext = new AudioContext();
  if (audioContext.state === 'suspended') {
    await audioContext.resume();
  }

  sourceNode = audioContext.createMediaStreamSource(mediaStream);

  // CRITICAL: Route captured tab audio back to speakers so YouTube stays audible!
  sourceNode.connect(audioContext.destination);

  const processorUrl = chrome.runtime.getURL('offscreen/pcm-processor.js');
  await audioContext.audioWorklet.addModule(processorUrl);

  workletNode = new AudioWorkletNode(audioContext, 'quran-pcm-processor', {
    processorOptions: {
      targetSampleRate: 16000,
      windowSeconds: 3.5,
      strideSeconds: 1.0,
      vadRmsThreshold: 0.008,
    },
  });

  workletNode.port.onmessage = (event) => {
    if (!isRunning) return;
    const data = event.data;
    if (data?.type === 'PCM_CHUNK' && ws && ws.readyState === WebSocket.OPEN) {
      // Drop if WebSocket send buffer is backed up
      if (ws.bufferedAmount < 256 * 1024) {
        ws.send(data.buffer);
      }
    }
  };

  // Connect source to AudioWorklet (do NOT connect worklet output to destination to avoid echo)
  sourceNode.connect(workletNode);

  connectWebSocket();
}

async function stopCapture() {
  isRunning = false;
  clearTimeout(reconnectTimer);
  reconnectTimer = null;

  if (ws) {
    try {
      ws.close(1000, 'Sync stopped');
    } catch {}
    ws = null;
  }

  if (workletNode) {
    try {
      workletNode.port.onmessage = null;
      workletNode.disconnect();
    } catch {}
    workletNode = null;
  }

  if (sourceNode) {
    try {
      sourceNode.disconnect();
    } catch {}
    sourceNode = null;
  }

  if (audioContext) {
    try {
      await audioContext.close();
    } catch {}
    audioContext = null;
  }

  if (mediaStream) {
    for (const track of mediaStream.getTracks()) {
      track.stop();
    }
    mediaStream = null;
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || msg.target !== 'offscreen') return false;

  (async () => {
    try {
      if (msg.type === 'OFFSCREEN_START') {
        await startCapture(msg);
        sendResponse({ ok: true });
      } else if (msg.type === 'OFFSCREEN_STOP') {
        await stopCapture();
        sendResponse({ ok: true });
      } else if (msg.type === 'OFFSCREEN_CONFIG') {
        const configPayload = { type: 'config' };
        if ('surahHint' in msg) {
          pendingConfig.surahHint = msg.surahHint;
          configPayload.surah_hint = msg.surahHint;
        }
        if ('lockedSurah' in msg) {
          pendingConfig.lockedSurah = msg.lockedSurah;
          configPayload.locked_surah = msg.lockedSurah;
        }
        sendWsJson(configPayload);
        sendResponse({ ok: true });
      } else if (msg.type === 'OFFSCREEN_ANCHOR') {
        sendWsJson({ type: 'anchor', surah: msg.surah, ayah: msg.ayah });
        sendResponse({ ok: true });
      } else if (msg.type === 'OFFSCREEN_RESET') {
        sendWsJson({ type: 'reset' });
        sendResponse({ ok: true });
      } else if (msg.type === 'OFFSCREEN_SET_WS_URL') {
        if (msg.wsUrl && msg.wsUrl !== wsUrl) {
          wsUrl = msg.wsUrl;
          clearTimeout(reconnectTimer);
          if (ws) {
            try {
              ws.close(1000, 'Backend URL changed');
            } catch {}
            ws = null;
          }
          if (isRunning) {
            connectWebSocket();
          }
        }
        sendResponse({ ok: true });
      } else {
        sendResponse({ ok: false, error: `Unknown offscreen message: ${msg.type}` });
      }
    } catch (err) {
      console.error('[QuranSync Offscreen] Error:', err);
      sendResponse({ ok: false, error: err?.message || String(err) });
    }
  })();

  return true;
});
