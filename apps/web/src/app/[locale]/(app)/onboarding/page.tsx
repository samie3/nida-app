"use client";
import { ArrowLeft, ArrowRight, Check, ListChecks, Package } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { SECTOR_ICONS } from "@/components/site/sectors";
import { useCan, useMe } from "@/components/shell/me-context";
import { LocaleSwitch, ThemeSwitch } from "@/components/shell/preferences";
import { PhoneInput } from "@/components/ui/phone-input";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, Input, Textarea } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";
import { useFormat } from "@/lib/format";
import { applyMagic, productsToSave, type MagicHours, type MagicProduct, type MagicResult } from "@/lib/magic-fill";
import { FILLED, MagicFill, MagicProducts } from "@/components/workspace/magic-fill";
import { cn } from "@/lib/utils";

type State = {
  step: string;
  sector: string;
  completed: boolean;
  sectors: { key: string; name: string }[];
  business: { name: string; phone: string; website: string; city: string; description: string };
  services: { id: string; name: string; price_sar: number | null; faqs: number }[];
  instructions: { id: string; kind: string; title: string }[];
};
type Step = 1 | 2 | 3;
const stepFrom = (s: State): Step => (s.step === "review" || s.step === "done" ? 3 : s.step === "business" ? 2 : 1);

/** Full-page reload into the dashboard so the shell re-reads "needs onboarding". */
const goHome = (locale: string) => window.location.replace(`/${locale}`);

