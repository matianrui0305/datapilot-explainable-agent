// Return text segments, never HTML. Vue renders the document as escaped text.
export function highlightText(text, needle) {
  if (!needle) return [{ text, hit: false }]
  const segments = []; let cursor = 0, next
  while (segments.length < 200 && (next = text.indexOf(needle, cursor)) >= 0) {
    segments.push({ text: text.slice(cursor, next), hit: false }, { text: needle, hit: true })
    cursor = next + needle.length
  }
  segments.push({ text: text.slice(cursor), hit: false })
  return segments
}
