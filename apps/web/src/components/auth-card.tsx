/**
 * The form block of the sign-in screens. On desktop it sits next to the brand panel with no card around
 * it (cleaner, like Linear / Vercel); on phones it is a card with the logo on top.
 */
export function AuthCard({ title, subtitle, children }: { title: string; subtitle: string; children: React.ReactNode }) {
  return (
    <div className="w-full max-w-[400px] rounded-2xl border border-border bg-surface p-6 shadow-card animate-fade-in sm:p-8 lg:border-0 lg:bg-transparent lg:p-0 lg:shadow-none">
      <div className="mb-7 flex flex-col gap-4">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/icon.svg" alt="" className="size-11 rounded-xl shadow-card lg:hidden" />
        <div className="flex flex-col gap-1.5">
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          {subtitle && <p className="text-sm leading-relaxed text-muted">{subtitle}</p>}
        </div>
      </div>
      {children}
    </div>
  );
}
