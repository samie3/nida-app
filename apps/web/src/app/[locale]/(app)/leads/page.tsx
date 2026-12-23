"use client";
import { Ban, ChevronLeft, ChevronRight, KanbanSquare, List, Plus, Search, ShieldCheck, Upload, Users, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { type ContactPage, type Stage, type Tag, stageTone, stageLabel } from "@/components/leads/types";
import { useCan } from "@/components/shell/me-context";
import { PhoneInput } from "@/components/ui/phone-input";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { FixHint, useOpenParam } from "@/components/ui/fix-hint";
import { Field, Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link, useRouter } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

const PAGE_SIZE = 25;

export default function LeadsPage() {
  return (
    <React.Suspense>
      <LeadsInner />
    </React.Suspense>
  );
}

function LeadsInner() {
  const t = useTranslations("leads");
  const tc = useTranslations("common");
  const tb = useTranslations("crm.board");
  const te = useTranslations("errors");
  const f = useFormat();
  const locale = useLocale();
  const router = useRouter();
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();

  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [stage, setStage] = React.useState("");
  const [tag, setTag] = React.useState("");
  // Deep links from hints: /leads?consent=false, /leads?no_phone=1, /leads?open=add
  const search = useSearchParams();
  const [consent, setConsent] = React.useState(() => (["true", "false"].includes(search.get("consent") ?? "") ? (search.get("consent") as string) : ""));
  const [noPhone, setNoPhone] = React.useState(() => search.get("no_phone") === "1");
  const [page, setPage] = React.useState(1);
  const [adding, setAdding] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [dupId, setDupId] = React.useState<string | null>(null);
  useOpenParam((what) => what === "add" && canEdit && setAdding(true));

  React.useEffect(() => {
    const id = setTimeout(() => {
      setDebounced(q);
      setPage(1);
    }, 250);
    return () => clearTimeout(id);
  }, [q]);

  const params = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
  if (debounced) params.set("q", debounced);
  if (stage) params.set("stage_id", stage);
  if (tag) params.set("tag_id", tag);
  if (consent) params.set("consent", consent);
  if (noPhone) params.set("has_phone", "false");
  const { data, loading } = useApi<ContactPage>(`/contacts?${params}`);
  const stages = useApi<Stage[]>("/pipeline/stages").data ?? [];
  const tags = useApi<Tag[]>("/tags").data ?? [];
  const stageById = Object.fromEntries(stages.map((s) => [s.id, s]));
  const filtered = Boolean(debounced || stage || tag || consent || noPhone);
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  const Prev = locale === "ar" ? ChevronRight : ChevronLeft;
  const Next = locale === "ar" ? ChevronLeft : ChevronRight;

  async function addLead(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    if (!String(form.get("phone") ?? "").trim() && !String(form.get("email") ?? "").trim()) {
      const phone = e.currentTarget.querySelector<HTMLInputElement>("#ld-phone");
      phone?.setAttribute("aria-invalid", "true");
      phone?.focus();
      toast(te("phone_or_email_required"), "error");
      return;
    }
    setSaving(true);
    try {
      const created = await api<{ id: string }>("/contacts", {
        method: "POST",
        body: {
          full_name: form.get("full_name"),
          phone: form.get("phone") || null,
          email: form.get("email") || null,
          city: form.get("city") || "",
        },
      });
      toast(t("added"));
      router.push(`/leads/${created.id}`);
    } catch (err) {
      const id = err instanceof ApiError && err.status === 409 ? (err.body as { detail?: { id?: string } } | null)?.detail?.id : undefined;
      if (id) setDupId(id);
      else if (err instanceof ApiError && err.status === 409) toast(t("duplicate"), "error");
      else toast(errorText(err), "error");
    } finally {
      setSaving(false);
    }
  }

  // An empty, unfiltered list has one primary action: the empty state's Add button.
  const emptyList = !!data && !data.items.length && !filtered;

  return (
    <>
      <PageHeader
        title={t("title")}
        description={data ? t("count", { n: f.number(data.total) }) : t("subtitle")}
        actions={
          <>
            <div className="material inline-flex rounded-xl p-1" role="group" aria-label={tb("view")}>
              <span className="flex size-8 items-center justify-center rounded-lg bg-surface-solid shadow-sm" aria-current="page" aria-label={tb("list")} data-tip={tb("list")}>
                <List className="size-4" />
              </span>
              <Link href="/pipeline" className="flex size-8 items-center justify-center rounded-lg text-muted hover:text-fg" aria-label={tb("board")} data-tip={tb("board")}>
                <KanbanSquare className="size-4" />
              </Link>
            </div>
            {canEdit && !emptyList && (
              <Button onClick={() => setAdding(true)}>
                <Plus /> {t("add")}
              </Button>
            )}
          </>
        }
      />

      <Card className="mb-4 flex flex-col gap-3 p-3 sm:flex-row sm:items-center">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute inset-y-0 start-3 my-auto size-4 text-subtle" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} aria-label={tc("search")} className="ps-9" />
        </div>
        <div className="grid grid-cols-3 gap-2 sm:flex">
          <Select value={stage} onChange={(e) => (setStage(e.target.value), setPage(1))} aria-label={t("stage")} className="sm:w-40">
            <option value="">{t("allStages")}</option>
            {stages.map((s) => (
              <option key={s.id} value={s.id}>
                {stageLabel(s, locale)}
              </option>
            ))}
          </Select>
          <Select value={tag} onChange={(e) => (setTag(e.target.value), setPage(1))} aria-label={t("tag")} className="sm:w-36">
            <option value="">{t("allTags")}</option>
            {tags.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </Select>
          <Select value={consent} onChange={(e) => (setConsent(e.target.value), setPage(1))} aria-label={t("consent")} className="sm:w-40">
            <option value="">{t("anyConsent")}</option>
            <option value="true">{t("withConsent")}</option>
            <option value="false">{t("withoutConsent")}</option>
          </Select>
        </div>
        {noPhone && (
          <Badge tone="warning" className="self-start sm:self-auto">
            {t("noPhoneFilter")}
          </Badge>
        )}
        {filtered && (
          <Button variant="ghost" size="sm" onClick={() => (setQ(""), setStage(""), setTag(""), setConsent(""), setNoPhone(false), setPage(1))}>
            <X /> {t("clear")}
          </Button>
        )}
      </Card>

      <Card className="overflow-hidden">
        {loading && !data ? (
          <div className="flex flex-col gap-0 divide-y divide-[var(--border)]">
            {Array.from({ length: 8 }).map((_, i) => (
              <div key={i} className="flex items-center gap-4 px-5 py-4">
                <Skeleton className="size-9 rounded-full" />
                <Skeleton className="h-4 w-40" />
                <Skeleton className="ms-auto h-4 w-28" />
              </div>
            ))}
          </div>
        ) : !data?.items.length ? (
          filtered ? (
            <EmptyState icon={Search} title={t("noMatchTitle")} description={t("noMatchBody")} />
          ) : (
            <EmptyState
              icon={Users}
              title={t("emptyTitle")}
              description={t("emptyBody")}
              action={
                canEdit && (
                  <div className="flex flex-col items-center gap-2">
                    <Button onClick={() => setAdding(true)}>
                      <Plus /> {t("add")}
                    </Button>
                    <Link href="/import" className={buttonVariants({ variant: "ghost", size: "sm" })}>
                      <Upload /> {t("import")}
                    </Link>
                  </div>
                )
              }
            />
          )
        ) : (
          <>
            {/* Desktop table */}
            <table className={`hidden w-full text-sm md:table ${loading ? "opacity-60" : ""} transition-opacity`}>
              <thead>
                <tr className="border-b border-border text-start text-xs text-subtle">
                  <th className="px-5 py-3 text-start font-medium">{t("name")}</th>
                  <th className="px-3 py-3 text-start font-medium">{t("phone")}</th>
                  <th className="px-3 py-3 text-start font-medium">{t("stage")}</th>
                  <th className="px-3 py-3 text-start font-medium">{t("tags")}</th>
                  <th className="px-5 py-3 text-end font-medium">{t("added_at")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)]">
                {data.items.map((c) => (
                  <tr key={c.id} onClick={() => router.push(`/leads/${c.id}`)} className="cursor-pointer transition hover:bg-surface-muted">
                    <td className="px-5 py-3">
                      <div className="flex items-center gap-3">
                        <div className="flex size-9 shrink-0 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent">
                          {(c.full_name || c.email || "?").slice(0, 1)}
                        </div>
                        <div className="min-w-0">
                          <Link href={`/leads/${c.id}`} className="flex items-center gap-1.5 font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
                            <span className="truncate">{c.full_name || t("noName")}</span>
                            {c.has_consent && (
                              <span role="img" aria-label={t("withConsent")} data-tip={t("withConsent")} className="shrink-0 text-success">
                                <ShieldCheck className="size-3.5" />
                              </span>
                            )}
                            {c.on_dnc && (
                              <Badge tone="danger" icon={Ban} compact>
                                {t("onDnc")}
                              </Badge>
                            )}
                          </Link>
                          <p className="truncate text-xs text-subtle" dir="ltr">
                            {c.email || c.company_name || ""}
                          </p>
                        </div>
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <Phone value={c.phone} />
                    </td>
                    <td className="px-3 py-3">
                      {c.stage_id && stageById[c.stage_id] ? <Badge tone={stageTone(stageById[c.stage_id])}>{stageLabel(stageById[c.stage_id], locale)}</Badge> : "—"}
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex flex-wrap gap-1">
                        {c.tags.slice(0, 3).map((x) => (
                          <Badge key={x.id}>{x.name}</Badge>
                        ))}
                        {c.tags.length > 3 && <Badge>+{c.tags.length - 3}</Badge>}
                      </div>
                    </td>
                    <td className="px-5 py-3 text-end text-muted">{f.date(c.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            {/* Mobile cards */}
            <ul className="divide-y divide-[var(--border)] md:hidden">
              {data.items.map((c) => (
                <li key={c.id}>
                  <Link href={`/leads/${c.id}`} className="flex items-center gap-3 px-4 py-3.5 active:bg-surface-muted">
                    <div className="flex size-10 shrink-0 items-center justify-center rounded-full bg-accent-soft font-semibold text-accent">
                      {(c.full_name || c.email || "?").slice(0, 1)}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="flex items-center gap-1.5 truncate font-medium">
                        {c.full_name || t("noName")}
                        {c.has_consent && <ShieldCheck className="size-3.5 shrink-0 text-success" aria-label={t("withConsent")} />}
                        {c.on_dnc && (
                          <Badge tone="danger" icon={Ban} compact>
                            {t("onDnc")}
                          </Badge>
                        )}
                      </p>
                      <p className="truncate text-sm text-muted">
                        <Phone value={c.phone ?? c.email} />
                      </p>
                    </div>
                    {c.stage_id && stageById[c.stage_id] && <Badge tone={stageTone(stageById[c.stage_id])}>{stageLabel(stageById[c.stage_id], locale)}</Badge>}
                  </Link>
                </li>
              ))}
            </ul>

            {pages > 1 && (
              <div className="flex items-center justify-between border-t border-border px-5 py-3 text-sm">
                <span className="text-muted">{t("pageOf", { page: f.number(page), pages: f.number(pages) })}</span>
                <div className="flex gap-2">
                  <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label={t("prev")}>
                    <Prev />
                  </Button>
                  <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label={t("next")}>
                    <Next />
                  </Button>
                </div>
              </div>
            )}
          </>
        )}
      </Card>

      <Sheet open={adding} onClose={() => (setAdding(false), setDupId(null))} title={t("add")} description={t("addHint")} closeLabel={tc("close")}>
        <form onSubmit={addLead} onChange={() => dupId && setDupId(null)} className="flex flex-col gap-4">
          {dupId && (
            <FixHint tone="warning" href={`/leads/${dupId}`} action={t("openExisting")} compact>
              {t("duplicate")}
            </FixHint>
          )}
          <Field label={t("name")} htmlFor="ld-name">
            <Input id="ld-name" name="full_name" autoFocus maxLength={200} />
          </Field>
          <Field label={t("phone")} htmlFor="ld-phone" hint={t("phoneHint")}>
            <PhoneInput id="ld-phone" name="phone" placeholder="05xxxxxxxx" maxLength={40} />
          </Field>
          <Field label={t("email")} htmlFor="ld-email">
            <Input id="ld-email" name="email" type="email" dir="ltr" />
          </Field>
          <Field label={t("city")} htmlFor="ld-city">
            <Input id="ld-city" name="city" />
          </Field>
          <Button type="submit" size="lg" loading={saving}>
            {t("add")}
          </Button>
        </form>
      </Sheet>
    </>
  );
}
