"use client";
import { ExternalLink, FilePlus2, RefreshCw, Sheet as SheetIcon, Link2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Button, buttonVariants } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { useToast } from "@/components/ui/toast";
import { api, ApiError } from "@/lib/api";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Target = "auto" | "new" | "sheet";
type ExportStatus = { spreadsheet_id: string | null; url: string | null; title?: string; last_exported_at: string | null };
type ExportResult = { spreadsheet_id: string; url: string; title: string; tabs: string[]; rows: number; created: boolean };

/** Report filters as sent to the API (same as the Reports screen uses). */
export type ReportFilters = { start: string; end: string; campaign_id?: string; agent_id?: string; line_id?: string };

/** Google error codes get their own words (the generic helper turns every 403 into "not allowed"). */
function useExportError() {
  const t = useTranslations("errors");
  const tr = useTranslations("reports.sheet");
  return (err: unknown) => {
    const code = err instanceof ApiError ? err.detail : "error";
    if (tr.has(`errors.${code}`)) return tr(`errors.${code}`);
    if (t.has(code)) return t(code);
    return t("generic");
  };
}

/** "Google Sheets" button on the Reports screen: writes the overview, per-campaign and per-day tables
 *  (with the current filters) to a spreadsheet in the company's Google account. Checklist 8.4. */
export function ReportSheetExport({ filters }: { filters: ReportFilters }) {
  const t = useTranslations("reports.sheet");
  const tc = useTranslations("common");
  const locale = useLocale();
  const f = useFormat();
  const toast = useToast();
  const errorText = useExportError();
  const canExport = useCan("agent");
  const [open, setOpen] = React.useState(false);
  const [target, setTarget] = React.useState<Target>("auto");
  const [lang, setLang] = React.useState<"ar" | "en">(locale === "en" ? "en" : "ar");
  const [url, setUrl] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [result, setResult] = React.useState<ExportResult | null>(null);
  const { data: last, reload } = useApi<ExportStatus>(open ? "/google/reports/export" : null);

  if (!canExport) return null;

  const run = async () => {
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const body = { ...filters, locale: lang, target, ...(target === "sheet" ? { url } : {}) };
      const res = await api<ExportResult>("/google/reports/export", { method: "POST", body });
      setResult(res);
      toast(res.created ? t("doneNew") : t("doneUpdated"));
      reload();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const options: { value: Target; icon: typeof SheetIcon }[] = [
    { value: "auto", icon: RefreshCw },
    { value: "new", icon: FilePlus2 },
    { value: "sheet", icon: Link2 },
  ];

  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        <SheetIcon /> {t("button")}
      </Button>
      <Sheet
        open={open}
        onClose={() => setOpen(false)}
        title={t("title")}
        description={t("description")}
        closeLabel={tc("close")}
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)}>
              {tc("close")}
            </Button>
            <Button onClick={run} loading={busy} disabled={target === "sheet" && !url.trim()}>
              <SheetIcon /> {t("export")}
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-5">
          <p className="rounded-2xl bg-surface-muted p-3 text-xs leading-relaxed text-muted">
            {t("period", { start: filters.start, end: filters.end })}
          </p>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-2 text-sm font-medium">{t("where")}</legend>
            {options.map(({ value, icon: Icon }) => (
              <label
                key={value}
                className={cn(
                  "flex cursor-pointer items-start gap-3 rounded-2xl border p-3.5 transition-colors",
                  target === value ? "border-accent bg-accent-soft/50" : "border-border hover:bg-surface-muted",
                )}
              >
                <input
                  type="radio"
                  name="report-sheet-target"
                  className="mt-1 size-4 accent-[var(--accent)]"
                  checked={target === value}
                  onChange={() => setTarget(value)}
                />
                <Icon className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />
                <span className="flex flex-col gap-0.5">
                  <span className="text-sm font-medium">{t(`targets.${value}`)}</span>
                  <span className="text-xs leading-relaxed text-muted">{t(`targetHints.${value}`)}</span>
                </span>
              </label>
            ))}
          </fieldset>
          {target === "sheet" && (
            <Field label={t("url")} hint={t("urlHint")} htmlFor="report-sheet-url">
              <Input id="report-sheet-url" dir="ltr" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://docs.google.com/spreadsheets/d/…" />
            </Field>
          )}
          <Field label={t("language")} htmlFor="report-sheet-lang">
            <Select id="report-sheet-lang" value={lang} onChange={(e) => setLang(e.target.value === "en" ? "en" : "ar")}>
              <option value="ar">العربية</option>
              <option value="en">English</option>
            </Select>
          </Field>
          {error && (
            <p role="alert" className="rounded-2xl bg-danger/10 p-3 text-sm text-danger">
              {error}
            </p>
          )}
          {result ? (
            <a href={result.url} target="_blank" rel="noreferrer" className={cn(buttonVariants({ variant: "secondary" }), "justify-center")}>
              <ExternalLink /> {t("open")}
            </a>
          ) : (
            last?.url && (
              <a href={last.url} target="_blank" rel="noreferrer" className="flex items-center gap-2 text-sm text-accent hover:underline">
                <ExternalLink className="size-4" />
                {t("last", { when: last.last_exported_at ? f.dateTime(last.last_exported_at) : "—" })}
              </a>
            )
          )}
        </div>
      </Sheet>
    </>
  );
}
