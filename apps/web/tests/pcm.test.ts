import { test } from "node:test";
import assert from "node:assert/strict";
import { PHONE_FRAME, createFramer, downsample, floatToPcm16, level, micToPhoneFrames, pcm16ToFloat } from "../src/lib/pcm.ts";

test("downsample 48k -> 16k keeps duration", () => {
  const input = new Float32Array(4800).fill(0.5); // 100 ms
  const out = downsample(input, 48000, 16000);
  assert.equal(out.length, 1600);
  assert.ok(Math.abs(out[100] - 0.5) < 1e-6);
  assert.equal(downsample(input, 16000, 16000), input);
});

test("float <-> pcm16 round trip and clipping", () => {
  const pcm = floatToPcm16(new Float32Array([0, 1, -1, 2, -2, 0.5]));
  assert.deepEqual(Array.from(pcm), [0, 32767, -32768, 32767, -32768, 16384]);
  const back = pcm16ToFloat(pcm.buffer as ArrayBuffer);
  assert.ok(Math.abs(back[5] - 0.5) < 0.001);
  assert.equal(pcm16ToFloat(new ArrayBuffer(3)).length, 1); // odd byte ignored
});

test("framer emits fixed 20 ms frames", () => {
  const frame = createFramer(320);
  assert.equal(frame(new Int16Array(200)).length, 0);
  const out = frame(new Int16Array(500)); // 700 buffered -> 2 frames, 60 left
  assert.equal(out.length, 2);
  assert.equal(out[0].length, 320);
  assert.equal(frame(new Int16Array(260)).length, 1);
});

test("level is 0 for silence and capped at 1", () => {
  assert.equal(level(new Float32Array(10)), 0);
  assert.equal(level(new Float32Array(10).fill(1)), 1);
});

test("supervisor mic becomes 8 kHz 20 ms phone frames", () => {
  const framer = createFramer(PHONE_FRAME);
  const mic = new Float32Array(48000 * 0.05).fill(0.25); // 50 ms at 48 kHz
  const frames = micToPhoneFrames(mic, 48000, framer);
  assert.equal(frames.length, 2); // 400 samples at 8 kHz -> two 160-sample frames, 80 kept for later
  assert.ok(frames.every((f) => f.length === PHONE_FRAME));
  assert.equal(micToPhoneFrames(new Float32Array(48000 * 0.01), 48000, framer).length, 1); // 80 + 80
});
