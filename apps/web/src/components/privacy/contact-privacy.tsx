"use client";
import { Download, ShieldAlert, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { useToast } from "@/components/ui/toast";
import { useRouter } from "@/i18n/navigation";
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";

type Summary = { tables: Record<string, number>; calls: number; recordings: number; on_dnc: boolean };

/** PDPL tools on a contact page (admins): download everything about this person, or erase it all. */
export function ContactPrivacy({ contactId, name }: { contactId: string; name: string }) {
  const t = useTranslations("privacy.contact");
  const tc = useTranslations("common");
  const f = useFormat();
  const locale = useLocale();
  const toast = useToast();
  const errorText = useErrorText();
  const router = useRouter();
  const [downloading, setDownloading] = React.useState(false);
  const [erasing, setErasing] = React.useState(false);
  const [open, setOpen] = React.useState(false);
  const [word, setWord] = React.useState("");
  const { data } = useApi<Summary>(`/privacy/contacts/${contactId}/summary`);
  const confirmWord = locale === "ar" ? "حذف" : "ERASE";

  async function download() {
    setDownloading(true);
    try {
      const res = await fetch(`/api/privacy/contacts/${contactId}/export`, { credentials: "same-origin", headers: { "X-Requested-With": "nida" } });
      if (!res.ok) throw new ApiError(res.status, res.status === 403 ? "insufficient_role" : "error");
      const blob = await res.blob();
      const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "personal-data.zip";
      const url = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: name });
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      toast(t("downloaded"));
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setDownloading(false);
    }
  }

  async function erase() {
    setErasing(true);
    try {
      await api(`/privacy/contacts/${contactId}/erase`, { method: "POST", body: { confirm: word } });
      toast(t("erased"));
      router.replace("/leads");
    } catch (e) {
      toast(e instanceof ApiError && e.detail === "confirm_word_mismatch" ? t("wordMismatch", { word: confirmWord }) : errorText(e), "error");
      setErasing(false);
    }
  }

  const records = data ? Object.entries(data.tables).reduce((n, [k, v]) => (k === "contact" ? n : n + v), 0) : null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShieldAlert className="size-4 text-accent" /> {t("title")}
        </CardTitle>
        <CardDescription>{t("subtitle")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {data && (
          <p className="text-xs text-muted">
            {t("holding", { records: f.number(records ?? 0), calls: f.number(data.calls), recordings: f.number(data.recordings) })}
          </p>
        )}
        <Button variant="secondary" size="sm" loading={downloading} onClick={download}>
          <Download /> {t("download")}
        </Button>
        <Button variant="danger-soft" size="sm" onClick={() => (setWord(""), setOpen(true))}>
          <Trash2 /> {t("erase")}
        </Button>
      </CardContent>
      <Sheet open={open} onClose={() => setOpen(false)} title={t("eraseTitle", { name: name || "—" })} description={t("eraseBody")} closeLabel={tc("close")}>
        <div className="flex flex-col gap-4">
          <ul className="flex list-disc flex-col gap-1.5 ps-5 text-sm text-muted">
            <li>{t("eraseItems.calls", { n: f.number(data?.calls ?? 0), count: data?.calls ?? 0 })}</li>
            <li>{t("eraseItems.recordings", { n: f.number(data?.recordings ?? 0), count: data?.recordings ?? 0 })}</li>
            <li>{t("eraseItems.timeline")}</li>
            <li>{t("eraseItems.deals")}</li>
          </ul>
          {data?.on_dnc && <p className="rounded-2xl bg-warning-soft p-3 text-xs text-warning">{t("dncKept")}</p>}
          <p className="rounded-2xl bg-surface-muted p-3 text-xs text-muted">{t("tipExportFirst")}</p>
          <Field label={t("typeWord", { word: confirmWord })} htmlFor="erase-word">
            <Input id="erase-word" value={word} onChange={(e) => setWord(e.target.value)} autoComplete="off" />
          </Field>
          <Button variant="danger" loading={erasing} disabled={word.trim().toUpperCase() !== confirmWord.toUpperCase()} onClick={erase}>
            <Trash2 /> {t("eraseNow")}
          </Button>
        </div>
      </Sheet>
    </Card>
  );
}
