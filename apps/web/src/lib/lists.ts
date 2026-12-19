/** "a, b ،, c\nd" -> ["a", "b", "c", "d"]: comma (Latin or Arabic) or newline separated, blanks dropped. */
export function splitList(text: string): string[] {
  return text
    .split(/[,،\n]/)
    .map((x) => x.trim())
    .filter(Boolean);
}
