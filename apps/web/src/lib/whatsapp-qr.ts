/** WhatsApp linked by QR (GET/POST/DELETE /messaging/whatsapp-qr). */
export type QrStatus = "unavailable" | "unreachable" | "disconnected" | "qr" | "connecting" | "connected";
export type QrState = { available: boolean; status: QrStatus; qr: string | null; phone: string; name: string };

/** The bridge rotates the code about every 20 s; checking every 2 s shows the new one in time. */
export const QR_POLL_MS = 2000;
/** Stop asking after 3 minutes on the code screen; "Show a new code" starts again. */
export const QR_GIVE_UP_MS = 3 * 60 * 1000;
/** While the linking service is not answering, look again this often so the panel recovers by itself. */
export const QR_OFFLINE_RETRY_MS = 10000;

/**
 * Merge a fresh answer into what is on screen. While linking, a poll can come back between two codes
 * (status "qr" with no image yet): keep the last code instead of flashing an empty box.
 */
export function nextQrState(prev: QrState | null, next: QrState): QrState {
  if (prev && prev.status === "qr" && next.status === "qr" && !next.qr && prev.qr) return { ...next, qr: prev.qr };
  return next;
}
