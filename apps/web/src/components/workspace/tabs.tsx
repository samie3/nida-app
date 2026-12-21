"use client";
import { MessageSquareQuote, Package, PhoneForwarded, PhoneOff, Plus, Trash2, UsersRound } from "lucide-react";
import { useTranslations } from "next-intl";
import { PhoneInput } from "@/components/ui/phone-input";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Phone, useFormat } from "@/lib/format";
import { CrudList } from "./crud-list";

type Faq = { q: string; a: string };
type Product = { id: string; name: string; description: string; price_sar: string | null; offers: string; faqs: Faq[]; is_active: boolean };
type ProductForm = Omit<Product, "id" | "price_sar"> & { price_sar: string };

export function ProductsTab() {
  const t = useTranslations("workspace.products");
  const f = useFormat();
  return (
    <CrudList<Product, ProductForm>
      endpoint="/workspace/products"
      ns="workspace.products"
      icon={Package}
      empty={{ name: "", description: "", price_sar: "", offers: "", faqs: [], is_active: true }}
      toForm={(p) => ({ ...p, price_sar: p.price_sar ?? "" })}
      fromForm={(p) => ({
        ...p,
        price_sar: p.price_sar === "" ? null : p.price_sar,
        faqs: p.faqs.filter((x) => x.q.trim() && x.a.trim()),
      })}
      renderRow={(p) => (
        <div className="flex items-center gap-4">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent">
            <Package className="size-5" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium">{p.name}</p>
            <p className="truncate text-sm text-muted">{p.offers || p.description || t("noDescription")}</p>
          </div>
          <div className="flex flex-col items-end gap-1">
            <span className="text-sm font-semibold tabular">{f.sar(p.price_sar)}</span>
            {!p.is_active ? <Badge>{t("hidden")}</Badge> : p.faqs.length > 0 && <Badge tone="accent">{t("faqCount", { n: f.number(p.faqs.length) })}</Badge>}
          </div>
        </div>
      )}
      renderForm={(p, set) => (
        <>
          <Field label={t("name")} htmlFor="pr-name">
            <Input id="pr-name" required value={p.name} onChange={(e) => set({ name: e.target.value })} maxLength={200} autoFocus />
          </Field>
          <Field label={t("price")} htmlFor="pr-price" hint={t("priceHint")}>
            <div className="relative">
              <Input id="pr-price" type="number" inputMode="decimal" min={0} step="0.01" dir="ltr" className="pe-14" value={p.price_sar} onChange={(e) => set({ price_sar: e.target.value })} />
              <span className="pointer-events-none absolute inset-y-0 end-3 flex items-center text-sm text-subtle">SAR</span>
            </div>
          </Field>
          <Field label={t("description")} htmlFor="pr-desc">
            <Textarea id="pr-desc" value={p.description} onChange={(e) => set({ description: e.target.value })} maxLength={5000} />
          </Field>
          <Field label={t("offers")} htmlFor="pr-offers" hint={t("offersHint")}>
            <Input id="pr-offers" value={p.offers} onChange={(e) => set({ offers: e.target.value })} maxLength={2000} />
          </Field>
          <div className="flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium">{t("faqs")}</p>
              <Button type="button" variant="ghost" size="sm" onClick={() => set({ faqs: [...p.faqs, { q: "", a: "" }] })}>
                <Plus /> {t("addFaq")}
              </Button>
            </div>
            {p.faqs.length === 0 && <p className="rounded-xl bg-surface-muted p-3 text-sm text-muted">{t("faqHint")}</p>}
            {p.faqs.map((faq, i) => (
              <div key={i} className="flex flex-col gap-2 rounded-xl border border-border p-3">
                <div className="flex gap-2">
                  <Input placeholder={t("question")} value={faq.q} aria-label={t("question")} onChange={(e) => set({ faqs: p.faqs.map((x, j) => (j === i ? { ...x, q: e.target.value } : x)) })} />
                  <Button type="button" variant="ghost" size="icon" aria-label={t("removeFaq")} onClick={() => set({ faqs: p.faqs.filter((_, j) => j !== i) })}>
                    <Trash2 />
                  </Button>
                </div>
                <Textarea placeholder={t("answer")} aria-label={t("answer")} className="min-h-16" value={faq.a} onChange={(e) => set({ faqs: p.faqs.map((x, j) => (j === i ? { ...x, a: e.target.value } : x)) })} />
              </div>
            ))}
          </div>
          <label className="flex items-center justify-between gap-3 rounded-xl bg-surface-muted p-3">
            <span className="text-sm">{t("active")}</span>
            <Switch checked={p.is_active} onChange={(v) => set({ is_active: v })} label={t("active")} />
          </label>
        </>
      )}
    />
  );
}

type Instruction = { id: string; kind: "must_say" | "must_not_say" | "goal" | "general"; title: string; body: string; is_active: boolean };
const KIND_TONE = { must_say: "success", must_not_say: "danger", goal: "accent", general: "neutral" } as const;

