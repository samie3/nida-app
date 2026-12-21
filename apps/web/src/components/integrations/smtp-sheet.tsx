"use client";
import { AlertTriangle, ExternalLink, KeyRound, Send, Server, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { GoogleMark } from "@/components/google/google-tab";
import { Button, buttonVariants } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { cn } from "@/lib/utils";
import {
  APP_PASSWORD_URL,
  MICROSOFT_SMTP_AUTH_URL,
  SMTP_PRESETS,
  cleanPassword,
  guessPreset,
  presetById,
  smtpConfig,
  switchedSecurity,
  type SmtpForm,
  type SmtpPresetId,
  type SmtpSecurity,
} from "./smtp-presets";

/* Small brand marks drawn inline (no external images). */
function GmailMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 48 48" className={className} aria-hidden>
      <path fill="#4285F4" d="M6 40h7V22L4 15v22a3 3 0 0 0 2 3z" />
      <path fill="#34A853" d="M35 40h7a3 3 0 0 0 2-3V15l-9 7z" />
      <path fill="#FBBC05" d="M35 10v12l9-7v-3c0-3.7-4.2-5.8-7.2-3.6z" />
      <path fill="#EA4335" d="M13 22V10l11 8.2L35 10v12l-11 8.2z" />
      <path fill="#C5221F" d="M4 12v3l9 7V10l-1.8-1.6C8.2 6.2 4 8.3 4 12z" />
    </svg>
  );
}
function HostingerMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 48 48" className={className} aria-hidden>
      <rect width="48" height="48" rx="10" fill="#673DE6" />
      <path fill="#fff" d="M14 9l8 4v9l12 .1V13l8-4v30l-8-4v-8.7H22V39l-8-4z" />
    </svg>
  );
}
function OutlookMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 48 48" className={className} aria-hidden>
      <rect x="14" y="8" width="30" height="32" rx="3" fill="#28A8EA" />
      <rect x="4" y="12" width="24" height="24" rx="3" fill="#0078D4" />
      <ellipse cx="16" cy="24" rx="6" ry="7" fill="none" stroke="#fff" strokeWidth="3.2" />
    </svg>
  );
}
const ServerMark = ({ className }: { className?: string }) => <Server className={cn("text-muted", className)} aria-hidden />;

const MARK: Record<SmtpPresetId, (p: { className?: string }) => React.ReactNode> = {
  gmail: GmailMark,
  workspace: GoogleMark,
  hostinger: HostingerMark,
  outlook: OutlookMark,
  custom: ServerMark,
};

export type SmtpTestResult = { ok: boolean; code?: string; to: string };

