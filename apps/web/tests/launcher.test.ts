import assert from "node:assert/strict";
import { test } from "node:test";
import { landing, pickTarget, targets } from "../src/lib/launcher.ts";

test("home is tried first, online second; bad and duplicate addresses are dropped", () => {
  assert.deepEqual(
    targets("http://localhost:3000/", "https://nida-x.onrender.com").map((t) => [t.id, t.url]),
    [
      ["home", "http://localhost:3000"],
      ["online", "https://nida-x.onrender.com"],
    ],
  );
  assert.deepEqual(targets("", "https://a.example").map((t) => t.id), ["online"]);
  assert.deepEqual(targets("http://a", "http://a/").map((t) => t.id), ["home"]);
  assert.deepEqual(targets("javascript:alert(1)", undefined), []);
  // The online copy gets time to wake up.
  assert.ok(targets("http://a", "https://b")[1].timeoutMs >= 60000);
});

test("opens home when it answers, without waking the online copy", async () => {
  const asked: string[] = [];
  const t = await pickTarget(targets("http://home", "https://online"), async (u) => (asked.push(u), true));
  assert.equal(t?.id, "home");
  assert.deepEqual(asked, ["http://home"]);
});

test("falls back to online when home is down, and reports each check", async () => {
  const seen: [string, boolean][] = [];
  const t = await pickTarget(
    targets("http://home", "https://online"),
    async (u) => u.startsWith("https"),
    (id, up) => seen.push([id, up]),
  );
  assert.equal(t?.id, "online");
  assert.deepEqual(seen, [
    ["home", false],
    ["online", true],
  ]);
});

test("nothing up gives null; landing keeps the language", async () => {
  assert.equal(await pickTarget(targets("http://h", "https://o"), async () => false), null);
  const [home] = targets("http://h", "");
  assert.equal(landing(home, "en"), "http://h/en");
  assert.equal(landing(home, "fr"), "http://h/ar");
});
