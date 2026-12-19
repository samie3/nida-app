import { test } from "node:test";
import assert from "node:assert/strict";
import { splitList } from "../src/lib/lists.ts";

test("alert recipients: comma (Latin or Arabic) or newline separated, blanks dropped", () => {
  assert.deepEqual(splitList(" +966501234567, owner@x.sa ،\n a@b.c ,, "), ["+966501234567", "owner@x.sa", "a@b.c"]);
  assert.deepEqual(splitList(""), []);
});
