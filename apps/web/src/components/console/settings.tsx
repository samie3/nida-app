"use client";
import { Check, Copy, ExternalLink, KeyRound, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { GoogleMark } from "@/components/google/google-tab";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { Field, Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { LoadError, RowsSkeleton } from "./shared";

type GoogleSettings = {
  configured: boolean;
  source: "console" | "env" | "";
  client_id: string;
  from_env: boolean;
  redirect_uris: string[];
  js_origin: string;
  companies_connected: number;
  updated_at: string | null;
};

function CopyRow({ value, label }: { value: string; label: string }) {
  const t = useTranslations("owner.google");
  const [done, setDone] = React.useState(false);
  return (
    <div className="flex items-center gap-2">
      <Input readOnly dir="ltr" value={value} aria-label={label} className="font-mono text-xs" onFocus={(e) => e.currentTarget.select()} />
      <Button
        type="button"
        variant="secondary"
        size="icon"
        aria-label={t("copy")}
        title={t("copy")}
        onClick={async () => {
          await navigator.clipboard?.writeText(value).catch(() => undefined);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        }}
      >
        {done ? <Check className="text-success" /> : <Copy />}
      </Button>
    </div>
  );
}

/** The ONE Google OAuth client every company connects through (stored encrypted). */
function GoogleClientCard() {
  const t = useTranslations("owner.google");
  const tc = useTranslations("common");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const { data, error, reload, setData } = useApi<GoogleSettings>("/platform/settings/google");
  const [clientId, setClientId] = React.useState<string | null>(null);
  const [secret, setSecret] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [err, setErr] = React.useState<string | null>(null);
  const ref = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    if (data && window.location.hash === "#google") ref.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [data]);

  if (error && !data) return <LoadError onRetry={reload} />;
  if (!data) return <RowsSkeleton rows={3} />;
  const id = clientId ?? (data.source === "console" ? data.client_id : "");
  const hasSecret = data.source === "console";

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const out = await api<GoogleSettings>("/platform/settings/google", { method: "PUT", body: { client_id: id.trim(), client_secret: secret.trim() || null } });
      setData(out);
      setSecret("");
      setClientId(null);
      toast(t("saved"));
    } catch (e2) {
      setErr(errorText(e2));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div id="google" ref={ref} className="scroll-mt-24">
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <CardTitle className="flex items-center gap-2">
              <GoogleMark className="size-5" /> {t("title")}
            </CardTitle>
            <CardDescription>{t("body")}</CardDescription>
          </div>
          {data.configured ? (
            <Badge tone="success" className="shrink-0 whitespace-nowrap">
              <Check className="size-3" /> {data.source === "env" ? t("fromEnv") : t("ready")}
            </Badge>
          ) : (
            <Badge tone="warning" className="shrink-0 whitespace-nowrap">
              {t("notSet")}
            </Badge>
          )}
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <div className="flex flex-col gap-2">
          <p className="text-sm font-medium">{t("redirect")}</p>
          {data.redirect_uris.map((u) => (
            <CopyRow key={u} value={u} label={t("redirect")} />
          ))}
          <p className="text-xs text-subtle">{t("redirectHint")}</p>
        </div>
        <div className="flex flex-col gap-2">
          <p className="text-sm font-medium">{t("origin")}</p>
          <CopyRow value={data.js_origin} label={t("origin")} />
        </div>
        <form onSubmit={save} className="flex flex-col gap-4 border-t border-border pt-5">
          <Field label={t("clientId")} hint={data.source === "env" ? t("envHint") : t("clientIdHint")} htmlFor="pg-cid">
            <Input id="pg-cid" dir="ltr" required autoComplete="off" placeholder={data.source === "env" ? data.client_id : ""} value={id} onChange={(e) => setClientId(e.target.value)} />
          </Field>
          <Field label={t("clientSecret")} hint={hasSecret ? t("secretKept") : t("secretHint")} error={err ?? undefined} htmlFor="pg-sec">
            <Input id="pg-sec" dir="ltr" type="password" autoComplete="off" required={!hasSecret} placeholder={hasSecret ? "••••••••" : ""} value={secret} onChange={(e) => setSecret(e.target.value)} />
          </Field>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" loading={busy}>
              <KeyRound /> {tc("save")}
            </Button>
            {data.source === "console" && (
              <ConfirmButton
                size="sm"
                aria-label={t("remove")}
                title={t("remove")}
                onConfirm={async () => {
                  try {
                    setData(await api<GoogleSettings>("/platform/settings/google", { method: "DELETE" }));
                    setClientId(null);
                    toast(t("removed"));
                  } catch (e) {
                    toast(errorText(e), "error");
                  }
                }}
              >
                <Trash2 />
              </ConfirmButton>
            )}
            <a
              href="https://console.cloud.google.com/apis/credentials"
              target="_blank"
              rel="noreferrer noopener"
              className="ms-auto inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline"
            >
              {t("openCloud")} <ExternalLink className="size-3.5" />
            </a>
          </div>
          {data.configured && (
            <p className="text-xs text-subtle">
              {t("companies", { n: data.companies_connected })}
              {data.updated_at && data.source === "console" ? ` · ${t("updated", { when: f.ago(data.updated_at) })}` : ""}
            </p>
          )}
        </form>
      </CardContent>
    </Card>
    </div>
  );
}

export function SettingsTab() {
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <GoogleClientCard />
    </div>
  );
}
