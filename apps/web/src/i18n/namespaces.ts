/**
 * Which message namespaces each part of the website sends to the browser.
 *
 * Every page used to carry every message of the whole product (~250 KB of text inside the HTML, even on the
 * sign-in page). Now the public pages ship only what they use; the signed-in app still gets everything
 * (it is one app where any screen can open any other without a reload).
 *
 * Server components are not affected: they read every message on the server. Only client components need
 * their namespace listed here. `tests/namespaces.test.ts` follows the imports of each route group and fails
 * when a group uses a namespace that is missing below, so a new screen cannot show raw keys by accident.
 */

type Messages = Record<string, unknown>;

/** Used by the root layout and the pages outside the groups (not found, health, go links). */
export const ROOT_NAMESPACES = ["common", "errors", "validation", "fix", "pwa", "health", "go"] as const;

/** Public marketing pages: (site). */
export const SITE_NAMESPACES = [...ROOT_NAMESPACES, "site", "shell", "nav", "phoneInput"] as const;

/** Sign-in, sign-up, verify e-mail, unsubscribe, first-run setup: (auth). */
export const AUTH_NAMESPACES = [
  ...ROOT_NAMESPACES,
  "auth",
  "authPanel",
  "signup",
  "verify",
  "onboarding",
  "unsubscribe",
  "shell",
  "nav",
  "phoneInput",
] as const;

/** Only the listed top-level namespaces (missing ones are skipped). */
export function pickMessages(messages: Messages, namespaces: readonly string[]): Messages {
  const out: Messages = {};
  for (const ns of namespaces) if (ns in messages) out[ns] = messages[ns];
  return out;
}
