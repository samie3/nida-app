/**
 * Same-origin proxy: the browser calls /api/*, this forwards to the FastAPI
 * service (API_INTERNAL_URL). Benefits: the session cookie stays first-party
 * and httpOnly, and the API never needs to be exposed to the browser directly.
 */
import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";

const API = process.env.API_INTERNAL_URL ?? "http://localhost:8000";
// range/if-range: lets the browser seek inside call recordings (206 Partial Content).
const FORWARD_REQ = ["content-type", "cookie", "accept", "accept-language", "user-agent", "range", "if-range"];
// Payment providers sign their webhooks in these headers; the API verifies them on the raw body.
const WEBHOOK_HEADERS = ["stripe-signature", "hashstring", "x-fake-signature"];
// Meta signs WhatsApp Cloud API webhooks (/webhooks/whatsapp/<org>) with the app secret in this header.
const MESSAGING_WEBHOOK_HEADERS = ["x-hub-signature-256"];
const DROP_RES = new Set(["content-encoding", "content-length", "transfer-encoding", "connection"]);

/**
 * The visitor's IP for the API (login rate limits, audit log). The first X-Forwarded-For entry is
 * whatever the browser typed, so it is never trusted: by default the LAST entry is used (the one our
 * own reverse proxy added, e.g. Caddy). Behind Cloudflare/Render set CLIENT_IP_HEADER=cf-connecting-ip,
 * a header the edge sets itself and a visitor cannot forge.
 */
function clientIp(h: Headers): string | null {
  const named = process.env.CLIENT_IP_HEADER?.trim().toLowerCase();
  const pick = (v: string | null, last: boolean) => {
    const parts = (v ?? "").split(",").map((p) => p.trim()).filter(Boolean);
    return (last ? parts.at(-1) : parts[0])?.slice(0, 64) ?? null;
  };
  if (named) {
    const v = pick(h.get(named), false);
    if (v) return v;
  }
  return pick(h.get("x-forwarded-for"), true) ?? pick(h.get("x-real-ip"), false);
}

async function forward(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  // Only plain path segments; never let a caller reach another host.
  if (path.some((p) => p === ".." || p.includes("/") || p.includes("\\"))) {
    return Response.json({ detail: "bad_path" }, { status: 400 });
  }
  // Worker-only endpoints (they hand out provider keys) are never reachable from a browser.
  if (path[0]?.toLowerCase() === "internal") {
    return Response.json({ detail: "not_found" }, { status: 404 });
  }
  const target = `${API}/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;

  const headers = new Headers();
  for (const h of FORWARD_REQ) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  if (path[0] === "billing" && path[1] === "webhooks") {
    for (const h of WEBHOOK_HEADERS) {
      const v = req.headers.get(h);
      if (v) headers.set(h, v);
    }
  }
  // A paired SIM Box (install script, health reporter) proves itself with its own box token.
  if (path[0] === "simbox") {
    const v = req.headers.get("x-box-token");
    if (v) headers.set("x-box-token", v);
  }
  // Two-way sync between the PC copy and the online copy (the API checks the token).
  if (path[0] === "sync") {
    const v = req.headers.get("x-sync-token");
    if (v) headers.set("x-sync-token", v);
  }
  if (path[0] === "webhooks") {
    for (const h of MESSAGING_WEBHOOK_HEADERS) {
      const v = req.headers.get(h);
      if (v) headers.set(h, v);
    }
  }
  const ip = clientIp(req.headers);
  if (ip) headers.set("x-forwarded-for", ip);

  const hasBody = !["GET", "HEAD"].includes(req.method);
  try {
    const res = await fetch(target, {
      method: req.method,
      headers,
      body: hasBody ? await req.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
    });
    const out = new Headers();
    res.headers.forEach((v, k) => {
      if (!DROP_RES.has(k) && k !== "set-cookie") out.set(k, v);
    });
    // fetch() decompresses bodies, so a length is only trustworthy for uncompressed responses
    // (e.g. audio): keep it there, the player needs it to seek.
    const len = res.headers.get("content-length");
    if (len && !res.headers.get("content-encoding")) out.set("content-length", len);
    for (const c of res.headers.getSetCookie()) out.append("set-cookie", c);
    return new Response(res.body, { status: res.status, headers: out });
  } catch {
    return Response.json({ detail: "api_unreachable" }, { status: 502 });
  }
}

export { forward as GET, forward as POST, forward as PUT, forward as PATCH, forward as DELETE };
