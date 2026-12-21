"use client";
import {
  ArrowDown,
  ArrowUp,
  BarChart3,
  CheckCircle2,
  ExternalLink,
  KeyRound,
  ListOrdered,
  Mail,
  MessageCircle,
  MessageSquareText,
  Plus,
  RotateCcw,
  Send,
  SlidersHorizontal,
  Trash2,
  XCircle,
  Zap,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge, StatusDot, type Health } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { GoogleMark, GoogleTab } from "@/components/google/google-tab";
import { SmtpErrorNote, SmtpSheet, type SmtpTestResult } from "@/components/integrations/smtp-sheet";
import { Tabs } from "@/components/ui/tabs";
import { useToast } from "@/components/ui/toast";
import type { ChannelStatus } from "@/components/phase3/types";
import type { GoogleStatus } from "@/components/google/types";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { useHashFocus } from "@/components/ui/fix-hint";

type Provider = { provider: string; name: string; capabilities: string[]; docs_url: string; test_supported: boolean; config_fields: string[]; optional_fields?: string[]; stub: boolean; keys: number; health: Health };
type Key = { id: string; provider: string; label: string; key_hint: string; priority: number; enabled: boolean; config: Record<string, string>; cooldown_until: string | null; success_count: number; failure_count: number; last_error: string | null; last_used_at: string | null; health: Health };
type Order = Record<string, { provider: string; enabled: boolean }[]>;
type Usage = { days: number; items: { provider: string; calls: number; failures: number; cost_usd: number; avg_latency_ms: number }[]; total_calls: number; total_cost_usd: number };

const CAPS = ["realtime", "llm", "stt", "tts", "embedding"] as const;

/** Optional fields that pick a model ("tts_model") get the model wording; others (WhatsApp, email) do not. */
const onlyModels = (fields: string[] = []) => fields.every((f) => f.endsWith("model"));

/** Provider names are brand names; the few that are plain words read in the user's language. */
function useProviderName() {
  const t = useTranslations("integrations.providerName");
  return (p: { provider: string; name: string } | undefined, fallback = "") => (p ? (t.has(p.provider) ? t(p.provider) : p.name) : fallback);
}

