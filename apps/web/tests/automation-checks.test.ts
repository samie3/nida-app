import { test } from "node:test";
import assert from "node:assert/strict";
import { minutesBeforeOk, stepProblem } from "../src/lib/automation-checks.ts";

/** The automation editor stops a save in the form (the same rules the API checks). */
test("message steps need a text or a template; spaces are not text", () => {
  assert.equal(stepProblem({ type: "send_sms", body: "   " }), "message_required");
  assert.equal(stepProblem({ type: "send_whatsapp", body: "hi" }), null);
  assert.equal(stepProblem({ type: "send_email", template_id: "t1" }), null);
  assert.equal(stepProblem({ type: "send_whatsapp_voice", text: " " }), "message_required");
  assert.equal(stepProblem({ type: "create_task" }), null);
});

test("minutes before is a whole number from 0 to 1440", () => {
  for (const ok of [undefined, "", 0, 30, 1440]) assert.ok(minutesBeforeOk(ok), String(ok));
  for (const bad of [-5, 1441, 2.5, "abc", Number.NaN]) assert.ok(!minutesBeforeOk(bad), String(bad));
});
