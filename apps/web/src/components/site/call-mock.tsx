import { CalendarCheck, PhoneCall } from "lucide-react";
import { getTranslations } from "next-intl/server";

/** A live-call card drawn in HTML/CSS (no images, renders instantly, works in RTL and dark mode). */
export async function CallMock() {
  const t = await getTranslations("site.mock");
  const bars = [0.5, 0.8, 0.35, 1, 0.6, 0.9, 0.4, 0.75, 0.55, 0.95, 0.45, 0.7, 0.3, 0.85, 0.5, 0.65];
  return (
    <div className="relative mx-auto w-full max-w-md animate-float" aria-hidden>
      <div className="absolute -inset-6 -z-10 rounded-[2.5rem] bg-brand-gradient opacity-20 blur-3xl" />
      <div className="material overflow-hidden rounded-[2rem] shadow-2xl">
        <div className="flex items-center justify-between border-b border-border p-5">
          <div className="flex items-center gap-3">
            <div className="flex size-11 items-center justify-center rounded-full bg-brand-gradient text-sm font-semibold text-white">
              {t("contact").slice(0, 1)}
            </div>
            <div>
              <p className="font-semibold leading-tight">{t("contact")}</p>
              <p className="text-xs text-muted">{t("company")}</p>
            </div>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full bg-danger-soft px-2.5 py-1 text-xs font-medium text-danger">
            <span className="relative flex size-2">
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-danger opacity-60" />
              <span className="relative inline-flex size-2 rounded-full bg-danger" />
            </span>
            {t("live")} · <span className="tabular">{t("duration")}</span>
          </span>
        </div>
        <div className="flex h-14 items-center justify-center gap-1 px-6">
          {bars.map((h, i) => (
            <span
              key={i}
              className="wave-bar w-1.5 rounded-full bg-brand-gradient"
              style={{ height: `${Math.round(h * 40)}px`, animationDelay: `${i * 70}ms` }}
            />
          ))}
        </div>
        <div className="flex flex-col gap-3 p-5 pt-1 text-sm">
          <Bubble who={t("you")} text={t("ai1")} delay={0} ai />
          <Bubble who={t("customer")} text={t("c1")} delay={400} />
          <Bubble who={t("you")} text={t("ai2")} delay={800} ai />
          <div className="bubble mt-1 flex items-center gap-2 rounded-2xl bg-success-soft px-3.5 py-2.5 text-[13px] font-medium text-success" style={{ animationDelay: "1200ms" }}>
            <CalendarCheck className="size-4 shrink-0" />
            {t("outcome")}
          </div>
        </div>
      </div>
      <div className="material absolute -bottom-5 start-6 hidden items-center gap-2 rounded-2xl px-3 py-2 text-xs shadow-card sm:flex">
        <PhoneCall className="size-3.5 text-accent" />
        <span className="font-medium">AR · EN</span>
      </div>
    </div>
  );
}

function Bubble({ who, text, ai, delay }: { who: string; text: string; ai?: boolean; delay: number }) {
  return (
    <div className={`bubble flex flex-col gap-1 ${ai ? "items-start" : "items-end"}`} style={{ animationDelay: `${delay}ms` }}>
      <span className="px-1 text-[11px] text-subtle">{who}</span>
      <p
        className={
          ai
            ? "max-w-[88%] rounded-2xl rounded-ss-md bg-accent-soft px-3.5 py-2.5 leading-relaxed"
            : "max-w-[80%] rounded-2xl rounded-se-md bg-surface-muted px-3.5 py-2.5 leading-relaxed"
        }
      >
        {text}
      </p>
    </div>
  );
}
