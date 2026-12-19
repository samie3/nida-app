"use client";
import {
  AlertTriangle,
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
import { useCan } from "@/components/shell/me-context";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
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
type Result = { total_rows: number; created: number; updated: number; merged_in_file: number; skipped_empty: number; invalid_phones: number; with_consent: number; on_dnc: number; errors: { row: number; problem: string; value: string }[] };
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
  const inputRef = React.useRef<HTMLInputElement>(null);
  const step = result ? 2 : preview ? 1 : 0;

  const formData = () => {
    const fd = new FormData();
    if (mode === "file" && file) fd.append("file", file);
    else fd.append("text", text);
    return fd;
  };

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

  async function commit() {
    const fd = formData();
    fd.append("mapping", JSON.stringify(mapping));
    if (tag.trim()) fd.append("tag", tag.trim());
    setBusy(true);
    try {
      const r = await api<Result>("/imports/commit", { method: "POST", form: fd });
      setResult(r);
      jobs.reload();
      window.scrollTo({ top: 0, behavior: "smooth" });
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
            <div className="flex items-start gap-3 rounded-2xl bg-danger-soft p-4 text-sm text-danger" role="alert">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {t("needKey")}
            </div>
          )}
          {!hasConsent && hasKey && (
            <div className="flex items-start gap-3 rounded-2xl bg-warning-soft p-4 text-sm text-warning">
              <ShieldAlert className="mt-0.5 size-4 shrink-0" /> {t("noConsentColumn")}
            </div>
          )}

          <Card className="p-5">
            <Field label={t("tagAll")} htmlFor="tag" hint={t("tagAllHint")}>
              <Input id="tag" value={tag} onChange={(e) => setTag(e.target.value)} maxLength={64} className="sm:max-w-xs" />
            </Field>
          </Card>

          <div className="sticky bottom-4 z-10 flex justify-between gap-2">
            <Button variant="secondary" onClick={reset}>
              {t("startOver")}
            </Button>
            <Button size="lg" onClick={commit} disabled={!hasKey} loading={busy} className="shadow-card">
              {t("importRows", { n: f.number(preview.row_count) })}
            </Button>
          </div>
        </div>
      )}

      {step === 2 && result && (
        <div className="flex flex-col gap-4 animate-slide-up">
          <Card className="flex flex-col items-center gap-3 px-6 py-10 text-center">
            <div className="flex size-16 items-center justify-center rounded-full bg-success-soft text-success">
              <CheckCircle2 className="size-8" />
            </div>
            <p className="text-xl font-semibold">{t("doneTitle")}</p>
            <p className="max-w-md text-sm text-muted">{t("doneBody", { created: f.number(result.created), updated: f.number(result.updated) })}</p>
          </Card>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {(["created", "updated", "merged_in_file", "with_consent", "invalid_phones", "skipped_empty", "on_dnc", "total_rows"] as const).map((k) => (
              <Card key={k} className="p-4">
                <p className="text-xs text-muted">{t(`stats.${k}`)}</p>
                <p className="mt-1 text-2xl font-semibold tabular">{f.number(result[k])}</p>
              </Card>
            ))}
          </div>
          {result.errors.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>{t("problems")}</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="flex flex-col gap-1 text-sm">
                  {result.errors.map((e, i) => (
                    <li key={i} className="flex gap-3">
                      <span className="w-16 text-subtle">{t("row", { n: e.row })}</span>
                      <span>{t(`problem.${e.problem}`)}</span>
                      <span className="text-muted" dir="ltr">
                        {e.value}
                      </span>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}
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
