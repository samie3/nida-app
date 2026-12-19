"use client";
/**
 * Browser side of "Talk to it": microphone -> voice worker (WebSocket) -> speaker.
 *
 * Wire format (same socket):
 *   client -> binary: 16 kHz mono PCM16 (20 ms frames) | text: {"type":"text","text":...} / {"type":"hangup"}
 *   server -> binary: 24 kHz mono PCM16 to play       | text: JSON events (ready, state, transcript, mode,
 *             fallback, filler, sound, knowledge, interrupt/interrupted, error, ended)
 */
import { FRAME_SAMPLES, IN_RATE, OUT_RATE, createFramer, downsample, floatToPcm16, level, pcm16ToFloat } from "./pcm";

export type VoiceEvent = { type: string; [k: string]: unknown };
export type SessionStatus = "idle" | "connecting" | "live" | "ended" | "error";

export type VoiceCallbacks = {
  onEvent: (e: VoiceEvent) => void;
  onStatus: (s: SessionStatus, detail?: string) => void;
  onLevel?: (mic: number, bot: number) => void;
};

// Runs on the audio thread: forwards raw mic samples to the main thread.
const WORKLET = `
class NidaMic extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch && ch.length) this.port.postMessage(ch.slice(0));
    return true;
  }
}
registerProcessor("nida-mic", NidaMic);
`;

/** Close codes sent by the voice worker (see services/voice-worker/voice_worker/main.py). */
export const CLOSE_REASONS: Record<number, string> = {
  4401: "bad_ticket",
  4403: "origin_not_allowed",
  4502: "api_unreachable",
  4503: "voice_worker_not_configured",
};

export class VoiceSession {
  private ws: WebSocket | null = null;
  private micCtx: AudioContext | null = null;
  private outCtx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: AudioWorkletNode | null = null;
  private playHead = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private botLevel = 0;
  private muted = false;
  private ended = false;
  private soundEl: HTMLAudioElement | null = null;

  constructor(private cb: VoiceCallbacks) {}

  async start(wsUrl: string, ticket: string): Promise<void> {
    this.cb.onStatus("connecting");
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
    } catch {
      this.cb.onStatus("error", "mic_denied");
      return;
    }
    this.outCtx = new AudioContext({ sampleRate: OUT_RATE });
    this.micCtx = new AudioContext();
    const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
    await this.micCtx.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);

    const sep = wsUrl.includes("?") ? "&" : "?";
    const ws = new WebSocket(`${wsUrl}${sep}ticket=${encodeURIComponent(ticket)}`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => {
      this.cb.onStatus("live");
      this.startMic();
    };
    ws.onmessage = (m) => {
      if (typeof m.data === "string") {
        try {
          this.handleEvent(JSON.parse(m.data) as VoiceEvent);
        } catch {
          /* ignore malformed */
        }
      } else this.play(m.data as ArrayBuffer);
    };
    ws.onerror = () => {
      if (!this.ended) this.cb.onStatus("error", "voice_worker_unreachable");
    };
    ws.onclose = (e) => {
      const reason = CLOSE_REASONS[e.code];
      if (reason) this.cb.onStatus("error", reason);
      else if (!this.ended) this.cb.onStatus("ended");
      this.ended = true;
      this.teardown(false);
    };
  }

  private startMic() {
    if (!this.micCtx || !this.stream) return;
    const src = this.micCtx.createMediaStreamSource(this.stream);
    const node = new AudioWorkletNode(this.micCtx, "nida-mic");
    const frame = createFramer(FRAME_SAMPLES);
    const rate = this.micCtx.sampleRate;
    node.port.onmessage = (e: MessageEvent<Float32Array>) => {
      const samples = downsample(e.data, rate, IN_RATE);
      this.cb.onLevel?.(this.muted ? 0 : level(samples), this.botLevel);
      this.botLevel *= 0.85;
      if (this.muted || this.ws?.readyState !== WebSocket.OPEN) return;
      for (const f of frame(floatToPcm16(samples))) this.ws.send(f.buffer);
    };
    src.connect(node);
    this.node = node;
  }

  private play(buf: ArrayBuffer) {
    const ctx = this.outCtx;
    if (!ctx || !buf.byteLength) return;
    const samples = pcm16ToFloat(buf);
    this.botLevel = Math.max(this.botLevel, level(samples));
    const audio = ctx.createBuffer(1, samples.length, OUT_RATE);
    audio.copyToChannel(samples as Float32Array<ArrayBuffer>, 0);
    const node = ctx.createBufferSource();
    node.buffer = audio;
    node.connect(ctx.destination);
    const at = Math.max(ctx.currentTime + 0.03, this.playHead);
    node.start(at);
    this.playHead = at + audio.duration;
    this.sources.add(node);
    node.onended = () => this.sources.delete(node);
  }

  /** Barge-in: drop everything queued for playback right now. */
  private stopPlayback() {
    for (const s of this.sources) {
      try {
        s.stop();
      } catch {
        /* already stopped */
      }
    }
    this.sources.clear();
    this.playHead = 0;
    this.botLevel = 0;
  }

  private handleEvent(e: VoiceEvent) {
    if (e.type === "interrupt" || e.type === "interrupted") this.stopPlayback();
    if (e.type === "sound" && typeof e.sound_id === "string") {
      this.soundEl?.pause();
      this.soundEl = new Audio(`/api/voice/sounds/${encodeURIComponent(e.sound_id)}/file`);
      this.soundEl.volume = 0.5;
      void this.soundEl.play().catch(() => undefined);
    }
    if (e.type === "ended") this.ended = true;
    this.cb.onEvent(e);
  }

  sendText(text: string) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ type: "text", text }));
  }

  setMuted(m: boolean) {
    this.muted = m;
  }

  hangUp() {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "hangup" }));
      // Give the worker a moment to say "ended", then close for sure.
      setTimeout(() => this.teardown(true), 1500);
    } else this.teardown(true);
  }

  teardown(closeSocket = true) {
    this.stopPlayback();
    this.soundEl?.pause();
    this.node?.disconnect();
    this.node = null;
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    void this.micCtx?.close().catch(() => undefined);
    void this.outCtx?.close().catch(() => undefined);
    this.micCtx = this.outCtx = null;
    if (closeSocket && this.ws && this.ws.readyState <= WebSocket.OPEN) this.ws.close(1000);
  }
}
