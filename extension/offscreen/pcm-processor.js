/**
 * AudioWorkletProcessor that downsamples tab audio to 16 kHz mono Int16 PCM,
 * maintains a 4-second sliding window, emits every 1.5 seconds, and applies
 * RMS silence/VAD gating so silent passages are skipped locally.
 */
class QuranPcmProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opts = options?.processorOptions || {};
    this.targetSampleRate = opts.targetSampleRate || 16000;
    this.windowSeconds = opts.windowSeconds || 4.0;
    this.strideSeconds = opts.strideSeconds || 1.5;
    this.vadRmsThreshold = opts.vadRmsThreshold || 0.008;

    this.windowSamples = Math.round(this.targetSampleRate * this.windowSeconds);
    this.strideSamples = Math.round(this.targetSampleRate * this.strideSeconds);

    // Circular ring buffer for 16 kHz mono float32 samples
    this.ring = new Float32Array(this.windowSamples);
    this.writeIndex = 0;
    this.totalSamplesWritten = 0;
    this.samplesSinceEmit = 0;

    // Linear resampling state
    this.ratio = sampleRate / this.targetSampleRate;
    this.resampleOffset = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;

    const ch0 = input[0];
    const ch1 = input.length > 1 ? input[1] : null;
    const frameCount = ch0.length;
    if (frameCount === 0) return true;

    // Mix down to mono and downsample to 16 kHz via linear interpolation
    let pos = this.resampleOffset;
    while (pos < frameCount) {
      const idx = Math.floor(pos);
      const frac = pos - idx;
      const nextIdx = Math.min(idx + 1, frameCount - 1);

      const s0 = ch1 ? (ch0[idx] + ch1[idx]) * 0.5 : ch0[idx];
      const s1 = ch1 ? (ch0[nextIdx] + ch1[nextIdx]) * 0.5 : ch0[nextIdx];
      const sample = s0 + (s1 - s0) * frac;

      this.ring[this.writeIndex] = sample;
      this.writeIndex = (this.writeIndex + 1) % this.windowSamples;
      this.totalSamplesWritten += 1;
      this.samplesSinceEmit += 1;

      pos += this.ratio;
    }
    this.resampleOffset = pos - frameCount;

    // Emit sliding window every strideSamples once we have at least 1.5s buffered
    if (
      this.samplesSinceEmit >= this.strideSamples &&
      this.totalSamplesWritten >= this.strideSamples
    ) {
      this.samplesSinceEmit = 0;
      const validLen = Math.min(this.totalSamplesWritten, this.windowSamples);
      const pcm = new Int16Array(validLen);

      let sumSq = 0;
      const start =
        validLen < this.windowSamples
          ? 0
          : this.writeIndex; // oldest sample in full ring

      for (let i = 0; i < validLen; i++) {
        const val = this.ring[(start + i) % this.windowSamples];
        sumSq += val * val;
        const clamped = Math.max(-1, Math.min(1, val));
        pcm[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
      }

      const rms = Math.sqrt(sumSq / validLen);
      if (rms >= this.vadRmsThreshold) {
        this.port.postMessage(
          { type: 'PCM_CHUNK', buffer: pcm.buffer, rms },
          [pcm.buffer]
        );
      } else {
        this.port.postMessage({ type: 'SILENCE', rms });
      }
    }

    return true;
  }
}

registerProcessor('quran-pcm-processor', QuranPcmProcessor);
