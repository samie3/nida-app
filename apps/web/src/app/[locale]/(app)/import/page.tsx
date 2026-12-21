"use client";
import {
  CheckCircle2,
  ClipboardPaste,
  Download,
  FileSpreadsheet,
  RotateCcw,
  ShieldAlert,
  UploadCloud,
  Users,
} from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { GoogleImportCard } from "@/components/google/import-card";
import { ImportReport, mergeFollowUp, type ImportResult } from "@/components/leads/import-report";
import { useCan } from "@/components/shell/me-context";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FixHint } from "@/components/ui/fix-hint";
import { Switch } from "@/components/ui/switch";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Preview = { source: string; headers: string[]; sample: string[][]; row_count: number; has_header: boolean; mapping: Record<string, string>; fields: string[] };
type Result = ImportResult;
type Job = { id: string; source: string; filename: string; stats: Partial<Result>; created_at: string };

function Steps({ step }: { step: number }) {
  const t = useTranslations("import.steps");
  const f = useFormat();
  return (
    <ol className="mb-6 flex items-center gap-2 text-sm">
      {["source", "match", "done"].map((s, i) => (
        <li key={s} className="flex flex-1 items-center gap-2">
          <span
            className={cn(
              "flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold transition-colors",
              i < step ? "bg-success text-white" : i === step ? "bg-accent text-accent-fg" : "bg-surface-muted text-subtle",
            )}
          >
            {i < step ? <CheckCircle2 className="size-4" /> : f.number(i + 1)}
          </span>
          <span className={cn("hidden sm:inline", i === step ? "font-medium" : "text-muted")}>{t(s)}</span>
          {i < 2 && <span className="h-px flex-1 bg-border" />}
        </li>
      ))}
    </ol>
  );
}

