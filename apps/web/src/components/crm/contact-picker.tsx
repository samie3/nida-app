"use client";
import { Search, X } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import type { ContactPage } from "@/components/leads/types";
import { Input } from "@/components/ui/input";
import { useApi } from "@/lib/use-api";

/** Search-as-you-type picker for one lead. */
export function ContactPicker({
  value,
  onChange,
  id,
}: {
  value: { id: string; name: string } | null;
  onChange: (v: { id: string; name: string } | null) => void;
  id?: string;
}) {
  const t = useTranslations("crm.picker");
  const [q, setQ] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  React.useEffect(() => {
    const h = setTimeout(() => setDebounced(q), 200);
    return () => clearTimeout(h);
  }, [q]);
  const { data, loading } = useApi<ContactPage>(!value && debounced.trim() ? `/contacts?${new URLSearchParams({ q: debounced, page_size: "6" })}` : null);

  if (value)
    return (
      <div className="flex h-10 items-center justify-between rounded-xl border border-border bg-surface-solid/70 px-3.5 text-sm">
        <span className="truncate">{value.name}</span>
        <button type="button" onClick={() => onChange(null)} aria-label={t("clear")} className="rounded-full p-1 text-muted hover:bg-surface-muted">
          <X className="size-4" />
        </button>
      </div>
    );
  return (
    <div className="relative">
      <Search className="pointer-events-none absolute inset-y-0 start-3 my-auto size-4 text-subtle" />
      <Input id={id} value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("placeholder")} className="ps-9" autoComplete="off" />
      {debounced.trim() && (
        <ul role="listbox" className="absolute inset-x-0 top-11 z-10 overflow-hidden rounded-2xl border border-border bg-surface-solid shadow-xl">
          {loading && !data ? (
            <li className="px-3 py-2.5 text-sm text-subtle">{t("searching")}</li>
          ) : !data?.items.length ? (
            <li className="px-3 py-2.5 text-sm text-subtle">{t("none")}</li>
          ) : (
            data.items.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  role="option"
                  aria-selected={false}
                  className="flex w-full items-center justify-between gap-3 px-3 py-2.5 text-start text-sm hover:bg-surface-muted"
                  onClick={() => (onChange({ id: c.id, name: c.full_name || c.phone || c.email || "—" }), setQ(""))}
                >
                  <span className="truncate">{c.full_name || "—"}</span>
                  <span dir="ltr" className="shrink-0 text-xs text-subtle tabular">
                    {c.phone ?? c.email}
                  </span>
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
