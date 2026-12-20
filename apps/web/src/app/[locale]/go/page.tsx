import { getTranslations, setRequestLocale } from "next-intl/server";
import { GoLauncher } from "@/components/launcher/go-launcher";

// The addresses come from the server's settings at request time (not baked into the build).
export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "go" });
  return { title: t("metaTitle") };
}

/** One bookmark for both copies: opens the PC copy when it answers, the online copy otherwise. */
export default async function GoPage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const home = process.env.NIDA_HOME_URL || (process.env.SYNC_ROLE !== "standby" && process.env.APP_URL) || "http://localhost:3000";
  const online = process.env.NIDA_ONLINE_URL || process.env.ONLINE_URL || process.env.RENDER_EXTERNAL_URL || "";
  return <GoLauncher home={home} online={online} locale={locale} />;
}
