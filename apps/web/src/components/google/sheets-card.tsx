"use client";
import { AlertTriangle, CheckCircle2, Link2, Package, RefreshCw, Sheet as SheetIcon, Unlink, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import type { SheetLink } from "./types";

type Kind = SheetLink["kind"];
type SheetPreview = {
  spreadsheet_id: string;
  title: string;
  sheets: string[];
  sheet_name: string;
  headers: string[];
  sample: string[][];
  row_count: number;
  mapping: Record<string, string>;
  fields: string[];
};

const INTERVALS = [15, 30, 60, 180, 360, 720, 1440];

/** The label of a mapping target: lead fields reuse the import screen's names. */
function useFieldLabel() {
  const tl = useTranslations("import.fields");
  const tp = useTranslations("google.sheets.productFields");
  return (kind: Kind, field: string) => (kind === "products" ? tp(field) : tl(field));
}

function useEvery() {
  const t = useTranslations("google.sheets");
  const f = useFormat();
  return (m: number) => (m < 60 ? t("everyMinutes", { n: f.number(m) }) : t("everyHours", { n: m / 60 }));
}

function LinkSheet({ open, onClose, onLinked }: { open: boolean; onClose: () => void; onLinked: () => void }) {
  const t = useTranslations("google.sheets");
  const tc = useTranslations("common");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const label = useFieldLabel();
  const every = useEvery();
  const [url, setUrl] = React.useState("");
  const [kind, setKind] = React.useState<Kind>("products");
  const [preview, setPreview] = React.useState<SheetPreview | null>(null);
  const [mapping, setMapping] = React.useState<Record<string, string>>({});
  const [auto, setAuto] = React.useState(true);
  const [interval, setIntervalMin] = React.useState(60);
  const [tag, setTag] = React.useState("");
  const [busy, setBusy] = React.useState<"read" | "link" | null>(null);
  const [err, setErr] = React.useState<string | null>(null);

  async function read(sheetName = "") {
    setBusy("read");
    setErr(null);
    try {
      const p = await api<SheetPreview>("/google/sheets/preview", { method: "POST", body: { url: url.trim(), sheet_name: sheetName, kind } });
      setPreview(p);
      setMapping(p.mapping);
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function link() {
    if (!preview) return;
    setBusy("link");
    try {
      const r = await api<SheetLink>("/google/sheets", {
        method: "POST",
        body: { url: url.trim(), sheet_name: preview.sheet_name, kind, mapping, auto_sync: auto, interval_minutes: interval, tag: tag.trim() },
      });
      if (r.last_status === "error") toast(errorText(new ApiError(0, r.last_error ?? "error")), "error");
      else toast(t("linked"));
      onLinked();
      onClose();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  }

  const values = Object.values(mapping);
  const ready = kind === "products" ? values.includes("name") : values.includes("phone") || values.includes("email");

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={t("addTitle")}
      description={t("body")}
      closeLabel={tc("close")}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {tc("cancel")}
          </Button>
          {preview ? (
            <Button onClick={link} loading={busy === "link"} disabled={!ready}>
              <Link2 /> {t("link")}
            </Button>
          ) : (
            <Button onClick={() => read()} loading={busy === "read"} disabled={url.trim().length < 10}>
              {t("check")}
            </Button>
          )}
        </>
      }
    >
      <div className="flex flex-col gap-5">
        <Field label={t("url")} hint={t("urlHint")} error={err ?? undefined} htmlFor="gs-url">
          <Input
            id="gs-url"
            dir="ltr"
            inputMode="url"
            placeholder="https://docs.google.com/spreadsheets/d/…"
            value={url}
            onChange={(e) => {
              setUrl(e.target.value);
              setPreview(null);
            }}
          />
        </Field>
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-sm font-medium">{t("kind")}</legend>
          <div className="grid gap-2">
            {(["products", "leads"] as const).map((k) => {
              const Icon = k === "products" ? Package : Users;
              return (
                <label
                  key={k}
                  className={cn(
                    "flex cursor-pointer items-start gap-3 rounded-2xl border p-3.5 transition-colors",
                    kind === k ? "border-accent bg-accent-soft/50" : "border-border hover:bg-surface-muted",
                  )}
                >
                  <input
                    type="radio"
                    name="gs-kind"
                    className="mt-1 size-4 accent-[var(--accent)]"
                    checked={kind === k}
                    onChange={() => {
                      setKind(k);
                      setPreview(null);
                    }}
                  />
                  <Icon className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />
                  <span className="flex flex-col gap-0.5">
                    <span className="text-sm font-medium">{t(`kinds.${k}`)}</span>
                    <span className="text-xs leading-relaxed text-muted">{t(`kindHints.${k}`)}</span>
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>

        {preview && (
          <div className="flex flex-col gap-4 animate-fade-in">
            <div className="flex items-center gap-3 rounded-2xl bg-surface-muted p-3">
              <SheetIcon className="size-5 shrink-0 text-success" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium" dir="auto">
                  {preview.title}
                </p>
                <p className="text-xs text-subtle">{t("rows", { n: f.number(preview.row_count) })}</p>
              </div>
            </div>
            {preview.sheets.length > 1 && (
              <Field label={t("tab")} htmlFor="gs-tab">
                <Select id="gs-tab" value={preview.sheet_name} onChange={(e) => read(e.target.value)} disabled={busy === "read"}>
                  {preview.sheets.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </Select>
              </Field>
            )}
            <div>
              <p className="mb-2 text-sm font-medium">{t("columns")}</p>
              <ul className="flex flex-col divide-y divide-[var(--border)] rounded-2xl border border-border">
                {preview.headers.map((h, i) => {
                  const samples = preview.sample.map((r) => r[i]).filter(Boolean).slice(0, 2);
                  const on = mapping[h] && mapping[h] !== "ignore";
                  return (
                    <li key={h} className="grid gap-2 px-3 py-2.5 sm:grid-cols-[1fr_180px] sm:items-center">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium" dir="auto">
                          {h}
                        </p>
                        <p className="truncate text-xs text-subtle" dir="auto">
                          {samples.join(" · ") || "—"}
                        </p>
                      </div>
                      <Select
                        value={mapping[h] ?? "ignore"}
                        onChange={(e) => setMapping({ ...mapping, [h]: e.target.value })}
                        aria-label={h}
                        className={cn(on && "border-accent/40 bg-accent-soft/40")}
                      >
                        {preview.fields.map((fld) => (
                          <option key={fld} value={fld}>
                            {label(kind, fld)}
                          </option>
                        ))}
                      </Select>
                    </li>
                  );
                })}
              </ul>
            </div>
            {!ready && (
              <p className="flex items-start gap-2 rounded-2xl bg-danger-soft p-3 text-sm text-danger" role="alert">
                <AlertTriangle className="mt-0.5 size-4 shrink-0" />
                {kind === "products" ? t("needName") : t("needKey")}
              </p>
            )}
            {kind === "leads" && (
              <Field label={t("tag")} htmlFor="gs-tag">
                <Input id="gs-tag" value={tag} maxLength={64} onChange={(e) => setTag(e.target.value)} dir="auto" />
              </Field>
            )}
            <div className="flex flex-col gap-3 rounded-2xl bg-surface-muted p-3">
              <div className="flex items-center justify-between gap-3">
                <span className="text-sm font-medium">{t("auto")}</span>
                <Switch checked={auto} onChange={setAuto} label={t("auto")} />
              </div>
              {auto && (
                <Field label={t("every")} htmlFor="gs-every">
                  <Select id="gs-every" value={interval} onChange={(e) => setIntervalMin(Number(e.target.value))}>
                    {INTERVALS.map((m) => (
                      <option key={m} value={m}>
                        {every(m)}
                      </option>
                    ))}
                  </Select>
                </Field>
              )}
            </div>
          </div>
        )}
      </div>
    </Sheet>
  );
}

function SheetRow({ link, onChange }: { link: SheetLink; onChange: () => void }) {
  const t = useTranslations("google.sheets");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const every = useEvery();
  const canAdmin = useCan("admin");
  const canEdit = useCan("agent");
  const [busy, setBusy] = React.useState(false);
  const s = link.last_stats ?? {};
  const n = (k: string) => f.number(Number(s[k] ?? 0));
  const Icon = link.kind === "products" ? Package : Users;

  async function sync() {
    setBusy(true);
    try {
      const r = await api<SheetLink>(`/google/sheets/${link.id}/sync`, { method: "POST" });
      if (r.last_status === "error") toast(errorText(new ApiError(0, r.last_error ?? "error")), "error");
      else toast(t("synced"));
      onChange();
    } catch (e) {
      toast(errorText(e), "error");
      onChange();
    } finally {
      setBusy(false);
    }
  }

  async function toggle(v: boolean) {
    try {
      await api(`/google/sheets/${link.id}`, { method: "PATCH", body: { auto_sync: v } });
      onChange();
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  return (
    <li className="flex flex-col gap-3 rounded-2xl bg-surface-muted p-3.5">
      <div className="flex items-start gap-3">
        <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-solid shadow-sm">
          <Icon className="size-4 text-accent" />
        </div>
        <div className="min-w-0 flex-1">
          <a
            href={`https://docs.google.com/spreadsheets/d/${link.spreadsheet_id}`}
            target="_blank"
            rel="noreferrer noopener"
            className="block truncate text-sm font-medium hover:underline"
            dir="auto"
          >
            {link.title}
            {link.sheet_name && <span className="text-subtle"> · {link.sheet_name}</span>}
          </a>
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-subtle">
            <Badge tone="neutral" className="px-2 py-0">
              {t(`kinds.${link.kind}`)}
            </Badge>
            {link.last_status === "ok" && <CheckCircle2 className="size-3.5 text-success" aria-hidden />}
            <span>{link.last_synced_at ? t("lastSync", { when: f.ago(link.last_synced_at) }) : t("never")}</span>
            {link.last_status === "ok" && (
              <span>
                ·{" "}
                {link.kind === "products"
                  ? t("statsProducts", { created: n("created"), updated: n("updated"), deactivated: n("deactivated") })
                  : t("statsLeads", { created: n("created"), updated: n("updated") })}
              </span>
            )}
          </p>
        </div>
      </div>
      {link.last_status === "error" && (
        <p className="flex items-start gap-2 rounded-xl bg-danger-soft px-3 py-2 text-xs text-danger" role="alert">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" /> {errorText(new ApiError(0, link.last_error ?? "error"))}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {canEdit && (
          <Button size="sm" variant="secondary" onClick={sync} loading={busy}>
            <RefreshCw /> {t("syncNow")}
          </Button>
        )}
        <label className="flex items-center gap-2 text-xs text-muted">
          <Switch checked={link.auto_sync} onChange={toggle} label={t("auto")} disabled={!canAdmin} />
          {link.auto_sync ? every(link.interval_minutes) : t("autoOff")}
        </label>
        {canAdmin && (
          <ConfirmButton
            size="sm"
            className="ms-auto"
            onConfirm={async () => {
              try {
                await api(`/google/sheets/${link.id}`, { method: "DELETE" });
                toast(t("unlinked"));
                onChange();
              } catch (e) {
                toast(errorText(e), "error");
              }
            }}
          >
            <Unlink /> {t("unlink")}
          </ConfirmButton>
        )}
      </div>
    </li>
  );
}

export function SheetsCard() {
  const t = useTranslations("google.sheets");
  const canAdmin = useCan("admin");
  const sheets = useApi<SheetLink[]>("/google/sheets");
  const [adding, setAdding] = React.useState(false);
  const list = sheets.data ?? [];

  return (
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <CardTitle className="flex items-center gap-2">
              <SheetIcon className="size-4 text-accent" /> {t("title")}
            </CardTitle>
            <CardDescription>{t("body")}</CardDescription>
          </div>
          {canAdmin && list.length > 0 && (
            <Button size="sm" onClick={() => setAdding(true)}>
              <Link2 /> {t("add")}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent>
        {sheets.loading && !sheets.data ? (
          <SkeletonRows rows={2} />
        ) : sheets.error && !sheets.data ? (
          <EmptyState icon={AlertTriangle} title={t("loadError")} action={<Button size="sm" onClick={sheets.reload}>{t("retry")}</Button>} className="py-8" />
        ) : list.length === 0 ? (
          <EmptyState
            icon={SheetIcon}
            title={t("empty")}
            description={t("emptyBody")}
            className="py-8"
            action={
              canAdmin ? (
                <Button size="sm" onClick={() => setAdding(true)}>
                  <Link2 /> {t("add")}
                </Button>
              ) : undefined
            }
          />
        ) : (
          <ul className="flex flex-col gap-2">
            {list.map((l) => (
              <SheetRow key={l.id} link={l} onChange={sheets.reload} />
            ))}
          </ul>
        )}
      </CardContent>
      {adding && <LinkSheet open={adding} onClose={() => setAdding(false)} onLinked={sheets.reload} />}
    </Card>
  );
}
