"use client";
import { MessageCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import type { AnyPlatform } from "@/lib/social";
import { cn } from "@/lib/utils";

/** Simple one-colour glyphs so each platform is recognisable at a glance (lucide has no brand icons). */
function Glyph({ platform, className }: { platform: Exclude<AnyPlatform, "whatsapp">; className?: string }) {
  const common = { viewBox: "0 0 24 24", className: cn("size-4", className), "aria-hidden": true } as const;
  if (platform === "instagram")
    return (
      <svg {...common} fill="none" stroke="currentColor" strokeWidth={2}>
        <rect x="3" y="3" width="18" height="18" rx="5" />
        <circle cx="12" cy="12" r="4" />
        <circle cx="17.5" cy="6.5" r="1" fill="currentColor" stroke="none" />
      </svg>
    );
  if (platform === "x")
    return (
      <svg {...common} fill="currentColor">
        <path d="M17.8 3h3.1l-6.8 7.8L22 21h-6.2l-4.9-6.4L5.3 21H2.2l7.3-8.3L2 3h6.4l4.4 5.8L17.8 3Zm-1.1 16.2h1.7L7.4 4.7H5.6l11.1 14.5Z" />
      </svg>
    );
  return (
    <svg {...common} fill="currentColor">
      <path d="M16.6 3c.3 2.2 1.6 3.6 3.9 3.8v3.1c-1.4.1-2.6-.3-3.9-1.1v5.6c0 7-7.6 9.2-10.7 4.2-2-3.2-.8-8.9 5.6-9.1v3.2c-.5.1-1 .2-1.5.4-1.4.5-2.2 1.4-2 3 .5 3.1 6.2 4 5.7-2V3h2.9Z" />
    </svg>
  );
}

const TONE: Record<AnyPlatform, string> = {
  instagram: "text-[#d6249f]",
  x: "text-fg",
  tiktok: "text-fg",
  whatsapp: "text-success",
};

export function PlatformIcon({ platform, className }: { platform: AnyPlatform; className?: string }) {
  if (platform === "whatsapp") return <MessageCircle aria-hidden className={cn("size-4", TONE.whatsapp, className)} />;
  return <Glyph platform={platform} className={cn(TONE[platform], className)} />;
}

/** Icon with the platform name as tooltip and accessible name. */
export function PlatformMark({ platform, className }: { platform: AnyPlatform; className?: string }) {
  const t = useTranslations("social.platform");
  return (
    <span role="img" aria-label={t(platform)} data-tip={t(platform)} className="inline-flex">
      <PlatformIcon platform={platform} className={className} />
    </span>
  );
}
