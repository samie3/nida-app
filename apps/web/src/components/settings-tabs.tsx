"use client";
import { SyncCard } from "@/components/sync/sync-card";
import { Ban, Building, CircleCheck, Crown, Eye, Headset, Info, KeyRound, Plus, ScrollText, ShieldCheck, Trash2, UserPlus } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan, useMe } from "@/components/shell/me-context";
import { PhoneInput } from "@/components/ui/phone-input";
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
import { api, ROLE_RANK, type Role } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { normalizeQuoteLanguage, QUOTE_LANGUAGES, QUOTE_SETTINGS_PATH, quoteLanguageBody, type QuoteLanguage } from "@/lib/quote-language";
import { Tabs } from "@/components/ui/tabs";
import { Phone, useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

function useSaver() {
  const toast = useToast();
  const errorText = useErrorText();
  const tc = useTranslations("common");
  return async (fn: () => Promise<unknown>, ok = tc("saved")) => {
    try {
      await fn();
      toast(ok);
      return true;
    } catch (e) {
      toast(errorText(e), "error");
      return false;
    }
  };
}

export function CompanyTab() {
  const t = useTranslations("settings.company");
  const tc = useTranslations("common");
  const canAdmin = useCan("admin");
  const save = useSaver();
  const { data } = useApi<{ name: string; locale: string; timezone: string }>("/settings/org");
  const [busy, setBusy] = React.useState(false);
  if (!data) return <Card className="p-6"><SkeletonRows rows={2} /></Card>;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <CardDescription>{t("subtitle")}</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-4 sm:grid-cols-2"
          onSubmit={async (e) => {
            e.preventDefault();
            const fd = new FormData(e.currentTarget);
            setBusy(true);
            await save(() => api("/settings/org", { method: "PATCH", body: { name: fd.get("name"), locale: fd.get("locale"), timezone: fd.get("timezone") } }));
            setBusy(false);
          }}
        >
          <fieldset disabled={!canAdmin} className="contents">
            <Field label={t("name")} htmlFor="org-name" className="sm:col-span-2">
              <Input id="org-name" name="name" defaultValue={data.name} required maxLength={200} />
            </Field>
            <Field label={t("language")} htmlFor="org-locale" hint={t("languageHint")}>
              <Select id="org-locale" name="locale" defaultValue={data.locale}>
                <option value="ar">العربية</option>
                <option value="en">English</option>
              </Select>
            </Field>
            <Field label={t("timezone")} htmlFor="org-tz">
              <Input id="org-tz" name="timezone" defaultValue={data.timezone} dir="ltr" maxLength={64} />
            </Field>
          </fieldset>
          {canAdmin && (
            <div className="flex justify-end sm:col-span-2">
              <Button type="submit" loading={busy}>
                {tc("save")}
              </Button>
            </div>
          )}
        </form>
        <QuoteLanguageSetting canAdmin={canAdmin} />
      </CardContent>
    </Card>
  );
}

/** Company-wide language for quote PDFs (customer-care add-on): auto follows the client, or always Arabic / English. */
function QuoteLanguageSetting({ canAdmin }: { canAdmin: boolean }) {
  const t = useTranslations("settings.company");
  const save = useSaver();
  const { data, error } = useApi<{ quote_language?: string }>(QUOTE_SETTINGS_PATH);
  const [value, setValue] = React.useState<QuoteLanguage | null>(null);
  const [busy, setBusy] = React.useState(false);
  // Add-on not reachable for this company: leave the rest of the card as it was.
  if (error) return null;
  if (!data) return <div className="mt-6 border-t border-border pt-5"><SkeletonRows rows={1} /></div>;
  const current = value ?? normalizeQuoteLanguage(data.quote_language);
  return (
    <div className="mt-6 flex flex-col gap-2 border-t border-border pt-5" aria-busy={busy}>
      <div className="flex items-center gap-1.5 text-sm font-medium">
        <span id="quote-language-label">{t("quoteLanguage")}</span>
        <span role="img" tabIndex={0} aria-label={t("quoteLanguageTip")} data-tip={t("quoteLanguageTip")} className="inline-flex text-subtle">
          <Info className="size-4" />
        </span>
      </div>
      <fieldset disabled={!canAdmin || busy} aria-labelledby="quote-language-label" className={!canAdmin ? "opacity-70" : undefined}>
        <Tabs
          label={t("quoteLanguage")}
          value={current}
          onChange={async (v) => {
            if (!canAdmin || busy || v === current) return;
            const before = current;
            setValue(v);
            setBusy(true);
            const ok = await save(() => api(QUOTE_SETTINGS_PATH, { method: "POST", body: quoteLanguageBody(v) }), t("quoteLanguageSaved"));
            if (!ok) setValue(before);
            setBusy(false);
          }}
          items={QUOTE_LANGUAGES.map((v) => ({ value: v, label: t(`quoteLanguageOptions.${v}`) }))}
        />
      </fieldset>
    </div>
  );
}

