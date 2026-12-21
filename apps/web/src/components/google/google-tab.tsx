"use client";
import {
  AlertTriangle,
  CalendarDays,
  Check,
  ChevronDown,
  Copy,
  ExternalLink,
  HardDrive,
  KeyRound,
  Mail,
  Settings2,
  SlidersHorizontal,
  Sheet as SheetIcon,
  Unplug,
  Users,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge, StatusDot, type Health } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { BackupCard } from "./backup-card";
import { CalendarCard } from "./calendar-card";
import { ContactsCard, GmailCard } from "./simple-cards";
import { SheetsCard } from "./sheets-card";
import { FEATURES, type GoogleFeature, type GoogleStatus } from "./types";

export const FEATURE_ICON: Record<GoogleFeature, typeof Mail> = {
  calendar: CalendarDays,
  gmail: Mail,
  contacts: Users,
  sheets: SheetIcon,
  drive: HardDrive,
};

/** Google's four-colour "G" mark, drawn inline (no external image). */
export function GoogleMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 48 48" className={className} aria-hidden>
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.6 5.4 2.7 13.3l7.9 6.1C12.5 13.7 17.8 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.1 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.4c-.5 2.9-2.2 5.3-4.6 6.9l7.4 5.7c4.3-4 6.9-9.9 6.9-17.1z" />
      <path fill="#FBBC05" d="M10.6 28.6c-.5-1.4-.8-3-.8-4.6s.3-3.2.8-4.6l-7.9-6.1C1 16.6 0 20.2 0 24s1 7.4 2.7 10.7l7.9-6.1z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.4-5.7c-2.1 1.4-4.8 2.3-8.5 2.3-6.2 0-11.5-4.2-13.4-9.9l-7.9 6.1C6.6 42.6 14.6 48 24 48z" />
    </svg>
  );
}

function CopyField({ value, label }: { value: string; label: string }) {
  const t = useTranslations("google.setup");
  const [copied, setCopied] = React.useState(false);
  return (
    <Field label={label}>
      <div className="flex gap-2">
        <Input readOnly value={value} dir="ltr" className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
        <Button
          type="button"
          variant="secondary"
          onClick={async () => {
            await navigator.clipboard?.writeText(value).catch(() => undefined);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}
        >
          {copied ? <Check /> : <Copy />}
          {copied ? t("copied") : t("copy")}
        </Button>
      </div>
    </Field>
  );
}

/** Advanced, rarely needed: a company uses its own Google Cloud project instead of the platform's. */
function OwnClientCard({ status, onSaved }: { status: GoogleStatus; onSaved: () => void }) {
  const t = useTranslations("google.setup");
  const tc = useTranslations("common");
  const toast = useToast();
  const errorText = useErrorText();
  const [editing, setEditing] = React.useState(!status.own_client);
  const [clientId, setClientId] = React.useState(status.client_id);
  const [secret, setSecret] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [err, setErr] = React.useState<string | null>(null);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await api("/google/client", { method: "PUT", body: { client_id: clientId.trim(), client_secret: secret.trim() || null } });
      toast(t("saved"));
      setSecret("");
      setEditing(false);
      onSaved();
    } catch (e2) {
      setErr(errorText(e2));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details id="google-own" className="group scroll-mt-24 rounded-[var(--radius-card)] border border-border bg-surface-solid/60 p-5" open={status.own_client || undefined}>
      <summary className="flex cursor-pointer select-none items-center gap-2 text-sm font-medium text-muted marker:content-none">
        <ChevronDown className="size-4 transition-transform group-open:rotate-180" aria-hidden />
        <KeyRound className="size-4" aria-hidden /> {t("title")}
        {status.own_client && (
          <Badge tone="success" className="ms-auto">
            <Check className="size-3" /> {t("inUse")}
          </Badge>
        )}
      </summary>
      <div className="mt-4 flex flex-col gap-4">
        <p className="text-sm text-muted">{t("body")}</p>
        <CopyField value={status.redirect_uri} label={t("redirect")} />
        {editing ? (
          <form onSubmit={save} className="flex flex-col gap-4">
            <Field label={t("clientId")} hint={t("clientIdHint")} htmlFor="g-cid">
              <Input id="g-cid" dir="ltr" required autoComplete="off" value={clientId} onChange={(e) => setClientId(e.target.value)} />
            </Field>
            <Field label={t("clientSecret")} hint={status.has_secret ? t("clientSecretHint") : undefined} error={err ?? undefined} htmlFor="g-sec">
              <Input
                id="g-sec"
                dir="ltr"
                type="password"
                autoComplete="off"
                required={!status.has_secret}
                placeholder={status.has_secret ? "••••••••" : ""}
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
              />
            </Field>
            <div className="flex flex-wrap items-center gap-2">
              <Button type="submit" loading={busy}>
                {t("save")}
              </Button>
              {status.own_client && (
                <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
                  {tc("cancel")}
                </Button>
              )}
              <a
                href="https://console.cloud.google.com/apis/credentials"
                target="_blank"
                rel="noreferrer noopener"
                className="ms-auto inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline"
              >
                {t("openCloud")} <ExternalLink className="size-3.5" />
              </a>
            </div>
          </form>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <code dir="ltr" className="truncate rounded-lg bg-surface-muted px-2 py-1 text-xs text-muted">
              {status.client_id}
            </code>
            <Button variant="secondary" size="sm" onClick={() => setEditing(true)}>
              {t("edit")}
            </Button>
            <ConfirmButton
              size="sm"
              onConfirm={async () => {
                try {
                  await api("/google/client", { method: "DELETE" });
                  toast(t("removed"));
                  onSaved();
                } catch (e) {
                  toast(errorText(e), "error");
                }
              }}
            >
              {t("remove")}
            </ConfirmButton>
          </div>
        )}
      </div>
    </details>
  );
}