/** The fix for an SMTP error, as a link the person can press (falls back to a plain message). */
export function SmtpErrorNote({ code, onFixServer, switchTo }: { code: string; onFixServer?: () => void; switchTo?: { mode: string; apply: () => void } }) {
  const t = useTranslations("integrations.smtp");
  const key = t.has(`err.${code}`) ? code : "smtp_error";
  const link = key === "smtp_app_password" ? APP_PASSWORD_URL : key === "smtp_microsoft_auth" ? MICROSOFT_SMTP_AUTH_URL : null;
  const serverFix = ["smtp_host", "smtp_tls", "smtp_connect"].includes(key) && onFixServer;
  return (
    <div role="alert" className="flex flex-col gap-2 rounded-xl bg-danger-soft p-3 text-sm text-danger">
      <p className="flex items-start gap-2">
        <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden /> {t(`err.${key}`)}
      </p>
      {link && (
        <a href={link} target="_blank" rel="noopener noreferrer" className={cn(buttonVariants({ variant: "secondary", size: "sm" }), "self-start")}>
          {key === "smtp_app_password" ? t("createAppPassword") : t("howToFix")} <ExternalLink />
        </a>
      )}
      {(serverFix || (key === "smtp_tls" && switchTo)) && (
        <div className="flex flex-wrap gap-2">
          {key === "smtp_tls" && switchTo && (
            <Button type="button" variant="secondary" size="sm" onClick={switchTo.apply}>
              <ShieldCheck /> {t("switchTo", { mode: switchTo.mode })}
            </Button>
          )}
          {serverFix && (
            <Button type="button" variant="secondary" size="sm" onClick={onFixServer}>
              <Server /> {t("checkServer")}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

/** Add an email (SMTP) account: one-tap presets, App Password help, a real test email. */
export function SmtpSheet({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: () => void }) {
  const t = useTranslations("integrations.smtp");
  const tc = useTranslations("common");
  const toast = useToast();
  const errorText = useErrorText();
  const [f, setF] = React.useState<SmtpForm>({ preset: "gmail", email: "", fromName: "", fromAddress: "", host: "", port: "", security: "" });
  const [picked, setPicked] = React.useState(false); // the person chose a preset: stop guessing from the email
  const [password, setPassword] = React.useState("");
  const [busy, setBusy] = React.useState<"test" | "save" | null>(null);
  const [result, setResult] = React.useState<SmtpTestResult | null>(null);
  const advanced = React.useRef<HTMLDetailsElement>(null);
  const preset = presetById(f.preset);
  const set = <K extends keyof SmtpForm>(k: K, v: SmtpForm[K]) => {
    setF((x) => ({ ...x, [k]: v }));
    setResult(null);
  };

  const choose = (id: SmtpPresetId) => {
    setPicked(true);
    const p = presetById(id);
    setF((x) => ({ ...x, preset: id, host: id === "custom" ? x.host : "", port: id === "custom" ? x.port || String(p.port) : "", security: "" }));
    setResult(null);
    if (id === "custom" && advanced.current) advanced.current.open = true;
  };

  const onEmail = (v: string) => {
    const guess = guessPreset(v);
    setF((x) => ({ ...x, email: v, preset: !picked && guess ? guess : x.preset }));
    setResult(null);
  };

  /** The TLS handshake failed: offer the other security mode, with its usual port. */
  const switchSecurity = (form: SmtpForm) => {
    const next = switchedSecurity(smtpConfig(form));
    return {
      mode: next.security === "ssl" ? "SSL" : "STARTTLS",
      apply: () => {
        setF((x) => ({ ...x, ...next }));
        setResult(null);
        if (advanced.current) advanced.current.open = true;
      },
    };
  };
  const config = smtpConfig(f);
  const ready = config.host && config.username.includes("@") && password.trim().length > 0;

  async function sendTest() {
    setBusy("test");
    setResult(null);
    try {
      const r = await api<SmtpTestResult>("/integrations/smtp/test", { method: "POST", body: { config, password: cleanPassword(password) } });
      setResult(r);
      if (r.ok) toast(t("testSent", { to: r.to }));
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      setBusy(null);
    }
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy("save");
    try {
      await api("/integrations/keys", { method: "POST", body: { provider: "smtp", key: cleanPassword(password), label: config.username, config } });
      toast(t("saved"));
      onSaved();
      onClose();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Sheet open={open} onClose={onClose} title={t("title")} description={t("subtitle")} closeLabel={tc("close")}>
      <form onSubmit={save} className="flex flex-col gap-4">
        <div role="radiogroup" aria-label={t("provider")} className="flex flex-wrap gap-2">
          {SMTP_PRESETS.map((p) => {
            const Mark = MARK[p.id];
            const on = f.preset === p.id;
            return (
              <button
                key={p.id}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => choose(p.id)}
                className={cn(
                  "flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm font-medium transition",
                  on ? "border-accent bg-accent-soft text-fg" : "border-border text-muted hover:bg-surface-muted",
                )}
              >
                <Mark className="size-4" />
                {t(`presets.${p.id}`)}
              </button>
            );
          })}
        </div>

        {preset.appPassword && (
          <div className="flex flex-wrap items-center gap-3 rounded-xl bg-accent-soft/60 px-3 py-2.5 text-sm">
            <KeyRound className="size-4 shrink-0 text-accent" aria-hidden />
            <span className="min-w-0 flex-1">{t("appPasswordHint")}</span>
            <a href={APP_PASSWORD_URL} target="_blank" rel="noopener noreferrer" className={buttonVariants({ variant: "secondary", size: "sm" })}>
              {t("createAppPassword")} <ExternalLink />
            </a>
          </div>
        )}

        <Field label={t("email")} htmlFor="smtp-email">
          <Input id="smtp-email" type="email" dir="ltr" required autoComplete="off" placeholder="name@company.com" value={f.email} onChange={(e) => onEmail(e.target.value)} />
        </Field>
        <Field label={preset.appPassword ? t("appPassword") : t("password")} htmlFor="smtp-pass" hint={preset.appPassword ? t("appPasswordFormat") : t("passwordHint")}>
          <Input
            id="smtp-pass"
            type="password"
            dir="ltr"
            required
            autoComplete="new-password"
            spellCheck={false}
            placeholder={preset.appPassword ? "xxxx xxxx xxxx xxxx" : ""}
            value={password}
            onChange={(e) => {
              setPassword(e.target.value);
              setResult(null);
            }}
          />
        </Field>
        <Field label={t("fromName")} htmlFor="smtp-name" hint={t("fromNameHint")}>
          <Input id="smtp-name" dir="auto" maxLength={120} value={f.fromName} onChange={(e) => set("fromName", e.target.value)} />
        </Field>

        <details ref={advanced} className="group rounded-2xl bg-surface-muted/70 p-4" open={f.preset === "custom" || undefined}>
          <summary className="cursor-pointer select-none text-sm font-medium">{t("server")}</summary>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <Field label={t("fromAddress")} htmlFor="smtp-from" hint={t("fromAddressHint")}>
              <Input id="smtp-from" type="email" dir="ltr" maxLength={120} placeholder={f.email || "name@company.com"} value={f.fromAddress} onChange={(e) => set("fromAddress", e.target.value)} />
            </Field>
            <Field label={t("host")} htmlFor="smtp-host">
              <Input id="smtp-host" dir="ltr" maxLength={120} required={f.preset === "custom"} placeholder={preset.host || "smtp.company.com"} value={f.host} onChange={(e) => set("host", e.target.value)} />
            </Field>
            <Field label={t("port")} htmlFor="smtp-port">
              <Input id="smtp-port" dir="ltr" inputMode="numeric" maxLength={5} placeholder={String(preset.port)} value={f.port} onChange={(e) => set("port", e.target.value.replace(/\D/g, ""))} />
            </Field>
            <Field label={t("security")} htmlFor="smtp-sec" hint={t("securityHint")}>
              <Select id="smtp-sec" value={f.security} onChange={(e) => set("security", e.target.value as SmtpSecurity)}>
                <option value="">{t("securityAuto")}</option>
                <option value="ssl">SSL</option>
                <option value="starttls">STARTTLS</option>
              </Select>
            </Field>
          </div>
        </details>

        {result && !result.ok && (
          <SmtpErrorNote
            code={result.code ?? "smtp_error"}
            switchTo={switchSecurity(f)}
            onFixServer={() => {
              if (advanced.current) advanced.current.open = true;
              document.getElementById("smtp-host")?.focus();
            }}
          />
        )}
        {result?.ok && <p className="rounded-xl bg-success-soft px-3 py-2 text-sm text-success">{t("testSent", { to: result.to })}</p>}

        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="secondary" onClick={sendTest} loading={busy === "test"} disabled={!ready}>
            {busy !== "test" && <Send />} {t("sendTest")}
          </Button>
          <Button type="submit" loading={busy === "save"} disabled={!ready} className="ms-auto">
            <KeyRound /> {t("save")}
          </Button>
        </div>
      </form>
    </Sheet>
  );
}
