"use client";
import { EyeOff, FileClock, HeartPulse, MicOff, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

type Privacy = {
  sensitive_mode: boolean;
  sensitive_retention_days: number;
  recording_enabled: boolean;
  recording_retention_days: number;
  effective_recording_days: number | null;
  effective_transcript_days: number | null;
  sector: string;
  suggested: boolean;
};

/** Settings → Privacy: sensitive mode for clinics/hospitals (5.12) and how PDPL requests work (5.11). */
export function PrivacyTab() {
  const t = useTranslations("privacy.settings");
  const f = useFormat();
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, setData } = useApi<Privacy>("/privacy/settings");
  const [days, setDays] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  React.useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- form mirrors the saved value
    if (data) setDays(String(data.sensitive_retention_days));
  }, [data]);

  async function patch(body: Partial<Privacy>, ok: string) {
    setBusy(true);
    try {
      setData(await api<Privacy>("/privacy/settings", { method: "PATCH", body }));
      toast(ok);
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  }

  if (!data) return <Card className="p-6"><SkeletonRows rows={3} /></Card>;
  const rules = [
    { icon: FileClock, text: t("rules.retention", { n: f.number(data.sensitive_retention_days), count: data.sensitive_retention_days }) },
    { icon: EyeOff, text: t("rules.noText") },
    { icon: MicOff, text: t("rules.recording") },
    { icon: ShieldCheck, text: t("rules.masked") },
  ];
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-4">
          <div className="flex flex-col gap-1.5">
            <CardTitle className="flex items-center gap-2">
              <HeartPulse className="size-5 text-accent" /> {t("title")}
              {data.sensitive_mode ? <Badge tone="success">{t("on")}</Badge> : <Badge>{t("off")}</Badge>}
            </CardTitle>
            <CardDescription>{t("subtitle")}</CardDescription>
          </div>
          <Switch
            checked={data.sensitive_mode}
            disabled={!canAdmin || busy}
            label={t("title")}
            onChange={(v) => patch({ sensitive_mode: v }, v ? t("turnedOn") : t("turnedOff"))}
          />
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {data.suggested && !data.sensitive_mode && <p className="rounded-2xl bg-warning-soft p-3 text-sm text-warning">{t("suggested")}</p>}
          <ul className="grid gap-2 sm:grid-cols-2">
            {rules.map((r) => (
              <li key={r.text} className="flex items-start gap-3 rounded-2xl bg-surface-muted p-3 text-sm">
                <r.icon className="mt-0.5 size-4 shrink-0 text-accent" />
                <span className={data.sensitive_mode ? "" : "text-muted"}>{r.text}</span>
              </li>
            ))}
          </ul>
          {data.sensitive_mode && (
            <form
              className="flex flex-col gap-3 sm:flex-row sm:items-end"
              onSubmit={(e) => {
                e.preventDefault();
                patch({ sensitive_retention_days: Number(days) }, t("saved"));
              }}
            >
              <Field label={t("days")} hint={t("daysHint")} htmlFor="sens-days" className="sm:w-60">
                <Input id="sens-days" type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} disabled={!canAdmin} />
              </Field>
              {canAdmin && (
                <Button type="submit" variant="secondary" loading={busy} disabled={Number(days) === data.sensitive_retention_days || !(Number(days) >= 1 && Number(days) <= 365)}>
                  {t("save")}
                </Button>
              )}
            </form>
          )}
          <dl className="grid gap-2 text-sm sm:grid-cols-3">
            <div className="rounded-2xl border border-border p-3">
              <dt className="text-xs text-muted">{t("recording")}</dt>
              <dd className="font-medium">{data.recording_enabled ? t("recordingOn") : t("recordingOff")}</dd>
            </div>
            <div className="rounded-2xl border border-border p-3">
              <dt className="text-xs text-muted">{t("recordingsKept")}</dt>
              <dd className="font-medium">{data.effective_recording_days ? t("nDays", { n: f.number(data.effective_recording_days), count: data.effective_recording_days }) : t("forever")}</dd>
            </div>
            <div className="rounded-2xl border border-border p-3">
              <dt className="text-xs text-muted">{t("transcriptsKept")}</dt>
              <dd className="font-medium">{data.effective_transcript_days ? t("nDays", { n: f.number(data.effective_transcript_days), count: data.effective_transcript_days }) : t("untilDeleted")}</dd>
            </div>
          </dl>
          <p className="text-xs text-subtle">
            {t("recordingHint")}{" "}
            <Link href="/settings?tab=calls" className="text-accent hover:underline">
              {t("callRules")}
            </Link>
          </p>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{t("pdplTitle")}</CardTitle>
          <CardDescription>{t("pdplSubtitle")}</CardDescription>
        </CardHeader>
        <CardContent>
          <ol className="flex list-decimal flex-col gap-1.5 ps-5 text-sm text-muted">
            <li>{t("pdplSteps.open")}</li>
            <li>{t("pdplSteps.download")}</li>
            <li>{t("pdplSteps.erase")}</li>
            <li>{t("pdplSteps.audit")}</li>
          </ol>
        </CardContent>
      </Card>
    </div>
  );
}
