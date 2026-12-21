"use client";
import { Antenna, Check, CheckCircle2, CircleCheck, CircleDot, Copy, Cpu, Download, Loader2, Monitor, PhoneCall, Plug, Plus, RefreshCw, RotateCcw, Router, ScanSearch, Server, Signal, Terminal, TriangleAlert, Unlink, Volume2, Wifi, WifiOff, XCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { usePoll } from "@/components/calls/shared";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { Sheet } from "@/components/ui/sheet";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";

export type CheckState = "ok" | "fail" | "wait" | "todo";
export type BoxCheck = { id: string; state: CheckState; detail: string; device: string };
export type SimBox = {
  id: string;
  name: string;
  hostname: string;
  os: string;
  version: string;
  paired_at: string;
  last_report_at: string | null;
  online: boolean;
  pending_action: string | null;
  lines: { id: string; name: string; device: string }[];
  modems: { device: string; model: string | null; imei: string | null; firmware: string | null }[];
  events: { device?: string; action?: string; detail?: string; at?: number }[];
  checklist: BoxCheck[];
  ready: boolean;
};
type Pairing = { code: string; expires_at: string; api_url: string; commands: { windows: string; linux: string; code: string } };
type Fix = "reprobe" | "reinit" | "restart_modem";

export const DRIVER_URL = "https://quectel.com/download-zone/?_sft_downloads-type=usb-drivers";

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  box: Server,
  modem: Cpu,
  at: Plug,
  sim: Cpu,
  network: Antenna,
  signal: Signal,
  volte: Wifi,
  audio: Volume2,
  line: Router,
  test_call: PhoneCall,
};

/** Which fix button a failing item gets (sent to the box, which runs it on its next report). */
export function fixActionFor(item: BoxCheck): Fix | null {
  if (item.state !== "fail") return null;
  switch (item.id) {
    case "modem":
    case "at":
    case "signal":
      return "reprobe";
    case "sim":
    case "network":
    case "audio":
      return "reinit";
    case "volte":
      return "restart_modem";
    default:
      return null;
  }
}

/** The message key explaining the fix: the most specific one that exists for this item + detail. */
export function fixKeyFor(item: BoxCheck, os: string): string {
  if (item.id === "at" && os === "windows") return "at_windows";
  const specific = `${item.id}_${item.detail}`;
  const known = ["box_never", "box_silent", "modem_not_on_usb", "modem_no_ports", "sim_no_sim", "volte_reboot_needed", "line_missing", "line_disabled"];
  return known.includes(specific) ? specific : item.id;
}

function StateIcon({ state }: { state: CheckState }) {
  if (state === "ok") return <CheckCircle2 className="size-5 text-success" />;
  if (state === "fail") return <XCircle className="size-5 text-danger" />;
  if (state === "todo") return <CircleDot className="size-5 text-accent" />;
  return <Loader2 className="size-5 animate-spin text-subtle" />;
}

function CopyField({ value, label }: { value: string; label: string }) {
  const t = useTranslations("simbox");
  const [copied, setCopied] = React.useState(false);
  return (
    <div className="flex items-start gap-2">
      <code dir="ltr" aria-label={label} className="min-w-0 flex-1 select-all break-all rounded-xl bg-surface-muted px-3 py-2.5 text-start font-mono text-xs">
        {value}
      </code>
      <Button
        type="button"
        variant="secondary"
        size="icon"
        aria-label={copied ? t("copied") : t("copy")}
        title={copied ? t("copied") : t("copy")}
        onClick={async () => {
          await navigator.clipboard?.writeText(value).catch(() => undefined);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        }}
      >
        {copied ? <Check /> : <Copy />}
      </Button>
    </div>
  );
}

