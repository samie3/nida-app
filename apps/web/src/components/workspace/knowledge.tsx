"use client";
import { BookOpenText, FilePlus2, FileText, StickyNote, Trash2, UploadCloud } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { useCan } from "@/components/shell/me-context";
import { Badge } from "@/components/ui/badge";
import { statusIcon } from "@/components/ui/status-icons";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input, Textarea } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { useFormat } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

type Doc = { id: string; title: string; filename: string; size_bytes: number; status: string; text_chars: number; chunks: number; created_at: string };
const STATUS_TONE: Record<string, "success" | "warning" | "danger" | "neutral"> = { extracted: "success", unsupported: "warning", failed: "danger", uploaded: "neutral" };

export function KnowledgeTab() {
  const t = useTranslations("workspace.knowledge");
  const tfix = useTranslations("fix");
  const tc = useTranslations("common");
  const f = useFormat();
  const canEdit = useCan("admin");
  const toast = useToast();
  const errorText = useErrorText();
  const { data, loading, reload } = useApi<Doc[]>("/knowledge");
  const [drag, setDrag] = React.useState(false);
  const [uploading, setUploading] = React.useState(0);
  const [note, setNote] = React.useState<{ title: string; text: string } | null>(null);
  const [preview, setPreview] = React.useState<{ doc: Doc; chunks: { idx: number; content: string }[] } | null>(null);
  const inputRef = React.useRef<HTMLInputElement>(null);

  async function upload(files: FileList | File[]) {
    const list = Array.from(files);
    setUploading((n) => n + list.length);
    for (const file of list) {
      const form = new FormData();
      form.append("file", file);
      try {
        const doc = await api<Doc>("/knowledge", { method: "POST", form });
        toast(doc.status === "extracted" ? t("uploaded", { name: doc.title }) : t(`status.${doc.status}`), doc.status === "failed" ? "error" : "success");
      } catch (e) {
        toast(errorText(e), "error");
      } finally {
        setUploading((n) => n - 1);
      }
    }
    reload();
  }

  async function saveNote() {
    if (!note) return;
    try {
      await api("/knowledge/note", { method: "POST", body: note });
      toast(tc("saved"));
      setNote(null);
      reload();
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function open(doc: Doc) {
    const chunks = await api<{ idx: number; content: string }[]>(`/knowledge/${doc.id}/chunks`).catch(() => []);
    setPreview({ doc, chunks });
  }

  async function remove(doc: Doc) {
    await api(`/knowledge/${doc.id}`, { method: "DELETE" }).catch((e) => toast(errorText(e), "error"));
    toast(tc("deleted"));
    setPreview(null);
    reload();
  }

  const kb = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

  return (
    <div className="flex flex-col gap-4">
      {canEdit && (
        <div
          onDragOver={(e) => (e.preventDefault(), setDrag(true))}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            upload(e.dataTransfer.files);
          }}
          className={cn(
            "material flex flex-col items-center gap-3 rounded-[var(--radius-card)] border-2 border-dashed px-6 py-10 text-center transition-all",
            drag ? "scale-[1.01] border-accent bg-accent-soft" : "border-border-strong",
          )}
        >
          <div className="flex size-14 items-center justify-center rounded-2xl bg-accent-soft text-accent">
            <UploadCloud className={cn("size-7", uploading > 0 && "animate-bounce")} />
          </div>
          <div>
            <p className="font-semibold">{uploading > 0 ? t("uploading") : t("dropTitle")}</p>
            <p className="text-sm text-muted">{t("dropBody")}</p>
          </div>
          <div className="flex flex-wrap justify-center gap-2">
            <Button onClick={() => inputRef.current?.click()} loading={uploading > 0}>
              <FilePlus2 /> {t("choose")}
            </Button>
            <Button variant="secondary" onClick={() => setNote({ title: "", text: "" })}>
              <StickyNote /> {t("pasteText")}
            </Button>
          </div>
          <input ref={inputRef} type="file" multiple hidden accept=".pdf,.docx,.txt,.md,.csv" onChange={(e) => e.target.files && upload(e.target.files)} />
        </div>
      )}

      <Card>
        {loading && !data ? (
          <div className="p-6">
            <SkeletonRows rows={3} />
          </div>
        ) : !data?.length ? (
          <EmptyState
            icon={BookOpenText}
            title={t("emptyTitle")}
            description={t("emptyBody")}
            action={
              canEdit && (
                <Button size="sm" onClick={() => inputRef.current?.click()}>
                  <UploadCloud /> {tfix("uploadFile")}
                </Button>
              )
            }
          />
        ) : (
          <ul className="divide-y divide-[var(--border)]">
            {data.map((d) => (
              <li key={d.id}>
                <button onClick={() => open(d)} className="flex w-full items-center gap-3 px-4 py-3.5 text-start transition hover:bg-surface-muted sm:px-6">
                  <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-surface-muted text-muted">
                    {d.filename ? <FileText className="size-5" /> : <StickyNote className="size-5" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">{d.title}</p>
                    <p className="truncate text-xs text-subtle">
                      {d.filename ? `${d.filename} · ${kb(d.size_bytes)}` : t("note")} · {f.ago(d.created_at)}
                    </p>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <Badge tone={STATUS_TONE[d.status] ?? "neutral"} icon={statusIcon(d.status)}>{t(`status.${d.status}`)}</Badge>
                    {d.chunks > 0 && <span className="text-[11px] text-subtle">{t("chunks", { n: d.chunks })}</span>}
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Sheet
        open={!!note}
        onClose={() => setNote(null)}
        title={t("pasteText")}
        description={t("pasteHint")}
        closeLabel={tc("close")}
        footer={
          <>
            <Button variant="secondary" onClick={() => setNote(null)}>
              {tc("cancel")}
            </Button>
            <Button onClick={saveNote} disabled={!note?.title.trim() || !note?.text.trim()}>
              {tc("save")}
            </Button>
          </>
        }
      >
        {note && (
          <div className="flex flex-col gap-4">
            <Field label={t("noteTitle")} htmlFor="kn-title">
              <Input id="kn-title" value={note.title} onChange={(e) => setNote({ ...note, title: e.target.value })} autoFocus />
            </Field>
            <Field label={t("noteText")} htmlFor="kn-text">
              <Textarea id="kn-text" className="min-h-64" value={note.text} onChange={(e) => setNote({ ...note, text: e.target.value })} />
            </Field>
          </div>
        )}
      </Sheet>

      <Sheet
        open={!!preview}
        onClose={() => setPreview(null)}
        title={preview?.doc.title ?? ""}
        description={preview ? t("previewHint", { n: preview.chunks.length }) : undefined}
        closeLabel={tc("close")}
        footer={
          canEdit && preview ? (
            <Button variant="danger-soft" onClick={() => remove(preview.doc)}>
              <Trash2 /> {tc("delete")}
            </Button>
          ) : undefined
        }
      >
        <div className="flex flex-col gap-3">
          {preview?.chunks.length === 0 && <p className="text-sm text-muted">{t(`status.${preview.doc.status}`)}</p>}
          {preview?.chunks.map((c) => (
            <div key={c.idx} dir="auto" className="rounded-xl bg-surface-muted p-3 text-sm leading-relaxed whitespace-pre-wrap">
              {c.content}
            </div>
          ))}
        </div>
      </Sheet>
    </div>
  );
}
