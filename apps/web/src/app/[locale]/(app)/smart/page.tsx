"use client";
import { Clock3, Dumbbell, FlaskConical, Gauge, GraduationCap, LayoutGrid, RefreshCw, UserRound } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { AbTestsTab } from "@/components/smart/ab-tests";
import { BestTimeTab } from "@/components/smart/best-time";
import { CoachingTab } from "@/components/smart/coaching";
import { MetersTab } from "@/components/smart/meters";
import { OverviewTab } from "@/components/smart/overview";
import { PersonalTab } from "@/components/smart/personal";
import { PracticeTab } from "@/components/smart/practice";
import { ReactivationTab } from "@/components/smart/reactivation";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs } from "@/components/ui/tabs";
import { usePathname, useRouter } from "@/i18n/navigation";

const TABS = ["overview", "bestTime", "abTests", "reactivation", "personal", "practice", "coaching", "meters"] as const;
type Tab = (typeof TABS)[number];
const ICONS = {
  overview: LayoutGrid,
  bestTime: Clock3,
  abTests: FlaskConical,
  reactivation: RefreshCw,
  personal: UserRound,
  practice: Dumbbell,
  coaching: GraduationCap,
  meters: Gauge,
};

function SmartInner() {
  const t = useTranslations("smart");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tab = (TABS.includes(params.get("tab") as Tab) ? params.get("tab") : "overview") as Tab;
  const go = React.useCallback(
    (v: string) => {
      router.replace(`${pathname}?tab=${v}`, { scroll: false });
    },
    [router, pathname],
  );
  return (
    <>
      <PageHeader title={t("title")} description={tab === "overview" ? t("description") : undefined} />
      <div className="mb-5">
        <Tabs
          label={t("tabs.label")}
          compact
          value={tab}
          onChange={go}
          items={TABS.map((v) => ({ value: v, label: t(`tabs.${v}`), icon: ICONS[v] }))}
        />
      </div>
      <div key={tab} className="animate-fade-in">
        {tab === "overview" && <OverviewTab go={go} />}
        {tab === "bestTime" && <BestTimeTab />}
        {tab === "abTests" && <AbTestsTab />}
        {tab === "reactivation" && <ReactivationTab />}
        {tab === "personal" && <PersonalTab />}
        {tab === "practice" && <PracticeTab />}
        {tab === "coaching" && <CoachingTab />}
        {tab === "meters" && <MetersTab />}
      </div>
    </>
  );
}

export default function SmartPage() {
  return (
    <React.Suspense>
      <SmartInner />
    </React.Suspense>
  );
}
