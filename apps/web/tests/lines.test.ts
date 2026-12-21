import { test } from "node:test";
import assert from "node:assert/strict";
import { newLineSpot, nextFreeDevice } from "../src/lib/lines.ts";

test("a new line gets the next free modem in its box", () => {
  assert.equal(nextFreeDevice([], "main"), "quectel0");
  assert.equal(nextFreeDevice([{ box: "main", device: "quectel0" }, { box: "main", device: "quectel2" }], "main"), "quectel1");
  assert.equal(nextFreeDevice([{ box: "office", device: "quectel0" }], "main"), "quectel0");
});

test("a new line goes in the box most lines use", () => {
  assert.deepEqual(newLineSpot([]), { box: "main", device: "quectel0" });
  assert.deepEqual(newLineSpot([{ box: "riyadh", device: "quectel0" }]), { box: "riyadh", device: "quectel1" });
});
