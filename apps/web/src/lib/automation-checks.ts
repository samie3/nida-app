/** Checks an automation draft before saving (pure, shared by the editor and its tests). */

type Step = { type: string; template_id?: string; body?: string; text?: string };
const MESSAGE_STEPS = new Set(["send_sms", "send_whatsapp", "send_email"]);

/** Why a step cannot be saved yet (an error code under `errors`), or null. */
export function stepProblem(a: Step): string | null {
  const blank = (v: unknown) => typeof v !== "string" || v.trim() === "";
  if (a.type === "send_whatsapp_voice") return blank(a.text) ? "message_required" : null;
  if (MESSAGE_STEPS.has(a.type) && !a.template_id && blank(a.body)) return "message_required";
  return null;
}

/** "Minutes before" of a callback trigger: a whole number from 0 to 1440 (one day). */
export function minutesBeforeOk(v: unknown): boolean {
  if (v === undefined || v === null || v === "") return true;
  const n = Number(v);
  return Number.isInteger(n) && n >= 0 && n <= 1440;
}
