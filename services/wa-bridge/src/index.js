// WhatsApp QR bridge for Nida. Settings come from the environment:
//   PORT (8090), DATA_DIR (/data/wa), API_URL (http://api:8000), INTERNAL_API_TOKEN (required).
import { createServer } from "./server.js";
import { SessionManager } from "./sessions.js";

const port = Number(process.env.PORT || 8090);
const apiUrl = (process.env.API_URL || "http://api:8000").replace(/\/$/, "");
const token = process.env.INTERNAL_API_TOKEN || "";
if (!token) console.warn("wa-bridge: INTERNAL_API_TOKEN is empty, every request will be refused");

async function notify(path, body) {
  try {
    const r = await fetch(apiUrl + path, {
      method: "POST",
      headers: { "content-type": "application/json", "x-internal-token": token },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(10000),
    });
    if (!r.ok) console.warn(`wa-bridge: API ${path} answered ${r.status}`);
  } catch (e) {
    console.warn(`wa-bridge: API ${path} unreachable: ${e.message}`);
  }
}

const manager = new SessionManager({ dataDir: process.env.DATA_DIR || "/data/wa", notify });
const server = createServer({ manager, token });
server.listen(port, process.env.HOST || "0.0.0.0", () => console.log(`wa-bridge listening on ${port}`));
manager.restore().catch((e) => console.error("wa-bridge: restore failed", e));

for (const sig of ["SIGTERM", "SIGINT"]) process.on(sig, () => server.close(() => process.exit(0)));