export default function OnboardingPage() {
  const t = useTranslations("onboarding");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const locale = useLocale();
  const me = useMe();
  const canEdit = useCan("admin");
  const toast = useToast();
  const fmt = useFormat();
  const [state, setState] = React.useState<State | null>(null);
  const [step, setStep] = React.useState<Step>(1);
  const [failed, setFailed] = React.useState(false);
  const [busy, setBusy] = React.useState<string | null>(null);
  const tm = useTranslations("magicFill");
  const tp = useTranslations("workspace.profile");
  // Magic fill (step 2): values put into the form (remounted with `formKey`), extras saved on "Next".
  const formRef = React.useRef<HTMLFormElement>(null);
  const [formKey, setFormKey] = React.useState(0);
  const [prefill, setPrefill] = React.useState<Partial<State["business"]> | null>(null);
  const [extras, setExtras] = React.useState<{ tone: string; hours: MagicHours; locations: string[] } | null>(null);
  const [filled, setFilled] = React.useState<Set<string>>(new Set());
  const [applied, setApplied] = React.useState<number | null>(null);
  const [products, setProducts] = React.useState<MagicProduct[]>([]);
  const [picked, setPicked] = React.useState<Set<number>>(new Set());
  const hl = (k: string) => (filled.has(k) ? FILLED : undefined);

  const onMagic = (r: MagicResult) => {
    const cur = Object.fromEntries(new FormData(formRef.current ?? undefined)) as Record<string, string>;
    const base = { name: cur.name ?? "", phone: cur.phone ?? "", website: cur.website ?? "", description: cur.description ?? "", city: cur.city ?? "" };
    const { next, changed } = applyMagic({ name: base.name, phone: base.phone, website: base.website, description: base.description }, r.fields);
    const city = r.fields.locations[0] ?? "";
    const cityChanged = !!city && city !== base.city;
    setPrefill({ ...base, ...next, description: (next.description ?? "").slice(0, 2000), city: cityChanged ? city : base.city });
    setExtras({ tone: r.fields.tone, hours: r.fields.hours, locations: r.fields.locations });
    const all = new Set<string>([...changed, ...(cityChanged ? ["city"] : [])]);
    setFilled(all);
    setProducts(r.products);
    setPicked(new Set(r.products.map((_, i) => i)));
    const extraCount = (r.fields.tone ? 1 : 0) + (Object.keys(r.fields.hours).length ? 1 : 0);
    setApplied(all.size + extraCount + r.products.length);
    setFormKey((k) => k + 1);
  };
  const undoMagic = () => {
    setPrefill(null);
    setExtras(null);
    setFilled(new Set());
    setProducts([]);
    setPicked(new Set());
    setApplied(null);
    setFormKey((k) => k + 1);
  };
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;
  const Next = locale === "ar" ? ArrowLeft : ArrowRight;

  const load = React.useCallback(() => {
    setFailed(false);
    api<State>("/onboarding")
      .then((s) => {
        setState(s);
        setStep(stepFrom(s));
      })
      .catch(() => setFailed(true));
  }, []);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- initial load
  React.useEffect(load, [load]);

  const run = async (key: string, fn: () => Promise<State>, next?: Step) => {
    setBusy(key);
    try {
      const s = await fn();
      setState(s);
      if (next) setStep(next);
    } catch (e) {
      const code = e instanceof ApiError ? e.detail : "generic";
      toast(te.has(code) ? te(code) : te("generic"), "error");
    } finally {
      setBusy(null);
    }
  };

  const chooseSector = (key: string) =>
    run(key, () => api<State>("/onboarding/sector", { method: "POST", body: { sector: key } }), 2);

  const saveBusiness = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f: Record<string, unknown> = Object.fromEntries(new FormData(e.currentTarget));
    if (extras) {
      if (extras.tone) f.tone = extras.tone;
      if (Object.keys(extras.hours).length) f.hours = extras.hours;
      if (extras.locations.length) f.locations = extras.locations;
    }
    const items = productsToSave(products, picked);
    run(
      "business",
      async () => {
        if (items.length) await api("/workspace/products/bulk", { method: "POST", body: { items } });
        return api<State>("/onboarding/business", { method: "PUT", body: f });
      },
      3,
    );
  };

  const finish = async () => {
    setBusy("finish");
    try {
      await api("/onboarding/complete", { method: "POST" });
      goHome(locale);
    } catch {
      toast(te("generic"), "error");
      setBusy(null);
    }
  };

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="mx-auto flex w-full max-w-4xl items-center justify-between gap-3 px-5 py-4">
        <div className="flex items-center gap-2.5">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/icon.svg" alt="" className="size-8 rounded-[10px] shadow-sm" />
          <span className="text-[15px] font-semibold tracking-tight">{tc("appName")}</span>
        </div>
        <div className="flex items-center gap-2">
          <LocaleSwitch />
          <ThemeSwitch className="hidden w-28 sm:flex" />
          <button onClick={() => goHome(locale)} className="rounded-xl px-3 py-2 text-sm text-muted transition hover:bg-surface-muted hover:text-fg">
            {t("skip")}
          </button>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-8 px-5 pb-16 pt-4">
        <div className="flex flex-col gap-4 animate-slide-up">
          <p className="text-sm font-medium text-accent">{t("step", { n: fmt.number(step) })}</p>
          <div className="flex gap-2" aria-hidden>
            {[1, 2, 3].map((i) => (
              <span key={i} className={cn("h-1.5 flex-1 rounded-full transition-colors duration-500", i <= step ? "bg-accent" : "bg-surface-muted")} />
            ))}
          </div>
          <h1 className="text-balance text-3xl font-semibold tracking-tight sm:text-4xl">
            {step === 1 ? t("sectorTitle") : step === 2 ? t("businessTitle") : t("reviewTitle")}
          </h1>
          <p className="max-w-2xl text-muted sm:text-lg">
            {step === 1 ? t("sectorBody") : step === 2 ? t("businessBody") : t("reviewBody")}
          </p>
        </div>

        {!canEdit && <Card className="p-6 text-center text-muted">{t("noAccess")}</Card>}

        {failed ? (
          <Card className="flex flex-col items-center gap-3 p-10 text-center">
            <p className="font-semibold">{tc("errorGeneric")}</p>
            <Button variant="secondary" onClick={load}>
              {tc("retry")}
            </Button>
          </Card>
        ) : !state ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" aria-busy aria-label={tc("loading")}>
            {Array.from({ length: 8 }).map((_, i) => (
              <Skeleton key={i} className="h-32 rounded-3xl" />
            ))}
          </div>
        ) : step === 1 ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" role="radiogroup" aria-label={t("sectorTitle")}>
            {state.sectors.map((s) => {
              const Icon = SECTOR_ICONS[s.key] ?? Package;
              const selected = state.sector === s.key;
              return (
                <button
                  key={s.key}
                  role="radio"
                  aria-checked={selected}
                  disabled={!canEdit || busy !== null}
                  onClick={() => chooseSector(s.key)}
                  className={cn(
                    "material group relative flex flex-col items-start gap-4 rounded-3xl p-5 text-start shadow-card transition-all hover:-translate-y-0.5 disabled:opacity-60",
                    selected ? "ring-2 ring-accent" : "hover:ring-2 hover:ring-accent/30",
                  )}
                >
                  <div className="flex size-12 items-center justify-center rounded-2xl bg-accent-soft text-accent transition group-hover:bg-brand-gradient group-hover:text-white">
                    <Icon className="size-6" aria-hidden />
                  </div>
                  <span className="font-semibold">{s.name}</span>
                  {selected && <Check className="absolute end-4 top-4 size-5 text-accent" aria-hidden />}
                  {busy === s.key && <span className="absolute inset-0 animate-pulse rounded-3xl bg-accent-soft" aria-hidden />}
                </button>
              );
            })}
          </div>
        ) : step === 2 ? (
          <Card className="flex flex-col gap-6 p-6 sm:p-8 animate-slide-up">
            {canEdit && <MagicFill onResult={onMagic} onUndo={undoMagic} applied={applied} />}
            <form key={formKey} ref={formRef} onSubmit={saveBusiness} className="grid gap-5 sm:grid-cols-2">
              <Field label={t("name")} htmlFor="ob-name" className="sm:col-span-2">
                <Input id="ob-name" name="name" required maxLength={200} className={hl("name")} defaultValue={prefill?.name ?? (state.business.name || me.org.name)} />
              </Field>
              <Field label={t("phone")} htmlFor="ob-phone">
                <PhoneInput id="ob-phone" name="phone" placeholder="05xxxxxxxx" maxLength={32} className={hl("phone")} defaultValue={prefill?.phone ?? state.business.phone} />
              </Field>
              <Field label={t("city")} htmlFor="ob-city">
                <Input id="ob-city" name="city" maxLength={120} className={hl("city")} defaultValue={prefill?.city ?? state.business.city} />
              </Field>
              <Field label={t("website")} htmlFor="ob-web" className="sm:col-span-2">
                <Input id="ob-web" name="website" dir="ltr" inputMode="url" placeholder="https://" maxLength={300} className={hl("website")} defaultValue={prefill?.website ?? state.business.website} />
              </Field>
              <Field label={t("description")} htmlFor="ob-desc" hint={t("descriptionHint")} className="sm:col-span-2">
                <Textarea id="ob-desc" name="description" rows={4} maxLength={2000} className={hl("description")} defaultValue={prefill?.description ?? state.business.description} />
              </Field>
              {extras && (extras.tone || Object.keys(extras.hours).length > 0 || extras.locations.length > 1) && (
                <div className="flex flex-col gap-2 rounded-xl border border-accent/30 bg-accent-soft/50 p-3 text-sm sm:col-span-2">
                  <span className="text-xs font-medium text-muted">{tm("alsoFound")}</span>
                  {extras.tone && (
                    <p>
                      <span className="text-muted">{tp("tone")}: </span>
                      {extras.tone}
                    </p>
                  )}
                  {Object.keys(extras.hours).length > 0 && (
                    <p>
                      <span className="text-muted">{tp("hours")}: </span>
                      {Object.entries(extras.hours)
                        .map(([d, v]) => `${tp(`days.${d}`)} ${v ? `\u2068${v[0]}–${v[1]}\u2069` : tp("closed")}`)
                        .join(locale === "ar" ? "، " : ", ")}
                    </p>
                  )}
                  {extras.locations.length > 1 && (
                    <p>
                      <span className="text-muted">{tp("locations")}: </span>
                      {extras.locations.join(locale === "ar" ? "، " : ", ")}
                    </p>
                  )}
                </div>
              )}
              {products.length > 0 && (
                <div className="sm:col-span-2">
                  <MagicProducts
                    products={products}
                    picked={picked}
                    onToggle={(i) =>
                      setPicked((p) => {
                        const n = new Set(p);
                        if (n.has(i)) n.delete(i);
                        else n.add(i);
                        return n;
                      })
                    }
                  />
                </div>
              )}
              <div className="flex flex-col-reverse gap-3 sm:col-span-2 sm:flex-row sm:justify-between">
                <Button type="button" variant="ghost" onClick={() => setStep(1)}>
                  <Back className="size-4" />
                  {t("back")}
                </Button>
                <Button type="submit" size="lg" loading={busy === "business"} disabled={!canEdit}>
                  {t("next")}
                  <Next className="size-4" />
                </Button>
              </div>
            </form>
          </Card>
        ) : (
          <div className="flex flex-col gap-5 animate-slide-up">
            <div className="grid gap-4 md:grid-cols-2">
              <Card className="p-6">
                <h2 className="mb-4 flex items-center gap-2 font-semibold">
                  <Package className="size-4 text-accent" aria-hidden />
                  {t("services")}
                </h2>
                {state.services.length === 0 && <p className="text-sm text-muted">{t("emptyList")}</p>}
                <ul className="flex flex-col divide-y divide-border">
                  {state.services.map((s) => (
                    <li key={s.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{s.name}</span>
                        <span className="text-xs text-subtle">{t("faqs", { n: s.faqs })}</span>
                      </span>
                      <span className="shrink-0 text-muted tabular">{s.price_sar === null ? t("priceOnRequest") : fmt.sar(s.price_sar)}</span>
                    </li>
                  ))}
                </ul>
              </Card>
              <Card className="p-6">
                <h2 className="mb-4 flex items-center gap-2 font-semibold">
                  <ListChecks className="size-4 text-accent" aria-hidden />
                  {t("instructions")}
                </h2>
                {state.instructions.length === 0 && <p className="text-sm text-muted">{t("emptyList")}</p>}
                <ul className="flex flex-col gap-2.5">
                  {state.instructions.map((i) => (
                    <li key={i.id} className="flex items-start gap-3 text-sm">
                      <span className="mt-0.5 shrink-0 rounded-md bg-surface-muted px-1.5 py-0.5 text-[11px] text-muted">
                        {t.has(`kinds.${i.kind}`) ? t(`kinds.${i.kind}`) : i.kind}
                      </span>
                      <span>{i.title}</span>
                    </li>
                  ))}
                </ul>
              </Card>
            </div>
            <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex gap-2">
                <Button variant="ghost" onClick={() => setStep(2)}>
                  <Back className="size-4" />
                  {t("back")}
                </Button>
                <Link href="/workspace" className={buttonVariants({ variant: "ghost" })}>
                  {t("editLater")}
                </Link>
              </div>
              <Button size="lg" onClick={finish} loading={busy === "finish"} disabled={!canEdit}>
                {t("finish")}
                <Next className="size-4" />
              </Button>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