/** One checklist row. Anything not done opens its fix: what to do + the button that does it. */
function CheckRow({
  item,
  box,
  onFix,
  onShowCommand,
  onAddLine,
  onTestCall,
  onOpenLine,
}: {
  item: BoxCheck;
  box: SimBox;
  onFix: (fix: Fix) => Promise<void>;
  onShowCommand: () => void;
  onAddLine: (box: string, device: string) => void;
  onTestCall: (lineId: string) => void;
  onOpenLine: (lineId: string) => void;
}) {
  const t = useTranslations("simbox");
  const needsFix = item.state === "fail" || item.state === "todo";
  const [open, setOpen] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const Icon = ICONS[item.id] ?? CircleDot;
  const fix = fixActionFor(item);
  const pending = Boolean(box.pending_action) && fix === box.pending_action;
  const firstLine = box.lines.find((l) => !item.device || l.device === item.device) ?? box.lines[0];
  const label = t(`items.${item.id}` as "items.box");
  const showDetail = item.state === "ok" && item.detail && ["network", "signal"].includes(item.id);

  return (
    <li className="rounded-xl transition-colors hover:bg-surface-muted/60">
      <button
        type="button"
        className="flex w-full items-center gap-3 px-3 py-2.5 text-start disabled:cursor-default"
        onClick={() => setOpen((o) => !o)}
        disabled={!needsFix}
        aria-expanded={needsFix ? open : undefined}
      >
        <Icon className="size-4 shrink-0 text-muted" />
        <span className="flex-1 text-sm">
          {label}
          {item.device && box.modems.length > 1 && (
            <span dir="ltr" className="ms-1.5 text-xs text-subtle">
              {item.device}
            </span>
          )}
          {showDetail && (
            <span dir="ltr" className="ms-2 text-xs text-subtle">
              {item.id === "signal" ? `${item.detail}%` : item.detail}
            </span>
          )}
        </span>
        <span title={t(`states.${item.state}`)} aria-label={t(`states.${item.state}`)}>
          <StateIcon state={item.state} />
        </span>
      </button>
      {needsFix && open && (
        <div className="flex flex-col gap-2.5 px-3 pb-3 ps-10">
          <p className="text-sm text-muted">{t(`fix.${fixKeyFor(item, box.os)}` as "fix.box")}</p>
          <div className="flex flex-wrap gap-2">
            {fix && (
              <Button
                size="sm"
                variant="secondary"
                loading={busy}
                disabled={pending}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await onFix(fix);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {fix === "restart_modem" ? <RotateCcw /> : fix === "reprobe" ? <ScanSearch /> : <RefreshCw />}
                {pending ? t("fixPending") : t(`actions.${fix}`)}
              </Button>
            )}
            {item.id === "at" && box.os === "windows" && (
              <a href={DRIVER_URL} target="_blank" rel="noreferrer" className="inline-flex h-8 items-center gap-2 rounded-xl px-3 text-sm text-muted hover:bg-surface-muted hover:text-fg">
                <Download className="size-4" /> {t("actions.driver")}
              </a>
            )}
            {item.id === "box" && (
              <Button size="sm" variant="secondary" onClick={onShowCommand}>
                <Terminal /> {t("actions.showCommand")}
              </Button>
            )}
            {item.id === "line" && item.detail === "missing" && (
              <>
                <Button size="sm" variant="secondary" onClick={() => onAddLine(box.name, box.modems[0]?.device ?? "quectel0")}>
                  <Plus /> {t("actions.addLine")}
                </Button>
                <Link href="/billing" className="inline-flex h-8 items-center gap-2 rounded-xl px-3 text-sm text-muted hover:bg-surface-muted hover:text-fg">
                  {t("actions.plans")}
                </Link>
              </>
            )}
            {item.id === "line" && item.detail === "disabled" && firstLine && (
              <Button size="sm" variant="secondary" onClick={() => onOpenLine(firstLine.id)}>
                <Router /> {t("actions.openLine")}
              </Button>
            )}
            {item.id === "test_call" && firstLine && (
              <Button size="sm" onClick={() => onTestCall(firstLine.id)}>
                <PhoneCall /> {t("actions.testCall")}
              </Button>
            )}
          </div>
        </div>
      )}
    </li>
  );
}

export function BoxCard({
  box,
  canEdit,
  onChanged,
  onShowCommand,
  onAddLine,
  onTestCall,
  onOpenLine,
}: {
  box: SimBox;
  canEdit: boolean;
  onChanged: () => void;
  onShowCommand: () => void;
  onAddLine: (box: string, device: string) => void;
  onTestCall: (lineId: string) => void;
  onOpenLine: (lineId: string) => void;
}) {
  const t = useTranslations("simbox");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const lastHeal = box.events.length ? box.events[box.events.length - 1] : null;

  async function fix(action: Fix) {
    try {
      await api(`/simboxes/${box.id}/action`, { method: "POST", body: { action } });
      toast(t("fixSent"));
      onChanged();
    } catch (err) {
      toast(errorText(err), "error");
    }
  }

  return (
    <Card className="flex flex-col gap-3 p-5 animate-slide-up">
      <div className="flex items-start gap-3">
        <div className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-accent">
          {box.os === "windows" ? <Monitor className="size-5" /> : <Server className="size-5" />}
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate font-semibold" dir="ltr">
            {box.hostname || box.name}
          </p>
          <p className="truncate text-xs text-subtle">
            {box.last_report_at ? t("lastReport", { ago: f.ago(box.last_report_at) }) : t("waiting")}
            {box.modems[0]?.model && (
              <span dir="ltr">
                {" · "}
                {box.modems.map((m) => m.model).join(", ")}
              </span>
            )}
          </p>
        </div>
        {box.ready ? <Badge tone="success" icon={CircleCheck}>{t("ready")}</Badge> : box.last_report_at ? <Badge tone={box.online ? "warning" : "danger"} icon={box.online ? TriangleAlert : WifiOff}>{box.online ? t("notReady") : t("offline")}</Badge> : null}
      </div>

      <ul className="-mx-2 flex flex-col">
        {box.checklist.map((item) => (
          <CheckRow
            key={`${item.id}-${item.device}`}
            item={item}
            box={box}
            onFix={canEdit ? fix : async () => undefined}
            onShowCommand={onShowCommand}
            onAddLine={onAddLine}
            onTestCall={onTestCall}
            onOpenLine={onOpenLine}
          />
        ))}
      </ul>

      {lastHeal?.action && (
        <p className="text-xs text-subtle">
          {t("self_heal", { action: t(`actions.${lastHeal.action}` as "actions.reprobe") })}
          {lastHeal.at ? ` · ${f.ago(new Date(lastHeal.at * 1000).toISOString())}` : ""}
        </p>
      )}

      {canEdit && (
        <div className="flex justify-end border-t border-border pt-3">
          <ConfirmButton
            size="sm"
            onConfirm={async () => {
              try {
                await api(`/simboxes/${box.id}`, { method: "DELETE" });
                toast(t("unpaired"));
                onChanged();
              } catch (err) {
                toast(errorText(err), "error");
              }
            }}
          >
            <Unlink /> {t("unpair")}
          </ConfirmButton>
        </div>
      )}
    </Card>
  );
}

