"use client";
import { Bot, CalendarClock, CalendarDays, CalendarPlus, ChevronLeft, ChevronRight, Clock, ExternalLink, MapPin, Settings2, UserRound, Video } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { ChannelIcon } from "@/components/phase3/shared";
import { CHANNELS, type CalendarSettings, type Channel, type Meeting, type Slot } from "@/components/phase3/types";
import { useCan, useOrgTimeZone } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useToast } from "@/components/ui/toast";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { Phone, useFormat } from "@/lib/format";
import { ymdIn, zonedMidnight } from "@/lib/timezone";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const DAY_MS = 86_400_000;

/** Saturday-first week (the Saudi calendar week) containing `d`: midnight of that Saturday in the company's zone. */
function weekStart(d: Date, tz: string): Date {
  const [y, m, day] = ymdIn(d, tz).split("-").map(Number);
  const sinceSaturday = (new Date(Date.UTC(y, m - 1, day)).getUTCDay() + 1) % 7;
  const sat = new Date(Date.UTC(y, m - 1, day - sinceSaturday));
  return zonedMidnight(sat.getUTCFullYear(), sat.getUTCMonth() + 1, sat.getUTCDate(), tz);
}

/** Times, days and "YYYY-MM-DD" keys in the company's time zone (Settings → Workspace → Time zone). */
function useTimeFmt() {
  const locale = useLocale();
  const tz = useOrgTimeZone();
  return React.useMemo(() => {
    const tag = locale === "ar" ? "ar-SA" : "en-GB";
    const time = new Intl.DateTimeFormat(tag, { timeStyle: "short", timeZone: tz });
    const day = new Intl.DateTimeFormat(tag, { weekday: "long", day: "numeric", month: "long", timeZone: tz, calendar: "gregory" });
    const short = new Intl.DateTimeFormat(tag, { weekday: "short", day: "numeric", timeZone: tz, calendar: "gregory" });
    const hijri = new Intl.DateTimeFormat(`${tag}-u-ca-islamic-umalqura`, { day: "numeric", month: "long", timeZone: tz });
    return {
      time: (iso: string) => time.format(new Date(iso)),
      day: (d: Date) => day.format(d),
      short: (d: Date) => short.format(d),
      hijri: (d: Date) => hijri.format(d),
      ymd: (d: Date) => ymdIn(d, tz),
      weekStart: (d: Date) => weekStart(d, tz),
    };
  }, [locale, tz]);
}

const STATUS_TONE = { booked: "accent", done: "success", canceled: "neutral", no_show: "warning" } as const;

function MeetingCard({ m, onOpen }: { m: Meeting; onOpen: () => void }) {
  const t = useTranslations("calendar");
  const tf = useTimeFmt();
  return (
    <button
      data-meeting={m.id}
      onClick={onOpen}
      className={cn(
        "group flex w-full items-start gap-3 rounded-2xl border border-border bg-surface-solid p-3 text-start shadow-sm transition hover:-translate-y-px hover:shadow-md lg:flex-col lg:gap-2 lg:p-2.5",
        m.status !== "booked" && "opacity-70",
      )}
    >
      <div className="flex w-16 shrink-0 flex-col items-center rounded-xl bg-accent-soft py-2 text-accent lg:w-full lg:flex-row lg:justify-center lg:gap-1.5 lg:py-1.5">
        <span className="text-sm font-semibold tabular">{tf.time(m.starts_at)}</span>
        <span className="text-[10px] opacity-80 tabular">{tf.time(m.ends_at)}</span>
      </div>
      <div className="min-w-0 flex-1 lg:w-full">
        <p className="truncate font-medium">{m.contact_name || m.title}</p>
        <p className="truncate text-xs text-muted">{m.contact_name ? m.title : <Phone value={m.contact_phone} />}</p>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <Badge tone={STATUS_TONE[m.status]} icon={statusIcon(m.status)}>{t(`status.${m.status}`)}</Badge>
          {m.booked_by === "ai" && (
            <Badge tone="accent" className="gap-1">
              <Bot className="size-3" /> {t("byAi")}
            </Badge>
          )}
          {m.booked_by === "google" && <Badge>{t("byGoogle")}</Badge>}
          {m.meet_url && <Video className="size-3.5 text-accent" aria-label={t("join")} />}
          {m.confirmation?.channel && (
            <span className="flex items-center gap-1 text-[11px] text-subtle">
              <ChannelIcon channel={m.confirmation.channel} className="size-3" /> {t("confirmed")}
            </span>
          )}
        </div>
      </div>
    </button>
  );
}

