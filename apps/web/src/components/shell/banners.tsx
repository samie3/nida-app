"use client";
import { AlertTriangle, Clock, MailCheck, Sparkles, X } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Button, buttonVariants } from "@/components/ui/button";
import { Link, usePathname } from "@/i18n/navigation";
import { api, ApiError, ROLE_RANK, type Me } from "@/lib/api";
import { useFormat } from "@/lib/format";
import { cn } from "@/lib/utils";

type Tone = "accent" | "warning" | "danger";
const TONES: Record<Tone, string> = {
  accent: "bg-accent-soft text-accent",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
};

function Banner({
  tone,
  icon: Icon,
  children,
  action,
  onDismiss,
  dismissLabel,
}: {
  tone: Tone;
  icon: React.ComponentType<{ className?: string }>;
  children: React.ReactNode;
  action?: React.ReactNode;
  onDismiss?: () => void;
  dismissLabel?: string;
}) {
  return (
    <div
      role="status"
      className={cn("mb-3 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-2xl px-4 py-3 text-sm animate-slide-up", TONES[tone])}
    >
      <Icon className="size-4 shrink-0" aria-hidden />
      <p className="min-w-0 flex-1 font-medium text-fg">{children}</p>
      <div className="flex items-center gap-1">
        {action}
        {onDismiss && (
          <button onClick={onDismiss} aria-label={dismissLabel} data-tip={dismissLabel} className="rounded-lg p-1.5 opacity-70 transition hover:bg-black/5 hover:opacity-100">
            <X className="size-4" />
          </button>
        )}
      </div>
    </div>
  );
}

/** Dismissed banners stay hidden for this browser session only. */
function useDismissed(key: string): [boolean, () => void] {
  const [hidden, setHidden] = React.useState(false);
  React.useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read sessionStorage after hydration
    setHidden(sessionStorage.getItem(`banner:${key}`) === "1");
  }, [key]);
  return [
    hidden,
    () => {
      sessionStorage.setItem(`banner:${key}`, "1");
      setHidden(true);
    },
  ];
}

/** Verify email · finish setup · trial ending / expired / payment overdue. One line each, calm colours. */
export function AccountBanners({ me }: { me: Me }) {
  const t = useTranslations("banners");
  const tc = useTranslations("common");
  const pathname = usePathname();
  const fmt = useFormat();
  const acc = me.account;
  const isAdmin = ROLE_RANK[me.user.role] >= ROLE_RANK.admin;
  const [sent, setSent] = React.useState<"idle" | "busy" | "sent" | "limited">("idle");
  const [onbHidden, hideOnb] = useDismissed(`onboarding:${me.org.id}`);
  const [trialHidden, hideTrial] = useDismissed(`trial:${me.org.id}`);
  if (!acc) return null;

  const resend = async () => {
    setSent("busy");
    try {
      await api("/auth/resend-verification", { method: "POST" });
      setSent("sent");
    } catch (e) {
      setSent(e instanceof ApiError && e.status === 409 ? "sent" : "limited");
    }
  };

  const banners: React.ReactNode[] = [];
  if (!acc.email_verified)
    banners.push(
      <Banner
        key="verify"
        tone="accent"
        icon={MailCheck}
        action={
          sent === "sent" ? (
            <span className="px-2 text-xs font-medium">{t("resent")}</span>
          ) : (
            <Button size="sm" variant="ghost" onClick={resend} loading={sent === "busy"} className="text-accent hover:text-accent">
              {sent === "limited" ? tc("retry") : t("resend")}
            </Button>
          )
        }
      >
        {t("verify", { email: me.user.email })}
      </Banner>,
    );
  const onBilling = pathname.startsWith("/billing");
  const planLink = isAdmin && !onBilling && (
    <Link href="/billing" className={cn(buttonVariants({ size: "sm" }))}>
      {t("upgrade")}
    </Link>
  );
  if (acc.subscription_status === "expired")
    banners.push(
      <Banner key="expired" tone="danger" icon={AlertTriangle} action={planLink}>
        {t("expired")}
      </Banner>,
    );
  else if (acc.subscription_status === "past_due")
    banners.push(
      <Banner key="pastdue" tone="warning" icon={AlertTriangle} action={planLink}>
        {t("pastDue")}
      </Banner>,
    );
  else if (acc.subscription_status === "trialing" && acc.trial_days_left !== null && acc.trial_days_left <= 7 && !trialHidden)
    banners.push(
      <Banner key="trial" tone="warning" icon={Clock} action={planLink} onDismiss={hideTrial} dismissLabel={tc("close")}>
        {t("trial", { days: fmt.number(acc.trial_days_left) })}
      </Banner>,
    );
  if (acc.needs_onboarding && isAdmin && !onbHidden && pathname !== "/" && !pathname.startsWith("/onboarding"))
    banners.push(
      <Banner
        key="onboarding"
        tone="accent"
        icon={Sparkles}
        onDismiss={hideOnb}
        dismissLabel={tc("close")}
        action={
          <Link href="/onboarding" className={buttonVariants({ size: "sm" })}>
            {t("onboardingCta")}
          </Link>
        }
      >
        {t("onboarding")}
      </Banner>,
    );
  return banners.length ? <div className="mb-4">{banners}</div> : null;
}
