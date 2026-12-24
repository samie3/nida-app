import type { LucideIcon } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className,
}: {
  icon: LucideIcon;
  title: string;
  description?: string;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center justify-center gap-3 px-6 py-14 text-center animate-fade-in", className)}>
      {/* Icon on a soft tile with a faint ring of "ripples" behind it. */}
      <div className="relative mb-1 flex size-12 items-center justify-center rounded-xl border border-border bg-surface-solid text-accent shadow-card">
        <span aria-hidden className="absolute -inset-3 rounded-2xl border border-dashed border-border" />
        <Icon className="size-5" aria-hidden />
      </div>
      <div className="flex max-w-sm flex-col gap-1">
        <p className="text-[15px] font-semibold">{title}</p>
        {description && <p className="text-sm leading-relaxed text-muted">{description}</p>}
      </div>
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}
