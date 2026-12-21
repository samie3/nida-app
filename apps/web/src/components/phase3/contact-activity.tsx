"use client";
import { CalendarCheck, CheckCircle2, Circle, ClipboardList, MessagesSquare, Plus } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import type { Meeting, Task } from "./types";

/** Contact page side card: open the conversation, upcoming meetings, and follow-up tasks. */
export function ContactFollowUps({ contactId }: { contactId: string }) {
  const t = useTranslations("contactActivity");
  const tcal = useTranslations("calendar");
  const f = useFormat();
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  // "Now" is read once when the card opens; the list shows meetings from a day ago up to 90 days ahead.
  const [from] = React.useState(() => new Date(Date.now() - 86_400_000).toISOString());
  const [to] = React.useState(() => new Date(Date.now() + 90 * 86_400_000).toISOString());
  const meetings = useApi<Meeting[]>(`/calendar/meetings?contact_id=${contactId}&start=${encodeURIComponent(from)}&end=${encodeURIComponent(to)}`);
  const tasks = useApi<Task[]>(`/tasks?status=all&contact_id=${contactId}`);
  const [title, setTitle] = React.useState("");
  const [busy, setBusy] = React.useState<string | null>(null);

  const act = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key);
    try {
      await fn();
      tasks.reload();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  };
  const open = (tasks.data ?? []).filter((x) => x.status === "open");
  const done = (tasks.data ?? []).filter((x) => x.status === "done").slice(0, 3);

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2">
          <ClipboardList className="size-4 text-accent" /> {t("title")}
        </CardTitle>
        <Link href={`/inbox?c=${contactId}`} className={buttonVariants({ variant: "secondary", size: "sm" })}>
          <MessagesSquare /> {t("message")}
        </Link>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          <p className="text-xs font-medium text-muted">{t("meetings")}</p>
          {meetings.loading && !meetings.data ? (
            <SkeletonRows rows={1} />
          ) : !meetings.data?.length ? (
            <p className="text-sm text-subtle">{t("noMeetings")}</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {meetings.data.map((m) => (
                <li key={m.id}>
                  <Link href="/calendar" className="flex items-center gap-3 rounded-xl bg-surface-muted px-3 py-2 text-sm transition hover:bg-accent-soft">
                    <CalendarCheck className="size-4 shrink-0 text-accent" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{m.title}</span>
                      <span className="block text-xs text-subtle">{f.dateTime(m.starts_at)}</span>
                    </span>
                    <Badge tone={m.status === "booked" ? "accent" : m.status === "done" ? "success" : "neutral"} icon={statusIcon(m.status)}>{tcal(`status.${m.status}`)}</Badge>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="flex flex-col gap-2 border-t border-border pt-4">
          <p className="text-xs font-medium text-muted">{t("tasks")}</p>
          {tasks.loading && !tasks.data ? (
            <SkeletonRows rows={2} />
          ) : (
            <ul className="flex flex-col gap-1">
              {open.length === 0 && <li className="text-sm text-subtle">{t("noTasks")}</li>}
              {[...open, ...done].map((x) => (
                <li key={x.id} className="flex items-start gap-2 py-1">
                  <button
                    disabled={!canEdit || busy === x.id}
                    aria-label={x.status === "open" ? t("markDone") : t("reopen")}
                    onClick={() => act(x.id, () => api(`/tasks/${x.id}`, { method: "PATCH", body: { status: x.status === "open" ? "done" : "open" } }))}
                    className="mt-0.5 text-subtle transition hover:text-success disabled:opacity-60"
                  >
                    {x.status === "done" ? <CheckCircle2 className="size-4 text-success" /> : <Circle className="size-4" />}
                  </button>
                  <span className={cn("min-w-0 flex-1 text-sm", x.status === "done" && "text-subtle line-through")}>
                    {x.title}
                    {x.due_at && x.status === "open" && <span className="block text-xs text-subtle">{t("due", { when: f.dateTime(x.due_at) })}</span>}
                  </span>
                  {x.source !== "manual" && <Badge className="shrink-0">{t(`source.${x.source}`)}</Badge>}
                </li>
              ))}
            </ul>
          )}
          {canEdit && (
            <form
              className="mt-1 flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (!title.trim()) return;
                void act("new", async () => {
                  await api("/tasks", { method: "POST", body: { title: title.trim(), contact_id: contactId } });
                  setTitle("");
                });
              }}
            >
              <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={t("newTask")} aria-label={t("newTask")} maxLength={300} className="h-9" />
              <Button type="submit" size="sm" variant="secondary" loading={busy === "new"} disabled={!title.trim()} aria-label={t("add")}>
                <Plus />
              </Button>
            </form>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
