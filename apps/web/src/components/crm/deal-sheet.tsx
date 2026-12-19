"use client";
import { Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import type { Stage } from "@/components/leads/types";
import { Button } from "@/components/ui/button";
import { ConfirmButton } from "@/components/ui/confirm";
import { Field, Input, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { ContactPicker } from "./contact-picker";
import type { Deal } from "./types";

/** Create or edit a deal. `deal` = null for a new one; `contact` pre-selects the lead. */
export function DealSheet({
  open,
  onClose,
  deal,
  stages,
  contact,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  deal: Deal | null;
  stages: Stage[];
  contact?: { id: string; name: string } | null;
  onSaved: () => void;
}) {
  const t = useTranslations("crm.deals");
  const tc = useTranslations("common");
  const toast = useToast();
  const errorText = useErrorText();
  const [busy, setBusy] = React.useState(false);
  const [who, setWho] = React.useState<{ id: string; name: string } | null>(null);
  React.useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reset the picker each time the sheet opens
    if (open) setWho(deal?.contact_id ? { id: deal.contact_id, name: deal.contact_name ?? "—" } : (contact ?? null));
  }, [open, deal, contact]);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const value = String(fd.get("value_sar") ?? "").trim();
    const body = {
      title: String(fd.get("title") ?? "").trim(),
      value_sar: value === "" ? null : value,
      stage_id: (fd.get("stage_id") as string) || null,
      status: fd.get("status"),
      contact_id: who?.id ?? null,
    };
    setBusy(true);
    try {
      if (deal) await api(`/deals/${deal.id}`, { method: "PATCH", body });
      else await api("/deals", { method: "POST", body });
      toast(deal ? tc("saved") : t("created"));
      onSaved();
      onClose();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={deal ? t("editTitle") : t("newTitle")}
      description={t("sheetHint")}
      closeLabel={tc("close")}
    >
      <form key={deal?.id ?? "new"} className="flex flex-col gap-4" onSubmit={submit}>
        <Field label={t("dealTitle")} htmlFor="deal-title">
          <Input id="deal-title" name="title" required maxLength={200} defaultValue={deal?.title ?? ""} placeholder={t("titlePlaceholder")} />
        </Field>
        <Field label={t("contact")} htmlFor="deal-contact" hint={t("contactHint")}>
          <ContactPicker id="deal-contact" value={who} onChange={setWho} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t("value")} htmlFor="deal-value">
            <Input id="deal-value" name="value_sar" inputMode="decimal" dir="ltr" pattern="^\d{0,9}(\.\d{1,2})?$" defaultValue={deal?.value_sar ?? ""} placeholder="0" />
          </Field>
          <Field label={t("status")} htmlFor="deal-status">
            <Select id="deal-status" name="status" defaultValue={deal?.status ?? "open"}>
              <option value="open">{t("statuses.open")}</option>
              <option value="won">{t("statuses.won")}</option>
              <option value="lost">{t("statuses.lost")}</option>
            </Select>
          </Field>
        </div>
        <Field label={t("stage")} htmlFor="deal-stage">
          <Select id="deal-stage" name="stage_id" defaultValue={deal?.stage_id ?? stages[0]?.id ?? ""}>
            <option value="">{t("noStage")}</option>
            {stages.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
        </Field>
        <div className="flex items-center justify-between gap-2 pt-2">
          {deal ? (
            <ConfirmButton
              size="sm"
              onConfirm={async () => {
                try {
                  await api(`/deals/${deal.id}`, { method: "DELETE" });
                  toast(tc("deleted"));
                  onSaved();
                  onClose();
                } catch (err) {
                  toast(errorText(err), "error");
                }
              }}
            >
              <Trash2 /> {tc("delete")}
            </ConfirmButton>
          ) : (
            <span />
          )}
          <Button type="submit" loading={busy}>
            {tc("save")}
          </Button>
        </div>
      </form>
    </Sheet>
  );
}
