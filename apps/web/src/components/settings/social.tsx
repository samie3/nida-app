"use client";
import { Check, ChevronDown, Copy, KeyRound, Link2, MessageSquareReply, MessagesSquare, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { PlatformIcon } from "@/components/social/platform-icon";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { useHashFocus } from "@/components/ui/fix-hint";
import { Field, Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { ALL_PLATFORMS, SOCIAL_PLATFORMS, type AnyPlatform, type SocialAccount, type SocialOverview, type SocialPlatform } from "@/lib/social";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

/** Social → Accounts (admins): per-platform switches (all OFF by default), the daily safety limit and app keys. */
export function SocialTab({ onChange }: { onChange?: () => void } = {}) {
  const t = useTranslations("social.settings");
  const { data, reload: own } = useApi<SocialOverview>("/social/overview");
  const reload = React.useCallback(() => {
    own();
    onChange?.();
  }, [own, onChange]);
  // App keys are needed once: folded unless a link points at them (#social-keys…).
  const [keysOpen, setKeysOpen] = React.useState(false);
  React.useEffect(() => {
    const check = () => {
      const h = window.location.hash;
      if (!h.startsWith("#social-keys")) return;
      setKeysOpen(true);
      window.setTimeout(() => document.getElementById(h.slice(1))?.scrollIntoView({ behavior: "smooth", block: "center" }), 50);
    };
    check();
    window.addEventListener("hashchange", check);
    return () => window.removeEventListener("hashchange", check);
  }, []);
  useHashFocus(!!data);
  if (!data) return <Card className="p-6"><SkeletonRows rows={4} /></Card>;
  return (
    <div className="flex flex-col gap-5">
      <Switches data={data} onChange={reload} />
      <Card id="social-keys">
        <details open={keysOpen} onToggle={(e) => setKeysOpen(e.currentTarget.open)} className="group">
          <summary className="flex cursor-pointer list-none items-start gap-3 p-5 [&::-webkit-details-marker]:hidden">
            <KeyRound className="mt-0.5 size-4 text-muted" aria-hidden />
            <span className="flex-1">
              <span className="block font-semibold">{t("keysTitle")}</span>
              <span className="block text-sm text-muted">{t("keysSubtitle")}</span>
            </span>
            <ChevronDown className="mt-0.5 size-4 text-subtle transition-transform group-open:rotate-180" aria-hidden />
          </summary>
          <CardContent className="flex flex-col gap-6">
            {SOCIAL_PLATFORMS.map((p) => (
              <KeysForm key={p} account={data.accounts.find((a) => a.platform === p)!} data={data} onSaved={reload} />
            ))}
          </CardContent>
        </details>
      </Card>
    </div>
  );
}

function Switches({ data, onChange }: { data: SocialOverview; onChange: () => void }) {
  const t = useTranslations("social.settings");
  const tp = useTranslations("social.platform");
  const tc = useTranslations("common");
  const f = useFormat();
  const isAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const s = data.settings;
  const [cap, setCap] = React.useState(String(s.daily_cap));
  const patch = async (body: object) => {
    try {
      await api("/social/settings", { method: "PATCH", body });
      toast(tc("saved"));
      onChange();
    } catch (e) {
      toast(errorText(e), "error");
    }
  };
  const caps = (p: AnyPlatform) => data.accounts.find((a) => a.platform === p)?.capabilities ?? { dm: false, comments: false };
  return (
    <Card id="social-switches">
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <CardDescription>{t("subtitle")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="hidden grid-cols-[1fr_7rem_7rem] gap-3 px-1 text-xs font-medium text-subtle sm:grid">
          <span />
          <span className="flex items-center gap-1.5"><MessagesSquare className="size-3.5" aria-hidden />{t("dm")}</span>
          <span className="flex items-center gap-1.5"><MessageSquareReply className="size-3.5" aria-hidden />{t("comments")}</span>
        </div>
        <ul className="divide-y divide-[var(--border)]">
          {ALL_PLATFORMS.map((p) => {
            const c = caps(p);
            return (
              <li key={p} className="grid grid-cols-[1fr_auto] items-center gap-3 py-3 sm:grid-cols-[1fr_10rem_10rem]">
                <span className="flex items-center gap-2 whitespace-nowrap font-medium">
                  <PlatformIcon platform={p} />
                  {tp(p)}
                </span>
                <span className="flex items-center gap-2 justify-self-end sm:justify-self-start">
                  <span className="text-xs text-muted sm:hidden">{t("dm")}</span>
                  {c.dm ? (
                    <Switch
                      id={`social-dm-${p}`}
                      checked={s.dm_auto_reply[p]}
                      disabled={!isAdmin}
                      label={`${t("dm")} · ${tp(p)}`}
                      onChange={(v) => patch({ dm_auto_reply: { [p]: v } })}
                    />
                  ) : (
                    <Badge>{t("notAvailable")}</Badge>
                  )}
                </span>
                <span className="col-span-2 flex items-center gap-2 justify-self-end sm:col-span-1 sm:justify-self-start">
                  <span className="text-xs text-muted sm:hidden">{t("comments")}</span>
                  {c.comments ? (
                    <Switch
                      id={`social-comments-${p}`}
                      checked={s.auto_comment[p]}
                      disabled={!isAdmin}
                      label={`${t("comments")} · ${tp(p)}`}
                      onChange={(v) => patch({ auto_comment: { [p]: v } })}
                    />
                  ) : (
                    <Badge>{t("notAvailable")}</Badge>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
        <p className="text-xs text-subtle">
          {t("dmHint")} {t("commentsHint")}{" "}
          <Link href="/social?tab=rules" className="text-accent hover:underline">
            {t("rulesLink")}
          </Link>
        </p>
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            patch({ daily_cap: Math.max(0, Math.min(s.hard_max, Number(cap) || 0)) });
          }}
        >
          <Field label={t("cap")} htmlFor="social-cap" hint={t("capHint", { max: f.number(s.hard_max) })} className="max-w-xs">
            <Input id="social-cap" type="number" required min={0} max={s.hard_max} value={cap} disabled={!isAdmin} onChange={(e) => setCap(e.target.value)} />
          </Field>
          {isAdmin && (
            <Button type="submit" variant="secondary" disabled={Number(cap) === s.daily_cap}>
              {tc("save")}
            </Button>
          )}
        </form>
        {!isAdmin && <p className="text-xs text-subtle">{t("adminOnly")}</p>}
      </CardContent>
    </Card>
  );
}

function KeysForm({ account: a, data, onSaved }: { account: SocialAccount; data: SocialOverview; onSaved: () => void }) {
  const t = useTranslations("social.settings");
  const tp = useTranslations("social.platform");
  const tc = useTranslations("common");
  const ta = useTranslations("social.accounts");
  const isAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const p = a.platform as SocialPlatform;
  const [appId, setAppId] = React.useState(a.app_id);
  const [secret, setSecret] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  return (
    <section id={`social-keys-${p}`} className="flex flex-col gap-3 rounded-2xl border border-border p-4">
      <div className="flex items-center gap-2">
        <PlatformIcon platform={p} />
        <h3 className="font-semibold">{tp(p)}</h3>
        {a.keys_ready && <Badge tone="success" icon={KeyRound}>{a.keys_source === "platform" ? t("fromPlatform") : tc("saved")}</Badge>}
      </div>
      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await api(`/social/accounts/${p}/keys`, { method: "PUT", body: { app_id: appId.trim(), app_secret: secret.trim() || null } });
            setSecret("");
            toast(tc("saved"));
            onSaved();
          } catch (err) {
            toast(errorText(err), "error");
          } finally {
            setBusy(false);
          }
        }}
      >
        <fieldset disabled={!isAdmin} className="contents">
          <Field label={t(`appId.${p}`)} htmlFor={`social-appid-${p}`}>
            <Input id={`social-appid-${p}`} value={appId} onChange={(e) => setAppId(e.target.value)} dir="ltr" autoComplete="off" maxLength={200} />
          </Field>
          <Field label={t(`appSecret.${p}`)} htmlFor={`social-secret-${p}`} hint={a.has_secret ? t("secretSaved") : undefined}>
            <Input
              id={`social-secret-${p}`}
              type="password"
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
              dir="ltr"
              autoComplete="new-password"
              maxLength={300}
              placeholder={a.has_secret ? "••••••••" : undefined}
            />
          </Field>
        </fieldset>
        <CopyField value={a.redirect_uri} label={t("redirect")} className="sm:col-span-2" />
        {p === "instagram" && isAdmin && (
          <>
            <CopyField value={data.settings.webhook_url} label={t("webhook")} />
            <CopyField value={data.settings.webhook_verify_token} label={t("verifyToken")} />
          </>
        )}
        {isAdmin && (
          <div className="flex items-center gap-2 sm:col-span-2">
            {a.app_id && (
              <ConfirmButton
                type="button"
                size="sm"
                variant="ghost"
                onConfirm={async () => {
                  try {
                    await api(`/social/accounts/${p}/keys`, { method: "DELETE" });
                    setAppId("");
                    toast(t("keysRemoved"));
                    onSaved();
                  } catch (err) {
                    toast(errorText(err), "error");
                  }
                }}
              >
                <Trash2 />
                {t("removeKeys")}
              </ConfirmButton>
            )}
            <Button type="submit" className="ms-auto" size="sm" loading={busy} disabled={appId.trim().length < 3 || (!a.has_secret && !secret.trim())}>
              {tc("save")}
            </Button>
          </div>
        )}
      </form>
      {a.keys_ready && a.status !== "connected" && isAdmin && (
        <Link href="/social?tab=accounts#social-accounts" className={buttonVariants({ size: "sm", variant: "secondary" }) + " self-start"}>
          <Link2 />
          {ta("connect")}
        </Link>
      )}
    </section>
  );
}

function CopyField({ value, label, className }: { value: string; label: string; className?: string }) {
  const t = useTranslations("social.settings");
  const [copied, setCopied] = React.useState(false);
  return (
    <Field label={label} className={className}>
      <div className="flex gap-2">
        <Input readOnly value={value} dir="ltr" className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
        <Button
          type="button"
          variant="secondary"
          size="icon"
          aria-label={copied ? t("copied") : t("copy")}
          data-tip={copied ? t("copied") : t("copy")}
          onClick={async () => {
            await navigator.clipboard?.writeText(value).catch(() => undefined);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}
        >
          {copied ? <Check /> : <Copy />}
        </Button>
      </div>
    </Field>
  );
}
