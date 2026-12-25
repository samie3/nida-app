"use client";
import { Bot, CheckCircle2, Circle, Radio, Users, X } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Card } from "@/components/ui/card";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import { useFormat } from "@/lib/format";

type OnboardingRes = {
  dismissed?: boolean;
  steps?: { id: string; ready: boolean; href?: string }[];
  counts?: { agents: number; contacts: number; lines: number; transport: string };
};

export function QuickOnboardingStrip() {
  const t = useTranslations("quickOnboarding");
  const f = useFormat();
  const [data, setData] = React.useState<OnboardingRes | null>(null);
  const [hidden, setHidden] = React.useState(false);

  React.useEffect(() => {
    api<OnboardingRes>("/call-intelligence/onboarding/status")
      .then((res) => {
        if (res.dismissed) setHidden(true);
        else setData(res);
      })
      .catch(() => {});
  }, []);

  if (hidden || !data) return null;

  const dismiss = async () => {
    setHidden(true);
    try {
      await api("/call-intelligence/onboarding/dismiss", { method: "POST", body: { dismissed: true } });
    } catch {
      // non-fatal
    }
  };

  const steps = [
    {
      id: "hardware",
      href: data.steps?.[0]?.href ?? "/phones",
      icon: Radio,
      ready: data.steps?.[0]?.ready === true,
      title: t("stepVoice"),
      desc: t("stepVoiceDesc"),
    },
    {
      id: "ai",
      href: data.steps?.[1]?.href ?? "/agent-studio",
      icon: Bot,
      ready: data.steps?.[1]?.ready === true,
      title: t("stepAgent"),
      desc: t("stepAgentDesc"),
    },
    {
      id: "kb",
      href: data.steps?.[2]?.href ?? "/leads",
      icon: Users,
      ready: data.steps?.[2]?.ready === true,
      title: t("stepLeads"),
      desc: t("stepLeadsDesc"),
    },
  ];
  const doneCount = steps.filter((s) => s.ready).length;

  return (
    <Card className="p-3.5 sm:p-4">
      <div className="mb-2.5 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="inline-flex size-2 rounded-full bg-success" aria-hidden />
          <p className="text-sm font-semibold tracking-tight">{t("title")}</p>
          <span className="rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-medium tabular text-accent">
            {f.number(doneCount)} / {f.number(steps.length)}
          </span>
        </div>
        <button
          type="button"
          onClick={dismiss}
          aria-label={t("dismiss")}
          data-tip={t("dismiss")}
          className="rounded-lg p-1 text-muted transition hover:bg-surface-muted hover:text-fg"
        >
          <X className="size-4" />
        </button>
      </div>
      <div className="grid gap-2 sm:grid-cols-3">
        {steps.map((step) => {
          const Icon = step.icon;
          return (
            <Link
              key={step.id}
              href={step.href}
              className="group flex items-center gap-3 rounded-xl border border-border bg-surface-muted/50 px-3 py-2.5 transition hover:border-accent/40 hover:bg-accent-soft/40"
            >
              <div className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-surface-solid text-accent shadow-xs">
                <Icon className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-semibold text-fg">{step.title}</p>
                <p className="truncate text-[11px] text-muted">{step.desc}</p>
              </div>
              {step.ready ? (
                <CheckCircle2 className="size-4 shrink-0 text-success" />
              ) : (
                <Circle className="size-4 shrink-0 text-subtle" />
              )}
            </Link>
          );
        })}
      </div>
    </Card>
  );
}
