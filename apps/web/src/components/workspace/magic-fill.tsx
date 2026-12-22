"use client";
import { AtSign, Globe, KeyRound, MapPin, PenLine, RotateCcw, Sparkles, Type, Undo2, WandSparkles } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { Button } from "@/components/ui/button";
import { FixHint } from "@/components/ui/fix-hint";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useFormat } from "@/lib/format";
import { api } from "@/lib/api";
import { errorCode } from "@/lib/errors";
import { inputKind, magicErrorFix, type MagicProduct, type MagicResult } from "@/lib/magic-fill";
import { cn } from "@/lib/utils";

const KIND_ICON = { maps: MapPin, social: AtSign, website: Globe, text: Type, empty: Sparkles } as const;

/** Classes for a field the magic fill just filled (teal tint until saved). */
export const FILLED = "border-accent bg-accent-soft ring-2 ring-[var(--ring)]/30";

/**
 * One box + one button: paste a Google Maps / website / Instagram link or type a few words, and the
 * parent gets suggested values to put in its form. Nothing is saved here.
 */
export function MagicFill({
  onResult,
  onUndo,
  applied,
  disabled,
  className,
}: {
  onResult: (r: MagicResult) => void;
  /** Shown after a fill: puts the form back as it was. */
  onUndo?: () => void;
  /** How many fields the parent filled from the last result (null = nothing applied yet). */
  applied: number | null;
  disabled?: boolean;
  className?: string;
}) {
  const t = useTranslations("magicFill");
  const te = useTranslations("errors");
  const locale = useLocale();
  const boxRef = React.useRef<HTMLDivElement>(null);
  const input = () => boxRef.current?.querySelector("input");
  const [value, setValue] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<MagicResult["notice"]>(null);
  const [tip, setTip] = React.useState<MagicResult["tip"]>(null);
  const kind = inputKind(value);
  const KindIcon = KIND_ICON[kind];

  async function go(e?: React.FormEvent) {
    e?.preventDefault();
    if (!value.trim() || busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    setTip(null);
    try {
      const r = await api<MagicResult>("/workspace/magic-fill", { method: "POST", body: { input: value.trim(), locale } });
      setNotice(r.notice);
      setTip(r.tip ?? null);
      onResult(r);
    } catch (err) {
      setError(errorCode(err));
    } finally {
      setBusy(false);
    }
  }

  const focusInput = (clear = false) => {
    if (clear) setValue("");
    setError(null);
    requestAnimationFrame(() => {
      input()?.focus();
      if (!clear) input()?.select();
    });
  };

  const fix = error ? magicErrorFix(error) : null;
  const errorText = error ? (t.has(`errors.${error}`) ? t(`errors.${error}`) : te.has(error) ? te(error) : te("generic")) : "";

  return (
    <section className={cn("rounded-2xl border border-accent/20 bg-accent-soft p-4 sm:p-5", className)} aria-labelledby="magic-fill-title">
      <div className="mb-3 flex items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-brand-gradient text-white shadow-sm">
          <WandSparkles className="size-4.5" aria-hidden />
        </span>
        <div className="min-w-0">
          <h2 id="magic-fill-title" className="text-sm font-semibold">
            {t("title")}
          </h2>
          <p className="text-xs text-muted">{t("hint")}</p>
        </div>
      </div>

      <form onSubmit={go} className="flex flex-col gap-2 sm:flex-row">
        <div ref={boxRef} className="relative min-w-0 flex-1">
          <KindIcon className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-accent" aria-hidden />
          <Input
            dir="auto"
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
              if (error) setError(null);
            }}
            placeholder={t("placeholder")}
            aria-label={t("title")}
            aria-invalid={!!error}
            maxLength={2000}
            disabled={disabled || busy}
            className="h-11 bg-surface-solid px-9"
            autoComplete="off"
          />
        </div>
        <Button type="submit" size="lg" className="h-11 shrink-0" loading={busy} disabled={disabled || !value.trim()}>
          {!busy && <Sparkles className="size-4" aria-hidden />}
          {t("go")}
        </Button>
      </form>

      <div aria-live="polite" className="empty:hidden mt-3 flex flex-col gap-2">
        {busy && (
          <div role="status" className="flex flex-col gap-2">
            <span className="text-xs text-muted">{t(`reading.${kind === "empty" ? "text" : kind}`)}</span>
            <Skeleton className="h-3.5 w-2/3 bg-surface-solid" />
            <Skeleton className="h-3.5 w-1/2 bg-surface-solid" />
            <Skeleton className="h-3.5 w-3/5 bg-surface-solid" />
          </div>
        )}
        {error && fix && (
          <FixHint
            tone="danger"
            compact
            action={t(`fix.${fix}`)}
            actionIcon={fix === "edit" ? PenLine : fix === "words" ? Type : RotateCcw}
            onAction={() => (fix === "retry" ? go() : focusInput(fix === "words"))}
          >
            {errorText}
          </FixHint>
        )}
        {!busy && applied !== null && !error && (
          <div role="status" className="flex flex-wrap items-center gap-2 text-xs">
            <Sparkles className="size-3.5 text-accent" aria-hidden />
            <span className="flex-1">{applied > 0 ? t("filled", { n: applied }) : t("nothingNew")}</span>
            {onUndo && applied > 0 && (
              <button type="button" onClick={onUndo} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 font-medium text-accent hover:bg-surface-solid">
                <Undo2 className="size-3.5" aria-hidden />
                {t("undo")}
              </button>
            )}
          </div>
        )}
        {!busy && tip && !error && (
          <FixHint tone="info" compact icon={Globe} action={t("pasteWebsite")} actionIcon={PenLine} onAction={() => focusInput(true)}>
            {t(`tip.${tip}`)}
          </FixHint>
        )}
        {!busy && notice && !tip && (
          <FixHint tone="info" compact href="/integrations" action={t("addKey")} actionIcon={KeyRound}>
            {t(`notice.${notice}`)}
          </FixHint>
        )}
      </div>
    </section>
  );
}

/** The products/services the fill found, each with a tick; ticked ones are saved with the form. */
export function MagicProducts({
  products,
  picked,
  onToggle,
}: {
  products: MagicProduct[];
  picked: ReadonlySet<number>;
  onToggle: (i: number) => void;
}) {
  const t = useTranslations("magicFill");
  const fmt = useFormat();
  if (!products.length) return null;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-sm font-semibold">
          <Sparkles className="size-4 text-accent" aria-hidden />
          {t("productsTitle")}
        </h3>
        <span className="text-xs text-subtle">{t("productsPicked", { n: picked.size, total: products.length })}</span>
      </div>
      <p className="text-xs text-muted">{t("productsHint")}</p>
      <ul className="flex flex-col divide-y divide-[var(--border)] rounded-xl border border-accent/30 bg-accent-soft/50">
        {products.map((p, i) => (
          <li key={`${p.name}-${i}`}>
            <label className="flex cursor-pointer items-start gap-3 px-3 py-2.5 text-sm">
              <input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-[var(--accent)]" checked={picked.has(i)} onChange={() => onToggle(i)} />
              <span className="min-w-0 flex-1">
                <span className="block font-medium">{p.name}</span>
                {p.description && <span className="block text-xs text-muted">{p.description}</span>}
              </span>
              <span className="shrink-0 text-xs text-muted tabular">{p.price_sar === null ? t("noPrice") : fmt.sar(p.price_sar)}</span>
            </label>
          </li>
        ))}
      </ul>
    </div>
  );
}
