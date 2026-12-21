"use client";
import { CreditCard } from "lucide-react";
import { useTranslations } from "next-intl";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { LoadError, RowsSkeleton } from "./shared";
import type { PaymentRow } from "./types";

const TONE: Record<string, "success" | "danger" | "warning" | "neutral"> = {
  paid: "success",
  failed: "danger",
  mismatch: "danger",
  unknown_invoice: "warning",
};

export function PaymentsTab() {
  const t = useTranslations("owner");
  const fmt = useFormat();
  const { data, error, reload } = useApi<PaymentRow[]>("/platform/payments");
  if (error) return <LoadError onRetry={reload} />;
  if (!data) return <RowsSkeleton />;
  if (data.length === 0)
    return (
      <Card>
        <EmptyState icon={CreditCard} title={t("noPayments")} description={t("noPaymentsBody")} />
      </Card>
    );
  return (
    <Card className="overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[620px] text-sm">
          <tbody>
            {data.map((p) => (
              <tr key={p.id} className="border-b border-border last:border-0">
                <td className="px-6 py-3">
                  <Badge tone={TONE[p.outcome] ?? "neutral"} icon={statusIcon(p.outcome)}>{t.has(`outcome.${p.outcome}`) ? t(`outcome.${p.outcome}`) : p.outcome}</Badge>
                </td>
                <td className="px-3 py-3 font-medium" dir="ltr">{p.provider}</td>
                <td className="px-3 py-3 text-muted" dir="ltr">{p.type}</td>
                <td className="px-3 py-3 font-mono text-xs text-subtle" dir="ltr">{p.event_id}</td>
                <td className="px-6 py-3 text-end text-xs text-subtle">{fmt.dateTime(p.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
