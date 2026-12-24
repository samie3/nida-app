"use client";
import { CirclePause, History, Inbox, Link2, MessageSquareReply, Settings2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import dynamic from "next/dynamic";
import * as React from "react";
import { AccountsPanel } from "@/components/social/accounts";
import { ActivityLog } from "@/components/social/activity-log";
import { PauseControl } from "@/components/social/pause-control";
import { SocialTab } from "@/components/settings/social";
import { useCan } from "@/components/shell/me-context";
import { buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { useFormat } from "@/lib/format";
import { allOff, type SocialOverview } from "@/lib/social";
import { useApi } from "@/lib/use-api";

// Loaded when opened, not with the page (smaller first load).
const Loading = () => <SkeletonRows rows={3} />;
const CommentRules = dynamic(() => import("@/components/social/comment-rules").then((m) => m.CommentRules), { loading: Loading });
const DmInbox = dynamic(() => import("@/components/social/dm-inbox").then((m) => m.DmInbox), { loading: Loading });

type Tab = "inbox" | "rules" | "accounts" | "log";
const TABS: Tab[] = ["inbox", "rules", "accounts", "log"];
const ICONS = { inbox: Inbox, rules: MessageSquareReply, accounts: Link2, log: History };

function SocialInner() {
  const t = useTranslations("social");
  const ta = useTranslations("social.accounts");
  const tp = useTranslations("social.platform");
  const f = useFormat();
  const isAdmin = useCan("admin");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const toast = useToast();
  const { data, reload } = useApi<SocialOverview>("/social/overview");
  const tab = (TABS.includes(params.get("tab") as Tab) ? params.get("tab") : "inbox") as Tab;
  const go = React.useCallback((v: Tab) => router.replace(`${pathname}?tab=${v}`, { scroll: false }), [router, pathname]);

  // Back from a platform's sign-in page: say how it went once, then clean the address.
  const connected = params.get("connected");
  const failed = params.get("error");
  React.useEffect(() => {
    if (!connected && !failed) return;
    const platform = (connected || params.get("platform") || "instagram") as "instagram" | "x" | "tiktok";
    if (connected) toast(ta("connectedToast", { platform: tp(platform) }));
    else {
      const key = ta.has(`connectReason.${failed}`) ? `connectReason.${failed}` : "connectReason.failed";
      toast(`${ta("connectError", { platform: tp(platform) })} ${ta(key)}`, "error");
    }
    router.replace(`${pathname}?tab=accounts`, { scroll: false });
  }, [connected, failed]); // eslint-disable-line react-hooks/exhaustive-deps

  const s = data?.settings;
  return (
    <>
      <PageHeader title={t("title")} actions={s && <PauseControl settings={s} onChange={reload} />} />
      {s?.paused ? (
        <Card className="mb-4 flex items-start gap-3 border-danger/30 bg-danger-soft p-4 text-danger">
          <CirclePause className="mt-0.5 size-5 shrink-0" aria-hidden />
          <div>
            <p className="font-semibold">{t("pause.paused")}</p>
            <p className="text-sm">{t("pause.pausedBody")}</p>
          </div>
        </Card>
      ) : s && allOff(s) ? (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-2xl bg-surface-muted px-4 py-3 text-sm text-muted">
          <span className="flex-1">{t("offBanner")}</span>
          {isAdmin && (
            <Link href="/social?tab=accounts#social-switches" onClick={() => go("accounts")} className={buttonVariants({ size: "sm", variant: "secondary" })}>
              <Settings2 />
              {t("offBannerAction")}
            </Link>
          )}
        </div>
      ) : s ? (
        <p className="mb-4 text-xs text-subtle">{t("today", { n: f.number(s.sent_today), cap: f.number(s.daily_cap) })}</p>
      ) : null}
      <div className="mb-5">
        <Tabs label={t("title")} value={tab} onChange={go} items={TABS.map((v) => ({ value: v, label: t(`tabs.${v}`), icon: ICONS[v] }))} />
      </div>
      {!data ? (
        <Card className="p-6">
          <SkeletonRows rows={4} />
        </Card>
      ) : (
        <div key={tab} className="animate-fade-in">
          {tab === "inbox" && <DmInbox accounts={data.accounts} onConnect={() => go("accounts")} />}
          {tab === "rules" && <CommentRules accounts={data.accounts} settings={data.settings} onSettings={reload} />}
          {tab === "accounts" && (
            <div className="flex flex-col gap-5">
              <div id="social-accounts">
                <AccountsPanel accounts={data.accounts} onChange={reload} />
              </div>
              {isAdmin && <SocialTab onChange={reload} />}
            </div>
          )}
          {tab === "log" && <ActivityLog />}
        </div>
      )}
    </>
  );
}

export default function SocialPage() {
  return (
    <React.Suspense>
      <SocialInner />
    </React.Suspense>
  );
}
