"use client";
import { Ear, Headphones, Loader2, Mic, MicOff, PhoneOff, Send, UserRound } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import type { CallRow } from "@/components/calls/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmButton } from "@/components/ui/confirm";
import { Input } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone } from "@/lib/format";
import { SuperviseSession, type SuperviseEvent, type SuperviseStatus } from "@/lib/supervise-session";
import { cn } from "@/lib/utils";

type Line = { role: string; text: string };

function Meter({ value, label }: { value: number; label: string }) {
  const bars = 12;
  const lit = Math.round(Math.min(1, value * 6) * bars);
  return (
    <div className="flex h-6 items-end gap-[3px]" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={bars} aria-valuenow={lit}>
      {Array.from({ length: bars }, (_, i) => (
        <span key={i} className={cn("w-1.5 rounded-full transition-all duration-100", i < lit ? "bg-success" : "bg-border")} style={{ height: `${30 + (i / bars) * 70}%` }} />
      ))}
    </div>
  );
}

/** Listen to a live AI call, whisper to the AI, or take the call over (voice-worker /ws/supervise). */
export function SuperviseSheet({ call, onClose }: { call: CallRow | null; onClose: () => void }) {
  const t = useTranslations("supervise");
  const tc = useTranslations("common");
  const errorText = useErrorText();
  const [status, setStatus] = React.useState<SuperviseStatus>("idle");
  const [detail, setDetail] = React.useState<string | null>(null);
  const [lines, setLines] = React.useState<Line[]>([]);
  const [takenOver, setTakenOver] = React.useState(false);
  const [whisper, setWhisper] = React.useState("");
  const [sent, setSent] = React.useState<string[]>([]);
  const [levels, setLevels] = React.useState({ call: 0, mic: 0 });
  const [busy, setBusy] = React.useState(false);
  const session = React.useRef<SuperviseSession | null>(null);
  const end = React.useRef<HTMLDivElement>(null);

  const stop = React.useCallback(() => {
    session.current?.teardown();
    session.current = null;
  }, []);
  React.useEffect(() => stop, [stop]);
  React.useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [lines.length]);

  const close = () => {
    stop();
    setStatus("idle");
    setLines([]);
    setSent([]);
    setTakenOver(false);
    setDetail(null);
    onClose();
  };

  const connect = async () => {
    if (!call) return;
    setBusy(true);
    setDetail(null);
    try {
      const r = await api<{ ticket: string; ws_url: string }>(`/calls/${call.id}/supervise`, { method: "POST", body: { mode: "takeover" } });
      const s = new SuperviseSession({
        onStatus: (st, d) => {
          setStatus(st);
          if (d) setDetail(d);
          if (st !== "live") setTakenOver(false);
        },
        onEvent: (e: SuperviseEvent) => {
          if (e.type === "transcript") setLines((l) => [...l, { role: String(e.role ?? ""), text: String(e.text ?? "") }]);
          if (e.type === "takeover") setTakenOver(true);
          if (e.type === "release") setTakenOver(false);
          if (e.type === "error") setDetail(String(e.error ?? "error"));
          if (e.type === "ended") setStatus("ended");
        },
        onLevel: (c, m) => setLevels({ call: c, mic: m }),
      });
      session.current = s;
      await s.start(r.ws_url, r.ticket);
    } catch (e) {
      setStatus("error");
      setDetail(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const live = status === "live";
  const statusText =
    status === "connecting" ? t("connecting") : live ? (takenOver ? t("youAreOnTheCall") : t("listening")) : status === "ended" ? t("ended") : status === "error" ? t("failed") : t("idle");
  const detailText = detail ? (t.has(`error.${detail}`) ? t(`error.${detail}`) : detail) : null;

  return (
    <Sheet open={Boolean(call)} onClose={close} title={t("title")} description={t("subtitle")} closeLabel={tc("close")}>
      {call && (
        <div className="flex flex-col gap-5">
          <div className="flex items-center gap-3 rounded-2xl bg-surface-muted p-3">
            <span className="flex size-10 items-center justify-center rounded-full bg-accent-soft text-accent">
              <UserRound className="size-5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate font-medium">{call.contact_name || t("unknown")}</p>
              <p className="text-xs text-subtle">
                <Phone value={call.remote_number} />
              </p>
            </div>
            <Badge tone={live ? (takenOver ? "warning" : "success") : status === "error" ? "danger" : "neutral"} className="gap-1.5">
              {status === "connecting" && <Loader2 className="size-3 animate-spin" />}
              {statusText}
            </Badge>
          </div>

          {status === "idle" || status === "ended" || status === "error" ? (
            <div className="flex flex-col items-center gap-3 py-4 text-center">
              <span className="flex size-16 items-center justify-center rounded-3xl bg-accent-soft text-accent">
                <Headphones className="size-7" />
              </span>
              <p className="max-w-xs text-sm text-muted">{status === "ended" ? t("endedBody") : t("listenBody")}</p>
              {detailText && <p className="text-sm text-danger" role="alert">{detailText}</p>}
              {status !== "ended" && (
                <Button size="lg" onClick={connect} loading={busy}>
                  <Ear /> {t("listen")}
                </Button>
              )}
              <p className="text-xs text-subtle">{t("headphones")}</p>
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between gap-3">
                <div className="flex flex-col gap-1">
                  <span className="text-xs text-muted">{t("callAudio")}</span>
                  <Meter value={levels.call} label={t("callAudio")} />
                </div>
                {takenOver && (
                  <div className="flex flex-col items-end gap-1">
                    <span className="text-xs text-muted">{t("yourMic")}</span>
                    <Meter value={levels.mic} label={t("yourMic")} />
                  </div>
                )}
              </div>

              <div className="flex max-h-64 min-h-32 flex-col gap-2 overflow-y-auto rounded-2xl bg-surface-muted/60 p-3" aria-live="polite">
                {lines.length === 0 && <p className="m-auto text-xs text-subtle">{t("waitingWords")}</p>}
                {lines.map((l, i) => (
                  <div key={i} className={cn("max-w-[85%] rounded-2xl px-3 py-1.5 text-sm", l.role === "customer" ? "self-start bg-surface-solid" : "self-end bg-accent-soft")} dir="auto">
                    <span className="block text-[10px] text-subtle">{t.has(`role.${l.role}`) ? t(`role.${l.role}`) : l.role}</span>
                    {l.text}
                  </div>
                ))}
                <div ref={end} />
              </div>

              {!takenOver && (
                <form
                  className="flex flex-col gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!whisper.trim()) return;
                    session.current?.whisper(whisper);
                    setSent((s) => [...s, whisper.trim()]);
                    setWhisper("");
                  }}
                >
                  <label htmlFor="whisper" className="text-sm font-medium">
                    {t("whisper")}
                  </label>
                  <div className="flex gap-2">
                    <Input id="whisper" dir="auto" maxLength={500} value={whisper} onChange={(e) => setWhisper(e.target.value)} placeholder={t("whisperPlaceholder")} />
                    <Button type="submit" variant="secondary" disabled={!whisper.trim()} aria-label={t("send")}>
                      <Send className="rtl:-scale-x-100" />
                    </Button>
                  </div>
                  <p className="text-xs text-subtle">{t("whisperHint")}</p>
                  {sent.length > 0 && (
                    <ul className="flex flex-col gap-1">
                      {sent.slice(-3).map((s, i) => (
                        <li key={i} className="truncate text-xs text-muted" dir="auto">
                          ✓ {s}
                        </li>
                      ))}
                    </ul>
                  )}
                </form>
              )}

              <div className="flex flex-col gap-2 border-t border-border pt-4">
                {takenOver ? (
                  <Button variant="secondary" size="lg" onClick={() => session.current?.release()}>
                    <MicOff /> {t("giveBack")}
                  </Button>
                ) : (
                  <Button
                    size="lg"
                    onClick={async () => {
                      const ok = await session.current?.takeOver();
                      if (!ok) setDetail("mic_denied");
                    }}
                  >
                    <Mic /> {t("takeOver")}
                  </Button>
                )}
                <p className="text-xs text-subtle">{takenOver ? t("takenOverHint") : t("takeOverHint")}</p>
                {detailText && <p className="text-sm text-danger" role="alert">{detailText}</p>}
                <ConfirmButton variant="danger-soft" onConfirm={() => session.current?.hangUp()}>
                  <PhoneOff /> {t("hangUp")}
                </ConfirmButton>
              </div>
            </>
          )}
        </div>
      )}
    </Sheet>
  );
}
