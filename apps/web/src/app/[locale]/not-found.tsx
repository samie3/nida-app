import { Compass } from "lucide-react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { buttonVariants } from "@/components/ui/button";

export default function NotFound() {
  const t = useTranslations("common");
  return (
    <div className="flex min-h-[70dvh] flex-col items-center justify-center gap-4 px-6 text-center">
      <div className="flex size-16 items-center justify-center rounded-3xl bg-accent-soft text-accent">
        <Compass className="size-7" />
      </div>
      <h1 className="text-xl font-semibold">{t("notFoundTitle")}</h1>
      <p className="max-w-sm text-sm text-muted">{t("notFoundBody")}</p>
      <Link href="/" className={buttonVariants()}>
        {t("goHome")}
      </Link>
    </div>
  );
}
