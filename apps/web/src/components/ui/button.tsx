import { cva, type VariantProps } from "class-variance-authority";
import { Loader2 } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

export const buttonVariants = cva(
  "inline-flex select-none items-center justify-center gap-2 whitespace-nowrap rounded-lg font-medium transition-[background-color,border-color,color,box-shadow,transform,opacity] duration-150 active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        // Solid brand button with a faint top highlight (reads as a raised key, like Stripe / Linear).
        primary:
          "bg-accent text-accent-fg shadow-[inset_0_1px_0_rgb(255_255_255/0.14),0_1px_2px_rgb(16_24_40/0.12)] hover:bg-accent-hover",
        secondary: "border border-border bg-surface-solid text-fg shadow-card hover:border-border-strong hover:bg-surface-muted",
        ghost: "text-muted hover:bg-surface-hover hover:text-fg",
        outline: "border border-border-strong text-fg hover:bg-surface-muted",
        danger: "bg-danger text-white shadow-[0_1px_2px_rgb(16_24_40/0.12)] hover:opacity-90",
        "danger-soft": "bg-danger-soft text-danger hover:bg-danger hover:text-white",
      },
      size: {
        sm: "h-8 px-3 text-[13px]",
        // 40px on phones (easy to tap), 36px on desktop (dense like Linear).
        md: "h-10 px-4 text-sm sm:h-9 sm:px-3.5",
        lg: "h-11 px-5 text-[15px]",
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