function defaultOs(): "windows" | "linux" {
  if (typeof navigator === "undefined") return "windows";
  return /Windows/i.test(navigator.userAgent) ? "windows" : /Linux|X11/i.test(navigator.userAgent) ? "linux" : "windows";
}

/** "Connect SIM Box": a fresh pairing code + the one-line command, then the box's live checklist. */
export function ConnectWizard({
  open,
  onClose,
  boxes,
  onBoxesChanged,
  ...handlers
}: {
  open: boolean;
  onClose: () => void;
  boxes: SimBox[];
  onBoxesChanged: () => void;
  onAddLine: (box: string, device: string) => void;
  onTestCall: (lineId: string) => void;
  onOpenLine: (lineId: string) => void;
}) {
  const t = useTranslations("simbox");
  const tc = useTranslations("common");
  const f = useFormat();
  const errorText = useErrorText();
  const [pairing, setPairing] = React.useState<Pairing | null>(null);
  const [since, setSince] = React.useState<number>(0);
  const [error, setError] = React.useState<string | null>(null);
  const [os, setOs] = React.useState<"windows" | "linux">("windows");
  const [now, setNow] = React.useState(() => Date.now());

  const newCode = React.useCallback(async () => {
    setError(null);
    try {
      setPairing(await api<Pairing>("/simboxes/pair", { method: "POST" }));
      setSince(Date.now() - 5000);
    } catch (err) {
      setError(errorText(err));
    }
  }, [errorText]);

  React.useEffect(() => {
    if (!open) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setOs(defaultOs());
    void newCode();
  }, [open, newCode]);
  usePoll(onBoxesChanged, 4000, open);
  usePoll(() => setNow(Date.now()), 5000, open);

  const expired = pairing ? new Date(pairing.expires_at).getTime() < now : false;
  const fresh = boxes.filter((b) => new Date(b.paired_at).getTime() >= since);

  return (
    <Sheet open={open} onClose={onClose} title={t("wizardTitle")} description={t("intro")} closeLabel={tc("close")}>
      <div className="flex flex-col gap-5">
        {fresh.length === 0 && (
          <>
            <div className="inline-flex self-start rounded-xl bg-surface-muted p-1" role="tablist">
              {(["windows", "linux"] as const).map((o) => (
                <button
                  key={o}
                  role="tab"
                  type="button"
                  aria-selected={os === o}
                  onClick={() => setOs(o)}
                  className={`rounded-lg px-3 py-1.5 text-sm transition-colors ${os === o ? "bg-surface text-fg shadow-sm" : "text-muted hover:text-fg"}`}
                >
                  {t(o)}
                </button>
              ))}
            </div>
            <p className="text-sm text-muted">{t("wizardBody")}</p>
            {error && <p className="text-sm text-danger">{error}</p>}
            {pairing ? (
              <>
                <CopyField value={pairing.commands[os]} label={t("wizardTitle")} />
                {os === "windows" && <p className="text-xs text-subtle">{t("orDoubleClick")}</p>}
                <div className="flex items-center justify-between gap-3 rounded-xl border border-border px-3 py-2.5">
                  <div>
                    <p className="text-xs text-subtle">{t("code")}</p>
                    <p dir="ltr" className="font-mono text-lg tracking-widest">
                      {pairing.code}
                    </p>
                  </div>
                  <div className="text-end text-xs text-subtle">
                    {expired ? <span className="text-danger">{t("expired")}</span> : t("expires", { time: f.dateTime(pairing.expires_at) })}
                    <div>
                      <Button size="sm" variant="ghost" onClick={newCode}>
                        <RefreshCw /> {t("newCode")}
                      </Button>
                    </div>
                  </div>
                </div>
              </>
            ) : (
              !error && <div className="h-24 animate-pulse rounded-xl bg-surface-muted" />
            )}
            <div className="flex items-start gap-3 rounded-xl bg-accent-soft/50 p-3">
              <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin text-accent" />
              <div>
                <p className="text-sm font-medium">{t("waiting")}</p>
                <p className="text-xs text-muted">{t("waitingBody")}</p>
              </div>
            </div>
          </>
        )}
        {fresh.map((b) => (
          <BoxCard key={b.id} box={b} canEdit onChanged={onBoxesChanged} onShowCommand={() => setSince(Date.now())} {...handlers} />
        ))}
      </div>
    </Sheet>
  );
}
