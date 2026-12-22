"use client";
import { Mail, MessageCircle, MessageSquareText } from "lucide-react";
import { useTranslations } from "next-intl";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { PlatformIcon } from "@/components/social/platform-icon";
import { isSocialChannel } from "@/lib/social";
import type { Channel, Message, MessageChannel } from "./types";

const ICON = { sms: MessageSquareText, whatsapp: MessageCircle, email: Mail } as const;
const TONE: Record<Channel, string> = {
  whatsapp: "text-success",
  sms: "text-accent",
  email: "text-warning",
};

export function ChannelIcon({ channel, className }: { channel: MessageChannel; className?: string }) {
  if (isSocialChannel(channel)) return <PlatformIcon platform={channel} className={className} />;
  const Icon = ICON[channel] ?? MessageSquareText;
  return <Icon aria-hidden className={cn("size-4", TONE[channel], className)} />;
}

export function ChannelBadge({ channel }: { channel: MessageChannel }) {
  const t = useTranslations("inbox");
  return (
    <Badge className="gap-1.5">
      <ChannelIcon channel={channel} className="size-3.5" />
      {t(`channel.${channel}`)}
    </Badge>
  );
}

export function MessageStatus({ m }: { m: Message }) {
  const t = useTranslations("inbox");
  if (m.direction === "in") return null;
  const tone = m.status === "failed" || m.status === "blocked" ? "text-danger" : m.status === "queued" ? "text-warning" : "text-subtle";
  const reason = m.error ? (t.has(`reason.${m.error}`) ? t(`reason.${m.error}`) : m.error.split(":")[0]) : null;
  return (
    <span className={cn("text-[11px]", tone)}>
      {t(`status.${m.status}`)}
      {reason && ` · ${reason}`}
    </span>
  );
}

/** Initials avatar (works for Arabic and Latin names). */
export function Avatar({ name, className }: { name: string; className?: string }) {
  const letters = (name || "?")
    .trim()
    .replace(/^@/, "") // social handles: "@sara" -> "S"
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0])
    .join("");
  return (
    <div className={cn("flex size-10 shrink-0 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent", className)}>
      {letters || "?"}
    </div>
  );
}

export function minutesToParts(m: number): { n: number; unit: "minutes" | "hours" | "days" } {
  if (m && m % 1440 === 0) return { n: m / 1440, unit: "days" };
  if (m && m % 60 === 0) return { n: m / 60, unit: "hours" };
  return { n: m, unit: "minutes" };
}

export const UNIT_MINUTES = { minutes: 1, hours: 60, days: 1440 } as const;
