/**
 * Where the two copies live, for the offline screen of the installed app (public/offline.html): the
 * service worker keeps a copy, so when this PC's copy is off the app still offers the online copy.
 * Addresses only, no personal data.
 */
export const dynamic = "force-dynamic";

export function GET() {
  const home = process.env.NIDA_HOME_URL || (process.env.SYNC_ROLE !== "standby" && process.env.APP_URL) || "http://localhost:3000";
  const online = process.env.NIDA_ONLINE_URL || process.env.ONLINE_URL || process.env.RENDER_EXTERNAL_URL || "";
  return Response.json(
    { home, online, role: process.env.SYNC_ROLE === "standby" ? "standby" : "primary" },
    { headers: { "cache-control": "no-store" } },
  );
}
