"use client";
import { Plus } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import type { LucideIcon } from "lucide-react";
import { useCan } from "@/components/shell/me-context";
import { useOpenParam } from "@/components/ui/fix-hint";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmButton } from "@/components/ui/confirm";
import { EmptyState } from "@/components/ui/empty-state";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { api, type Role } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useApi } from "@/lib/use-api";

/**
 * Reusable list + side-sheet editor for simple workspace tables
 * (products, instructions, team). Each caller supplies the row view and the form.
 */
export function CrudList<T extends { id: string }, F>({
  endpoint,
  ns,
  icon,
  empty,
  toForm,
  fromForm,
  renderRow,
  renderForm,
  writeRole = "admin",
}: {
  endpoint: string;
  ns: string;
  icon: LucideIcon;
  empty: F;
  toForm: (item: T) => F;
  fromForm: (form: F) => unknown;
  renderRow: (item: T) => React.ReactNode;
  renderForm: (form: F, set: (patch: Partial<F>) => void) => React.ReactNode;
  writeRole?: Role;
}) {
  const t = useTranslations(ns);
  const tc = useTranslations("common");
  const canEdit = useCan(writeRole);
  const toast = useToast();
  const errorText = useErrorText();
  const { data, loading, reload } = useApi<T[]>(endpoint);
  const [editing, setEditing] = React.useState<{ id: string | null; form: F } | null>(null);
  useOpenParam((what) => what === "add" && canEdit && setEditing({ id: null, form: empty })); // e.g. /workspace?tab=products&open=add
  const [saving, setSaving] = React.useState(false);

  const set = (patch: Partial<F>) => setEditing((e) => (e ? { ...e, form: { ...e.form, ...patch } } : e));

  async function save(e?: React.FormEvent) {
    e?.preventDefault();
    if (!editing) return;
    setSaving(true);
    try {
      await api(editing.id ? `${endpoint}/${editing.id}` : endpoint, {
        method: editing.id ? "PATCH" : "POST",
        body: fromForm(editing.form),
      });
      toast(tc("saved"));
      setEditing(null);
      reload();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setSaving(false);
    }
  }

  async function remove(id: string) {
    try {
      await api(`${endpoint}/${id}`, { method: "DELETE" });
      toast(tc("deleted"));
      setEditing(null);
      reload();
    } catch (err) {
      toast(errorText(err), "error");
    }
  }

  return (
    <>
      <Card>
        <div className="flex items-center justify-between gap-3 border-b border-border p-4 sm:px-6">
          <div>
            <p className="font-semibold">{t("title")}</p>
            <p className="text-sm text-muted">{t("subtitle")}</p>
          </div>
          {canEdit && (
            <Button onClick={() => setEditing({ id: null, form: empty })} size="sm">
              <Plus /> {t("add")}
            </Button>
          )}
        </div>
        {loading && !data ? (
          <div className="p-6">
            <SkeletonRows rows={3} />
          </div>
        ) : !data?.length ? (
          <EmptyState
            icon={icon}
            title={t("emptyTitle")}
            description={t("emptyBody")}
            action={canEdit && <Button onClick={() => setEditing({ id: null, form: empty })}><Plus /> {t("add")}</Button>}
          />
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {data.map((item) => (
              <li key={item.id}>
                <button
                  className="w-full px-4 py-3.5 text-start transition hover:bg-surface-muted disabled:cursor-default disabled:hover:bg-transparent sm:px-6"
                  onClick={() => setEditing({ id: item.id, form: toForm(item) })}
                  disabled={!canEdit}
                >
                  {renderRow(item)}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Sheet
        open={!!editing}
        onClose={() => setEditing(null)}
        title={editing?.id ? t("edit") : t("add")}
        closeLabel={tc("close")}
        footer={
          <>
            {editing?.id && (
              <ConfirmButton className="me-auto" onConfirm={() => remove(editing.id!)}>
                {tc("delete")}
              </ConfirmButton>
            )}
            <Button variant="secondary" onClick={() => setEditing(null)}>
              {tc("cancel")}
            </Button>
            <Button onClick={() => save()} loading={saving}>
              {tc("save")}
            </Button>
          </>
        }
      >
        {editing && (
          <form onSubmit={save} className="flex flex-col gap-4">
            {renderForm(editing.form, set)}
            <button type="submit" hidden />
          </form>
        )}
      </Sheet>
    </>
  );
}
