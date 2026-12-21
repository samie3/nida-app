"use client";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Button, type ButtonProps } from "./button";

/** Two-step inline confirm: first click arms, second click acts. No modal needed. */
export function ConfirmButton({ onConfirm, children, ...props }: ButtonProps & { onConfirm: () => void | Promise<void> }) {
  const t = useTranslations("common");
  const [armed, setArmed] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  React.useEffect(() => {
    if (!armed) return;
    const id = setTimeout(() => setArmed(false), 3000);
    return () => clearTimeout(id);
  }, [armed]);
  return (
    <Button
      type="button"
      {...props}
      variant={armed ? "danger" : (props.variant ?? "ghost")}
      size={armed && props.size === "icon" ? "sm" : props.size}
      loading={busy}
      onClick={async () => {
        if (!armed) return setArmed(true);
        setBusy(true);
        try {
          await onConfirm();
        } finally {
          setBusy(false);
          setArmed(false);
        }
      }}
    >
      {armed ? t("confirm") : children}
    </Button>
  );
}
