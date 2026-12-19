import { LocaleSwitch, ThemeSwitch } from "@/components/shell/preferences";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <div className="flex items-center justify-end gap-2 p-4">
        <LocaleSwitch />
        <ThemeSwitch className="w-28" />
      </div>
      <div className="flex flex-1 items-center justify-center px-4 pb-16">{children}</div>
    </div>
  );
}
