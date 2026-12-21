import { cva, type VariantProps } from "class-variance-authority";
import { Loader2 } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

export const buttonVariants = cva(
  "inline-flex select-none items-center justify-center gap-2 whitespace-nowrap rounded-xl font-medium transition-all duration-150 active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "bg-accent text-accent-fg shadow-sm hover:bg-accent-hover",
        secondary: "material text-fg shadow-sm hover:bg-surface-muted",
        ghost: "text-muted hover:bg-surface-muted hover:text-fg",
        outline: "border border-border-strong text-fg hover:bg-surface-muted",
        danger: "bg-danger text-white shadow-sm hover:opacity-90",
        "danger-soft": "bg-danger-soft text-danger hover:opacity-90",
      },
      size: {
        sm: "h-8 px-3 text-sm",
        md: "h-10 px-4 text-sm",
        lg: "h-12 px-6 text-base",
        icon: "size-9",
      },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  loading?: boolean;
}

export function Button({ className, variant, size, loading, children, disabled, title, ...props }: ButtonProps) {
  // Icon-only buttons show their label as our own tooltip (see TooltipLayer) instead of the browser's title.
  const own = (props as { "data-tip"?: string })["data-tip"];
  const tip = own ?? (size === "icon" ? (title ?? props["aria-label"]) : undefined);
  return (
    <button
      title={tip ? undefined : title}
      aria-label={tip && !props["aria-label"] ? tip : undefined}
      data-tip={tip}
      className={cn(buttonVariants({ variant, size }), className)}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading && <Loader2 className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}
