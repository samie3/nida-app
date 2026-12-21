/** Email (SMTP) presets: one tap fills the server, port and security. Pure code, unit-tested. */
export type SmtpSecurity = "ssl" | "starttls" | "";
export type SmtpPresetId = "gmail" | "workspace" | "hostinger" | "outlook" | "custom";

export type SmtpPreset = {
  id: SmtpPresetId;
  host: string;
  port: number;
  security: SmtpSecurity;
  /** Google accounts need an App Password (with 2-Step Verification), not the normal password. */
  appPassword: boolean;
};

export const APP_PASSWORD_URL = "https://myaccount.google.com/apppasswords";
export const MICROSOFT_SMTP_AUTH_URL =
  "https://learn.microsoft.com/exchange/clients-and-mobile-in-exchange-online/authenticated-client-smtp-submission";

export const SMTP_PRESETS: SmtpPreset[] = [
  { id: "gmail", host: "smtp.gmail.com", port: 587, security: "starttls", appPassword: true },
  { id: "workspace", host: "smtp.gmail.com", port: 587, security: "starttls", appPassword: true },
  { id: "hostinger", host: "smtp.hostinger.com", port: 465, security: "ssl", appPassword: false },
  { id: "outlook", host: "smtp.office365.com", port: 587, security: "starttls", appPassword: false },
  { id: "custom", host: "", port: 587, security: "", appPassword: false },
];

export const presetById = (id: SmtpPresetId): SmtpPreset => SMTP_PRESETS.find((p) => p.id === id) ?? SMTP_PRESETS[4];

const PERSONAL: Record<string, SmtpPresetId> = {
  "gmail.com": "gmail",
  "googlemail.com": "gmail",
  "outlook.com": "outlook",
  "hotmail.com": "outlook",
  "live.com": "outlook",
  "msn.com": "outlook",
};

/** Pick the preset from the email address when the domain gives it away (gmail.com, outlook.com…). */
export function guessPreset(email: string): SmtpPresetId | null {
  const domain = email.trim().toLowerCase().split("@")[1] ?? "";
  return PERSONAL[domain] ?? null;
}

/** Google shows App Passwords as "abcd efgh ijkl mnop"; the spaces are not part of it. */
export function cleanPassword(value: string): string {
  const v = value.trim();
  return /^[A-Za-z]{4}( [A-Za-z]{4}){3}$/.test(v) ? v.replace(/ /g, "") : v;
}

/** The port decides the security unless the person picked one: 465 = SSL, everything else STARTTLS. */
export function securityFor(port: number, chosen: SmtpSecurity = ""): "ssl" | "starttls" {
  if (chosen) return chosen;
  return port === 465 ? "ssl" : "starttls";
}

export type SmtpForm = {
  preset: SmtpPresetId;
  email: string;
  fromName: string;
  fromAddress: string;
  host: string;
  port: string;
  security: SmtpSecurity;
};

/** The non-secret settings saved with the key (the password is the key itself). */
export function smtpConfig(f: SmtpForm): Record<string, string> {
  const p = presetById(f.preset);
  const host = (f.preset === "custom" ? f.host : f.host || p.host).trim();
  const port = Number(f.port || p.port) || 587;
  const email = f.email.trim();
  return {
    host,
    port: String(port),
    security: securityFor(port, f.preset === "custom" ? f.security : f.security || p.security),
    username: email,
    from_address: (f.fromAddress || email).trim(),
    from_name: f.fromName.trim(),
  };
}

/**
 * The TLS handshake failed: the other security mode to try. Standard ports follow the mode
 * (465 SSL, 587 STARTTLS); a custom port such as 2525 stays as typed.
 */
export function switchedSecurity(config: { port?: string; security?: string }): { security: "ssl" | "starttls"; port: string } {
  const security = config.security === "ssl" ? "starttls" : "ssl";
  const std = !config.port || config.port === "465" || config.port === "587";
  return { security, port: std ? (security === "ssl" ? "465" : "587") : (config.port ?? "") };
}
