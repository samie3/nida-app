import { Plus } from "lucide-react";

/** Accordion built on <details>: accessible, works without JavaScript. */
export function Faq({ items }: { items: { q: string; a: string }[] }) {
  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-3">
      {items.map(({ q, a }) => (
        <details key={q} className="material group rounded-2xl px-5 py-1 shadow-card transition open:pb-4">
          <summary className="flex items-center justify-between gap-4 py-4 text-start text-[15px] font-medium sm:text-base">
            {q}
            <Plus className="size-5 shrink-0 text-muted transition-transform duration-200 group-open:rotate-45" aria-hidden />
          </summary>
          <p className="text-pretty leading-relaxed text-muted">{a}</p>
        </details>
      ))}
    </div>
  );
}
