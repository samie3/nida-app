/** The first modem name ("quectel0", "quectel1"…) not yet used by a line in this box, so "Add line" never collides. */
export function nextFreeDevice(lines: { box: string; device: string }[], box: string): string {
  const used = new Set(lines.filter((l) => l.box === box).map((l) => l.device));
  for (let i = 0; ; i++) if (!used.has(`quectel${i}`)) return `quectel${i}`;
}

/** Defaults for a new line: the box most lines already use (or "main") and its next free modem. */
export function newLineSpot(lines: { box: string; device: string }[]): { box: string; device: string } {
  const counts = new Map<string, number>();
  for (const l of lines) counts.set(l.box, (counts.get(l.box) ?? 0) + 1);
  const box = [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? "main";
  return { box, device: nextFreeDevice(lines, box) };
}
