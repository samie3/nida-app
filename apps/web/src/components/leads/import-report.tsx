"use client";
import { ArrowRight, CheckCircle2, Copy, Download, ExternalLink, RefreshCw, Upload, Wand2, XCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PhoneInput, usePhoneRegion } from "@/components/ui/phone-input";
import { Link } from "@/i18n/navigation";
import { useFormat } from "@/lib/format";
import { parsePhone } from "@/lib/phone";
import { cn } from "@/lib/utils";

export type FixedRow = { row: number; before: string; after: string; fixes: string[] };
export type DupRow = { row: number; value: string; name?: string; reason: "in_file" | "existing"; of_row?: number; contact_id?: string };
export type InvalidRow = { row: number; value: string; name?: string };
export type ImportResult = {
  job_id: string | null;
  dry_run?: boolean;
  total_rows: number;
  created: number;
  updated: number;
  merged_in_file: number;
  skipped_empty: number;
  skipped_existing?: number;
  invalid_phones: number;
  with_consent: number;
  on_dnc: number;
  fixed?: number;
  duplicates?: number;
  invalid?: number;
  fixed_rows?: FixedRow[];
  duplicate_rows?: DupRow[];
  invalid_rows?: InvalidRow[];
  errors: { row: number; problem: string; value: string }[];
};

type Kind = "created" | "fixed" | "duplicates" | "invalid";

