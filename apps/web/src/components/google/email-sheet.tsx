"use client";
import { ArrowDownLeft, ArrowUpRight, Mail, Send, Settings2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Button, buttonVariants } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import type { GoogleStatus } from "./types";

type GmailMsg = {
  id: string;
  direction: "out" | "in";
  from_email: string;
  to_email: string;
  subject: string;
  snippet: string;
  sent_at: string | null;
};

type Lead = { id: string; full_name: string; email: string | null };

/** "Email" button on a lead's page: opens a panel that sends from the company's Gmail. */
export function EmailButton({ contact, onSent }: { contact: Lead; onSent: () => void }) {
  const t = useTranslations("google.email");
  const [open, setOpen] = React.useState(false);
  return (
    <>
      <Button
        size="sm"
        variant="secondary"
        onClick={() => setOpen(true)}
        disabled={!contact.email}
        title={contact.email ? undefined : t("noEmail")}
      >
        <Mail /> {t("button")}
      </Button>
      {open && <EmailSheet contact={contact} onClose={() => setOpen(false)} onSent={onSent} />}
    </>
  );
}

function EmailSheet({ contact, onClose, onSent }: { contact: Lead; onClose: () => void; onSent: () => void }) {
  const t = useTranslations("google.email");
  const tc = useTranslations("common");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const status = useApi<GoogleStatus>("/google/status");
  const ready = status.data?.status === "connected" && status.data.features.includes("gmail");
  const history = useApi<GmailMsg[]>(ready ? `/google/gmail/messages?contact_id=${contact.id}` : null);
  const [subject, setSubject] = React.useState("");
  const [body, setBody] = React.useState("");
  const [busy, setBusy] = React.useState(false);

  async function send(e?: React.FormEvent) {
    e?.preventDefault();
    if (!subject.trim() || !body.trim()) return;
    setBusy(true);
    try {
      await api("/google/gmail/send", { method: "POST", body: { contact_id: contact.id, subject: subject.trim(), body } });
      toast(t("sent"));
      onSent();
      onClose();
    } catch (e2) {
      toast(errorText(e2), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet
      open
      onClose={onClose}
      title={t("title", { name: contact.full_name || contact.email || "" })}
      closeLabel={tc("close")}
      footer={
        ready ? (
          <>
            <Button variant="ghost" onClick={onClose}>
              {tc("cancel")}
            </Button>
            <Button onClick={() => send()} loading={busy} disabled={!subject.trim() || !body.trim()}>
              <Send className="rtl:-scale-x-100" /> {busy ? t("sending") : t("send")}
            </Button>
          </>
        ) : undefined
      }
    >
      {!status.data ? (
        <SkeletonRows rows={3} />
      ) : !ready ? (
        <div className="flex flex-col items-start gap-4 rounded-2xl bg-surface-muted p-5 text-sm">
          <p>{t("notConnected")}</p>
          <Link href="/integrations?tab=google" className={buttonVariants({ size: "sm" })}>
            <Settings2 /> {t("setup")}
          </Link>
        </div>
      ) : (
        <div className="flex flex-col gap-5">
          <form onSubmit={send} className="flex flex-col gap-4">
            <div className="grid gap-3 rounded-2xl bg-surface-muted p-3 text-sm">
              <div className="flex gap-3">
                <span className="w-12 shrink-0 text-subtle">{t("from")}</span>
                <span className="truncate" dir="ltr">
                  {status.data.account_email}
                </span>
              </div>
              <div className="flex gap-3">
                <span className="w-12 shrink-0 text-subtle">{t("to")}</span>
                <span className="truncate" dir="ltr">
                  {contact.email}
                </span>
              </div>
            </div>
            <Field label={t("subject")} htmlFor="em-subject">
              <Input id="em-subject" value={subject} maxLength={300} required dir="auto" onChange={(e) => setSubject(e.target.value)} />
            </Field>
            <Field label={t("body")} hint={t("bodyHint")} htmlFor="em-body">
              <Textarea id="em-body" value={body} maxLength={20000} required dir="auto" className="min-h-48" onChange={(e) => setBody(e.target.value)} />
            </Field>
          </form>
          <div>
            <p className="mb-2 text-sm font-medium">{t("history")}</p>
            {history.loading && !history.data ? (
              <SkeletonRows rows={2} />
            ) : (history.data ?? []).length === 0 ? (
              <p className="text-sm text-subtle">{t("noHistory")}</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {history.data!.slice(0, 10).map((m) => {
                  const Icon = m.direction === "out" ? ArrowUpRight : ArrowDownLeft;
                  return (
                    <li key={m.id} className="flex gap-3 rounded-2xl bg-surface-muted p-3">
                      <span
                        className={cn(
                          "flex size-7 shrink-0 items-center justify-center rounded-full",
                          m.direction === "out" ? "bg-accent-soft text-accent" : "bg-success-soft text-success",
                        )}
                      >
                        <Icon className="size-3.5" />
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium" dir="auto">
                          {m.subject || "—"}
                        </p>
                        <p className="line-clamp-2 text-xs text-muted" dir="auto">
                          {m.snippet}
                        </p>
                        {m.sent_at && <p className="mt-0.5 text-[11px] text-subtle">{f.ago(m.sent_at)}</p>}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>
      )}
    </Sheet>
  );
}
