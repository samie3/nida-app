import type { Plan } from "./billing";

/** Server-side fetch of the public price list. Returns null if the API isn't reachable (e.g. at build time). */
export async function fetchPublicPlans(): Promise<Plan[] | null> {
  const api = process.env.API_INTERNAL_URL ?? "http://localhost:8000";
  try {
    const res = await fetch(`${api}/public/plans`, {
      next: { revalidate: 300 },
      signal: AbortSignal.timeout(1500),
      headers: { Accept: "application/json" },
    });
    if (!res.ok) return null;
    return (await res.json()) as Plan[];
  } catch {
    return null;
  }
}