function ContactPicker({ value, onChange }: { value: { id: string; name: string } | null; onChange: (v: { id: string; name: string } | null) => void }) {
  const t = useTranslations("calendar");
  const [q, setQ] = React.useState("");
  const [query, setQuery] = React.useState("");
  React.useEffect(() => {
    const id = setTimeout(() => setQuery(q.trim()), 250);
    return () => clearTimeout(id);
  }, [q]);
  const { data } = useApi<{ items: { id: string; full_name: string; phone: string | null }[] }>(
    query && !value ? `/contacts?q=${encodeURIComponent(query)}&page_size=6` : null,
  );
  if (value)
    return (
      <div className="flex items-center gap-2 rounded-xl bg-surface-muted px-3 py-2 text-sm">
        <UserRound className="size-4 text-accent" />
        <span className="flex-1 truncate">{value.name}</span>
        <Button variant="ghost" size="sm" onClick={() => onChange(null)}>
          {t("change")}
        </Button>
      </div>
    );
  return (
    <div className="relative">
      <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("searchContact")} aria-label={t("contact")} />
      {data && data.items.length > 0 && (
        <ul className="material absolute inset-x-0 top-full z-10 mt-1 overflow-hidden rounded-xl shadow-lg">
          {data.items.map((c) => (
            <li key={c.id}>
              <button
                className="flex w-full items-center justify-between gap-2 px-3 py-2 text-start text-sm hover:bg-surface-muted"
                onClick={() => (onChange({ id: c.id, name: c.full_name || c.phone || "" }), setQ(""))}
              >
                <span className="truncate">{c.full_name || "—"}</span>
                <Phone value={c.phone} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Day field + the free times of that day; picking a time selects it (booking and moving a meeting). */
function SlotPicker({
  idPrefix,
  day,
  onDay,
  slot,
  onSlot,
  enabled,
}: {
  idPrefix: string;
  day: string;
  onDay: (d: string) => void;
  slot: string | null;
  onSlot: (s: string | null) => void;
  enabled: boolean;
}) {
  const t = useTranslations("calendar");
  const tf = useTimeFmt();
  const { data, loading } = useApi<{ slots: Slot[] }>(enabled ? `/calendar/slots?start=${day}&days=1` : null);
  return (
    <>
      <Field label={t("day")} htmlFor={`${idPrefix}-day`}>
        <Input id={`${idPrefix}-day`} type="date" value={day} min={tf.ymd(new Date())} onChange={(e) => (onDay(e.target.value), onSlot(null))} />
      </Field>
      <div className="flex flex-col gap-2">
        <p className="text-sm font-medium">{t("freeTimes")}</p>
        {loading && !data ? (
          <SkeletonRows rows={2} />
        ) : !data?.slots.length ? (
          <p className="rounded-xl bg-surface-muted p-3 text-sm text-muted">{t("noSlots")}</p>
        ) : (
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
            {data.slots.map((s) => (
              <button
                key={s.start}
                type="button"
                onClick={() => onSlot(s.start)}
                aria-pressed={slot === s.start}
                className={cn(
                  "rounded-xl border px-2 py-2 text-sm tabular transition",
                  slot === s.start ? "border-accent bg-accent text-accent-fg" : "border-border hover:border-accent hover:text-accent",
                )}
              >
                {tf.time(s.start)}
              </button>
            ))}
          </div>
        )}
      </div>
    </>
  );
}

function BookSheet({ open, onClose, onBooked }: { open: boolean; onClose: () => void; onBooked: () => void }) {
  const t = useTranslations("calendar");
  const tc = useTranslations("common");
  const tf = useTimeFmt();
  const toast = useToast();
  const errorText = useErrorText();
  const [contact, setContact] = React.useState<{ id: string; name: string } | null>(null);
  const [day, setDay] = React.useState(tf.ymd(new Date()));
  const [slot, setSlot] = React.useState<string | null>(null);
  const [notes, setNotes] = React.useState("");
  const [confirm, setConfirm] = React.useState(true);
  const [busy, setBusy] = React.useState(false);
  // Open on the first day that still has a free time (late evening, Friday off, ...) instead of an empty today.
  const [picked, setPicked] = React.useState(false);
  const { data: soon } = useApi<{ slots: Slot[] }>(open && !picked ? `/calendar/slots?start=${tf.ymd(new Date())}&days=14` : null);
  React.useEffect(() => {
    const first = soon?.slots[0]?.start;
    if (first && !picked) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setDay(tf.ymd(new Date(first)));
      setPicked(true);
    }
  }, [soon, picked, tf]);
  const book = async () => {
    if (!slot) return;
    setBusy(true);
    try {
      await api("/calendar/meetings", { method: "POST", body: { contact_id: contact?.id ?? null, starts_at: slot, notes, confirm } });
      toast(t("booked"));
      setSlot(null);
      setNotes("");
      setContact(null);
      onBooked();
      onClose();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={t("bookTitle")}
      description={t("bookBody")}
      closeLabel={tc("close")}
      footer={
        <Button className="w-full" disabled={!slot} loading={busy} onClick={book}>
          <CalendarPlus /> {slot ? t("bookAt", { time: tf.time(slot) }) : t("pickSlot")}
        </Button>
      }
    >
      <div className="flex flex-col gap-4">
        <Field label={t("contact")}>
          <ContactPicker value={contact} onChange={setContact} />
        </Field>
        <SlotPicker idPrefix="bk" day={day} onDay={(d) => (setPicked(true), setDay(d))} slot={slot} onSlot={setSlot} enabled={open} />
        <Field label={t("notes")} htmlFor="bk-notes">
          <Textarea id="bk-notes" value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={5000} dir="auto" />
        </Field>
        {contact && (
          <label className="flex items-center justify-between gap-3 rounded-xl bg-surface-muted px-3 py-2.5 text-sm">
            {t("sendConfirmation")}
            <Switch checked={confirm} onChange={setConfirm} label={t("sendConfirmation")} />
          </label>
        )}
      </div>
    </Sheet>
  );
}

function MeetingSheet({ m, onClose, onChanged }: { m: Meeting | null; onClose: () => void; onChanged: () => void }) {
  const t = useTranslations("calendar");
  const tc = useTranslations("common");
  const tf = useTimeFmt();
  const canEdit = useCan("agent");
  const toast = useToast();
  const errorText = useErrorText();
  const [busy, setBusy] = React.useState<string | null>(null);
  const [moving, setMoving] = React.useState(false);
  const [day, setDay] = React.useState(() => tf.ymd(m ? new Date(m.starts_at) : new Date()));
  const [slot, setSlot] = React.useState<string | null>(null);
  if (!m) return null;
  const move = async () => {
    if (!slot) return;
    setBusy("move");
    try {
      await api(`/calendar/meetings/${m.id}`, { method: "PATCH", body: { starts_at: slot } });
      toast(t("moved"));
      onChanged();
      onClose();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  };
  const set = async (status: string) => {
    setBusy(status);
    try {
      await api(`/calendar/meetings/${m.id}`, { method: "PATCH", body: { status } });
      toast(tc("saved"));
      onChanged();
      onClose();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  };
  return (
    <Sheet
      open
      onClose={onClose}
      title={m.contact_name || m.title}
      description={m.title}
      closeLabel={tc("close")}
      footer={
        moving ? (
          <div className="flex w-full gap-2">
            <Button variant="secondary" onClick={() => (setMoving(false), setSlot(null))}>
              {tc("cancel")}
            </Button>
            <Button className="flex-1" disabled={!slot} loading={busy === "move"} onClick={move}>
              <CalendarClock /> {slot ? t("moveTo", { time: tf.time(slot) }) : t("pickSlot")}
            </Button>
          </div>
        ) : undefined
      }
    >
      <div className="flex flex-col gap-4 text-sm">
        <div className="flex flex-col gap-2 rounded-2xl bg-surface-muted p-4">
          <p className="flex items-center gap-2">
            <CalendarDays className="size-4 text-accent" /> {tf.day(new Date(m.starts_at))}
          </p>
          <p className="flex items-center gap-2 tabular">
            <Clock className="size-4 text-accent" /> {tf.time(m.starts_at)} – {tf.time(m.ends_at)}
          </p>
          {m.location && (
            <p className="flex items-center gap-2">
              <MapPin className="size-4 text-accent" /> {m.location}
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge tone={STATUS_TONE[m.status]} icon={statusIcon(m.status)}>{t(`status.${m.status}`)}</Badge>
          <Badge>{m.booked_by === "ai" ? t("byAi") : m.booked_by === "google" ? t("byGoogle") : t("byTeam")}</Badge>
          {m.confirmation?.channel ? (
            <Badge tone="success" className="gap-1">
              <ChannelIcon channel={m.confirmation.channel} className="size-3" /> {t("confirmationSent")}
            </Badge>
          ) : m.confirmation?.tried?.length ? (
            <Badge tone="warning">{t("confirmationFailed")}</Badge>
          ) : null}
        </div>
        {m.notes && <p className="whitespace-pre-wrap rounded-xl border border-border p-3" dir="auto">{m.notes}</p>}
        <div className="flex flex-wrap gap-2">
          {m.meet_url && (
            <a href={m.meet_url} target="_blank" rel="noopener noreferrer" className={buttonVariants({ size: "sm" })}>
              <Video /> {t("join")}
            </a>
          )}
          {m.html_link && (
            <a href={m.html_link} target="_blank" rel="noopener noreferrer" className={buttonVariants({ variant: "secondary", size: "sm" })}>
              <ExternalLink /> {t("openInGoogle")}
            </a>
          )}
          {m.contact_id && (
            <Link href={`/leads/${m.contact_id}`} className={buttonVariants({ variant: "secondary", size: "sm" })}>
              <UserRound /> {t("openContact")}
            </Link>
          )}
          {m.call_id && (
            <Link href={`/calls/${m.call_id}`} className={buttonVariants({ variant: "secondary", size: "sm" })}>
              <Bot /> {t("openCall")}
            </Link>
          )}
        </div>
        {canEdit && m.status === "booked" && moving && (
          <div className="flex flex-col gap-4 border-t border-border pt-4">
            <SlotPicker idPrefix="mv" day={day} onDay={setDay} slot={slot} onSlot={setSlot} enabled />
          </div>
        )}
        {canEdit && m.status === "booked" && !moving && (
          <div className="grid grid-cols-2 gap-2 border-t border-border pt-4 sm:grid-cols-4">
            <Button size="sm" variant="secondary" onClick={() => setMoving(true)}>
              {t("move")}
            </Button>
            <Button size="sm" variant="secondary" loading={busy === "done"} onClick={() => set("done")}>
              {t("markDone")}
            </Button>
            <Button size="sm" variant="secondary" loading={busy === "no_show"} onClick={() => set("no_show")}>
              {t("markNoShow")}
            </Button>
            <Button size="sm" variant="danger-soft" loading={busy === "canceled"} onClick={() => set("canceled")}>
              {t("cancelMeeting")}
            </Button>
          </div>
        )}
      </div>
    </Sheet>
  );
}

const DAY_ORDER = [5, 6, 0, 1, 2, 3, 4]; // Sat..Fri as Python weekday numbers

function SettingsSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useTranslations("calendar");
  const tc = useTranslations("common");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, setData } = useApi<CalendarSettings>(open ? "/calendar/settings" : null);
  const [busy, setBusy] = React.useState(false);
  if (!open) return null;
  const upd = (patch: Partial<CalendarSettings>) => data && setData({ ...data, ...patch });
  const save = async () => {
    if (!data) return;
    setBusy(true);
    try {
      const { providers: _p, timezone: _tz, ...body } = data;
      void _p;
      void _tz;
      setData(await api<CalendarSettings>("/calendar/settings", { method: "PUT", body }));
      toast(tc("saved"));
      onClose();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={t("settingsTitle")}
      description={t("settingsBody")}
      closeLabel={tc("close")}
      footer={
        <Button className="w-full" loading={busy} onClick={save} disabled={!data}>
          {tc("save")}
        </Button>
      }
    >
      {!data ? (
        <SkeletonRows rows={6} />
      ) : (
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-2">
            <p className="text-sm font-medium">{t("workDays")}</p>
            <div className="flex flex-wrap gap-1.5">
              {DAY_ORDER.map((d) => {
                const on = data.days.includes(d);
                return (
                  <button
                    key={d}
                    aria-pressed={on}
                    onClick={() => upd({ days: on ? data.days.filter((x) => x !== d) : [...data.days, d] })}
                    className={cn("rounded-full px-3 py-1.5 text-xs transition", on ? "bg-accent text-accent-fg" : "bg-surface-muted text-muted")}
                  >
                    {t(`weekday.${d}`)}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label={t("from")} htmlFor="cs-start">
              <Input id="cs-start" type="time" value={data.day_start} onChange={(e) => upd({ day_start: e.target.value })} />
            </Field>
            <Field label={t("to")} htmlFor="cs-end">
              <Input id="cs-end" type="time" value={data.day_end} onChange={(e) => upd({ day_end: e.target.value })} />
            </Field>
            <Field label={t("length")} htmlFor="cs-len">
              <Select id="cs-len" value={data.slot_minutes} onChange={(e) => upd({ slot_minutes: Number(e.target.value) })}>
                {[15, 20, 30, 45, 60, 90].map((n) => (
                  <option key={n} value={n}>
                    {t("minutes", { n })}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("buffer")} htmlFor="cs-buf">
              <Select id="cs-buf" value={data.buffer_minutes} onChange={(e) => upd({ buffer_minutes: Number(e.target.value) })}>
                {[0, 5, 10, 15, 30].map((n) => (
                  <option key={n} value={n}>
                    {t("minutes", { n })}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("notice")} htmlFor="cs-notice">
              <Select id="cs-notice" value={data.min_notice_minutes} onChange={(e) => upd({ min_notice_minutes: Number(e.target.value) })}>
                {[0, 30, 60, 120, 240, 1440].map((n) => (
                  <option key={n} value={n}>
                    {n >= 60 ? t("hours", { n: n / 60 }) : t("minutes", { n })}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("horizon")} htmlFor="cs-hz">
              <Select id="cs-hz" value={data.horizon_days} onChange={(e) => upd({ horizon_days: Number(e.target.value) })}>
                {[7, 14, 30, 60].map((n) => (
                  <option key={n} value={n}>
                    {t("days", { n })}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Field label={t("location")} htmlFor="cs-loc">
            <Input id="cs-loc" value={data.location} onChange={(e) => upd({ location: e.target.value })} maxLength={300} dir="auto" />
          </Field>
          <label className="flex items-center justify-between gap-3 rounded-xl bg-surface-muted px-3 py-2.5 text-sm">
            <span>
              {t("avoidPrayer")}
              <span className="block text-xs text-subtle">{t("avoidPrayerHint")}</span>
            </span>
            <Switch checked={data.avoid_prayer} onChange={(v) => upd({ avoid_prayer: v })} label={t("avoidPrayer")} />
          </label>
          <div className="flex flex-col gap-2">
            <p className="text-sm font-medium">{t("confirmVia")}</p>
            <p className="text-xs text-subtle">{t("confirmViaHint")}</p>
            <div className="flex flex-wrap gap-1.5">
              {CHANNELS.map((ch: Channel) => {
                const on = data.confirm_channels.includes(ch);
                return (
                  <button
                    key={ch}
                    aria-pressed={on}
                    onClick={() => upd({ confirm_channels: on ? data.confirm_channels.filter((x) => x !== ch) : [...data.confirm_channels, ch] })}
                    className={cn("flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs transition", on ? "bg-accent text-accent-fg" : "bg-surface-muted text-muted")}
                  >
                    <ChannelIcon channel={ch} className={cn("size-3.5", on && "text-accent-fg")} />
                    {t(`channel.${ch}`)}
                  </button>
                );
              })}
            </div>
          </div>
          <Link href="/integrations?tab=google" className="rounded-xl border border-dashed border-border p-3 text-xs text-subtle transition hover:border-accent hover:text-accent">
            {data.provider === "google" ? t("googleOn") : t("googleOff")}
          </Link>
        </div>
      )}
    </Sheet>
  );
}

export default function CalendarPage() {
  const t = useTranslations("calendar");
  const f = useFormat();
  const tf = useTimeFmt();
  const locale = useLocale();
  const canEdit = useCan("agent");
  const canAdmin = useCan("admin");
  const [start, setStart] = React.useState(() => tf.weekStart(new Date()));
  const [booking, setBooking] = React.useState(false);
  const [settings, setSettings] = React.useState(false);
  const [open, setOpen] = React.useState<Meeting | null>(null);
  const end = new Date(start.getTime() + 7 * DAY_MS);
  const { data, loading, error, reload } = useApi<Meeting[]>(
    `/calendar/meetings?start=${encodeURIComponent(start.toISOString())}&end=${encodeURIComponent(end.toISOString())}`,
  );
  const days = Array.from({ length: 7 }, (_, i) => new Date(start.getTime() + i * DAY_MS + 12 * 3600_000));
  const today = tf.ymd(new Date());
  const Prev = locale === "ar" ? ChevronRight : ChevronLeft;
  const Next = locale === "ar" ? ChevronLeft : ChevronRight;
  const byDay = new Map<string, Meeting[]>();
  for (const m of data ?? []) {
    const k = tf.ymd(new Date(m.starts_at));
    byDay.set(k, [...(byDay.get(k) ?? []), m]);
  }
  const booked = (data ?? []).filter((m) => m.status === "booked").length;

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("subtitle")}
        actions={
          <>
            {canAdmin && (
              <Button variant="secondary" size="icon" aria-label={t("settings")} onClick={() => setSettings(true)}>
                <Settings2 />
              </Button>
            )}
            {canEdit && (
              <Button onClick={() => setBooking(true)}>
                <CalendarPlus /> {t("book")}
              </Button>
            )}
          </>
        }
      />
      <Card className="mb-4 flex flex-wrap items-center gap-3 p-3">
        <div className="flex items-center gap-1">
          <Button variant="ghost" size="icon" aria-label={t("prevWeek")} onClick={() => setStart(tf.weekStart(new Date(start.getTime() - 5 * DAY_MS)))}>
            <Prev />
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setStart(tf.weekStart(new Date()))}>
            {t("thisWeek")}
          </Button>
          <Button variant="ghost" size="icon" aria-label={t("nextWeek")} onClick={() => setStart(tf.weekStart(new Date(start.getTime() + 9 * DAY_MS)))}>
            <Next />
          </Button>
        </div>
        <p className="text-sm font-medium">
          {tf.day(days[0])} – {tf.day(days[6])}
        </p>
        <Badge tone="accent" className="ms-auto">
          {t("weekCount", { count: booked, n: f.number(booked) })}
        </Badge>
      </Card>
      {error && !data ? (
        <Card className="p-6 text-sm text-danger">{t("loadError")}</Card>
      ) : loading && !data ? (
        <Card className="p-6">
          <SkeletonRows rows={5} />
        </Card>
      ) : (
        <div className="grid gap-3 lg:grid-cols-7">
          {days.map((d) => {
            const key = tf.ymd(d);
            const list = byDay.get(key) ?? [];
            const isToday = key === today;
            return (
              <Card key={key} className={cn("flex min-h-36 flex-col animate-fade-in", isToday && "ring-2 ring-accent/40")}>
                {/* Seven narrow columns on desktop: day and Hijri date stack, so neither wraps mid-word. */}
                <div className="flex items-baseline justify-between gap-2 border-b border-border px-3 py-2.5 lg:flex-col lg:items-start lg:gap-0.5">
                  <p className={cn("whitespace-nowrap text-sm font-semibold", isToday && "text-accent")}>{tf.short(d)}</p>
                  <p className="whitespace-nowrap text-[11px] text-subtle">{tf.hijri(d)}</p>
                </div>
                <div className="flex flex-1 flex-col gap-2 p-2">
                  {list.length === 0 ? (
                    <p className="m-auto py-4 text-xs text-subtle">{t("free")}</p>
                  ) : (
                    list.map((m) => <MeetingCard key={m.id} m={m} onOpen={() => setOpen(m)} />)
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      )}
      {data && data.length === 0 && (
        <EmptyState
          className="mt-2"
          icon={CalendarDays}
          title={t("emptyTitle")}
          description={t("emptyBody")}
          action={
            canEdit && (
              <Button size="sm" onClick={() => setBooking(true)}>
                <CalendarPlus /> {t("book")}
              </Button>
            )
          }
        />
      )}
      <BookSheet open={booking} onClose={() => setBooking(false)} onBooked={reload} />
      <MeetingSheet key={open?.id ?? "none"} m={open} onClose={() => setOpen(null)} onChanged={reload} />
      <SettingsSheet open={settings} onClose={() => setSettings(false)} />
    </>
  );
}
