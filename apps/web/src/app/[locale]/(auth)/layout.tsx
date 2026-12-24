import { NextIntlClientProvider } from "next-intl";
import { getMessages, setRequestLocale } from "next-intl/server";
import { AUTH_NAMESPACES, pickMessages } from "@/i18n/namespaces";
import { AuthFrame } from "./auth-frame";

/** Sign-in screens get only the messages they use (src/i18n/namespaces.ts), so the page stays small. */
export default async function AuthLayout({ children, params }: { children: React.ReactNode; params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const messages = pickMessages(await getMessages({ locale }), AUTH_NAMESPACES);
  return (
    <NextIntlClientProvider messages={messages}>
      <AuthFrame>{children}</AuthFrame>
    </NextIntlClientProvider>
  );
}
