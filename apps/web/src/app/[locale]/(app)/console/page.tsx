"use client";
import { Building2, CreditCard, Inbox, LayoutDashboard, ShieldAlert, Tags } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { DemosTab } from "@/components/console/demos";
import { OrgsTab } from "@/components/console/orgs";
import { OverviewTab } from "@/components/console/overview";
import { PaymentsTab } from "@/components/console/payments";
import { PlansTab } from "@/components/console/plans";
import { useMe } from "@/components/shell/me-context";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs } from "@/components/ui/tabs";

type Tab = "overview" | "orgs" | "plans" | "demos" | "payments";
const ICONS = { overview: LayoutDashboard, orgs: Building2, plans: Tags, demos: Inbox, payments: CreditCard };

/** Platform owner console: every company, plans, demo requests, payment log, system health. */
export default function ConsolePage() {
  const t = useTranslations("owner");
  const me = useMe();
  const [tab, setTab] = React.useState<Tab>("overview");
  if (!me.user.is_platform_owner)
    return (
      <Card>
        <EmptyState icon={ShieldAlert} title={t("forbidden")} description={t("forbiddenBody")} />
      </Card>
    );
  return (
    <>
      <PageHeader title={t("title")} description={t("subtitle")} />
      <div className="mb-6">
        <Tabs
          value={tab}
          onChange={setTab}
          label={t("title")}
          items={(Object.keys(ICONS) as Tab[]).map((v) => ({ value: v, label: t(`tabs.${v}`), icon: ICONS[v] }))}
        />
      </div>
      {tab === "overview" && <OverviewTab />}
      {tab === "orgs" && <OrgsTab />}
      {tab === "plans" && <PlansTab />}
      {tab === "demos" && <DemosTab />}
      {tab === "payments" && <PaymentsTab />}
    </>
  );
}
