"use client";
import { CalendarDays, ExternalLink, Link2, Link2Off, RefreshCw } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { GoogleStatus } from "./types";

/**
 * Google Calendar connection: which Google calendar meetings go to, Meet links, and the sync.
 * Meetings themselves (free times, booking, hours) live on the Calendar page; while Google Calendar is
 * connected it is the calendar's provider, so every booking there also lands in Google.
 */
export function CalendarCard({ status, onSaved }: { status: GoogleStatus; onSaved: () => void }) {
  const t = useTranslations("google.calendar");
  const f = useFormat();
  const toast = useToast();
  const errorText = useErrorText();
  const canAdmin = useCan("admin");
  const [calendarId, setCalendarId] = React.useState(status.calendar.calendar_id);
  const [addMeet, setAddMeet] = React.useState(status.calendar.add_meet);
  const [busy, setBusy] = React.useState<"save" | "sync" | null>(null);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy("save");
    try {
      await api("/google/settings", { method: "PATCH", body: { calendar: { calendar_id: calendarId.trim() || "primary", add_meet: addMeet } } });
      toast(t("saved"));
      onSaved();
    } catch (e2) {
      toast(errorText(e2), "error");
    } finally {
      setBusy(null);
    }
  }

  async function sync() {
    setBusy("sync");
    try {
      const r = await api<{ created: number; updated: number; canceled: number }>("/google/calendar/sync", { method: "POST" });
      toast(t("synced", { created: f.number(r.created), updated: f.number(r.updated), canceled: f.number(r.canceled) }));
      onSaved();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  }

  const linked = status.calendar.provider === "google";
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <CalendarDays className="size-4 text-accent" /> {t("title")}
        </CardTitle>
        <CardDescription>{t("body")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={linked ? "success" : "warning"} icon={linked ? Link2 : Link2Off}>{linked ? t("linked") : t("notLinked")}</Badge>
          <span className={cn("text-xs", status.calendar.last_sync_error ? "text-danger" : "text-subtle")}>
            {status.calendar.last_sync_at ? t("lastSync", { when: f.ago(status.calendar.last_sync_at) }) : t("never")}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link href="/calendar" className={buttonVariants({ size: "sm" })}>
            <ExternalLink /> {t("openCalendar")}
          </Link>
          {canAdmin && (
            <Button size="sm" variant="secondary" onClick={sync} loading={busy === "sync"}>
              <RefreshCw /> {t("sync")}
            </Button>
          )}
        </div>
        {canAdmin && (
          <form onSubmit={save} className="flex flex-col gap-4 rounded-2xl bg-surface-muted p-4">
            <Field label={t("calendarId")} hint={t("calendarIdHint")} htmlFor="cal-id">
              <Input id="cal-id" dir="ltr" value={calendarId} onChange={(e) => setCalendarId(e.target.value)} maxLength={300} />
            </Field>
            <div className="flex items-center justify-between gap-3">
              <span className="text-sm font-medium">{t("meet")}</span>
              <Switch checked={addMeet} onChange={setAddMeet} label={t("meet")} />
            </div>
            <p className="text-xs text-subtle">{t("hoursHint")}</p>
            <Button type="submit" loading={busy === "save"} className="self-start">
              {t("save")}
            </Button>
          </form>
        )}
      </CardContent>
    </Card>
  );
}
