"use client";
import { Download, Inbox, Mail, Search, Users } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { GoogleStatus } from "./types";

export function GmailCard({ status, onChange }: { status: GoogleStatus; onChange: () => void }) {
  const t = useTranslations("google.gmail");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const canAdmin = useCan("admin");
  const [busy, setBusy] = React.useState(false);

  async function check() {
    setBusy(true);
    try {
      const r = await api<{ added: number }>("/google/gmail/poll", { method: "POST" });
      toast(t("checked", { n: f.number(r.added) }));
      onChange();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Mail className="size-4 text-accent" /> {t("title")}
        </CardTitle>
        <CardDescription>{t("body")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="flex items-start gap-2 rounded-2xl bg-surface-muted p-3 text-sm text-muted">
          <Inbox className="mt-0.5 size-4 shrink-0 text-accent" /> {t("how")}
        </p>
        <div className="flex flex-wrap items-center gap-3">
          {canAdmin && (
            <Button size="sm" variant="secondary" onClick={check} loading={busy}>
              {t("check")}
            </Button>
          )}
          {status.gmail.last_poll_at && (
            <span className={cn("text-xs", status.gmail.last_poll_error ? "text-danger" : "text-subtle")}>
              {t("lastCheck", { when: f.ago(status.gmail.last_poll_at) })}
            </span>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

type Preview = { total: number; with_phone: number; with_email: number; sample: string[][] };

export function ContactsCard() {
  const t = useTranslations("google.contacts");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const canEdit = useCan("agent");
  const [preview, setPreview] = React.useState<Preview | null>(null);
  const [tag, setTag] = React.useState("Google");
  const [busy, setBusy] = React.useState<"preview" | "import" | null>(null);
  const [result, setResult] = React.useState<{ created: number; updated: number } | null>(null);

  async function run(kind: "preview" | "import") {
    setBusy(kind);
    try {
      if (kind === "preview") {
        setPreview(await api<Preview>("/google/contacts/preview", { method: "POST" }));
        setResult(null);
      } else {
        const r = await api<{ created: number; updated: number }>("/google/contacts/import", { method: "POST", body: { tag } });
        setResult(r);
        toast(t("imported", { created: f.number(r.created), updated: f.number(r.updated) }));
      }
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Users className="size-4 text-accent" /> {t("title")}
        </CardTitle>
        <CardDescription>{t("body")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {canEdit && !preview && (
          <Button size="sm" variant="secondary" className="self-start" onClick={() => run("preview")} loading={busy === "preview"}>
            <Search /> {t("preview")}
          </Button>
        )}
        {preview && (
          <div className="flex flex-col gap-3 animate-fade-in">
            <p className="rounded-2xl bg-surface-muted p-3 text-sm">
              {t("found", { total: f.number(preview.total), phone: f.number(preview.with_phone), email: f.number(preview.with_email) })}
            </p>
            {preview.sample.length > 0 && (
              <ul className="divide-y divide-[var(--border)] rounded-2xl border border-border text-sm">
                {preview.sample.slice(0, 3).map((r, i) => (
                  <li key={i} className="flex items-center justify-between gap-3 px-3 py-2">
                    <span className="truncate" dir="auto">
                      {r[0] || "—"}
                    </span>
                    <span className="truncate text-xs text-subtle" dir="ltr">
                      {r[1] || r[2]}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {!result && preview.total > 0 && (
              <div className="flex flex-wrap items-end gap-2">
                <Field label={t("tag")} htmlFor="gc-tag" className="min-w-40 flex-1">
                  <Input id="gc-tag" value={tag} maxLength={64} onChange={(e) => setTag(e.target.value)} />
                </Field>
                <Button onClick={() => run("import")} loading={busy === "import"}>
                  <Download /> {t("import", { n: f.number(preview.total) })}
                </Button>
              </div>
            )}
            {result && (
              <p className="rounded-2xl bg-success-soft p-3 text-sm text-success" role="status">
                {t("imported", { created: f.number(result.created), updated: f.number(result.updated) })}
              </p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
