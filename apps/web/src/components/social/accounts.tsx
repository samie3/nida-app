"use client";
import { CircleAlert, KeyRound, Link2, MessageSquareReply, MessagesSquare, RefreshCw, Unlink } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { keysHref, nextStep, type SocialAccount, type SocialPlatform } from "@/lib/social";
import { PlatformIcon } from "./platform-icon";

export function AccountsPanel({ accounts, onChange }: { accounts: SocialAccount[]; onChange: () => void }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {accounts.map((a) => (
        <AccountCard key={a.platform} account={a} onChange={onChange} />
      ))}
    </div>
  );
}

function AccountCard({ account: a, onChange }: { account: SocialAccount; onChange: () => void }) {
  const t = useTranslations("social.accounts");
  const tp = useTranslations("social.platform");
  const locale = useLocale();
  const isAdmin = useCan("admin");
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  const [busy, setBusy] = React.useState(false);
  const step = nextStep(a);
  const tone = a.status === "connected" ? "success" : a.status === "error" ? "danger" : "neutral";
  const statusText = a.status === "connected" ? t("connected") : a.status === "error" ? t("error") : t("notConnected");

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  };
  const connect = () =>
    run(async () => {
      const r = await api<{ url: string }>(`/social/accounts/${a.platform}/connect`, { method: "POST", body: { locale } });
      window.location.assign(r.url);
    });

  return (
    <Card className="flex flex-col gap-4 p-5" id={`social-account-${a.platform}`}>
      <div className="flex items-center gap-3">
        <div className="flex size-11 items-center justify-center rounded-2xl bg-surface-muted">
          <PlatformIcon platform={a.platform} className="size-5" />
        </div>
        <div className="min-w-0 flex-1">
          <p className="font-semibold">{tp(a.platform)}</p>
          <p className="truncate text-sm text-muted" dir="ltr">
            {a.handle ? (a.platform === "whatsapp" ? a.handle : `@${a.handle}`) : "\u00a0"}
          </p>
        </div>
        <Badge tone={tone}>{statusText}</Badge>
      </div>
      <div className="flex flex-wrap gap-2 text-xs">
        <Badge tone={a.capabilities.dm ? "accent" : "neutral"} icon={MessagesSquare}>
          {a.capabilities.dm ? t("dm") : t("noDm")}
        </Badge>
        {a.platform !== "whatsapp" && (
          <Badge tone={a.capabilities.comments ? "accent" : "neutral"} icon={MessageSquareReply}>
            {a.capabilities.comments ? t("comments") : t("noComments")}
          </Badge>
        )}
        {a.platform === "whatsapp" && a.via && (a.via === "qr" || a.via === "cloud") && <Badge>{t(`whatsappVia.${a.via}`)}</Badge>}
      </div>
      {a.last_error && a.status === "error" && (
        <p className="flex items-center gap-1.5 text-xs text-danger">
          <CircleAlert className="size-3.5" aria-hidden />
          {errorText(new ApiError(409, `social_${a.last_error}`))}
        </p>
      )}
      {step === "keys" && <p className="text-sm text-muted">{t("needsKeys")}</p>}
      <div className="mt-auto flex flex-wrap items-center gap-2">
        {step === "whatsapp" || (a.platform === "whatsapp" && step === "ready") ? (
          <Link href="/integrations?tab=channels#wa-qr" className={buttonVariants({ variant: step === "ready" ? "secondary" : "primary", size: "sm" })}>
            {step === "ready" ? t("whatsappManage") : t("whatsappSetup")}
          </Link>
        ) : step === "keys" ? (
          isAdmin ? (
            // Same page (Social → Accounts): a plain anchor so the keys fold below opens and scrolls into view.
            <a href={`#${keysHref(a.platform as SocialPlatform).split("#")[1]}`} className={buttonVariants({ size: "sm" })}>
              <KeyRound />
              {t("addKeys")}
            </a>
          ) : (
            <p className="text-xs text-subtle">{t("adminOnly")}</p>
          )
        ) : step === "ready" ? (
          <>
            {a.platform === "x" && canEdit && (
              <Button
                size="sm"
                variant="secondary"
                loading={busy}
                onClick={() =>
                  run(async () => {
                    await api("/social/sync", { method: "POST" });
                    toast(t("synced"));
                    onChange();
                  })
                }
              >
                <RefreshCw />
                {t("sync")}
              </Button>
            )}
            {isAdmin && (
              <ConfirmButton
                size="sm"
                variant="ghost"
                onConfirm={() =>
                  run(async () => {
                    await api(`/social/accounts/${a.platform}/disconnect`, { method: "POST" });
                    onChange();
                  })
                }
              >
                <Unlink />
                {t("disconnect")}
              </ConfirmButton>
            )}
          </>
        ) : isAdmin ? (
          <Button size="sm" loading={busy} onClick={connect}>
            <Link2 />
            {step === "reconnect" ? t("reconnect") : t("connect")}
          </Button>
        ) : (
          <p className="text-xs text-subtle">{t("adminOnly")}</p>
        )}
      </div>
    </Card>
  );
}