/** Opens the "own Google project" section and puts the cursor in its first field. */
function openOwnClient() {
  const el = document.getElementById("google-own") as HTMLDetailsElement | null;
  if (!el) return;
  el.open = true;
  el.scrollIntoView({ behavior: "smooth", block: "start" });
  window.setTimeout(() => (document.getElementById("g-cid") as HTMLInputElement | null)?.focus({ preventScroll: true }), 300);
}

/** No Google client anywhere yet: the platform owner jumps to the console field; a company admin can use its own project. */
function NotReadyCard({ status }: { status: GoogleStatus }) {
  const t = useTranslations("google.notReady");
  const canAdmin = useCan("admin");
  const ownFix = canAdmin && !status.can_set_platform;
  return (
    <Card>
      <div className="flex flex-col items-start gap-4 p-5 sm:flex-row sm:items-center sm:p-6">
        <span className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-warning-soft text-warning">
          <AlertTriangle className="size-5" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <p className="font-semibold">{t("title")}</p>
          <p className="text-sm text-muted">{status.can_set_platform ? t("owner") : ownFix ? t("askAdminOrOwn") : t("askAdmin")}</p>
        </div>
        {ownFix && (
          <Button variant="secondary" onClick={openOwnClient}>
            <KeyRound /> {t("useOwn")}
          </Button>
        )}
        {status.can_set_platform && (
          <Link href="/console?tab=settings#google" className={buttonVariants({ variant: "primary" })}>
            <Settings2 /> {t("setUp")}
          </Link>
        )}
      </div>
    </Card>
  );
}

function ConnectCard({ status }: { status: GoogleStatus }) {
  const t = useTranslations("google");
  const toast = useToast();
  const errorText = useErrorText();
  const canAdmin = useCan("admin");
  const connected = status.status === "connected";
  const [picked, setPicked] = React.useState<GoogleFeature[]>(connected ? status.features : FEATURES);
  const [showScopes, setShowScopes] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const locale = typeof document !== "undefined" ? document.documentElement.lang || "ar" : "ar";

  async function go() {
    setBusy(true);
    try {
      const r = await api<{ url: string }>("/google/connect", { method: "POST", body: { features: picked, locale } });
      window.location.assign(r.url);
    } catch (e) {
      toast(errorText(e), "error");
      setBusy(false);
    }
  }

  if (!canAdmin)
    return connected ? null : (
      <Card className="p-5 text-sm text-muted">{t("connect.askAdmin")}</Card>
    );
  return (
    <Card>
      <CardContent className="flex flex-col gap-4 pt-5">
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={go} loading={busy} disabled={picked.length === 0} size="lg">
            {!busy && <GoogleMark className="size-5 rounded-full bg-white p-0.5" />}
            {busy ? t("connect.redirecting") : status.status === "error" ? t("connect.reconnect") : connected ? t("connect.update") : t("connect.button")}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-expanded={showScopes}
            aria-label={t("connect.permissions")}
            title={t("connect.permissions")}
            onClick={() => setShowScopes((v) => !v)}
          >
            <SlidersHorizontal />
          </Button>
          <p className="text-sm text-subtle">{t("connect.body")}</p>
        </div>
        {showScopes && (
          <div className="grid gap-2 sm:grid-cols-2 animate-fade-in">
            {FEATURES.map((f) => {
              const Icon = FEATURE_ICON[f];
              const on = picked.includes(f);
              return (
                <label
                  key={f}
                  className={cn(
                    "flex cursor-pointer items-start gap-3 rounded-2xl border p-3.5 transition-colors",
                    on ? "border-accent bg-accent-soft/50" : "border-border hover:bg-surface-muted",
                  )}
                >
                  <input
                    type="checkbox"
                    className="mt-1 size-4 accent-[var(--accent)]"
                    checked={on}
                    onChange={(e) => setPicked((p) => (e.target.checked ? [...p, f] : p.filter((x) => x !== f)))}
                  />
                  <Icon className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />
                  <span className="flex flex-col gap-0.5">
                    <span className="text-sm font-medium">{t(`features.${f}`)}</span>
                    <span className="text-xs leading-relaxed text-muted">{t(`featureHints.${f}`)}</span>
                  </span>
                </label>
              );
            })}
          </div>
        )}
        {picked.length === 0 && <p className="text-sm text-warning">{t("connect.pickOne")}</p>}
      </CardContent>
    </Card>
  );
}