type UserRow = { id: string; email: string; full_name: string; role: Role; is_active: boolean; last_login_at: string | null };

export function UsersTab() {
  const t = useTranslations("settings.users");
  const tr = useTranslations("roles");
  const tc = useTranslations("common");
  const me = useMe();
  const f = useFormat();
  const canAdmin = useCan("admin");
  const save = useSaver();
  const { data, loading, reload } = useApi<UserRow[]>("/users");
  const [open, setOpen] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const roles = (["owner", "admin", "agent", "viewer"] as Role[]).filter((r) => ROLE_RANK[r] <= ROLE_RANK[me.user.role]);

  return (
    <>
      <Card>
        <div className="flex items-center justify-between gap-3 border-b border-border p-4 sm:px-6">
          <div>
            <p className="font-semibold">{t("title")}</p>
            <p className="text-sm text-muted">{t("subtitle")}</p>
          </div>
          {canAdmin && (
            <Button size="sm" onClick={() => setOpen(true)}>
              <UserPlus /> {t("add")}
            </Button>
          )}
        </div>
        {loading && !data ? (
          <div className="p-6"><SkeletonRows rows={3} /></div>
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {data?.map((u) => (
              <li key={u.id} className="flex flex-wrap items-center gap-3 px-4 py-3 sm:px-6">
                <div className="flex size-9 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent">
                  {(u.full_name || u.email).slice(0, 1).toUpperCase()}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium">
                    {u.full_name || u.email} {u.id === me.user.id && <span className="text-xs text-subtle">({t("you")})</span>}
                  </p>
                  <p className="truncate text-xs text-subtle" dir="ltr">
                    {u.email}
                  </p>
                </div>
                {!u.is_active && <Badge tone="danger" icon={Ban}>{t("disabled")}</Badge>}
                <span className="hidden text-xs text-subtle md:inline">{u.last_login_at ? t("lastSeen", { when: f.ago(u.last_login_at) }) : t("never")}</span>
                {canAdmin && u.id !== me.user.id && ROLE_RANK[u.role] <= ROLE_RANK[me.user.role] ? (
                  <div className="flex items-center gap-2">
                    <Select
                      className="h-9 w-32"
                      value={u.role}
                      aria-label={t("role")}
                      onChange={async (e) => (await save(() => api(`/users/${u.id}`, { method: "PATCH", body: { role: e.target.value } }))) && reload()}
                    >
                      {roles.map((r) => (
                        <option key={r} value={r}>
                          {tr(r)}
                        </option>
                      ))}
                    </Select>
                    <Switch
                      checked={u.is_active}
                      label={t("active")}
                      onChange={async (v) => (await save(() => api(`/users/${u.id}`, { method: "PATCH", body: { is_active: v } }))) && reload()}
                    />
                  </div>
                ) : (
                  <Badge tone="accent" icon={u.role === "owner" ? Crown : u.role === "admin" ? ShieldCheck : u.role === "agent" ? Headset : Eye}>
                    {tr(u.role)}
                  </Badge>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {(["owner", "admin", "agent", "viewer"] as Role[]).map((r) => (
          <Card key={r} className="p-4">
            <p className="font-medium">{tr(r)}</p>
            <p className="mt-1 text-xs text-muted">{t(`roleHelp.${r}`)}</p>
          </Card>
        ))}
      </div>
      <Sheet open={open} onClose={() => setOpen(false)} title={t("add")} description={t("addHint")} closeLabel={tc("close")}>
        <form
          className="flex flex-col gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            const fd = new FormData(e.currentTarget);
            setBusy(true);
            const ok = await save(() =>
              api("/users", { method: "POST", body: { email: fd.get("email"), full_name: fd.get("full_name"), password: fd.get("password"), role: fd.get("role") } }),
            );
            setBusy(false);
            if (ok) {
              setOpen(false);
              reload();
            }
          }}
        >
          <Field label={t("name")} htmlFor="u-name">
            <Input id="u-name" name="full_name" maxLength={200} autoFocus />
          </Field>
          <Field label={t("email")} htmlFor="u-email">
            <Input id="u-email" name="email" type="email" required dir="ltr" />
          </Field>
          <Field label={t("tempPassword")} htmlFor="u-pass" hint={t("tempPasswordHint")}>
            <Input id="u-pass" name="password" type="text" required minLength={10} dir="ltr" autoComplete="off" />
          </Field>
          <Field label={t("role")} htmlFor="u-role">
            <Select id="u-role" name="role" defaultValue="agent">
              {roles.map((r) => (
                <option key={r} value={r}>
                  {tr(r)}
                </option>
              ))}
            </Select>
          </Field>
          <Button type="submit" loading={busy}>
            {t("add")}
          </Button>
        </form>
      </Sheet>
    </>
  );
}

type Flag = { key: string; enabled: boolean };

export function FeaturesTab() {
  const t = useTranslations("settings.features");
  const canAdmin = useCan("admin");
  const save = useSaver();
  const { data, setData } = useApi<Flag[]>("/settings/features");
  if (!data) return <Card className="p-6"><SkeletonRows rows={4} /></Card>;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <CardDescription>{t("subtitle")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col divide-y divide-[var(--border)]">
        {data.map((flag) => (
          <div key={flag.key} className="flex items-start gap-4 py-4">
            <div className="flex-1">
              <p className="font-medium">{t.has(`flags.${flag.key}.name`) ? t(`flags.${flag.key}.name`) : flag.key}</p>
              <p className="text-sm text-muted">{t.has(`flags.${flag.key}.help`) ? t(`flags.${flag.key}.help`) : ""}</p>
            </div>
            <Switch
              checked={flag.enabled}
              disabled={!canAdmin}
              label={flag.key}
              onChange={async (v) => {
                setData(data.map((x) => (x.key === flag.key ? { ...x, enabled: v } : x)));
                const ok = await save(() => api(`/settings/features/${flag.key}`, { method: "PUT", body: { enabled: v } }));
                if (!ok) setData(data);
              }}
            />
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

type Dnc = { id: string; phone: string; reason: string; created_at: string };

export function ComplianceTab() {
  const t = useTranslations("settings.compliance");
  const tc = useTranslations("common");
  const f = useFormat();
  const canEdit = useCan("agent");
  const canAdmin = useCan("admin");
  const save = useSaver();
  const { data, loading, reload } = useApi<Dnc[]>("/dnc");
  const [phone, setPhone] = React.useState("");
  return (
    <div className="flex flex-col gap-4">
      <Card className="p-5 text-sm leading-relaxed text-muted">{t("summary")}</Card>
      <Card>
        <CardHeader>
          <CardTitle>{t("dncTitle")}</CardTitle>
          <CardDescription>{t("dncSubtitle")}</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {canEdit && (
            <form
              className="flex gap-2"
              onSubmit={async (e) => {
                e.preventDefault();
                if (await save(() => api("/dnc", { method: "POST", body: { phone, reason: "manual" } }))) {
                  setPhone("");
                  reload();
                }
              }}
            >
              <PhoneInput value={phone} onChange={setPhone} placeholder="05xxxxxxxx" aria-label={t("phone")} className="max-w-xs" />
              <Button type="submit" variant="secondary" disabled={!phone.trim()}>
                <Plus /> {t("add")}
              </Button>
            </form>
          )}
          {loading && !data ? (
            <SkeletonRows rows={2} />
          ) : !data?.length ? (
            <EmptyState icon={Ban} title={t("emptyTitle")} description={t("emptyBody")} className="py-6" />
          ) : (
            <ul className="divide-y divide-[var(--border)]">
              {data.map((d) => (
                <li key={d.id} className="flex items-center gap-3 py-2.5 text-sm">
                  <Phone value={d.phone} />
                  <span className="flex-1 text-muted">{d.reason}</span>
                  <span className="text-xs text-subtle">{f.date(d.created_at)}</span>
                  {canAdmin && (
                    <ConfirmButton
                      size="icon"
                      className="size-8"
                      aria-label={tc("delete")}
                      onConfirm={async () => {
                        if (await save(() => api(`/dnc/${d.id}`, { method: "DELETE" }), tc("deleted"))) reload();
                      }}
                    >
                      <Trash2 />
                    </ConfirmButton>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export function SecurityTab() {
  const t = useTranslations("settings.security");
  const save = useSaver();
  const [busy, setBusy] = React.useState(false);
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <CardDescription>{t("subtitle")}</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className="flex max-w-sm flex-col gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            const form = e.currentTarget;
            const fd = new FormData(form);
            setBusy(true);
            const ok = await save(() => api("/auth/change-password", { method: "POST", body: { current_password: fd.get("current"), password: fd.get("password") } }), t("changed"));
            setBusy(false);
            if (ok) form.reset();
          }}
        >
          <Field label={t("current")} htmlFor="pw-cur">
            <Input id="pw-cur" name="current" type="password" required autoComplete="current-password" dir="ltr" />
          </Field>
          <Field label={t("new")} htmlFor="pw-new" hint={t("newHint")}>
            <Input id="pw-new" name="password" type="password" required minLength={10} autoComplete="new-password" dir="ltr" />
          </Field>
          <Button type="submit" loading={busy} className="self-start">
            <KeyRound /> {t("change")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

/** "campaign.created" -> "Campaign created" / "إنشاء حملة"; never shows the raw code. */
export function auditLabel(tl: ReturnType<typeof useTranslations>, action: string): string {
  const full = `actions.${action.replace(/\./g, "__")}`;
  if (tl.has(full)) return tl(full);
  const [thing, ...rest] = action.split(".");
  const verb = rest.join(".");
  if (tl.has(`things.${thing}`) && tl.has(`verbs.${verb}`)) return tl("pattern", { thing: tl(`things.${thing}`), verb: tl(`verbs.${verb}`) });
  if (tl.has(`things.${thing}`)) return `${tl(`things.${thing}`)} · ${tl("other")}`;
  return tl("other");
}

type AuditRow = { action: string; entity: string; entity_id: string | null; ip: string | null; created_at: string; user_email: string | null };

export function AuditTab() {
  const t = useTranslations("settings.audit");
  const f = useFormat();
  const { data, loading } = useApi<AuditRow[]>("/settings/audit?limit=100");
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <CardDescription>{t("subtitle")}</CardDescription>
      </CardHeader>
      <CardContent>
        {loading && !data ? (
          <SkeletonRows rows={5} />
        ) : !data?.length ? (
          <EmptyState icon={ScrollText} title={t("empty")} className="py-6" />
        ) : (
          <ul className="divide-y divide-[var(--border)] text-sm">
            {data.map((a, i) => (
              <li key={i} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
                <span className="font-medium" title={a.action}>
                  {auditLabel(t, a.action)}
                </span>
                <span className="flex-1 truncate text-muted" dir="ltr">
                  {a.user_email ?? "—"}
                </span>
                <span className="text-xs text-subtle" title={f.dateTime(a.created_at)}>
                  {f.ago(a.created_at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

type OrgRow = { id: string; name: string; locale: string; is_active: boolean; users: number };

export function PlatformTab() {
  const t = useTranslations("settings.platform");
  const tc = useTranslations("common");
  const save = useSaver();
  const { data, reload } = useApi<OrgRow[]>("/platform/orgs");
  const [open, setOpen] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  return (
    <>
      <SyncCard />
      <Card className="mt-5">
        <div className="flex items-center justify-between gap-3 border-b border-border p-4 sm:px-6">
          <div>
            <p className="font-semibold">{t("title")}</p>
            <p className="text-sm text-muted">{t("subtitle")}</p>
          </div>
          <Button size="sm" onClick={() => setOpen(true)}>
            <Building /> {t("add")}
          </Button>
        </div>
        <ul className="divide-y divide-[var(--border)]">
          {data?.map((o) => (
            <li key={o.id} className="flex items-center gap-3 px-4 py-3 sm:px-6">
              <span className="flex-1 font-medium">{o.name}</span>
              <span className="text-xs text-subtle">{t("users", { n: o.users })}</span>
              <Badge tone={o.is_active ? "success" : "danger"} icon={o.is_active ? CircleCheck : Ban}>{o.is_active ? t("active") : t("suspended")}</Badge>
            </li>
          ))}
        </ul>
      </Card>
      <Sheet open={open} onClose={() => setOpen(false)} title={t("add")} description={t("addHint")} closeLabel={tc("close")}>
        <form
          className="flex flex-col gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            const fd = new FormData(e.currentTarget);
            setBusy(true);
            const ok = await save(() =>
              api("/platform/orgs", {
                method: "POST",
                body: { name: fd.get("name"), locale: fd.get("locale"), owner_email: fd.get("email"), owner_name: fd.get("owner"), password: fd.get("password") },
              }),
            );
            setBusy(false);
            if (ok) {
              setOpen(false);
              reload();
            }
          }}
        >
          <Field label={t("company")} htmlFor="po-name">
            <Input id="po-name" name="name" required maxLength={200} autoFocus />
          </Field>
          <Field label={t("language")} htmlFor="po-loc">
            <Select id="po-loc" name="locale" defaultValue="ar">
              <option value="ar">العربية</option>
              <option value="en">English</option>
            </Select>
          </Field>
          <Field label={t("ownerName")} htmlFor="po-owner">
            <Input id="po-owner" name="owner" maxLength={200} />
          </Field>
          <Field label={t("ownerEmail")} htmlFor="po-email">
            <Input id="po-email" name="email" type="email" required dir="ltr" />
          </Field>
          <Field label={t("tempPassword")} htmlFor="po-pass" hint={t("tempPasswordHint")}>
            <Input id="po-pass" name="password" type="text" required minLength={10} dir="ltr" autoComplete="off" />
          </Field>
          <Button type="submit" loading={busy}>
            {t("add")}
          </Button>
        </form>
      </Sheet>
    </>
  );
}
