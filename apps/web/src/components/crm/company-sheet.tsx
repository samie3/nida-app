"use client";
import { useTranslations } from "next-intl";
import * as React from "react";
import { PhoneInput } from "@/components/ui/phone-input";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import type { Company } from "./types";

export function CompanySheet({
  open,
  onClose,
  company,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  company: Pick<Company, "id" | "name" | "website" | "industry" | "phone"> | null;
  onSaved: (id: string) => void;
}) {
  const t = useTranslations("crm.companies");
  const tc = useTranslations("common");
  const toast = useToast();
  const errorText = useErrorText();
  const [busy, setBusy] = React.useState(false);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const body = Object.fromEntries(["name", "website", "industry", "phone"].map((k) => [k, String(fd.get(k) ?? "").trim()]));
    setBusy(true);
    try {
      const saved = company
        ? await api<{ id: string }>(`/companies/${company.id}`, { method: "PATCH", body })
        : await api<{ id: string }>("/companies", { method: "POST", body });
      toast(company ? tc("saved") : t("created"));
      onSaved(saved.id);
      onClose();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet open={open} onClose={onClose} title={company ? t("editTitle") : t("newTitle")} closeLabel={tc("close")}>
      <form key={company?.id ?? "new"} className="flex flex-col gap-4" onSubmit={submit}>
        <Field label={t("name")} htmlFor="co-name">
          <Input id="co-name" name="name" required maxLength={200} defaultValue={company?.name ?? ""} />
        </Field>
        <Field label={t("industry")} htmlFor="co-industry">
          <Input id="co-industry" name="industry" maxLength={120} defaultValue={company?.industry ?? ""} placeholder={t("industryPlaceholder")} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("website")} htmlFor="co-web">
            <Input id="co-web" name="website" maxLength={300} dir="ltr" defaultValue={company?.website ?? ""} placeholder="example.sa" />
          </Field>
          <Field label={t("phone")} htmlFor="co-phone">
            <PhoneInput id="co-phone" name="phone" maxLength={32} defaultValue={company?.phone ?? ""} placeholder="011xxxxxxx" />
          </Field>
        </div>
        <Button type="submit" loading={busy} className="mt-2">
          {tc("save")}
        </Button>
      </form>
    </Sheet>
  );
}