export function InstructionsTab() {
  const t = useTranslations("workspace.instructions");
  return (
    <CrudList<Instruction, Omit<Instruction, "id">>
      endpoint="/workspace/instructions"
      ns="workspace.instructions"
      icon={MessageSquareQuote}
      empty={{ kind: "general", title: "", body: "", is_active: true }}
      toForm={(i) => ({ kind: i.kind, title: i.title, body: i.body, is_active: i.is_active })}
      fromForm={(x) => x}
      renderRow={(i) => (
        <div className="flex items-start gap-3">
          <Badge tone={KIND_TONE[i.kind]} className="mt-0.5 shrink-0">
            {t(`kinds.${i.kind}`)}
          </Badge>
          <div className="min-w-0 flex-1">
            {i.title && <p className="font-medium">{i.title}</p>}
            <p className="line-clamp-2 text-sm text-muted">{i.body}</p>
          </div>
          {!i.is_active && <Badge>{t("off")}</Badge>}
        </div>
      )}
      renderForm={(i, set) => (
        <>
          <Field label={t("kind")} htmlFor="in-kind">
            <Select id="in-kind" value={i.kind} onChange={(e) => set({ kind: e.target.value as Instruction["kind"] })}>
              {(["must_say", "must_not_say", "goal", "general"] as const).map((k) => (
                <option key={k} value={k}>
                  {t(`kinds.${k}`)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("titleField")} htmlFor="in-title">
            <Input id="in-title" value={i.title} onChange={(e) => set({ title: e.target.value })} maxLength={200} />
          </Field>
          <Field label={t("body")} htmlFor="in-body" hint={t(`examples.${i.kind}`)}>
            <Textarea id="in-body" required value={i.body} onChange={(e) => set({ body: e.target.value })} maxLength={5000} className="min-h-32" />
          </Field>
          <label className="flex items-center justify-between gap-3 rounded-xl bg-surface-muted p-3">
            <span className="text-sm">{t("active")}</span>
            <Switch checked={i.is_active} onChange={(v) => set({ is_active: v })} label={t("active")} />
          </label>
        </>
      )}
    />
  );
}

type Member = { id: string; name: string; title: string; phone: string; email: string; hours: { text?: string }; accepts_transfers: boolean };
type MemberForm = Omit<Member, "id" | "hours"> & { hoursText: string };

export function TeamTab() {
  const t = useTranslations("workspace.team");
  return (
    <CrudList<Member, MemberForm>
      endpoint="/workspace/team"
      ns="workspace.team"
      icon={UsersRound}
      empty={{ name: "", title: "", phone: "", email: "", hoursText: "", accepts_transfers: true }}
      toForm={(m) => ({ name: m.name, title: m.title, phone: m.phone, email: m.email, accepts_transfers: m.accepts_transfers, hoursText: m.hours?.text ?? "" })}
      fromForm={({ hoursText, ...m }) => ({ ...m, hours: hoursText ? { text: hoursText } : {} })}
      renderRow={(m) => (
        <div className="flex items-center gap-3">
          <div className="flex size-10 shrink-0 items-center justify-center rounded-full bg-accent-soft font-semibold text-accent">
            {m.name.slice(0, 1)}
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium">{m.name}</p>
            <p className="truncate text-sm text-muted">
              {m.title || "—"} · <Phone value={m.phone} />
            </p>
          </div>
          <Badge tone={m.accepts_transfers ? "success" : "neutral"} icon={m.accepts_transfers ? PhoneForwarded : PhoneOff}>{m.accepts_transfers ? t("takesTransfers") : t("noTransfers")}</Badge>
        </div>
      )}
      renderForm={(m, set) => (
        <>
          <Field label={t("name")} htmlFor="tm-name">
            <Input id="tm-name" required value={m.name} onChange={(e) => set({ name: e.target.value })} autoFocus />
          </Field>
          <Field label={t("role")} htmlFor="tm-title" hint={t("roleHint")}>
            <Input id="tm-title" value={m.title} onChange={(e) => set({ title: e.target.value })} />
          </Field>
          <Field label={t("phone")} htmlFor="tm-phone" hint={t("phoneHint")}>
            <PhoneInput id="tm-phone" value={m.phone} onChange={(v) => set({ phone: v })} />
          </Field>
          <Field label={t("email")} htmlFor="tm-email">
            <Input id="tm-email" dir="ltr" type="email" value={m.email} onChange={(e) => set({ email: e.target.value })} />
          </Field>
          <Field label={t("hours")} htmlFor="tm-hours" hint={t("hoursHint")}>
            <Input id="tm-hours" value={m.hoursText} onChange={(e) => set({ hoursText: e.target.value })} />
          </Field>
          <label className="flex items-center justify-between gap-3 rounded-xl bg-surface-muted p-3">
            <span className="text-sm">{t("transfers")}</span>
            <Switch checked={m.accepts_transfers} onChange={(v) => set({ accepts_transfers: v })} label={t("transfers")} />
          </label>
        </>
      )}
    />
  );
}
