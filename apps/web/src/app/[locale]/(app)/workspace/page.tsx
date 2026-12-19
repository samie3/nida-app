"use client";
import { BookOpenText, Building2, MessageSquareQuote, Package, UsersRound } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs } from "@/components/ui/tabs";
import { KnowledgeTab } from "@/components/workspace/knowledge";
import { ProfileTab } from "@/components/workspace/profile";
import { InstructionsTab, ProductsTab, TeamTab } from "@/components/workspace/tabs";
import { usePathname, useRouter } from "@/i18n/navigation";

const TABS = ["profile", "products", "instructions", "knowledge", "team"] as const;
type Tab = (typeof TABS)[number];
const ICONS = { profile: Building2, products: Package, instructions: MessageSquareQuote, knowledge: BookOpenText, team: UsersRound };

function WorkspaceInner() {
  const t = useTranslations("workspace");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tab = (TABS.includes(params.get("tab") as Tab) ? params.get("tab") : "profile") as Tab;
  const setTab = (v: Tab) => router.replace(v === "profile" ? pathname : `${pathname}?tab=${v}`, { scroll: false });

  return (
    <>
      <PageHeader title={t("title")} description={t("subtitle")} />
      <div className="mb-5">
        <Tabs label={t("title")} value={tab} onChange={setTab} items={TABS.map((v) => ({ value: v, label: t(`tabs.${v}`), icon: ICONS[v] }))} />
      </div>
      <div key={tab} className="animate-fade-in">
        {tab === "profile" && <ProfileTab />}
        {tab === "products" && <ProductsTab />}
        {tab === "instructions" && <InstructionsTab />}
        {tab === "knowledge" && <KnowledgeTab />}
        {tab === "team" && <TeamTab />}
      </div>
    </>
  );
}

export default function WorkspacePage() {
  return (
    <React.Suspense>
      <WorkspaceInner />
    </React.Suspense>
  );
}
