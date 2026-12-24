"use client";
import { CheckCircle2, CircleAlert } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { formatPhone, parsePhone, typingValue } from "@/lib/phone";
import { cn } from "@/lib/utils";
import { Input } from "./input";

// One profile read per page load for the company's phone region (Workspace → profile).
let regionPromise: Promise<string> | null = null;
const REGION_CHANGED = "nida:phone-region";
export function usePhoneRegion(): string {
  const [region, setRegion] = React.useState("SA");
  React.useEffect(() => {
    // Plain fetch (not api()): on public pages a 401 must not redirect to the login screen.
    regionPromise ??= fetch("/api/workspace/profile", { credentials: "same-origin", headers: { Accept: "application/json", "X-Requested-With": "nida" } })
      .then((r) => (r.ok ? r.json() : null))
      .then((p: { phone_region?: string | null } | null) => (p?.phone_region || "SA").toUpperCase())
      .catch(() => "SA");
    let alive = true;
    regionPromise.then((r) => alive && setRegion(r));
    // Fields already on screen follow a region change at once (Workspace → profile → phone country).
    const changed = (e: Event) => alive && setRegion((e as CustomEvent<string>).detail);
    window.addEventListener(REGION_CHANGED, changed);
    return () => {
      alive = false;
      window.removeEventListener(REGION_CHANGED, changed);
    };
  }, []);
  return region;
}
/** Call after the company changes its phone region: every phone field reads numbers the new way. */
export function setPhoneRegion(region: string) {
  const r = region.toUpperCase();
  regionPromise = Promise.resolve(r);
  window.dispatchEvent(new CustomEvent(REGION_CHANGED, { detail: r }));
}

type Props = Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "defaultValue" | "onChange"> & {
  value?: string;
  defaultValue?: string;
  onChange?: (value: string) => void;
  /** Show "✓ +966 50 …" / "check the number" under the field. Default true. */
  feedback?: boolean;
};

/**
 * Phone field: converts Arabic digits as you type, cleans pasted numbers (spaces, dashes, "جوال",
 * a lost leading 0, +966 05…) and shows the number as it will be saved. Works controlled (value +
 * onChange) or inside a plain <form> (name + defaultValue).
 */
export function PhoneInput({ value, defaultValue, onChange, feedback = true, className, onBlur, onPaste, ...props }: Props) {
  const t = useTranslations("phoneInput");
  const region = usePhoneRegion();
  const [inner, setInner] = React.useState(defaultValue ?? "");
  const [touched, setTouched] = React.useState(false);
  const current = value ?? inner;
  const set = (v: string) => {
    if (value === undefined) setInner(v);
    onChange?.(v);
  };
  const parsed = parsePhone(current, region);
  const unparsable = current.trim() !== "" && !parsed.e164;
  const invalid = touched && unparsable;
  // A number we cannot read blocks the form's submit (with the same message), so it never reaches the API.
  const ref = React.useRef<HTMLInputElement>(null);
  const checkText = t("check");
  React.useEffect(() => {
    ref.current?.setCustomValidity(unparsable ? checkText : "");
  }, [unparsable, checkText]);
  const hintId = props.id ? `${props.id}-hint` : undefined;

  return (
    <div className="flex flex-col gap-1">
      <Input
        {...props}
        ref={ref}
        type="tel"
        dir="ltr"
        inputMode="tel"
        autoComplete={props.autoComplete ?? "tel"}
        value={current}
        aria-invalid={invalid || undefined}
        aria-describedby={feedback && hintId ? hintId : props["aria-describedby"]}
        className={cn("tabular", className)}
        onChange={(e) => set(typingValue(e.target.value))}
        onPaste={(e) => {
          onPaste?.(e);
          const text = e.clipboardData.getData("text");
          const p = parsePhone(text, region);
          if (p.e164) {
            e.preventDefault();
            set(formatPhone(p.e164));
            setTouched(true);
          }
        }}
        onBlur={(e) => {
          onBlur?.(e);
          setTouched(true);
          if (parsed.e164) set(formatPhone(parsed.e164));
        }}
      />
      {feedback && current.trim() !== "" && (invalid || (parsed.e164 && formatPhone(parsed.e164) !== current)) && (
        <p id={hintId} className={cn("flex items-center gap-1 text-xs", invalid ? "text-danger" : "text-subtle")} aria-live="polite">
          {parsed.e164 ? (
            <>
              <CheckCircle2 className="size-3.5 text-success" aria-hidden />
              <span dir="ltr" className="tabular">
                {formatPhone(parsed.e164)}
              </span>
            </>
          ) : invalid ? (
            <>
              <CircleAlert className="size-3.5" aria-hidden /> {t("check")}
            </>
          ) : null}
        </p>
      )}
    </div>
  );
}
