"use client";
import { AtSign, Ban, Building, Building2, HeartPulse, KeyRound, MessagesSquare, PhoneCall, ScrollText, ToggleRight, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { AuditTab, CompanyTab, ComplianceTab, FeaturesTab, PlatformTab, SecurityTab, UsersTab } from "@/components/settings-tabs";
import { PrivacyTab } from "@/components/privacy/privacy-tab";
import { CallRulesTab } from "@/components/settings/call-rules";
import { ChannelsTab } from "@/components/settings/channels";
import { SocialTab } from "@/components/settings/social";
import { useCan, useMe } from "@/components/shell/me-context";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs } from "@/components/ui/tabs";
import { usePathname, useRouter } from "@/i18n/navigation";

type Tab = "company" | "users" | "features" | "calls" | "channels" | "social" | "compliance" | "privacy" | "security" | "audit" | "platform";
const ICONS = { company: Building2, users: Users, features: ToggleRight, calls: PhoneCall, channels: MessagesSquare, social: AtSign, compliance: Ban, privacy: HeartPulse, security: KeyRound, audit: ScrollText, platform: Building };

function SettingsInner() {
  const t = useTranslations("settings");
  const me = useMe();
  const isAdmin = useCan("admin");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tabs: Tab[] = ["company", "users", "features", "calls", "channels", "social", "compliance", "privacy", "security"];
  if (isAdmin) tabs.push("audit");
  if (me.user.is_platform_owner) tabs.push("platform");
  const tab = (tabs.includes(params.get("tab") as Tab) ? params.get("tab") : "company") as Tab;
  return (
    <>
      <PageHeader title={t("title")} description={t("subtitle")} />
      <div className="mb-5">
        <Tabs
          label={t("title")}
          value={tab}
          onChange={(v) => router.replace(`${pathname}?tab=${v}`, { scroll: false })}
          items={tabs.map((v) => ({ value: v, label: t(`tabs.${v}`), icon: ICONS[v] }))}
        />
      </div>
      <div key={tab} className="animate-fade-in">
        {tab === "company" && <CompanyTab />}
        {tab === "users" && <UsersTab />}
        {tab === "features" && <FeaturesTab />}
        {tab === "calls" && <CallRulesTab />}
        {tab === "channels" && <ChannelsTab />}
        {tab === "social" && <SocialTab />}
        {tab === "compliance" && <ComplianceTab />}
        {tab === "privacy" && <PrivacyTab />}
        {tab === "security" && <SecurityTab />}
        {tab === "audit" && <AuditTab />}
        {tab === "platform" && <PlatformTab />}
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
