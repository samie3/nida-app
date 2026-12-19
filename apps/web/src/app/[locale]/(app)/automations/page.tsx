"use client";
import { ArrowLeft, ArrowRight, Plus, ShieldCheck, Sparkles, Workflow } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { ACTION_ICON, RECIPE_KEY, TRIGGER_ICON, useDelayLabel, useRecipes, useTriggerText } from "@/components/automations/shared";
import type { Automation } from "@/components/phase3/types";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { PageHeader } from "@/components/ui/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

function Recipes() {
  const t = useTranslations("automations");
  const recipes = useRecipes();
  const router = useRouter();
  const triggerText = useTriggerText();
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {recipes.map(({ key, draft }) => {
        const Icon = TRIGGER_ICON[draft.trigger] ?? Workflow;
        return (
          <button
            key={key}
            onClick={() => {
              sessionStorage.setItem(RECIPE_KEY, JSON.stringify(draft));
              router.push("/automations/new");
            }}
            className="material group flex items-start gap-3 rounded-2xl p-4 text-start transition hover:-translate-y-px hover:shadow-md"
          >
            <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent">
              <Icon className="size-5" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block font-medium">{draft.name}</span>
              <span className="mt-0.5 block text-xs text-muted">{triggerText(draft)}</span>
              <span className="mt-2 flex flex-wrap gap-1">
                {draft.actions.map((a, i) => {
                  const A = ACTION_ICON[a.type] ?? Workflow;
                  return (
                    <Badge key={i} className="gap-1">
                      <A className="size-3" /> {t(`action.${a.type}`)}
                    </Badge>
                  );
                })}
              </span>
            </span>
            <Sparkles className="size-4 shrink-0 text-warning opacity-0 transition group-hover:opacity-100" />
          </button>
        );
      })}
    </div>
  );
}

function AutomationRow({ a, onChanged }: { a: Automation; onChanged: () => void }) {
  const t = useTranslations("automations");
  const f = useFormat();
  const locale = useLocale();
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const triggerText = useTriggerText();
  const delay = useDelayLabel();
  const [on, setOn] = React.useState(a.enabled);
  const Icon = TRIGGER_ICON[a.trigger] ?? Workflow;
  const Arrow = locale === "ar" ? ArrowLeft : ArrowRight;
  return (
    <Card className={cn("flex flex-col gap-4 p-4 animate-fade-in sm:flex-row sm:items-center sm:p-5", !on && "opacity-70")}>
      <Link href={`/automations/${a.id}`} className="flex min-w-0 flex-1 items-start gap-3">
        <span className={cn("flex size-11 shrink-0 items-center justify-center rounded-2xl", on ? "bg-accent-soft text-accent" : "bg-surface-muted text-subtle")}>
          <Icon className="size-5" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate font-semibold">{a.name}</p>
          <p className="truncate text-sm text-muted">{triggerText(a)}</p>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {a.actions.map((s, i) => {
              const A = ACTION_ICON[s.type] ?? Workflow;
              return (
                <React.Fragment key={i}>
                  {i > 0 && <Arrow className="size-3 text-subtle" />}
                  <span className="flex items-center gap-1 rounded-full bg-surface-muted px-2 py-0.5 text-[11px] text-muted" title={delay(s.delay_minutes)}>
                    <A className="size-3" /> {t(`action.${s.type}`)}
                  </span>
                </React.Fragment>
              );
            })}
          </div>
        </div>
      </Link>
      <div className="flex items-center justify-between gap-4 border-t border-border pt-3 sm:border-0 sm:pt-0">
        <div className="text-xs text-subtle sm:text-end">
          <p className="tabular">{t("runs", { n: a.run_count })}</p>
          <p>{a.last_run_at ? t("lastRun", { when: f.ago(a.last_run_at) }) : t("neverRan")}</p>
        </div>
        <Switch
          checked={on}
          disabled={!canAdmin}
          label={t("enabled")}
          onChange={async (v) => {
            setOn(v);
            try {
              await api(`/automations/${a.id}`, { method: "PATCH", body: { enabled: v } });
              toast(v ? t("turnedOn") : t("turnedOff"));
              onChanged();
            } catch (e) {
              setOn(!v);
              toast(errorText(e), "error");
            }
          }}
        />
      </div>
    </Card>
  );
}

export default function AutomationsPage() {
  const t = useTranslations("automations");
  const canAdmin = useCan("admin");
  const { data, loading, error, reload } = useApi<Automation[]>("/automations");
  const [showRecipes, setShowRecipes] = React.useState(false);
  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("subtitle")}
        actions={
          canAdmin && (
            <>
              {Boolean(data?.length) && (
                <Button variant="secondary" onClick={() => setShowRecipes((s) => !s)}>
                  <Sparkles /> {t("recipesButton")}
                </Button>
              )}
              <Link href="/automations/new" className={buttonVariants()} onClick={() => sessionStorage.removeItem(RECIPE_KEY)}>
                <Plus /> {t("new")}
              </Link>
            </>
          )
        }
      />
      <p className="mb-5 flex items-start gap-2 rounded-2xl bg-surface-muted px-4 py-3 text-sm text-muted">
        <ShieldCheck className="mt-0.5 size-4 shrink-0 text-success" /> {t("safety")}
      </p>
      {error && !data ? (
        <Card className="p-6 text-sm text-danger">{t("loadError")}</Card>
      ) : loading && !data ? (
        <div className="flex flex-col gap-3">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-24 rounded-3xl" />
          ))}
        </div>
      ) : !data?.length ? (
        <Card className="p-5 sm:p-6">
          <EmptyState icon={Workflow} title={t("emptyTitle")} description={t("emptyBody")} />
          {canAdmin && (
            <>
              <p className="mb-3 text-sm font-medium">{t("startFrom")}</p>
              <Recipes />
            </>
          )}
        </Card>
      ) : (
        <div className="flex flex-col gap-3">
          {showRecipes && canAdmin && (
            <Card className="p-4 sm:p-5">
              <p className="mb-3 text-sm font-medium">{t("startFrom")}</p>
              <Recipes />
            </Card>
          )}
          {data.map((a) => (
            <AutomationRow key={a.id} a={a} onChanged={reload} />
          ))}
        </div>
      )}
    </>
  );
}
