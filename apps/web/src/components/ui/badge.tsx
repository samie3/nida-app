import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "@/lib/utils";

const badge = cva("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium", {
  variants: {
    tone: {
      neutral: "bg-surface-muted text-muted",
      accent: "bg-accent-soft text-accent",
      success: "bg-success-soft text-success",
      warning: "bg-warning-soft text-warning",
      danger: "bg-danger-soft text-danger",
    },
  },
  defaultVariants: { tone: "neutral" },
});

export function Badge({
  className,
  tone,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badge>) {
  return <span className={cn(badge({ tone }), className)} {...props} />;
}

export type Health = "green" | "yellow" | "red" | "unknown";

/** Traffic-light health indicator with an accessible label. */
export function StatusDot({ status, label }: { status: Health; label?: string }) {
  const color = {
    green: "bg-success",
    yellow: "bg-warning",
    red: "bg-danger",
    unknown: "bg-subtle",
  }[status];
  return (
    <span className="inline-flex items-center gap-2" title={label}>
      <span className="relative flex size-2.5">
        {status === "green" && (
          <span className={cn("absolute inline-flex size-full animate-ping rounded-full opacity-40", color)} />
        )}
        <span className={cn("relative inline-flex size-2.5 rounded-full", color)} />
      </span>
      {label && <span className="text-sm text-muted">{label}</span>}
    </span>
  );
}