function AccountCard({ status, onChange }: { status: GoogleStatus; onChange: () => void }) {
  const t = useTranslations("google");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const canAdmin = useCan("admin");
  const health: Health = status.status === "connected" ? "green" : status.status === "error" ? "red" : "unknown";
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:p-6">
        <div className="flex min-w-0 flex-1 items-center gap-4">
          <div className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-surface-solid shadow-sm ring-1 ring-[var(--border)]">
            <GoogleMark className="size-7" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <p className="font-semibold">{t("title")}</p>
              <StatusDot status={health} label={t(`status.${status.status}`)} />
            </div>
            {status.account_email && (
              <p className="truncate text-sm text-muted" dir="ltr">
                {status.account_email}
              </p>
            )}
            {status.connected_at && <p className="text-xs text-subtle">{t("account.since", { when: f.ago(status.connected_at) })}</p>}
          </div>
        </div>
        {status.status !== "not_connected" && (
          <div className="flex flex-wrap gap-1.5 sm:max-w-[50%] sm:justify-end">
            {FEATURES.map((feat) => {
              const on = status.features.includes(feat);
              const Icon = FEATURE_ICON[feat];
              return (
                <Badge key={feat} tone={on ? "accent" : "neutral"} className={cn(!on && "opacity-60")}>
                  <Icon className="size-3" /> {t(`features.${feat}`)}
                  {!on && <span className="sr-only">({t("account.off")})</span>}
                </Badge>
              );
            })}
          </div>
        )}
        {canAdmin && status.status !== "not_connected" && (
          <ConfirmButton
            size="sm"
            className="self-start sm:self-auto"
            onConfirm={async () => {
              try {
                await api("/google/disconnect", { method: "POST" });
                toast(t("account.disconnected"));
                onChange();
              } catch (e) {
                toast(errorText(e), "error");
              }
            }}
          >
            <Unplug /> {t("account.disconnect")}
          </ConfirmButton>
        )}
      </div>
      {status.status === "error" && (
        <div className="flex items-start gap-2 border-t border-border bg-danger-soft px-5 py-3 text-sm text-danger sm:px-6" role="alert">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {t("account.reconnectNeeded")}
        </div>
      )}
    </Card>
  );
}

/** Shows the result of the Google consent screen once (?google=connected|partial|error&reason=…). */
function useConnectResult(reload: () => void) {
  const t = useTranslations("google.result");
  const toast = useToast();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const result = params.get("google");
  const reason = params.get("reason");
  React.useEffect(() => {
    if (!result) return;
    if (result === "connected") toast(t("connected"));
    else if (result === "partial") toast(t("partial"));
    else toast(`${t("error")}: ${reason && t.has(`reasons.${reason}`) ? t(`reasons.${reason}`) : ""}`, "error");
    reload();
    router.replace(`${pathname}?tab=google`, { scroll: false });
  }, [result, reason, t, toast, reload, router, pathname]);
}

export function GoogleTab() {
  const t = useTranslations("google");
  const canAdmin = useCan("admin");
  const { data, error, reload } = useApi<GoogleStatus>("/google/status");
  useConnectResult(reload);

  if (error && !data)
    return (
      <Card>
        <EmptyState icon={AlertTriangle} title={t("loadError")} action={<Button onClick={reload}>{t("retry")}</Button>} />
      </Card>
    );
  if (!data)
    return (
      <div className="flex flex-col gap-4" role="status" aria-live="polite">
        <Skeleton className="h-24 rounded-[var(--radius-card)]" />
        <div className="grid gap-4 lg:grid-cols-2">
          <Skeleton className="h-72 rounded-[var(--radius-card)]" />
          <Skeleton className="h-72 rounded-[var(--radius-card)]" />
        </div>
      </div>
    );

  const on = (f: GoogleFeature) => data.status === "connected" && data.features.includes(f);
  return (
    <div className="flex flex-col gap-4">
      <AccountCard status={data} onChange={reload} />
      {data.configured ? <ConnectCard key={data.features.join(",") + data.status} status={data} /> : <NotReadyCard status={data} />}
      {data.status === "connected" && (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          {on("calendar") && <CalendarCard status={data} onSaved={reload} />}
          {on("sheets") && <SheetsCard />}
          {on("gmail") && <GmailCard status={data} onChange={reload} />}
          {on("contacts") && <ContactsCard />}
          {on("drive") && <BackupCard status={data} onSaved={reload} />}
        </div>
      )}
      {canAdmin && <OwnClientCard key={`${data.client_id}-${data.own_client}`} status={data} onSaved={reload} />}
    </div>
  );
}
