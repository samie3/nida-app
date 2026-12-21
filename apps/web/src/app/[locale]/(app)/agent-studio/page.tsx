"use client";
import { Bot, ChevronLeft, Languages, Plus, PowerOff, RefreshCw, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { ROLES, type Agent } from "@/components/agents/types";
import { useCan, useMe } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { useOpenParam } from "@/components/ui/fix-hint";
import { Field, Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

export default function AgentStudioPage() {
  return (
    <React.Suspense>
      <AgentStudioInner />
    </React.Suspense>
  );
}

function AgentStudioInner() {
  const t = useTranslations("agents");
  const tc = useTranslations("common");
  const f = useFormat();
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const router = useRouter();
  const me = useMe();
  // Show the greeting the way callers hear it (placeholders filled in).
  const spoken = (a: Agent) => a.greeting.replaceAll("{agent_name}", a.name).replaceAll("{business_name}", me.org.name).replaceAll("{contact_name}", "…");
  const { data, error, loading, reload } = useApi<Agent[]>("/agents");
  const [creating, setCreating] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  useOpenParam((what) => what === "new" && canAdmin && setCreating(true)); // deep link: /agent-studio?open=new

  async function create(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setBusy(true);
    try {
      const agent = await api<Agent>("/agents", { method: "POST", body: { name: fd.get("name"), role: fd.get("role") } });
      toast(t("created"));
      router.push(`/agent-studio/${agent.id}`);
    } catch (err) {
      toast(errorText(err), "error");
      setBusy(false);
    }
  }

  const newButton = canAdmin && (
    <Button onClick={() => setCreating(true)}>
      <Plus /> {t("new")}
    </Button>
  );

  return (
    <>
      <PageHeader title={t("title")} description={t("subtitle")} actions={newButton} />

      {error && !data ? (
        <Card>
          <EmptyState
            icon={RefreshCw}
            title={tc("offlineTitle")}
            description={errorText(error)}
            action={
              <Button variant="secondary" onClick={reload}>
                <RefreshCw /> {tc("retry")}
              </Button>
            }
          />
        </Card>
      ) : loading && !data ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" role="status" aria-label={tc("loading")}>
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-44 rounded-[var(--radius-card)]" />
          ))}
        </div>
      ) : !data?.length ? (
        <Card className="overflow-hidden">
          <EmptyState
            icon={Bot}
            className="py-16"
            title={t("emptyTitle")}
            description={t("emptyBody")}
            action={newButton}
          />
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {data.map((a) => (
            <Link key={a.id} href={`/agent-studio/${a.id}`} className="group rounded-[var(--radius-card)] focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-[var(--ring)]/30">
              <Card className="flex h-full flex-col gap-4 p-5 transition-all duration-200 group-hover:-translate-y-0.5 group-hover:shadow-lg animate-fade-in">
                <div className="flex items-start gap-3">
                  <div className="relative flex size-12 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-accent to-accent-hover text-lg font-semibold text-accent-fg shadow-sm">
                    {a.name.slice(0, 1)}
                    {a.is_active && <span role="img" aria-label={t("active")} data-tip={t("active")} className="absolute -bottom-0.5 -end-0.5 size-3.5 rounded-full border-2 border-[var(--surface-solid)] bg-success" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-base font-semibold">{a.name}</p>
                    <p className="truncate text-sm text-muted">{t(`roles.${a.role}`)}</p>
                  </div>
                  <ChevronLeft className="size-5 text-subtle transition-transform group-hover:-translate-x-0.5 ltr:rotate-180 ltr:group-hover:translate-x-0.5" />
                </div>
                <p dir="auto" className="line-clamp-2 min-h-10 text-sm text-muted">“{spoken(a)}”</p>
                <div className="mt-auto flex flex-wrap items-center gap-1.5">
                  <Badge tone="accent">
                    <Sparkles className="size-3" /> {t("versionN", { n: f.number(a.version) })}
                  </Badge>
                  <Badge>
                    <Languages className="size-3" /> {a.languages.map((l) => t(`lang.${l}`)).join(" · ")}
                  </Badge>
                  {!a.is_active && <Badge tone="warning" icon={PowerOff}>{t("inactive")}</Badge>}
                  <span className="ms-auto text-xs text-subtle">{f.ago(a.updated_at)}</span>
                </div>
              </Card>
            </Link>
          ))}
        </div>
      )}

      <Sheet open={creating} onClose={() => setCreating(false)} title={t("new")} description={t("newHint")} closeLabel={tc("close")}>
        <form className="flex flex-col gap-4" onSubmit={create}>
          <Field label={t("fields.name")} htmlFor="a-name" hint={t("hints.name")}>
            <Input id="a-name" name="name" required maxLength={120} placeholder={t("placeholders.name")} autoFocus />
          </Field>
          <Field label={t("fields.role")} htmlFor="a-role">
            <Select id="a-role" name="role" defaultValue="sdr">
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {t(`roles.${r}`)}
                </option>
              ))}
            </Select>
          </Field>
          <Button type="submit" loading={busy}>
            <Plus /> {t("create")}
          </Button>
        </form>
      </Sheet>
    </>
  );
}
