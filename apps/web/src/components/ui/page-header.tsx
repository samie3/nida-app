"use client";
import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * True when the section tabs above the page already name it (a top-level page of a section with
 * several pages). The page title is then kept for screen readers only, so the name shows once.
 */
export const TitleShownByTabs = React.createContext(false);

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: React.ReactNode;
}) {
  const shownByTabs = React.useContext(TitleShownByTabs);
  if (shownByTabs && !description && !actions) return <h1 className="sr-only">{title}</h1>;
  return (
    <div
      className={cn(
        "mb-5 flex flex-col gap-3 sm:flex-row sm:justify-between animate-fade-in",
        shownByTabs ? "sm:items-center" : "sm:items-end",
      )}
    >
      <div className="flex min-w-0 flex-col gap-1">
        <h1 className={shownByTabs ? "sr-only" : "text-xl font-semibold leading-tight tracking-tight sm:text-[22px]"}>{title}</h1>
        {description && <p className="max-w-2xl text-sm leading-relaxed text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
