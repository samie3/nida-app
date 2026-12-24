"use client";
import { Building, Building2, ChevronDown, HeartPulse, KeyRound, PhoneCall, ScrollText, SlidersHorizontal, ToggleRight, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import dynamic from "next/dynamic";
import * as React from "react";
import { AuditTab, CompanyTab, ComplianceTab, FeaturesTab, PlatformTab, SecurityTab, UsersTab } from "@/components/settings-tabs";
import { useCan, useMe } from "@/components/shell/me-context";
import { useHashFocus } from "@/components/ui/fix-hint";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs } from "@/components/ui/tabs";
import { usePathname, useRouter } from "@/i18n/navigation";
import { SkeletonRows } from "@/components/ui/skeleton";

// Loaded when opened, not with the page (smaller first load).
const Loading = () => <SkeletonRows rows={3} />;
const PrivacyTab = dynamic(() => import("@/components/privacy/privacy-tab").then((m) => m.PrivacyTab), { loading: Loading });
const CallRulesTab = dynamic(() => import("@/components/settings/call-rules").then((m) => m.CallRulesTab), { loading: Loading });

type Tab = "users" | "calls" | "privacy" | "advanced";
const ICONS = { users: Users, calls: PhoneCall, privacy: HeartPulse, advanced: SlidersHorizontal };

/** Old addresses (links in e-mails, help articles, other pages) still land in the right place. */
const MOVED: Record<string, string> = { social: "/social?tab=accounts", channels: "/integrations?tab=channels" };
const ALIAS: Record<string, Tab> = { compliance: "calls", company: "advanced", features: "advanced", security: "advanced", audit: "advanced", platform: "advanced" };

/** One folded block on the Advanced tab: closed by default so the page stays short. */
function Fold({ id, icon: Icon, title, open, children }: { id: string; icon: React.ComponentType<{ className?: string }>; title: string; open?: boolean; children: React.ReactNode }) {
  return (
    <details id={id} open={open} className="group rounded-[var(--radius-card)] border border-border bg-surface shadow-card [&[open]]:pb-4">
      <summary className="flex cursor-pointer list-none items-center gap-3 rounded-[var(--radius-card)] px-4 py-3 text-sm font-medium transition hover:bg-surface-muted [&::-webkit-details-marker]:hidden group-open:rounded-b-none">
        <span className="flex size-8 items-center justify-center rounded-lg border border-border bg-surface-solid">
          <Icon className="size-4 text-muted" />
        </span>
        <span className="flex-1">{title}</span>
        <ChevronDown className="size-4 text-subtle transition-transform group-open:rotate-180" />
      </summary>
      <div className="px-4">{children}</div>
    </details>
  );
}

function SettingsInner() {
  const t = useTranslations("settings");
  const me = useMe();
  const isAdmin = useCan("admin");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const asked = params.get("tab") ?? "";
  const moved = MOVED[asked];
  React.useEffect(() => {
    if (moved) router.replace(`${moved}${window.location.hash}`);
  }, [moved, router]);
  const tabs: Tab[] = ["users", "calls", "privacy", "advanced"];
  const tab: Tab = (tabs as string[]).includes(asked) ? (asked as Tab) : (ALIAS[asked] ?? "users");
  const openFold = ALIAS[asked] === "advanced" ? asked : "";
  useHashFocus(!moved);
  if (moved) return null;
  return (
    <>
      <PageHeader title={t("title")} />
      <div className="mb-5">
        <Tabs
          label={t("title")}
          value={tab}
          onChange={(v) => router.replace(`${pathname}?tab=${v}`, { scroll: false })}
          items={tabs.map((v) => ({ value: v, label: t(`tabs.${v}`), icon: ICONS[v] }))}
        />
      </div>
      <div key={tab} className="animate-fade-in">
        {tab === "users" && <UsersTab />}
        {tab === "calls" && (
          <div className="flex flex-col gap-5">
            <CallRulesTab />
            <div id="compliance">
              <ComplianceTab />
            </div>
          </div>
        )}
        {tab === "privacy" && <PrivacyTab />}
        {tab === "advanced" && (
          <div className="flex flex-col gap-3">
            <Fold id="company" icon={Building2} title={t("tabs.company")} open={openFold === "company"}>
              <CompanyTab />
            </Fold>
            <Fold id="features" icon={ToggleRight} title={t("tabs.features")} open={openFold === "features"}>
              <FeaturesTab />
            </Fold>
            <Fold id="security" icon={KeyRound} title={t("tabs.security")} open={openFold === "security"}>
              <SecurityTab />
            </Fold>
            {isAdmin && (
              <Fold id="audit" icon={ScrollText} title={t("tabs.audit")} open={openFold === "audit"}>
                <AuditTab />
              </Fold>
            )}
            {me.user.is_platform_owner && (
              <Fold id="platform" icon={Building} title={t("tabs.platform")} open={openFold === "platform"}>
                <PlatformTab />
              </Fold>
            )}
          </div>
        )}
      </div>
    </>
  );
}

export default function SettingsPage() {
  return (
    <React.Suspense>
      <SettingsInner />
    </React.Suspense>
  );
}
