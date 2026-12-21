"use client";
import { ThemeProvider } from "next-themes";
import { ToastProvider } from "@/components/ui/toast";
import { TooltipLayer } from "@/components/ui/tooltip-layer";
import { ValidationLayer } from "@/components/ui/validation-layer";

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <ToastProvider>
        {children}
        <TooltipLayer />
        <ValidationLayer />
      </ToastProvider>
    </ThemeProvider>
  );
}
