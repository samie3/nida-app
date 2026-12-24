import { NextIntlClientProvider } from "next-intl";
import { getMessages, setRequestLocale } from "next-intl/server";
import { AppFrame } from "./app-frame";

/** The signed-in app: every message (any screen can open any other without a reload). */
export default async function AppLayout({ children, params }: { children: React.ReactNode; params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const messages = await getMessages({ locale });
  return (
    <NextIntlClientProvider messages={messages}>
      <AppFrame>{children}</AppFrame>
    </NextIntlClientProvider>
  );
}
