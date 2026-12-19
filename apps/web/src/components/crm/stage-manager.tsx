"use client";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import type { Stage } from "@/components/leads/types";
import { Button } from "@/components/ui/button";
import { ConfirmButton } from "@/components/ui/confirm";
import { Input, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useApi } from "@/lib/use-api";

type Kind = "open" | "won" | "lost";
const kindOf = (s: Stage): Kind => (s.is_won ? "won" : s.is_lost ? "lost" : "open");

/** Admins rename, add, delete and reorder pipeline stages (columns of the board). */
export function StageManager({ open, onClose, onChanged }: { open: boolean; onClose: () => void; onChanged: () => void }) {
  const t = useTranslations("crm.stages");
  const tc = useTranslations("common");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, reload, setData } = useApi<Stage[]>(open ? "/pipeline/stages" : null);
  const [name, setName] = React.useState("");
  const [busy, setBusy] = React.useState(false);

  async function run(fn: () => Promise<unknown>, ok?: string) {
    setBusy(true);
    try {
      await fn();
      if (ok) toast(ok);
      reload();
      onChanged();
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  }

  async function swap(i: number, j: number) {
    if (!data || j < 0 || j >= data.length) return;
    const next = [...data];
    [next[i], next[j]] = [next[j], next[i]];
    setData(next);
    await run(() => api("/crm/stages/order", { method: "PUT", body: { stage_ids: next.map((s) => s.id) } }));
  }

  return (
    <Sheet open={open} onClose={onClose} title={t("title")} description={t("subtitle")} closeLabel={tc("close")}>
      {!data ? (
        <SkeletonRows rows={4} />
      ) : (
        <div className="flex flex-col gap-4">
          <ol className="flex flex-col gap-2">
            {data.map((s, i) => (
              <li key={s.id} className="flex items-center gap-2 rounded-2xl border border-border bg-surface-solid p-2">
                <div className="flex flex-col">
                  <button className="rounded-md p-0.5 text-muted hover:bg-surface-muted disabled:opacity-30" disabled={i === 0 || busy} aria-label={t("moveUp")} onClick={() => swap(i, i - 1)}>
                    <ArrowUp className="size-4" />
                  </button>
                  <button className="rounded-md p-0.5 text-muted hover:bg-surface-muted disabled:opacity-30" disabled={i === data.length - 1 || busy} aria-label={t("moveDown")} onClick={() => swap(i, i + 1)}>
                    <ArrowDown className="size-4" />
                  </button>
                </div>
                <Input
                  defaultValue={s.name}
                  aria-label={t("name")}
                  maxLength={120}
                  className="h-9 flex-1"
                  onBlur={(e) => {
                    const v = e.target.value.trim();
                    if (v && v !== s.name) run(() => api(`/pipeline/stages/${s.id}`, { method: "PATCH", body: { name: v } }), tc("saved"));
                  }}
                />
                <Select
                  value={kindOf(s)}
                  aria-label={t("kind")}
                  className="h-9 w-28"
                  onChange={(e) => {
                    const k = e.target.value as Kind;
                    run(() => api(`/pipeline/stages/${s.id}`, { method: "PATCH", body: { is_won: k === "won", is_lost: k === "lost" } }), tc("saved"));
                  }}
                >
                  <option value="open">{t("kinds.open")}</option>
                  <option value="won">{t("kinds.won")}</option>
                  <option value="lost">{t("kinds.lost")}</option>
                </Select>
                <ConfirmButton size="sm" aria-label={tc("delete")} onConfirm={() => run(() => api(`/pipeline/stages/${s.id}`, { method: "DELETE" }), tc("deleted"))}>
                  <Trash2 />
                </ConfirmButton>
              </li>
            ))}
          </ol>
          <p className="text-xs text-subtle">{t("deleteHint")}</p>
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              const v = name.trim();
              if (!v) return;
              run(async () => {
                await api("/pipeline/stages", { method: "POST", body: { name: v, position: data.length } });
                setName("");
              }, t("added"));
            }}
          >
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder={t("newPlaceholder")} aria-label={t("newPlaceholder")} maxLength={120} />
            <Button type="submit" variant="secondary" disabled={!name.trim() || busy}>
              <Plus /> {tc("add")}
            </Button>
          </form>
        </div>
      )}
    </Sheet>
  );
}
