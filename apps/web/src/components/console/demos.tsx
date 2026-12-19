"use client";
import { Inbox, Mail, Phone } from "lucide-react";
import { useTranslations } from "next-intl";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Select } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { LoadError, RowsSkeleton } from "./shared";
import type { Demo } from "./types";

export function DemosTab() {
  const t = useTranslations("owner");
  const ts = useTranslations("onboarding.sectors");
  const te = useTranslations("errors");
  const fmt = useFormat();
  const toast = useToast();
  const { data, error, reload, setData } = useApi<Demo[]>("/platform/demo-requests");
  if (error) return <LoadError onRetry={reload} />;
  if (!data) return <RowsSkeleton />;
  if (data.length === 0)
    return (
      <Card>
        <EmptyState icon={Inbox} title={t("noDemos")} description={t("noDemosBody")} />
      </Card>
    );
  const setStatus = async (d: Demo, status: Demo["status"]) => {
    try {
      const out = await api<Demo>(`/platform/demo-requests/${d.id}`, { method: "PATCH", body: { status } });
      setData(data.map((x) => (x.id === d.id ? out : x)));
    } catch {
      toast(te("generic"), "error");
    }
  };
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {data.map((d) => (
        <Card key={d.id} className="flex flex-col gap-3 p-5 animate-slide-up">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="truncate font-semibold">{d.name}</p>
              <p className="truncate text-sm text-muted">
                {[d.company, d.sector && (ts.has(d.sector) ? ts(d.sector) : d.sector)].filter(Boolean).join(" · ") || "—"}
              </p>
            </div>
            <Select
              value={d.status}
              onChange={(e) => setStatus(d, e.target.value as Demo["status"])}
              aria-label={t("col.status")}
              className="h-8 w-auto text-xs"
            >
              {(["new", "contacted", "closed"] as const).map((s) => (
                <option key={s} value={s}>
                  {t(`demoStatus.${s}`)}
                </option>
              ))}
            </Select>
          </div>
          {d.message && <p className="text-pretty rounded-xl bg-surface-muted px-3 py-2 text-sm">{d.message}</p>}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
            {d.email && (
              <a href={`mailto:${d.email}`} className="inline-flex items-center gap-1.5 text-accent hover:underline" dir="ltr">
                <Mail className="size-3.5" aria-hidden />
                {d.email}
              </a>
            )}
            {d.phone && (
              <a href={`tel:${d.phone}`} className="inline-flex items-center gap-1.5 text-accent hover:underline" dir="ltr">
                <Phone className="size-3.5" aria-hidden />
                {d.phone}
              </a>
            )}
            <span className="ms-auto text-xs text-subtle">{fmt.ago(d.created_at)}</span>
          </div>
        </Card>
      ))}
    </div>
  );
}