function ProvidersTab() {
  const t = useTranslations("integrations");
  const tc = useTranslations("common");
  const f = useFormat();
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const providers = useApi<Provider[]>("/integrations/providers");
  const keys = useApi<Key[]>("/integrations/keys");
  const [adding, setAdding] = React.useState<Provider | null>(null);
  const [editing, setEditing] = React.useState<{ key: Key; provider: Provider } | null>(null);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [smtpOpen, setSmtpOpen] = React.useState(false);
  const [smtpErr, setSmtpErr] = React.useState<Record<string, string>>({});
  const nameOf = useProviderName();
  useHashFocus(!!providers.data && !!keys.data);
  const reload = () => {
    providers.reload();
    keys.reload();
  };

  /** Email keys: send a real test email to the person pressing the button. */
  async function sendTestEmail(k: Key) {
    setBusy(k.id);
    try {
      const r = await api<SmtpTestResult>("/integrations/smtp/test", { method: "POST", body: { key_id: k.id } });
      setSmtpErr((m) => {
        const next = { ...m };
        if (r.ok) delete next[k.id];
        else next[k.id] = r.code ?? "smtp_error";
        return next;
      });
      if (r.ok) toast(t("smtp.testSent", { to: r.to }));
      reload();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  }

  async function act(id: string, fn: () => Promise<unknown>, ok?: string) {
    setBusy(id);
    try {
      await fn();
      if (ok) toast(ok);
      reload();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  }

  async function test(k: Key) {
    setBusy(k.id);
    try {
      const r = await api<{ ok: boolean | null; status: string; message?: string; latency_ms?: number }>(`/integrations/keys/${k.id}/test`, { method: "POST" });
      if (r.ok === null) toast(t("testUnsupported"));
      else if (r.ok) toast(t("testOk", { ms: f.number(r.latency_ms ?? 0) }));
      else if (r.message?.startsWith("smtp_") && t.has(`smtp.err.${r.message}`)) toast(t(`smtp.err.${r.message}`), "error");
      else toast(t.has(`testFail.${r.status}`) ? t(`testFail.${r.status}`) : t("testFail.generic"), "error");
      reload();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  }

  if (!providers.data)
    return (
      <div className="grid gap-4 md:grid-cols-2">
        {Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} className="h-44 rounded-[var(--radius-card)]" />
        ))}
      </div>
    );

  const sorted = [...providers.data].sort((a, b) => b.keys - a.keys);
  return (
    <>
      <div className="grid gap-4 md:grid-cols-2">
        {sorted.map((p) => {
          const pKeys = (keys.data ?? []).filter((k) => k.provider === p.provider);
          return (
            <Card key={p.provider} id={`p-${p.provider}`} className="flex scroll-mt-24 flex-col animate-fade-in">
              <div className="flex items-start gap-3 p-5 pb-3">
                <div className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-accent-soft text-base font-semibold text-accent">
                  {p.name.slice(0, 1)}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="truncate font-semibold">{nameOf(p)}</p>
                    {p.stub && <Badge tone="warning">{t("stub")}</Badge>}
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {p.capabilities.map((c) => (
                      <Badge key={c}>{t(`caps.${c}`)}</Badge>
                    ))}
                  </div>
                </div>
                <StatusDot status={p.health} label={t(`health.${p.health}`)} />
              </div>
              <div className="flex-1 px-5">
                {pKeys.length === 0 ? (
                  <p className="pb-2 text-sm text-subtle">{t("noKeys")}</p>
                ) : (
                  <ul className="flex flex-col gap-2 pb-2">
                    {pKeys.map((k, i) => (
                      <li key={k.id} className="flex flex-col gap-2">
                      <div className="flex items-center gap-3 rounded-xl bg-surface-muted px-3 py-2.5">
                        <span className="w-5 text-center text-xs text-subtle tabular">{f.number(i + 1)}</span>
                        <StatusDot status={k.health} />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-sm font-medium">{k.label}</p>
                          <p className="truncate text-xs text-subtle">
                            <span dir="ltr">{k.key_hint}</span>
                            {k.cooldown_until && new Date(k.cooldown_until) > new Date() ? ` · ${t("coolingUntil", { time: f.dateTime(k.cooldown_until) })}` : ""}
                            {k.last_used_at ? ` · ${t("usedAgo", { when: f.ago(k.last_used_at) })}` : ""}
                          </p>
                        </div>
                        {canAdmin && (
                          <div className="flex items-center gap-1">
                            {p.provider === "smtp" && (
                              <Button size="icon" variant="ghost" className="size-8" onClick={() => sendTestEmail(k)} loading={busy === k.id} aria-label={t("smtp.sendTest")} title={t("smtp.sendTest")}>
                                {busy !== k.id && <Send />}
                              </Button>
                            )}
                            {p.test_supported && p.provider !== "smtp" && (
                              <Button size="icon" variant="ghost" className="size-8" onClick={() => test(k)} loading={busy === k.id} aria-label={t("test")} title={t("test")}>
                                {busy !== k.id && <Zap />}
                              </Button>
                            )}
                            {k.health === "yellow" && (
                              <Button size="icon" variant="ghost" className="size-8" aria-label={t("reset")} title={t("reset")} onClick={() => act(k.id, () => api(`/integrations/keys/${k.id}/reset`, { method: "POST" }))}>
                                <RotateCcw />
                              </Button>
                            )}
                            {(p.optional_fields?.length || p.config_fields.length) > 0 && (
                              <Button size="icon" variant="ghost" className="size-8" aria-label={t("keySettings")} title={t("keySettings")} onClick={() => setEditing({ key: k, provider: p })}>
                                <SlidersHorizontal />
                              </Button>
                            )}
                            <Switch checked={k.enabled} label={t("enabled")} onChange={(v) => act(k.id, () => api(`/integrations/keys/${k.id}`, { method: "PATCH", body: { enabled: v } }), v ? t("keyOn") : t("keyOff"))} />
                            <ConfirmButton size="icon" className="size-8" aria-label={tc("delete")} onConfirm={() => act(k.id, () => api(`/integrations/keys/${k.id}`, { method: "DELETE" }), tc("deleted"))}>
                              <Trash2 />
                            </ConfirmButton>
                          </div>
                        )}
                      </div>
                      {smtpErr[k.id] && <SmtpErrorNote code={smtpErr[k.id]} onFixServer={() => setEditing({ key: k, provider: p })} />}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div className="flex items-center justify-between gap-2 border-t border-border px-5 py-3">
                <a href={p.docs_url} target="_blank" rel="noopener noreferrer" className="flex items-center gap-1 text-xs text-muted hover:text-accent">
                  {t("getKey")} <ExternalLink className="size-3" />
                </a>
                {canAdmin && (
                  <Button size="sm" variant="secondary" onClick={() => (p.provider === "smtp" ? setSmtpOpen(true) : setAdding(p))}>
                    <Plus /> {t("addKey")}
                  </Button>
                )}
              </div>
            </Card>
          );
        })}
      </div>

      <OtherConnections />

      {smtpOpen && <SmtpSheet open={smtpOpen} onClose={() => setSmtpOpen(false)} onSaved={reload} />}

      <Sheet
        open={!!adding}
        onClose={() => setAdding(null)}
        title={adding ? t("addKeyFor", { name: nameOf(adding) }) : ""}
        description={t("addKeyHint")}
        closeLabel={tc("close")}
      >
        {adding && (
          <form
            className="flex flex-col gap-4"
            onSubmit={async (e) => {
              e.preventDefault();
              const fd = new FormData(e.currentTarget);
              const config: Record<string, string> = {};
              [...adding.config_fields, ...(adding.optional_fields ?? [])].forEach((cf) => (config[cf] = String(fd.get(cf) ?? "").trim()));
              await act("add", () => api("/integrations/keys", { method: "POST", body: { provider: adding.provider, key: fd.get("key"), label: fd.get("label"), config } }), t("keyAdded"));
              setAdding(null);
            }}
          >
            <Field label={t("keyLabel")} htmlFor="k-label" hint={t("keyLabelHint")}>
              <Input id="k-label" name="label" maxLength={120} placeholder={t("keyLabelPlaceholder")} />
            </Field>
            <Field
              label={t.has(`keyName.${adding.provider}`) ? t(`keyName.${adding.provider}`) : t("apiKey")}
              htmlFor="k-key"
              hint={t.has(`keyHint.${adding.provider}`) ? t(`keyHint.${adding.provider}`) : t("apiKeyHint")}
            >
              <Input id="k-key" name="key" type="password" required minLength={8} autoComplete="off" dir="ltr" spellCheck={false} />
            </Field>
            {adding.config_fields.map((cf) => (
              <Field key={cf} label={t(`config.${cf}`)} htmlFor={`k-${cf}`} hint={t(`configHint.${cf}`)}>
                <Input id={`k-${cf}`} name={cf} required dir="ltr" />
              </Field>
            ))}
            {!!adding.optional_fields?.length && (
              <details className="group rounded-2xl bg-surface-muted/70 p-4">
                <summary className="cursor-pointer select-none text-sm font-medium">{onlyModels(adding.optional_fields) ? t("advanced") : t("advancedOptional")}</summary>
                <p className="mt-1 text-xs text-subtle">{onlyModels(adding.optional_fields) ? t("advancedHint") : t("advancedOptionalHint")}</p>
                <div className="mt-3 flex flex-col gap-3">
                  {adding.optional_fields.map((cf) => (
                    <Field key={cf} label={t(`config.${cf}`)} htmlFor={`k-${cf}`} hint={t(`configHint.${cf}`)}>
                      <Input id={`k-${cf}`} name={cf} dir="ltr" maxLength={120} placeholder={cf.endsWith("model") ? t("providerDefault") : undefined} />
                    </Field>
                  ))}
                </div>
              </details>
            )}
            {adding.stub && <p className="rounded-xl bg-warning-soft p-3 text-sm text-warning">{t("stubHint")}</p>}
            <Button type="submit" loading={busy === "add"}>
              <KeyRound /> {t("saveKey")}
            </Button>
          </form>
        )}
      </Sheet>

      <Sheet open={!!editing} onClose={() => setEditing(null)} title={editing ? t("keySettingsFor", { name: editing.key.label }) : ""}
        description={editing && onlyModels(editing.provider.optional_fields) ? t("advancedHint") : t("advancedOptionalHint")} closeLabel={tc("close")}>
        {editing && (
          <form
            className="flex flex-col gap-4"
            onSubmit={async (e) => {
              e.preventDefault();
              const fd = new FormData(e.currentTarget);
              const config: Record<string, string> = {};
              [...editing.provider.config_fields, ...(editing.provider.optional_fields ?? [])].forEach((cf) => (config[cf] = String(fd.get(cf) ?? "").trim()));
              await act(editing.key.id, () => api(`/integrations/keys/${editing.key.id}`, { method: "PATCH", body: { config } }), tc("saved"));
              setEditing(null);
            }}
          >
            {[...editing.provider.config_fields, ...(editing.provider.optional_fields ?? [])].map((cf) => (
              <Field key={cf} label={t(`config.${cf}`)} htmlFor={`e-${cf}`} hint={t(`configHint.${cf}`)}>
                {editing.provider.provider === "smtp" && cf === "security" ? (
                  <Select id={`e-${cf}`} name={cf} defaultValue={editing.key.config?.[cf] ?? ""}>
                    <option value="">{t("smtp.securityAuto")}</option>
                    <option value="ssl">SSL</option>
                    <option value="starttls">STARTTLS</option>
                  </Select>
                ) : (
                  <Input id={`e-${cf}`} name={cf} dir="ltr" maxLength={120} defaultValue={editing.key.config?.[cf] ?? ""} required={editing.provider.config_fields.includes(cf)} placeholder={cf.endsWith("model") ? t("providerDefault") : undefined} />
                )}
              </Field>
            ))}
            <Button type="submit" loading={busy === editing.key.id}>
              {tc("save")}
            </Button>
          </form>
        )}
      </Sheet>
    </>
  );
}

function OrderTab() {
  const t = useTranslations("integrations");
  const f = useFormat();
  const tc = useTranslations("common");
  const canAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, setData } = useApi<Order>("/integrations/order");
  const providers = useApi<Provider[]>("/integrations/providers").data ?? [];
  const names = Object.fromEntries(providers.map((p) => [p.provider, p]));
  const nameOf = useProviderName();
  const [saving, setSaving] = React.useState<string | null>(null);
  if (!data) return <Skeleton className="h-96 rounded-[var(--radius-card)]" />;

  const move = (cap: string, i: number, dir: -1 | 1) => {
    const list = [...data[cap]];
    const j = i + dir;
    if (j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    setData({ ...data, [cap]: list });
  };
  const toggle = (cap: string, i: number, v: boolean) => setData({ ...data, [cap]: data[cap].map((x, k) => (k === i ? { ...x, enabled: v } : x)) });

  async function save(cap: string) {
    setSaving(cap);
    try {
      const next = await api<Order>(`/integrations/order/${cap}`, { method: "PUT", body: { providers: data![cap].map(({ provider, enabled }) => ({ provider, enabled })) } });
      setData(next);
      toast(tc("saved"));
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setSaving(null);
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {CAPS.map((cap) => (
        <Card key={cap}>
          <CardHeader>
            <CardTitle>{t(`caps.${cap}`)}</CardTitle>
            <CardDescription>{t(`capsHelp.${cap}`)}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            <ol className="flex flex-col gap-1.5">
              {data[cap].map((item, i) => (
                <li key={item.provider} className="flex items-center gap-3 rounded-xl bg-surface-muted px-3 py-2 transition-all">
                  <span className="w-5 text-center text-xs text-subtle tabular">{item.enabled ? f.number(i + 1) : "–"}</span>
                  <span className={item.enabled ? "flex-1 text-sm font-medium" : "flex-1 text-sm text-subtle line-through"}>{nameOf(names[item.provider], item.provider)}</span>
                  {names[item.provider] && names[item.provider].keys === 0 && item.enabled && <Badge tone="warning">{t("noKeyShort")}</Badge>}
                  {canAdmin && (
                    <>
                      <Button size="icon" variant="ghost" className="size-8" disabled={i === 0} onClick={() => move(cap, i, -1)} aria-label={t("moveUp")}>
                        <ArrowUp />
                      </Button>
                      <Button size="icon" variant="ghost" className="size-8" disabled={i === data[cap].length - 1} onClick={() => move(cap, i, 1)} aria-label={t("moveDown")}>
                        <ArrowDown />
                      </Button>
                      <Switch checked={item.enabled} onChange={(v) => toggle(cap, i, v)} label={t("enabled")} />
                    </>
                  )}
                </li>
              ))}
            </ol>
            {canAdmin && (
              <Button size="sm" className="mt-2 self-end" onClick={() => save(cap)} loading={saving === cap}>
                {tc("save")}
              </Button>
            )}
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

function UsageTab() {
  const t = useTranslations("integrations");
  const f = useFormat();
  const [days, setDays] = React.useState("30");
  const { data, loading } = useApi<Usage>(`/integrations/usage?days=${days}`);
  const providers = useApi<Provider[]>("/integrations/providers").data ?? [];
  const nameOf = useProviderName();
  const usd = (n: number) => new Intl.NumberFormat(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 4 }).format(n);
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <Card className="p-5">
          <p className="text-sm text-muted">{t("usage.calls")}</p>
          <p className="mt-2 text-3xl font-semibold tabular">{data ? f.number(data.total_calls) : "—"}</p>
        </Card>
        <Card className="p-5">
          <p className="text-sm text-muted">{t("usage.cost")}</p>
          <p className="mt-2 text-3xl font-semibold tabular" dir="ltr">
            {data ? usd(data.total_cost_usd) : "—"}
          </p>
        </Card>
        <Card className="col-span-2 flex items-center gap-3 p-5 sm:col-span-1">
          <label htmlFor="days" className="text-sm text-muted">
            {t("usage.period")}
          </label>
          <Select id="days" value={days} onChange={(e) => setDays(e.target.value)} className="flex-1">
            {["7", "30", "90"].map((d) => (
              <option key={d} value={d}>
                {t("usage.days", { n: f.number(Number(d)) })}
              </option>
            ))}
          </Select>
        </Card>
      </div>
      <Card>
        {loading && !data ? (
          <div className="p-6">
            <Skeleton className="h-32" />
          </div>
        ) : !data?.items.length ? (
          <EmptyState icon={BarChart3} title={t("usage.emptyTitle")} description={t("usage.emptyBody")} />
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-xs text-subtle">
                <th className="px-5 py-3 text-start font-medium">{t("usage.provider")}</th>
                <th className="px-3 py-3 text-end font-medium">{t("usage.calls")}</th>
                <th className="px-3 py-3 text-end font-medium">{t("usage.failures")}</th>
                <th className="hidden px-3 py-3 text-end font-medium sm:table-cell">{t("usage.latency")}</th>
                <th className="px-5 py-3 text-end font-medium">{t("usage.cost")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {data.items.map((u) => (
                <tr key={u.provider}>
                  <td className="px-5 py-3 font-medium">{nameOf(providers.find((x) => x.provider === u.provider), u.provider)}</td>
                  <td className="px-3 py-3 text-end tabular">{f.number(u.calls)}</td>
                  <td className="px-3 py-3 text-end tabular">
                    {u.failures > 0 ? (
                      <span className="inline-flex items-center gap-1 text-warning">
                        <XCircle className="size-3.5" /> {f.number(u.failures)}
                      </span>
                    ) : (
                      <CheckCircle2 className="ms-auto size-4 text-success" />
                    )}
                  </td>
                  <td className="hidden px-3 py-3 text-end tabular sm:table-cell">{f.number(u.avg_latency_ms)} ms</td>
                  <td className="px-5 py-3 text-end tabular" dir="ltr">
                    {usd(u.cost_usd)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

type Tab = "providers" | "order" | "usage" | "google";
const TABS: Tab[] = ["providers", "order", "usage", "google"];
const GoogleIcon = ({ className }: { className?: string }) => <GoogleMark className={className} />;

/** Messaging channels (set up in Settings → Channels) and other connections, with live status. */
function OtherConnections() {
  const t = useTranslations("integrations");
  const tg = useTranslations("google");
  const { data } = useApi<ChannelStatus>("/messaging/channels");
  const google = useApi<GoogleStatus>("/google/status").data;
  const items = [
    { key: "whatsapp", icon: MessageCircle, href: "/settings?tab=channels" },
    { key: "smtp", icon: Mail, href: "/settings?tab=channels" },
    { key: "sms", icon: MessageSquareText, href: "/settings?tab=channels" },
    { key: "google", icon: GoogleIcon, href: "/integrations?tab=google" },
  ] as const;
  const channelOf = { whatsapp: "whatsapp", smtp: "email", sms: "sms" } as const;
  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle>{t("otherTitle")}</CardTitle>
        <CardDescription>{t("otherBody")}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {items.map(({ key, icon: Icon, href }) => {
          const ch = key === "google" ? null : data?.[channelOf[key]];
          const health: Health =
            key === "google"
              ? !google
                ? "unknown"
                : google.status === "connected"
                  ? "green"
                  : google.status === "error"
                    ? "red"
                    : "unknown"
              : !ch
                ? "unknown"
                : !ch.enabled
                  ? "red"
                  : ch.ready
                    ? ch.health
                    : "unknown";
          const status =
            key === "google"
              ? !google
                ? "…"
                : google.status === "connected"
                  ? t("otherState.ready")
                  : tg("setUp")
              : !data
                ? "…"
                : !ch?.enabled
                  ? t("otherState.off")
                  : ch.ready
                    ? t("otherState.ready")
                    : t("otherState.setup");
          const body = (
            <>
              <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-solid shadow-sm">
                <Icon className="size-4 text-accent" />
              </span>
              <p className="min-w-0 flex-1 text-sm font-medium leading-snug">{t(`other.${key}`)}</p>
              <StatusDot status={health} label={status} />
            </>
          );
          return href ? (
            <Link key={key} href={href} className="flex items-center gap-3 rounded-2xl bg-surface-muted p-3 transition hover:-translate-y-px hover:shadow-sm">
              {body}
            </Link>
          ) : (
            <div key={key} className="flex items-center gap-3 rounded-2xl bg-surface-muted p-3 opacity-80">
              {body}
            </div>
          );
        })}
      </CardContent>
    </Card>
  );
}


function IntegrationsInner() {
  const t = useTranslations("integrations");
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tab = (TABS.includes(params.get("tab") as Tab) ? params.get("tab") : "providers") as Tab;
  const tg = useTranslations("google");
  return (
    <>
      <PageHeader title={t("title")} description={t("subtitle")} />
      <div className="mb-5">
        <Tabs
          label={t("title")}
          value={tab}
          onChange={(v) => router.replace(v === "providers" ? pathname : `${pathname}?tab=${v}`, { scroll: false })}
          items={[
            { value: "providers", label: t("tabs.providers"), icon: KeyRound },
            { value: "order", label: t("tabs.order"), icon: ListOrdered },
            { value: "usage", label: t("tabs.usage"), icon: BarChart3 },
            { value: "google", label: tg("tab"), icon: GoogleIcon },
          ]}
        />
      </div>
      <div key={tab} className="animate-fade-in">
        {tab === "providers" && <ProvidersTab />}
        {tab === "order" && <OrderTab />}
        {tab === "usage" && <UsageTab />}
        {tab === "google" && <GoogleTab />}
      </div>
    </>
  );
}

export default function IntegrationsPage() {
  return (
    <React.Suspense>
      <IntegrationsInner />
    </React.Suspense>
  );
}
