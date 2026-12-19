/**
 * PCM helpers for the browser "Talk to it" test (pure functions, unit-tested).
 * Mic audio goes to the voice worker as 16 kHz mono PCM16; the worker answers with 24 kHz mono PCM16.
 */

export const IN_RATE = 16000;
export const OUT_RATE = 24000;
/** 20 ms of 16 kHz audio. */
export const FRAME_SAMPLES = 320;

/** Downsample float audio to `outRate` by averaging (simple low-pass; fine for speech). */
export function downsample(input: Float32Array, inRate: number, outRate: number = IN_RATE): Float32Array {
  if (inRate === outRate) return input;
  if (inRate < outRate) throw new Error("upsampling not supported");
  const ratio = inRate / outRate;
  const n = Math.floor(input.length / ratio);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += input[j];
    out[i] = end > start ? sum / (end - start) : 0;
  }
  return out;
}

export function floatToPcm16(input: Float32Array): Int16Array {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]));
    out[i] = s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff);
  }
  return out;
}

export function pcm16ToFloat(buf: ArrayBuffer): Float32Array {
  const view = new Int16Array(buf, 0, Math.floor(buf.byteLength / 2));
  const out = new Float32Array(view.length);
  for (let i = 0; i < view.length; i++) out[i] = view[i] / 0x8000;
  return out;
}

/** Root-mean-square level 0..1 (for the live mic meter). */
export function level(input: Float32Array): number {
  if (!input.length) return 0;
  let sum = 0;
  for (let i = 0; i < input.length; i++) sum += input[i] * input[i];
  return Math.min(1, Math.sqrt(sum / input.length) * 4);
}

/** Collect samples and hand out fixed-size frames. */
export function createFramer(size: number = FRAME_SAMPLES) {
  let buf = new Int16Array(0);
  return (chunk: Int16Array): Int16Array[] => {
    const merged = new Int16Array(buf.length + chunk.length);
    merged.set(buf);
    merged.set(chunk, buf.length);
    const frames: Int16Array[] = [];
    let i = 0;
    for (; i + size <= merged.length; i += size) frames.push(merged.slice(i, i + size));
    buf = merged.slice(i);
    return frames;
  };
}

/** Phone audio (live call supervision): 8 kHz mono PCM16 in 20 ms frames. */
export const PHONE_RATE = 8000;
export const PHONE_FRAME = 160;

/** Pack Float32 mic samples recorded at `rate` into 8 kHz PCM16 phone frames. */
export function micToPhoneFrames(samples: Float32Array, rate: number, framer: (c: Int16Array) => Int16Array[]): Int16Array[] {
  return framer(floatToPcm16(downsample(samples, rate, PHONE_RATE)));
}
