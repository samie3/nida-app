import assert from "node:assert/strict";
import { test } from "node:test";
import { isTypingTarget, normalize, rank, score } from "../src/lib/command-search.ts";

const items = [
  { id: "leads", label: "العملاء", keywords: ["leads", "/leads"] },
  { id: "calls", label: "المكالمات", keywords: ["calls"] },
  { id: "agentStudio", label: "استوديو الوكيل", keywords: ["agent studio", "/agent-studio"] },
  { id: "campaigns", label: "الحملات", keywords: ["campaigns"] },
  { id: "billing", label: "الفوترة", keywords: ["billing"] },
];

test("normalize unifies Arabic letter shapes, harakat, tatweel and digits", () => {
  assert.equal(normalize("أحمد"), normalize("احمد"));
  assert.equal(normalize("إستيراد"), "استيراد");
  assert.equal(normalize("مُكالـمة"), "مكالمه");
  assert.equal(normalize("مستشفى"), "مستشفي");
  assert.equal(normalize("٠٥٠ ۱۲"), "050 12");
  assert.equal(normalize("  Café   Bar "), "cafe bar");
});

test("Arabic search ignores the article and letter shapes", () => {
  assert.equal(rank(items, "عملاء")[0].id, "leads");
  assert.equal(rank(items, "مكالمات")[0].id, "calls");
  assert.equal(rank(items, "حمل")[0].id, "campaigns");
  assert.equal(rank(items, "الوكيل")[0].id, "agentStudio");
});

test("English keywords work on the Arabic screen, and multi-word prefixes match", () => {
  assert.equal(rank(items, "lea")[0].id, "leads");
  assert.equal(rank(items, "agent stu")[0].id, "agentStudio");
  assert.equal(rank(items, "camp")[0].id, "campaigns");
  assert.deepEqual(rank(items, "zzz"), []);
});

test("label matches beat keyword matches; empty query keeps order", () => {
  const list = [
    { id: "a", label: "Reports", keywords: ["calls report"] },
    { id: "b", label: "Calls", keywords: [] },
  ];
  assert.equal(rank(list, "calls")[0].id, "b");
  assert.deepEqual(rank(list, "  ").map((x) => x.id), ["a", "b"]);
  assert.ok(score("rep", list[0]) > score("rep", list[1]));
});

test("shortcuts never fire while typing", () => {
  assert.equal(isTypingTarget({ tagName: "INPUT" } as unknown as EventTarget), true);
  assert.equal(isTypingTarget({ tagName: "TEXTAREA" } as unknown as EventTarget), true);
  assert.equal(isTypingTarget({ tagName: "DIV", isContentEditable: true } as unknown as EventTarget), true);
  assert.equal(isTypingTarget({ tagName: "BUTTON" } as unknown as EventTarget), false);
  assert.equal(isTypingTarget(null), false);
});
