import { getRequestConfig } from "next-intl/server";
import { hasLocale } from "next-intl";
import { brandName } from "@/config/brand";
import { DEFAULT_TIME_ZONE } from "@/lib/timezone";
import { routing } from "./routing";

type Messages = Record<string, unknown>;

/** Deep-merge message files so each area can keep its own file (fewer merge conflicts). */
function merge(target: Messages, source: Messages): Messages {
  for (const [k, v] of Object.entries(source)) {
    const cur = target[k];
    target[k] =
      v && typeof v === "object" && cur && typeof cur === "object"
        ? merge({ ...(cur as Messages) }, v as Messages)
        : v;
  }
  return target;
}

export default getRequestConfig(async ({ requestLocale }) => {
  const requested = await requestLocale;
  const locale = hasLocale(routing.locales, requested) ? requested : routing.defaultLocale;
  const base = (await import(`../../messages/${locale}.json`)).default as Messages;
  const site = (await import(`../../messages/site/${locale}.json`)).default as Messages;
  const account = (await import(`../../messages/account/${locale}.json`)).default as Messages;
  const platform = (await import(`../../messages/platform/${locale}.json`)).default as Messages;
  const phase3 = (await import(`../../messages/phase3/${locale}.json`)).default as Messages;
  const google = (await import(`../../messages/google/${locale}.json`)).default as Messages;
  const smart = (await import(`../../messages/smart/${locale}.json`)).default as Messages;
  const telephony = (await import(`../../messages/telephony/${locale}.json`)).default as Messages;
  const ux = (await import(`../../messages/ux/${locale}.json`)).default as Messages;
  const simbox = (await import(`../../messages/simbox/${locale}.json`)).default as Messages;
  const sync = (await import(`../../messages/sync/${locale}.json`)).default as Messages;
  const intg = (await import(`../../messages/intg/${locale}.json`)).default as Messages;
  const ui = (await import(`../../messages/ui/${locale}.json`)).default as Messages;
  const social = (await import(`../../messages/social/${locale}.json`)).default as Messages;
  const messages = [site, account, platform, phase3, google, smart, telephony, ux, simbox, sync, intg, ui, social].reduce((acc, m) => merge(acc, m), { ...base } as Messages);
  // The product name comes from src/config/brand.ts (single place to rename): every "{brand}" in the
  // message files is filled in here, so no message hard-codes the name.
  const name = brandName(locale);
  const fill = (node: unknown): unknown =>
    typeof node === "string"
      ? node.replaceAll("{brand}", name)
      : node && typeof node === "object"
        ? Object.fromEntries(Object.entries(node).map(([k, v]) => [k, fill(v)]))
        : node;
  const filled = fill(messages) as Messages;
  filled.common = { ...(filled.common as Messages), appName: name };
  // The server does not know who is signed in here, so it renders with the default zone; inside the app the
  // company's own zone replaces it as soon as it is known ((app)/app-frame.tsx), and the date helpers
  // (lib/format.tsx, components/calls/shared.tsx) read it from the company too.
  return { locale, timeZone: DEFAULT_TIME_ZONE, messages: filled };
});
