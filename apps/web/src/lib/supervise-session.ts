"use client";
/**
 * Browser side of live call supervision (listen / whisper / take over).
 *
 * Wire format (voice-worker /ws/supervise, see services/voice-worker/voice_worker/telephony/supervise.py):
 *   server -> binary: the live call mixed (8 kHz mono PCM16, 20 ms frames) | text: ready, transcript,
 *             takeover, release, ended, error
 *   client -> text: {"type":"whisper","text":...} | {"type":"takeover"} | {"type":"release"} | {"type":"hangup"}
 *   client -> binary: the supervisor's microphone (8 kHz mono PCM16), only while they have taken over
 */
import { PHONE_FRAME, PHONE_RATE, createFramer, level, micToPhoneFrames, pcm16ToFloat } from "./pcm";

export type SuperviseMode = "listen" | "whisper" | "takeover";
export type SuperviseStatus = "idle" | "connecting" | "live" | "ended" | "error";
export type SuperviseEvent = { type: string; [k: string]: unknown };
export type SuperviseCallbacks = {
  onEvent: (e: SuperviseEvent) => void;
  onStatus: (s: SuperviseStatus, detail?: string) => void;
  onLevel?: (call: number, mic: number) => void;
};

export const SUPERVISE_CLOSE: Record<number, string> = {
  4401: "bad_ticket",
  4403: "origin_not_allowed",
  4404: "call_not_live",
  4503: "voice_worker_not_configured",
};

const WORKLET = `
class NidaSupMic extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch && ch.length) this.port.postMessage(ch.slice(0));
    return true;
  }
}
registerProcessor("nida-sup-mic", NidaSupMic);
`;

export class SuperviseSession {
  private ws: WebSocket | null = null;
  private outCtx: AudioContext | null = null;
  private micCtx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: AudioWorkletNode | null = null;
  private playHead = 0;
  private callLevel = 0;
  private talking = false;
  private ended = false;

  constructor(private cb: SuperviseCallbacks) {}

  async start(wsUrl: string, ticket: string): Promise<void> {
    this.cb.onStatus("connecting");
    // Browsers resample a non-native context rate for us; 8 kHz playback keeps the call audio as-is.
    this.outCtx = new AudioContext({ sampleRate: PHONE_RATE });
    const sep = wsUrl.includes("?") ? "&" : "?";
    const ws = new WebSocket(`${wsUrl}${sep}ticket=${encodeURIComponent(ticket)}`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => this.cb.onStatus("live");
    ws.onmessage = (m) => {
      if (typeof m.data === "string") {
        try {
          const e = JSON.parse(m.data) as SuperviseEvent;
          if (e.type === "ended") this.ended = true;
          if (e.type === "release") void this.stopMic();
          this.cb.onEvent(e);
        } catch {
          /* ignore malformed */
        }
      } else this.play(m.data as ArrayBuffer);
    };
    ws.onerror = () => {
      if (!this.ended) this.cb.onStatus("error", "voice_worker_unreachable");
    };
    ws.onclose = (e) => {
      const reason = SUPERVISE_CLOSE[e.code];
      if (reason) this.cb.onStatus("error", reason);
      else this.cb.onStatus("ended");
      this.ended = true;
      this.teardown(false);
    };
  }

  private play(buf: ArrayBuffer) {
    const ctx = this.outCtx;
    if (!ctx || !buf.byteLength) return;
    const samples = pcm16ToFloat(buf);
    this.callLevel = Math.max(this.callLevel * 0.8, level(samples));
    this.cb.onLevel?.(this.callLevel, 0);
    const audio = ctx.createBuffer(1, samples.length, PHONE_RATE);
    audio.copyToChannel(samples as Float32Array<ArrayBuffer>, 0);
    const node = ctx.createBufferSource();
    node.buffer = audio;
    node.connect(ctx.destination);
    // Keep latency low: if we fell behind by more than 300 ms, jump to "now".
    const now = ctx.currentTime;
    const at = this.playHead < now || this.playHead - now > 0.3 ? now + 0.05 : this.playHead;
    node.start(at);
    this.playHead = at + audio.duration;
  }

  private send(data: object) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(data));
  }

  whisper(text: string) {
    if (text.trim()) this.send({ type: "whisper", text: text.trim() });
  }

  /** Take over: the AI goes quiet and the customer hears this browser's microphone. */
  async takeOver(): Promise<boolean> {
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
    } catch {
      this.cb.onStatus("error", "mic_denied");
      return false;
    }
    this.micCtx = new AudioContext();
    const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
    await this.micCtx.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);
    const src = this.micCtx.createMediaStreamSource(this.stream);
    const node = new AudioWorkletNode(this.micCtx, "nida-sup-mic");
    const framer = createFramer(PHONE_FRAME);
    const rate = this.micCtx.sampleRate;
    node.port.onmessage = (e: MessageEvent<Float32Array>) => {
      if (!this.talking || this.ws?.readyState !== WebSocket.OPEN) return;
      const frames = micToPhoneFrames(e.data, rate, framer);
      this.cb.onLevel?.(this.callLevel, level(e.data));
      for (const f of frames) this.ws.send(f.buffer);
    };
    src.connect(node);
    this.node = node;
    this.talking = true;
    this.send({ type: "takeover" });
    return true;
  }

  /** Hand the call back to the AI. */
  release() {
    this.send({ type: "release" });
    void this.stopMic();
  }

  hangUp() {
    this.send({ type: "hangup" });
  }

  private async stopMic() {
    this.talking = false;
    this.node?.disconnect();
    this.node = null;
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    await this.micCtx?.close().catch(() => undefined);
    this.micCtx = null;
  }

  teardown(closeSocket = true) {
    void this.stopMic();
    void this.outCtx?.close().catch(() => undefined);
    this.outCtx = null;
    if (closeSocket && this.ws && this.ws.readyState <= WebSocket.OPEN) this.ws.close(1000);
  }
}