export default function ImportPage() {
  const t = useTranslations("import");
  const tf = useTranslations("import.fields");
  const f = useFormat();
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  const jobs = useApi<Job[]>("/imports");

  const [mode, setMode] = React.useState<"file" | "paste">("file");
  const [file, setFile] = React.useState<File | null>(null);
  const [text, setText] = React.useState("");
  const [drag, setDrag] = React.useState(false);
  const [preview, setPreview] = React.useState<Preview | null>(null);
  const [mapping, setMapping] = React.useState<Record<string, string>>({});
  const [tag, setTag] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [result, setResult] = React.useState<Result | null>(null);
  const [check, setCheck] = React.useState<Result | null>(null); // dry run: what the import will do
  const [mergeExisting, setMergeExisting] = React.useState(false);
  const inputRef = React.useRef<HTMLInputElement>(null);
  const step = result ? 2 : preview ? 1 : 0;

  async function analyze(chosen?: File) {
    const fd = new FormData();
    if (chosen) fd.append("file", chosen);
    else if (mode === "file" && file) fd.append("file", file);
    else fd.append("text", text);
    setBusy(true);
    try {
      const p = await api<Preview>("/imports/preview", { method: "POST", form: fd });
      setPreview(p);
      setMapping(p.mapping);
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  }

  const send = React.useCallback(
    (extra: Record<string, string>) => {
      const fd = new FormData();
      if (mode === "file" && file) fd.append("file", file);
      else fd.append("text", text);
      fd.append("mapping", JSON.stringify(mapping));
      if (tag.trim()) fd.append("tag", tag.trim());
      for (const [k, v] of Object.entries(extra)) fd.append(k, v);
      return api<Result>("/imports/commit", { method: "POST", form: fd });
    },
    [mode, file, text, mapping, tag],
  );

  // Check the rows (numbers fixed / duplicates / invalid) before importing; re-run when the mapping changes.
  const mappingKey = JSON.stringify(mapping);
  const canCheck = !!preview && !result && (Object.values(mapping).includes("phone") || Object.values(mapping).includes("email"));
  React.useEffect(() => {
    if (!canCheck) return;
    let alive = true;
    const id = window.setTimeout(() => {
      send({ dry_run: "true", on_existing: mergeExisting ? "merge" : "skip" })
        .then((r) => alive && setCheck(r))
        .catch(() => alive && setCheck(null));
    }, 400);
    return () => {
      alive = false;
      window.clearTimeout(id);
    };
  }, [canCheck, mappingKey, mergeExisting, send]);

  async function commit() {
    setBusy(true);
    try {
      const r = await send({ on_existing: mergeExisting ? "merge" : "skip" });
      setResult(r);
      jobs.reload();
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  }

  async function importRows(rows: number[], opts: { overrides?: Record<number, string>; anyway?: boolean }) {
    if (!result || !rows.length) return;
    setBusy(true);
    try {
      const r = await send({
        rows: JSON.stringify(rows),
        on_existing: "skip",
        ...(opts.overrides ? { overrides: JSON.stringify(opts.overrides) } : {}),
        ...(opts.anyway ? { allow_invalid: "true" } : {}),
      });
      setResult(mergeFollowUp(result, r, rows, !!opts.anyway));
      toast(t("rowsImported", { n: f.number(r.created) }));
      jobs.reload();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  }

  async function mergeRows(rows: number[]) {
    if (!result) return;
    setBusy(true);
    try {
      const r = await send({ rows: JSON.stringify(rows), on_existing: "merge" });
      const done = new Set(rows);
      const dups = (result.duplicate_rows ?? []).filter((d) => !(d.reason === "existing" && done.has(d.row)));
      setResult({ ...result, updated: result.updated + r.updated, duplicate_rows: dups, duplicates: Math.max(0, (result.duplicates ?? 0) - r.updated) });
      toast(t("rowsMerged", { n: f.number(r.updated) }));
      jobs.reload();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  }

  function reset() {
    setFile(null);
    setText("");
    setPreview(null);
    setResult(null);
    setCheck(null);
    setTag("");
  }

  function downloadTemplate() {
    // Arabic + English headers; BOM so Excel opens Arabic correctly.
    const csv = "\uFEFFالاسم,رقم الجوال,البريد الإلكتروني,الشركة,المدينة,الموافقة,الوسوم\nمحمد أحمد,0501234567,m@example.com,شركة المثال,الرياض,نعم,معرض\n";
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: "nida-leads-template.csv" });
    a.click();
    URL.revokeObjectURL(url);
  }

  const mapped = Object.values(mapping);
  const hasKey = mapped.includes("phone") || mapped.includes("email");
  const hasConsent = mapped.includes("consent");

  if (!canEdit)
    return (
      <>
        <PageHeader title={t("title")} description={t("subtitle")} />
        <Card className="p-6 text-sm text-muted">{t("viewerOnly")}</Card>
      </>
    );

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("subtitle")}
        actions={
          <Button variant="ghost" onClick={downloadTemplate}>
            <Download /> {t("template")}
          </Button>
        }
      />
      <Steps step={step} />

      {step === 0 && (
        <div className="flex flex-col gap-4 animate-fade-in">
          <Tabs
            label={t("title")}
            value={mode}
            onChange={setMode}
            items={[
              { value: "file", label: t("fromFile"), icon: FileSpreadsheet },
              { value: "paste", label: t("fromPaste"), icon: ClipboardPaste },
            ]}
          />
          {mode === "file" ? (
            <div
              onDragOver={(e) => (e.preventDefault(), setDrag(true))}
              onDragLeave={() => setDrag(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDrag(false);
                const fl = e.dataTransfer.files[0];
                if (fl) {
                  setFile(fl);
                  analyze(fl);
                }
              }}
              className={cn(
                "material flex flex-col items-center gap-4 rounded-[var(--radius-card)] border-2 border-dashed px-6 py-14 text-center transition-all",
                drag ? "scale-[1.01] border-accent bg-accent-soft" : "border-border-strong",
              )}
            >
              <div className="flex size-16 items-center justify-center rounded-3xl bg-accent-soft text-accent">
                <UploadCloud className={cn("size-8", busy && "animate-bounce")} />
              </div>
              <div>
                <p className="text-lg font-semibold">{busy ? t("reading") : t("dropTitle")}</p>
                <p className="text-sm text-muted">{t("dropBody")}</p>
              </div>
              <Button size="lg" onClick={() => inputRef.current?.click()} loading={busy}>
                {t("chooseFile")}
              </Button>
              <input
                ref={inputRef}
                type="file"
                hidden
                accept=".xlsx,.csv,.txt,.tsv"
                onChange={(e) => {
                  const fl = e.target.files?.[0];
                  if (fl) {
                  setFile(fl);
                  analyze(fl);
                }
                  e.target.value = "";
                }}
              />
            </div>
          ) : (
            <Card className="p-5">
              <Field label={t("pasteLabel")} htmlFor="paste" hint={t("pasteHint")}>
                <Textarea id="paste" value={text} onChange={(e) => setText(e.target.value)} className="min-h-56 font-mono text-[13px]" dir="auto" placeholder={"الاسم\tالجوال\nأحمد\t0501234567"} />
              </Field>
              <div className="mt-4 flex justify-end">
                <Button onClick={() => analyze()} disabled={!text.trim()} loading={busy}>
                  {t("continue")}
                </Button>
              </div>
            </Card>
          )}
          <GoogleImportCard />
        </div>
      )}

      {step === 1 && preview && (
        <div className="flex flex-col gap-4 animate-fade-in">
          <Card>
            <CardHeader>
              <CardTitle>{t("matchTitle")}</CardTitle>
              <CardDescription>
                {t("matchBody", { rows: f.number(preview.row_count), file: file?.name ?? t("pasted") })}
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col divide-y divide-[var(--border)]">
              {preview.headers.map((h, i) => {
                const samples = preview.sample.map((r) => r[i]).filter(Boolean).slice(0, 3);
                return (
                  <div key={h} className="grid gap-2 py-3 sm:grid-cols-[1fr_220px] sm:items-center">
                    <div className="min-w-0">
                      <p className="truncate font-medium">{h}</p>
                      <p className="truncate text-xs text-subtle" dir="auto">
                        {samples.join(" · ") || t("emptyColumn")}
                      </p>
                    </div>
                    <Select
                      value={mapping[h] ?? ""}
                      onChange={(e) => setMapping({ ...mapping, [h]: e.target.value })}
                      aria-label={t("mapTo", { column: h })}
                      className={cn(mapping[h] && mapping[h] !== "ignore" && "border-accent/40 bg-accent-soft/40")}
                    >
                      {preview.fields.map((fld) => (
                        <option key={fld} value={fld}>
                          {tf(fld)}
                        </option>
                      ))}
                    </Select>
                  </div>
                );
              })}
            </CardContent>
          </Card>

          {!hasKey && (
            <FixHint
              tone="danger"
              action={t("mapPhone")}
              onAction={() => {
                const col = preview.headers.find((h) => !mapping[h] || mapping[h] === "custom" || mapping[h] === "ignore") ?? preview.headers[0];
                setMapping({ ...mapping, [col]: "phone" });
              }}
            >
              {t("needKey")}
            </FixHint>
          )}
          {!hasConsent && hasKey && (
            <FixHint tone="warning" icon={ShieldAlert} href="/help/compliance" action={t("learnConsent")}>
              {t("noConsentColumn")}
            </FixHint>
          )}

          {check && hasKey && (
            <div className="flex flex-wrap items-center gap-2 text-sm" aria-live="polite">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-success-soft px-3 py-1 text-success">
                <CheckCircle2 className="size-3.5" /> {t("willImport", { n: f.number(check.created + check.updated) })}
              </span>
              {!!check.fixed && <span className="rounded-full bg-accent-soft px-3 py-1 text-accent">{t("willFix", { c: check.fixed, n: f.number(check.fixed) })}</span>}
              {!!check.duplicates && <span className="rounded-full bg-surface-muted px-3 py-1 text-muted">{t("willSkip", { c: check.duplicates, n: f.number(check.duplicates) })}</span>}
              {!!check.invalid && <span className="rounded-full bg-danger-soft px-3 py-1 text-danger">{t("willReject", { c: check.invalid, n: f.number(check.invalid) })}</span>}
            </div>
          )}

          <Card className="flex flex-col gap-4 p-5">
            <Field label={t("tagAll")} htmlFor="tag" hint={t("tagAllHint")}>
              <Input id="tag" value={tag} onChange={(e) => setTag(e.target.value)} maxLength={64} className="sm:max-w-xs" />
            </Field>
            <label className="flex items-center justify-between gap-3 text-sm">
              <span>
                {t("mergeExisting")}
                <span className="block text-xs text-subtle">{t("mergeExistingHint")}</span>
              </span>
              <Switch checked={mergeExisting} onChange={setMergeExisting} label={t("mergeExisting")} />
            </label>
          </Card>

          <div className="material sticky bottom-4 z-10 flex items-center justify-between gap-2 rounded-2xl p-2 shadow-card">
            <Button variant="secondary" onClick={reset}>
              {t("startOver")}
            </Button>
            <Button size="lg" onClick={commit} disabled={!hasKey || (!!check && check.created + check.updated === 0)} loading={busy}>
              {t("importRows", { c: check ? check.created + check.updated : preview.row_count, n: f.number(check ? check.created + check.updated : preview.row_count) })}
            </Button>
          </div>
        </div>
      )}

      {step === 2 && result && (
        <div className="flex flex-col gap-4 animate-slide-up">
          <div className="flex items-center gap-3">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-full bg-success-soft text-success">
              <CheckCircle2 className="size-5" />
            </div>
            <p className="text-lg font-semibold">{t("doneTitle")}</p>
          </div>
          <ImportReport result={result} busy={busy} onImportRows={importRows} onMergeExisting={mergeRows} />
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" onClick={reset}>
              <RotateCcw /> {t("another")}
            </Button>
            <Link href="/leads" className={buttonVariants({ size: "lg" })}>
              <Users /> {t("viewLeads")}
            </Link>
          </div>
        </div>
      )}

      {step === 0 && !!jobs.data?.length && (
        <Card className="mt-6">
          <CardHeader>
            <CardTitle>{t("history")}</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="divide-y divide-[var(--border)]">
              {jobs.data.map((j) => (
                <li key={j.id} className="flex items-center gap-3 py-3 text-sm">
                  <FileSpreadsheet className="size-4 text-muted" />
                  <span className="min-w-0 flex-1 truncate">{j.filename || t("pasted")}</span>
                  <span className="text-muted">{t("historyLine", { created: f.number(j.stats.created ?? 0), updated: f.number(j.stats.updated ?? 0) })}</span>
                  <span className="hidden text-xs text-subtle sm:inline">{f.ago(j.created_at)}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
    </>
  );
}
