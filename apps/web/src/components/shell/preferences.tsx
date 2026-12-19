"use client";
import { Languages, Monitor, Moon, Sun } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useTheme } from "next-themes";
import * as React from "react";
import { usePathname, useRouter } from "@/i18n/navigation";
import { cn } from "@/lib/utils";

export function ThemeSwitch({ className }: { className?: string }) {
  const t = useTranslations("shell");
  const { theme, setTheme } = useTheme();
  const [mounted, setMounted] = React.useState(false);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- standard next-themes hydration guard
  React.useEffect(() => setMounted(true), []);
  const options = [
    { v: "light", icon: Sun, label: t("light") },
    { v: "dark", icon: Moon, label: t("dark") },
    { v: "system", icon: Monitor, label: t("system") },
  ];
  return (
    <div role="radiogroup" aria-label={t("theme")} className={cn("flex rounded-xl bg-surface-muted p-0.5", className)}>
      {options.map(({ v, icon: Icon, label }) => (
        <button
          key={v}
          role="radio"
          aria-checked={mounted && theme === v}
          title={label}
          aria-label={label}
          onClick={() => setTheme(v)}
          className={cn(
            "flex flex-1 items-center justify-center rounded-[10px] py-1.5 text-muted transition",
            mounted && theme === v && "bg-surface-solid text-fg shadow-sm",
          )}
        >
          <Icon className="size-4" />
        </button>
      ))}
    </div>
  );
}

export function LocaleSwitch({ className }: { className?: string }) {
  const t = useTranslations("shell");
  const locale = useLocale();
  const router = useRouter();
  const pathname = usePathname();
  const next = locale === "ar" ? "en" : "ar";
  return (
    <button
      onClick={() => router.replace(pathname, { locale: next })}
      className={cn(
        "flex items-center gap-2 rounded-xl px-3 py-2 text-sm text-muted transition hover:bg-surface-muted hover:text-fg",
        className,
      )}
      aria-label={t("language")}
    >
      <Languages className="size-4" />
      {next === "ar" ? "العربية" : "English"}
    </button>
  );
}
