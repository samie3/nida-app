"use client";
import { CircleAlert, FlaskConical, Hash, Moon, Pencil, Plus, Sparkles, Trash2, Type } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import {
  parseKeywords,
  quietValid,
  reasonKey,
  SOCIAL_PLATFORMS,
  type CommentRule,
  type SocialAccount,
  type SocialPlatform,
  type SocialSettings,
} from "@/lib/social";
import { useApi } from "@/lib/use-api";
import { PlatformIcon } from "./platform-icon";

type Draft = Omit<CommentRule, "id" | "keywords"> & { id?: string; keywords: string };

const blank = (platform: SocialPlatform): Draft => ({
  platform,
  name: "",
  enabled: true,
  keywords: "",
  reply_mode: "template",
  template: "",
  daily_cap: 30,
  quiet_start: "",
  quiet_end: "",
});

export function CommentRules({
  accounts,
  settings,
  onSettings,
}: {
  accounts: SocialAccount[];
  settings: SocialSettings;
  onSettings: () => void;
}) {
  const t = useTranslations("social.rules");
  const tp = useTranslations("social.platform");
  const tc = useTranslations("common");
  const f = useFormat();
  const isAdmin = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const { data: rules, reload } = useApi<CommentRule[]>("/social/rules");
  const [draft, setDraft] = React.useState<Draft | null>(null);
  const [busy, setBusy] = React.useState(false);
  const cap = (p: SocialPlatform) => accounts.find((a) => a.platform === p)?.capabilities.comments ?? false;

  const turnOn = async (p: SocialPlatform) => {
    try {
      await api("/social/settings", { method: "PATCH", body: { auto_comment: { [p]: true } } });
      onSettings();
    } catch (e) {
      toast(errorText(e), "error");
    }
  };

  const save = async () => {
    if (!draft) return;
    setBusy(true);
    const { id, ...rest } = draft;
    const body = { ...rest, keywords: parseKeywords(draft.keywords) };
    try {
      if (id) await api(`/social/rules/${id}`, { method: "PATCH", body: { ...body, platform: undefined } });
      else await api("/social/rules", { method: "POST", body });
      toast(t("saved"));
      setDraft(null);
      reload();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader className="flex-row items-start justify-between gap-3">
          <div>
            <CardTitle>{t("title")}</CardTitle>
            <CardDescription>{t("subtitle")}</CardDescription>
          </div>
          {isAdmin && (
            <Button size="sm" onClick={() => setDraft(blank("instagram"))}>
              <Plus />
              {t("add")}
            </Button>
          )}
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {SOCIAL_PLATFORMS.map((p) =>
            !cap(p) ? (
              <p key={p} className="flex items-center gap-2 rounded-xl bg-surface-muted px-3 py-2 text-xs text-muted">
                <PlatformIcon platform={p} className="size-3.5" />
                {t("unsupported", { platform: tp(p) })}
              </p>
            ) : !settings.auto_comment[p] && rules?.some((r) => r.platform === p) ? (
              <div key={p} className="flex flex-wrap items-center gap-2 rounded-xl bg-warning-soft px-3 py-2 text-xs text-warning">
                <CircleAlert className="size-3.5" aria-hidden />
                <span className="flex-1">{t("switchOff", { platform: tp(p) })}</span>
                {isAdmin && (
                  <Button size="sm" variant="secondary" onClick={() => turnOn(p)}>
                    {t("turnOn")}
                  </Button>
                )}
              </div>
            ) : null,
          )}
          {!rules ? (
            <SkeletonRows rows={3} />
          ) : rules.length === 0 ? (
            <EmptyState
              icon={Hash}
              title={t("emptyTitle")}
              description={t("emptyBody")}
              action={
                isAdmin && (
                  <Button size="sm" variant="secondary" onClick={() => setDraft(blank("instagram"))}>
                    <Plus />
                    {t("add")}
                  </Button>
                )
              }
            />
          ) : (
            <ul className="divide-y divide-[var(--border)]">
              {rules.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-3 py-3">
                  <PlatformIcon platform={r.platform} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium" dir="auto">
                      {r.name || (r.keywords.length ? r.keywords.join("، ") : t("everyComment"))}
                    </p>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      <Badge icon={r.reply_mode === "ai" ? Sparkles : Type} tone="accent">
                        {r.reply_mode === "ai" ? t("modeAi") : t("modeTemplate")}
                      </Badge>
                      <Badge>{t("perDay", { n: f.number(r.daily_cap) })}</Badge>
                      {r.quiet_start && (
                        <Badge icon={Moon}>
                          <span dir="ltr">
                            {r.quiet_start}–{r.quiet_end}
                          </span>
                        </Badge>
                      )}
                      {r.keywords.length > 0 && r.name && (
                        <Badge icon={Hash}>
                          <span dir="auto">{r.keywords.slice(0, 3).join("، ")}</span>
                        </Badge>
                      )}
                    </div>
                  </div>
                  <Switch
                    checked={r.enabled}
                    disabled={!isAdmin}
                    label={t("enabled")}
                    onChange={async (v) => {
                      try {
                        await api(`/social/rules/${r.id}`, { method: "PATCH", body: { enabled: v } });
                        reload();
                      } catch (e) {
                        toast(errorText(e), "error");
                      }
                    }}
                  />
                  {isAdmin && (
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={tc("edit")}
                      data-tip={tc("edit")}
                      onClick={() => setDraft({ ...r, keywords: r.keywords.join("، ") })}
                    >
                      <Pencil />
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {!isAdmin && <p className="text-xs text-subtle">{t("adminOnly")}</p>}
        </CardContent>
      </Card>
      <RuleTester />
      <Sheet
        open={draft !== null}
        onClose={() => setDraft(null)}
        title={draft?.id ? draft.name || t("title") : t("add")}
        closeLabel={tc("close")}
        footer={
          draft && (
            <div className="flex w-full items-center gap-2">
              {draft.id && (
                <ConfirmButton
                  variant="danger-soft"
                  size="sm"
                  onConfirm={async () => {
                    try {
                      await api(`/social/rules/${draft.id}`, { method: "DELETE" });
                      toast(t("deleted"));
                      setDraft(null);
                      reload();
                    } catch (e) {
                      toast(errorText(e), "error");
                    }
                  }}
                >
                  <Trash2 />
                  {t("delete")}
                </ConfirmButton>
              )}
              <Button
                className="ms-auto"
                loading={busy}
                disabled={
                  !quietValid(draft.quiet_start, draft.quiet_end) || (draft.reply_mode === "template" && !draft.template.trim())
                }
                onClick={save}
              >
                {t("save")}
              </Button>
            </div>
          )
        }
      >
        {draft && <RuleForm draft={draft} setDraft={setDraft} />}
      </Sheet>
    </div>
  );
}

function RuleForm({ draft, setDraft }: { draft: Draft; setDraft: (d: Draft) => void }) {
  const t = useTranslations("social.rules");
  const tp = useTranslations("social.platform");
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft({ ...draft, [k]: v });
  return (
    <div className="flex flex-col gap-4">
      <Field label={t("name")} htmlFor="rule-name">
        <Input id="rule-name" value={draft.name} maxLength={120} placeholder={t("namePlaceholder")} onChange={(e) => set("name", e.target.value)} />
      </Field>
      <Field label={t("platform")} htmlFor="rule-platform">
        <Select id="rule-platform" value={draft.platform} disabled={!!draft.id} onChange={(e) => set("platform", e.target.value as SocialPlatform)}>
          {SOCIAL_PLATFORMS.map((p) => (
            <option key={p} value={p}>
              {tp(p)}
            </option>
          ))}
        </Select>
      </Field>
      <Field label={t("keywords")} htmlFor="rule-keywords" hint={t("keywordsHint")}>
        <Input id="rule-keywords" value={draft.keywords} dir="auto" placeholder={t("keywordsPlaceholder")} onChange={(e) => set("keywords", e.target.value)} />
      </Field>
      <Field label={t("mode")} htmlFor="rule-mode" hint={draft.reply_mode === "ai" ? t("modeAiHint") : undefined}>
        <Select id="rule-mode" value={draft.reply_mode} onChange={(e) => set("reply_mode", e.target.value as Draft["reply_mode"])}>
          <option value="template">{t("modeTemplate")}</option>
          <option value="ai">{t("modeAi")}</option>
        </Select>
      </Field>
      {draft.reply_mode === "template" && (
        <Field label={t("template")} htmlFor="rule-template" hint={t("templateHint")}>
          <Textarea
            id="rule-template"
            rows={3}
            maxLength={900}
            dir="auto"
            value={draft.template}
            placeholder={t("templatePlaceholder")}
            onChange={(e) => set("template", e.target.value)}
          />
        </Field>
      )}
      <Field label={t("dailyCap")} htmlFor="rule-cap">
        <Input
          id="rule-cap"
          type="number"
          min={0}
          max={500}
          value={draft.daily_cap}
          onChange={(e) => set("daily_cap", Math.max(0, Math.min(500, Number(e.target.value) || 0)))}
        />
      </Field>
      <Field label={t("quiet")} hint={t("quietHint")}>
        <div className="flex items-center gap-2">
          <Input type="time" aria-label={t("from")} value={draft.quiet_start} onChange={(e) => set("quiet_start", e.target.value)} dir="ltr" />
          <span className="text-muted">–</span>
          <Input type="time" aria-label={t("to")} value={draft.quiet_end} onChange={(e) => set("quiet_end", e.target.value)} dir="ltr" />
        </div>
      </Field>
      <label className="flex items-center justify-between gap-3 text-sm">
        {t("enabled")}
        <Switch checked={draft.enabled} label={t("enabled")} onChange={(v) => set("enabled", v)} />
      </label>
    </div>
  );
}

function RuleTester() {
  const t = useTranslations("social.rules");
  const tp = useTranslations("social.platform");
  const tr = useTranslations("social.reason");
  const toast = useToast();
  const errorText = useErrorText();
  const [platform, setPlatform] = React.useState<SocialPlatform>("instagram");
  const [text, setText] = React.useState("");
  const [result, setResult] = React.useState<{ rule: CommentRule | null; would_send: boolean; reason: string } | null>(null);
  return (
    <Card>
      <CardContent className="flex flex-col gap-3 pt-5">
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              setResult(await api("/social/rules/test", { method: "POST", body: { platform, text } }));
            } catch (err) {
              toast(errorText(err), "error");
            }
          }}
        >
          <FlaskConical className="size-4 text-accent" aria-hidden />
          <span className="text-sm font-medium">{t("test")}</span>
          <Select aria-label={t("platform")} value={platform} onChange={(e) => setPlatform(e.target.value as SocialPlatform)} className="h-9 w-auto">
            {SOCIAL_PLATFORMS.map((p) => (
              <option key={p} value={p}>
                {tp(p)}
              </option>
            ))}
          </Select>
          <Input
            value={text}
            dir="auto"
            onChange={(e) => setText(e.target.value)}
            placeholder={t("testPlaceholder")}
            aria-label={t("testPlaceholder")}
            className="h-9 min-w-[12rem] flex-1"
          />
          <Button type="submit" size="sm" variant="secondary" disabled={!text.trim()}>
            {t("testRun")}
          </Button>
        </form>
        {result && (
          <p className={result.would_send ? "text-sm text-success" : "text-sm text-muted"}>
            {!result.rule
              ? t("testNoMatch")
              : result.would_send
                ? t("testWouldSend")
                : t("testBlocked", { reason: tr(reasonKey(result.reason)) })}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
