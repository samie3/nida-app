import { cn } from "@/lib/utils";

export function Section({ id, className, children }: { id?: string; className?: string; children: React.ReactNode }) {
  return (
    <section id={id} className={cn("mx-auto w-full max-w-6xl px-5 py-20 sm:px-8 sm:py-28", className)}>
      {children}
    </section>
  );
}

export function SectionHead({
  eyebrow,
  title,
  subtitle,
  center = true,
}: {
  eyebrow: string;
  title: string;
  subtitle?: string;
  center?: boolean;
}) {
  return (
    <div className={cn("reveal mb-12 flex max-w-3xl flex-col gap-3 sm:mb-16", center && "mx-auto items-center text-center")}>
      <p className="text-sm font-semibold text-accent">{eyebrow}</p>
      <h2 className="text-balance text-3xl font-semibold tracking-tight sm:text-5xl">{title}</h2>
      {subtitle && <p className="max-w-2xl text-pretty text-base text-muted sm:text-lg">{subtitle}</p>}
    </div>
  );
}
