"use client";
import { ArrowLeftRight, GripVertical } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useFormat } from "@/lib/format";
import { cn } from "@/lib/utils";

export type BoardCol<T> = {
  id: string; // "" = no stage
  title: string;
  tone: "neutral" | "accent" | "success" | "danger";
  count: number;
  footer?: React.ReactNode;
  items: T[];
};

const TONE_DOT = { neutral: "bg-subtle", accent: "bg-accent", success: "bg-success", danger: "bg-danger" } as const;

/**
 * Kanban board. Desktop: drag a card to another column (HTML5 drag and drop).
 * Touch screens and keyboards: every card has a "Move to" menu, so nothing depends on dragging.
 */
export function Board<T extends { id: string }>({
  columns,
  renderCard,
  onMove,
  canMove,
  label,
  emptyColumn,
}: {
  columns: BoardCol<T>[];
  renderCard: (item: T) => React.ReactNode;
  onMove: (itemId: string, toColumn: string) => void;
  canMove: boolean;
  label: string;
  emptyColumn: string;
}) {
  const t = useTranslations("crm.board");
  const f = useFormat();
  const [dragging, setDragging] = React.useState<{ id: string; from: string } | null>(null);
  const [over, setOver] = React.useState<string | null>(null);

  return (
    <div
      role="list"
      aria-label={label}
      className="-mx-4 flex snap-x snap-mandatory scroll-px-4 gap-3 overflow-x-auto px-4 pb-4 sm:mx-0 sm:scroll-px-0 sm:px-0 lg:snap-none"
    >
      {columns.map((col) => (
        <section
          key={col.id || "none"}
          role="listitem"
          aria-label={`${col.title} (${f.number(col.count)})`}
          onDragOver={(e) => {
            if (!dragging || !canMove) return;
            e.preventDefault();
            e.dataTransfer.dropEffect = "move";
            if (over !== col.id) setOver(col.id);
          }}
          onDragLeave={(e) => {
            if (!(e.currentTarget as HTMLElement).contains(e.relatedTarget as Node)) setOver(null);
          }}
          onDrop={(e) => {
            e.preventDefault();
            const id = e.dataTransfer.getData("text/plain") || dragging?.id;
            if (id && dragging && dragging.from !== col.id) onMove(id, col.id);
            setDragging(null);
            setOver(null);
          }}
          className={cn(
            "flex w-[82vw] max-w-[300px] shrink-0 snap-start flex-col rounded-xl border border-border bg-bg-subtle/70 p-1.5 transition-[background-color,box-shadow] sm:w-[280px]",
            over === col.id && dragging?.from !== col.id && "bg-accent-soft ring-2 ring-accent/50",
          )}
        >
          <header className="flex items-center gap-2 px-2 pb-2 pt-1.5">
            <span className={cn("size-2 rounded-full", TONE_DOT[col.tone])} aria-hidden />
            <h3 className="flex-1 truncate text-[13px] font-semibold">{col.title}</h3>
            <span className="rounded-md px-1.5 text-xs font-medium tabular text-subtle">{f.number(col.count)}</span>
          </header>
          {col.footer && <div className="px-2.5 pb-2 text-xs text-muted">{col.footer}</div>}
          <div className="flex min-h-24 flex-1 flex-col gap-1.5">
            {col.items.length === 0 ? (
              <div
                className={cn(
                  "flex flex-1 items-center justify-center rounded-lg border border-dashed border-border-strong/60 px-3 py-6 text-center text-xs text-subtle",
                  over === col.id && "border-accent text-accent",
                )}
              >
                {dragging ? t("dropHere") : emptyColumn}
              </div>
            ) : (
              col.items.map((item) => (
                <article
                  key={item.id}
                  draggable={canMove}
                  onDragStart={(e) => {
                    e.dataTransfer.setData("text/plain", item.id);
                    e.dataTransfer.effectAllowed = "move";
                    setDragging({ id: item.id, from: col.id });
                  }}
                  onDragEnd={() => (setDragging(null), setOver(null))}
                  className={cn(
                    "group relative rounded-lg border border-border bg-surface-solid p-3 shadow-card transition-[box-shadow,border-color] hover:border-border-strong hover:shadow-pop",
                    canMove && "cursor-grab active:cursor-grabbing",
                    dragging?.id === item.id && "opacity-40",
                  )}
                >
                  {canMove && (
                    <GripVertical className="absolute end-2 top-3 hidden size-4 text-subtle opacity-0 transition group-hover:opacity-100 md:block" aria-hidden />
                  )}
                  {renderCard(item)}
                  {canMove && (
                    <MoveMenu
                      label={t("moveTo")}
                      current={col.id}
                      columns={columns}
                      onPick={(to) => onMove(item.id, to)}
                    />
                  )}
                </article>
              ))
            )}
          </div>
        </section>
      ))}
    </div>
  );
}

function MoveMenu<T>({
  label,
  current,
  columns,
  onPick,
}: {
  label: string;
  current: string;
  columns: BoardCol<T>[];
  onPick: (to: string) => void;
}) {
  return (
    <label className="mt-2 flex items-center gap-1.5 text-xs text-subtle md:sr-only md:focus-within:not-sr-only">
      <ArrowLeftRight className="size-3.5 shrink-0" aria-hidden />
      <span className="sr-only">{label}</span>
      <select
        aria-label={label}
        value={current}
        onChange={(e) => onPick(e.target.value)}
        onClick={(e) => e.stopPropagation()}
        className="h-7 min-w-0 flex-1 cursor-pointer rounded-lg border border-border bg-transparent px-1.5 text-xs text-muted focus:border-accent focus:outline-none"
      >
        {columns.map((c) => (
          <option key={c.id || "none"} value={c.id}>
            {c.title}
          </option>
        ))}
      </select>
    </label>
  );
}
