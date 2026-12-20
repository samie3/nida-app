import assert from "node:assert/strict";
import { test } from "node:test";
// The API proxy must forward Range so the call-recording player can seek (HTTP 206).
import { GET, POST } from "../src/app/api/[...path]/route.ts";

test("proxy forwards range and keeps content-length/content-range for audio", async () => {
  const seen: { url: string; headers: Headers }[] = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    seen.push({ url, headers: new Headers(init.headers) });
    return new Response(new Uint8Array(10), {
      status: 206,
      headers: { "content-type": "audio/wav", "content-length": "10", "content-range": "bytes 0-9/1000", "accept-ranges": "bytes" },
    });
  }) as typeof fetch;
  try {
    const req = {
      method: "GET",
      headers: new Headers({ range: "bytes=0-9", cookie: "nida_session=x", host: "evil" }),
      nextUrl: { search: "" },
    };
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const res = await GET(req as any, { params: Promise.resolve({ path: ["calls", "abc", "recording"] }) });
    assert.equal(res.status, 206);
    assert.equal(res.headers.get("content-range"), "bytes 0-9/1000");
    assert.equal(res.headers.get("content-length"), "10");
    assert.equal(seen[0].headers.get("range"), "bytes=0-9");
    assert.equal(seen[0].headers.get("host"), null);
    assert.match(seen[0].url, /\/calls\/abc\/recording$/);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("proxy refuses path traversal", async () => {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const res = await GET({ method: "GET", headers: new Headers(), nextUrl: { search: "" } } as any, { params: Promise.resolve({ path: ["..", "x"] }) });
  assert.equal(res.status, 400);
});

test("proxy forwards the WhatsApp signature on /webhooks only", async () => {
  const seen: Headers[] = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = (async (_url: string, init: RequestInit) => {
    seen.push(new Headers(init.headers));
    return new Response("{}", { status: 200, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  try {
    const mk = () => ({
      method: "POST",
      headers: new Headers({ "x-hub-signature-256": "sha256=abc", "content-type": "application/json" }),
      nextUrl: { search: "" },
      arrayBuffer: async () => new TextEncoder().encode("{}").buffer,
    });
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    await POST(mk() as any, { params: Promise.resolve({ path: ["webhooks", "whatsapp", "org-1"] }) });
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    await POST(mk() as any, { params: Promise.resolve({ path: ["contacts"] }) });
    assert.equal(seen[0].get("x-hub-signature-256"), "sha256=abc");
    assert.equal(seen[1].get("x-hub-signature-256"), null);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("proxy forwards the SIM Box token on /simbox only", async () => {
  const seen: Headers[] = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = (async (_url: string, init: RequestInit) => {
    seen.push(new Headers(init.headers));
    return new Response("{}", { status: 200, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  try {
    const mk = () => ({ method: "GET", headers: new Headers({ "x-box-token": "nbx_abc" }), nextUrl: { search: "" } });
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    await GET(mk() as any, { params: Promise.resolve({ path: ["simbox", "status"] }) });
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    await GET(mk() as any, { params: Promise.resolve({ path: ["lines"] }) });
    assert.equal(seen[0].get("x-box-token"), "nbx_abc");
    assert.equal(seen[1].get("x-box-token"), null);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("the email unsubscribe page is public, the inbox is not", async () => {
  const { isPublicPage } = await import("../src/config/public-pages.ts");
  assert.ok(isPublicPage("unsubscribe"));
  assert.ok(!isPublicPage("inbox"));
  assert.ok(!isPublicPage("automations"));
});
