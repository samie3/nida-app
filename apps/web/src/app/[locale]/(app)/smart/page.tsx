"use client";
import { ChevronDown, Clock3, Dumbbell, FlaskConical, Gauge, GraduationCap, LayoutGrid, MessageSquareText, RefreshCw, UserRound, Users } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import dynamic from "next/dynamic";
import * as React from "react";
import { OverviewTab } from "@/components/smart/overview";
import { Card } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs } from "@/components/ui/tabs";
import { usePathname, useRouter } from "@/i18n/navigation";
import { cn } from "@/lib/utils";
import { SkeletonRows } from "@/components/ui/skeleton";

// Loaded when opened, not with the page (smaller first load).
const Loading = () => <SkeletonRows rows={3} />;
const AbTestsTab = dynamic(() => import("@/components/smart/ab-tests").then((m) => m.AbTestsTab), { loading: Loading });
const BestTimeTab = dynamic(() => import("@/components/smart/best-time").then((m) => m.BestTimeTab), { loading: Loading });
const CoachingTab = dynamic(() => import("@/components/smart/coaching").then((m) => m.CoachingTab), { loading: Loading });
const MetersTab = dynamic(() => import("@/components/smart/meters").then((m) => m.MetersTab), { loading: Loading });
const PersonalTab = dynamic(() => import("@/components/smart/personal").then((m) => m.PersonalTab), { loading: Loading });
const PracticeTab = dynamic(() => import("@/components/smart/practice").then((m) => m.PracticeTab), { loading: Loading });
const ReactivationTab = dynamic(() => import("@/components/smart/reactivation").then((m) => m.ReactivationTab), { loading: Loading });

/** Four sections. Each tool still has its own key so old links (?tab=reactivation) keep working. */
const TOOLS = ["bestTime", "reactivation", "abTests", "personal", "practice", "coaching", "meters"] as const;
type Tool = (typeof TOOLS)[number];
const GROUPS = {
  overview: ["meters"],
  reach: ["bestTime", "reactivation"],
  script: ["abTests", "personal"],
  training: ["practice", "coaching"],
} as const satisfies Record<string, readonly Tool[]>;
type Group = keyof typeof GROUPS;
const GROUP_KEYS = Object.keys(GROUPS) as Group[];
const GROUP_ICONS: Record<Group, LucideIcon> = { overview: LayoutGrid, reach: Users, script: MessageSquareText, training: GraduationCap };
const TOOL_ICONS: Record<Tool, LucideIcon> = {
  bestTime: Clock3,
  reactivation: RefreshCw,
  abTests: FlaskConical,
  personal: UserRound,
  practice: Dumbbell,
  coaching: GraduationCap,
  meters: Gauge,
};
const TOOL_VIEW: Record<Tool, React.ComponentType> = {
  bestTime: BestTimeTab,
  reactivation: ReactivationTab,
  abTests: AbTestsTab,
  personal: PersonalTab,
  practice: PracticeTab,
  coaching: CoachingTab,
  meters: MetersTab,
};

function groupOf(tool: Tool): Group {
  return GROUP_KEYS.find((g) => (GROUPS[g] as readonly Tool[]).includes(tool)) ?? "overview";
}

/** A tool shown as a fold: its content (and its requests) load only when it is open. */
function Fold({ tool, open, onToggle }: { tool: Tool; open: boolean; onToggle: () => void }) {
  const t = useTranslations("smart.tabs");
  const Icon = TOOL_ICONS[tool];
  const View = TOOL_VIEW[tool];
  const id = `smart-${tool}`;
  return (
    <section className="flex flex-col gap-4">
      <Card className="p-0">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          aria-controls={id}
          className="flex w-full items-center gap-3 px-5 py-4 text-start"
        >
          <span className="flex size-9 items-center justify-center rounded-xl bg-accent-soft text-accent">
            <Icon className="size-4" aria-hidden />
          </span>
          <span className="flex-1 font-semibold">{t(tool)}</span>
          <span className="sr-only">{open ? t("hide") : t("show")}</span>
          <ChevronDown className={cn("size-4 text-muted transition-transform", open && "rotate-180")} aria-hidden />
        </button>
      </Card>
      {open && (
        <div id={id} className="animate-fade-in">
          <View />
        </div>
      )}
    </section>
  );
}

function SmartInner() {
  const t = useTranslations("smart");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const raw = params.get("tab") ?? "overview";
  const legacyTool = (TOOLS as readonly string[]).includes(raw) ? (raw as Tool) : null;
  const group: Group = legacyTool ? groupOf(legacyTool) : GROUP_KEYS.includes(raw as Group) ? (raw as Group) : "overview";
  const openParam = params.get("open");
  const focus: Tool | null = legacyTool ?? ((TOOLS as readonly string[]).includes(openParam ?? "") ? (openParam as Tool) : null);
  const tools = GROUPS[group] as readonly Tool[];
  // The first tool of a section is open; rare ones stay folded until asked for.
  const key = `${group}:${focus ?? ""}`;
  const [folds, setFolds] = React.useState<{ key: string; open: Set<Tool> } | null>(null);
  const open: Set<Tool> =
    folds?.key === key ? folds.open : new Set(focus ? [focus] : group === "overview" ? [] : [tools[0]]);

  const go = React.useCallback(
    (v: string) => {
      if ((TOOLS as readonly string[]).includes(v)) {
        const g = groupOf(v as Tool);
        router.replace(`${pathname}?tab=${g}&open=${v}`, { scroll: false });
      } else router.replace(`${pathname}?tab=${v}`, { scroll: false });
    },
    [router, pathname],
  );
  const toggle = (tool: Tool) => {
    const n = new Set(open);
    if (n.has(tool)) n.delete(tool);
    else n.add(tool);
    setFolds({ key, open: n });
  };

  return (
    <>
      <PageHeader title={t("title")} description={group === "overview" ? t("description") : undefined} />
      <div className="mb-5">
        <Tabs
          label={t("tabs.label")}
          value={group}
          onChange={go}
          items={GROUP_KEYS.map((v) => ({ value: v, label: t(`tabs.${v}`), icon: GROUP_ICONS[v] }))}
        />
      </div>
      <div key={group} className="flex flex-col gap-6 animate-fade-in">
        {group === "overview" && <OverviewTab go={go} />}
        {tools.map((tool) => (
          <Fold key={tool} tool={tool} open={open.has(tool)} onToggle={() => toggle(tool)} />
        ))}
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