/** CSV download with a BOM so Excel shows Arabic correctly. */
function downloadCsv(name: string, header: string[], rows: (string | number)[][]) {
  const esc = (v: string | number) => {
    const s = String(v ?? "");
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const csv = "\uFEFF" + [header, ...rows].map((r) => r.map(esc).join(",")).join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}

/** Merge a follow-up import (corrected or forced rows) into the report the user is looking at. */
export function mergeFollowUp(prev: ImportResult, next: ImportResult, rows: number[], anyway: boolean): ImportResult {
  const stillBad = new Set(anyway ? [] : (next.invalid_rows ?? []).map((r) => r.row));
  const done = new Set(rows.filter((r) => !stillBad.has(r)));
  const leftInvalid = (prev.invalid_rows ?? []).filter((r) => !done.has(r.row));
  return {
    ...prev,
    created: prev.created + next.created,
    updated: prev.updated + next.updated,
    with_consent: prev.with_consent + next.with_consent,
    on_dnc: prev.on_dnc + next.on_dnc,
    fixed: (prev.fixed ?? 0) + (next.fixed ?? 0),
    fixed_rows: [...(prev.fixed_rows ?? []), ...(next.fixed_rows ?? [])],
    duplicates: (prev.duplicates ?? 0) + (next.skipped_existing ?? 0),
    duplicate_rows: [...(prev.duplicate_rows ?? []), ...(next.duplicate_rows ?? []).filter((d) => d.reason === "existing")],
    invalid: leftInvalid.length,
    invalid_phones: leftInvalid.length,
    invalid_rows: leftInvalid,
  };
}

/**
 * The compact import result: imported N · fixed M · duplicates D · invalid I. Each number opens its
 * rows (download as CSV); invalid rows can be corrected inline and imported, or imported as they are.
 */
export function ImportReport({
  result,
  busy,
  onImportRows,
  onMergeExisting,
}: {
  result: ImportResult;
  busy: boolean;
  /** Import these rows again: with corrected numbers (overrides) or as they are (anyway). */
  onImportRows: (rows: number[], opts: { overrides?: Record<number, string>; anyway?: boolean }) => Promise<void>;
  /** Update the existing contacts with these rows (fill blanks) instead of skipping them. */
  onMergeExisting: (rows: number[]) => Promise<void>;
}) {
  const t = useTranslations("importReport");
  const f = useFormat();
  const region = usePhoneRegion();
  const fixedRows = result.fixed_rows ?? [];
  const dupRows = result.duplicate_rows ?? [];
  const invalidRows = result.invalid_rows ?? [];
  const counts: Record<Kind, number> = {
    created: result.created + result.updated,
    fixed: result.fixed ?? fixedRows.length,
    duplicates: result.duplicates ?? result.merged_in_file,
    invalid: result.invalid ?? result.invalid_phones,
  };
  const [open, setOpen] = React.useState<Kind | null>(counts.invalid ? "invalid" : null);
  const [edits, setEdits] = React.useState<Record<number, string>>({});

  const tiles: { k: Kind; icon: React.ComponentType<{ className?: string }>; tone: string }[] = [
    { k: "created", icon: CheckCircle2, tone: "text-success" },
    { k: "fixed", icon: Wand2, tone: "text-accent" },
    { k: "duplicates", icon: Copy, tone: "text-muted" },
    { k: "invalid", icon: XCircle, tone: "text-danger" },
  ];
  const readyRows = invalidRows.filter((r) => parsePhone(edits[r.row], region).e164).map((r) => r.row);
  const existing = dupRows.filter((d) => d.reason === "existing");

  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" role="group" aria-label={t("summary")}>
        {tiles.map(({ k, icon: Icon, tone }) => {
          const n = counts[k];
          const clickable = k !== "created" && n > 0;
          return (
            <button
              key={k}
              type="button"
              disabled={!clickable}
              aria-expanded={clickable ? open === k : undefined}
              onClick={() => setOpen(open === k ? null : k)}
              className={cn(
                "material flex items-center gap-3 rounded-2xl p-3 text-start transition-all",
                clickable && "hover:shadow-card active:scale-[0.99]",
                open === k && "ring-2 ring-accent",
                !clickable && "cursor-default",
              )}
            >
              <Icon className={cn("size-5 shrink-0", n ? tone : "text-subtle")} />
              <span className="min-w-0 flex-1">
                <span className="block text-xl font-semibold tabular leading-tight">{f.number(n)}</span>
                <span className="block truncate text-xs text-muted">{t(k)}</span>
              </span>
            </button>
          );
        })}
      </div>
      <p className="text-xs text-subtle">
        {t("more", { rows: f.number(result.total_rows), consent: f.number(result.with_consent), dnc: f.number(result.on_dnc), updated: f.number(result.updated) })}
      </p>

      {open === "fixed" && (
        <Card className="p-4">
          <Head title={t("fixedTitle")} onDownload={() => downloadCsv("fixed-numbers.csv", [t("row"), t("before"), t("after")], fixedRows.map((r) => [r.row, r.before, r.after]))} />
          <ul className="max-h-80 divide-y divide-[var(--border)] overflow-auto text-sm">
            {fixedRows.map((r) => (
              <li key={r.row} className="flex items-center gap-3 py-2">
                <span className="w-14 shrink-0 text-xs text-subtle">{t("rowN", { n: f.number(r.row) })}</span>
                <span dir="ltr" className="min-w-0 truncate text-muted line-through decoration-subtle/60">
                  {r.before}
                </span>
                <ArrowRight className="size-3.5 shrink-0 text-subtle rtl:rotate-180" aria-label={t("becomes")} />
                <span dir="ltr" className="tabular font-medium">
                  {r.after}
                </span>
                <span className="ms-auto hidden text-xs text-subtle sm:inline">{r.fixes.map((x) => t(`fix.${x}`)).join(" · ")}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {open === "duplicates" && (
        <Card className="p-4">
          <Head title={t("dupTitle")} onDownload={() => downloadCsv("duplicates.csv", [t("row"), t("value"), t("name"), t("reasonCol")], dupRows.map((r) => [r.row, r.value, r.name ?? "", t(`reason.${r.reason}`, { row: r.of_row ?? "" })]))} />
          <ul className="max-h-80 divide-y divide-[var(--border)] overflow-auto text-sm">
            {dupRows.map((r) => (
              <li key={`${r.reason}-${r.row}`} className="flex items-center gap-3 py-2">
                <span className="w-14 shrink-0 text-xs text-subtle">{t("rowN", { n: f.number(r.row) })}</span>
                <span dir="ltr" className="tabular">
                  {r.value}
                </span>
                <span className="min-w-0 truncate text-muted">{r.name}</span>
                <span className="ms-auto shrink-0 text-xs text-subtle">
                  {r.reason === "existing" && r.contact_id ? (
                    <Link href={`/leads/${r.contact_id}`} className="inline-flex items-center gap-1 text-accent hover:underline">
                      {t("reason.existing")} <ExternalLink className="size-3" />
                    </Link>
                  ) : (
                    t("reason.in_file", { row: f.number(r.of_row ?? 0) })
                  )}
                </span>
              </li>
            ))}
          </ul>
          {existing.length > 0 && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3 text-xs text-muted">
              <span>{t("mergeHint")}</span>
              <Button size="sm" variant="secondary" loading={busy} onClick={() => onMergeExisting(existing.map((d) => d.row))}>
                <RefreshCw /> {t("mergeExisting", { n: f.number(existing.length) })}
              </Button>
            </div>
          )}
        </Card>
      )}

      {open === "invalid" && invalidRows.length > 0 && (
        <Card className="p-4">
          <Head title={t("invalidTitle")} onDownload={() => downloadCsv("invalid-numbers.csv", [t("row"), t("value"), t("name")], invalidRows.map((r) => [r.row, r.value, r.name ?? ""]))} />
          <p className="mb-2 text-xs text-muted">{t("invalidHint")}</p>
          <ul className="max-h-96 divide-y divide-[var(--border)] overflow-auto text-sm">
            {invalidRows.map((r) => (
              <li key={r.row} className="grid grid-cols-[3.5rem_1fr] items-start gap-x-3 gap-y-1 py-2 sm:grid-cols-[3.5rem_10rem_1fr_14rem] sm:items-center">
                <span className="pt-2 text-xs text-subtle sm:pt-0">{t("rowN", { n: f.number(r.row) })}</span>
                <span dir="ltr" className="truncate pt-1.5 text-danger sm:pt-0">
                  {r.value}
                </span>
                <span className="col-start-2 truncate text-muted sm:col-start-auto">{r.name}</span>
                <div className="col-start-2 sm:col-start-auto">
                  <PhoneInput
                    id={`fix-${r.row}`}
                    aria-label={t("fixFor", { n: r.row })}
                    placeholder={t("fixPlaceholder")}
                    value={edits[r.row] ?? ""}
                    onChange={(v) => setEdits((e) => ({ ...e, [r.row]: v }))}
                    className="h-8"
                  />
                </div>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3">
            <Button
              size="sm"
              variant="ghost"
              loading={busy}
              onClick={() => onImportRows(invalidRows.filter((r) => !readyRows.includes(r.row)).map((r) => r.row), { anyway: true })}
              title={t("anywayHint")}
            >
              <Upload /> {t("anyway")}
            </Button>
            <Button size="sm" loading={busy} disabled={!readyRows.length} onClick={() => onImportRows(readyRows, { overrides: Object.fromEntries(readyRows.map((n) => [n, edits[n]])) })}>
              <CheckCircle2 /> {t("importFixed", { n: f.number(readyRows.length) })}
            </Button>
          </div>
        </Card>
      )}
    </div>
  );
}

function Head({ title, onDownload }: { title: string; onDownload: () => void }) {
  const t = useTranslations("importReport");
  return (
    <div className="mb-2 flex items-center justify-between gap-2">
      <p className="font-medium">{title}</p>
      <Button size="icon" variant="ghost" onClick={onDownload} aria-label={t("download")} title={t("download")}>
        <Download />
      </Button>
    </div>
  );
}
