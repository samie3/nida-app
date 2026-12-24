import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULT_TIME_ZONE, safeTimeZone, tzOffsetMs, ymdIn, zonedMidnight } from "../src/lib/timezone.ts";

test("safeTimeZone keeps real zones and falls back to Riyadh", () => {
  assert.equal(safeTimeZone("Africa/Cairo"), "Africa/Cairo");
  assert.equal(safeTimeZone(" Europe/London "), "Europe/London");
  assert.equal(safeTimeZone(""), DEFAULT_TIME_ZONE);
  assert.equal(safeTimeZone(null), DEFAULT_TIME_ZONE);
  assert.equal(safeTimeZone(undefined), DEFAULT_TIME_ZONE);
  assert.equal(safeTimeZone("Mars/Olympus"), DEFAULT_TIME_ZONE);
});

test("ymdIn reads the calendar day in the company's zone", () => {
  const d = new Date("2026-12-24T22:30:00Z");
  assert.equal(ymdIn(d, "Asia/Riyadh"), "2026-12-25");
  assert.equal(ymdIn(d, "America/New_York"), "2026-12-24");
  assert.equal(ymdIn(d, "UTC"), "2026-12-24");
});

test("tzOffsetMs follows daylight saving", () => {
  const H = 3_600_000;
  assert.equal(tzOffsetMs(new Date("2026-12-24T12:00:00Z"), "Asia/Riyadh"), 3 * H);
  assert.equal(tzOffsetMs(new Date("2026-01-15T12:00:00Z"), "America/New_York"), -5 * H);
  assert.equal(tzOffsetMs(new Date("2026-07-15T12:00:00Z"), "America/New_York"), -4 * H);
  assert.equal(tzOffsetMs(new Date("2026-07-15T12:00:00Z"), "Asia/Kolkata"), 5.5 * H);
});

test("zonedMidnight is 00:00 local time, also on daylight-saving days", () => {
  assert.equal(zonedMidnight(2026, 12, 26, "Asia/Riyadh").toISOString(), "2026-12-25T21:00:00.000Z");
  assert.equal(zonedMidnight(2026, 1, 15, "America/New_York").toISOString(), "2026-01-15T05:00:00.000Z");
  // New York springs forward on 2026-03-08 (midnight is still EST, −5).
  assert.equal(zonedMidnight(2026, 3, 8, "America/New_York").toISOString(), "2026-03-08T05:00:00.000Z");
  assert.equal(zonedMidnight(2026, 3, 9, "America/New_York").toISOString(), "2026-03-09T04:00:00.000Z");
});
