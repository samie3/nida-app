"use client";
import { useTranslations } from "next-intl";
import { ApiError } from "./api";

/** Turn an API error code into friendly, translated microcopy. */
export function useErrorText() {
  const t = useTranslations("errors");
  return (err: unknown) => {
    const code = err instanceof ApiError ? (typeof err.detail === "string" ? err.detail : "error") : "error";
    if (err instanceof ApiError && err.status === 403) return t("insufficient_role");
    return t.has(code) ? t(code) : t("generic");
  };
}
