// Tolerant date parser for LLM-extracted strings.
// HTML <input type="date"> only accepts YYYY-MM-DD; LLMs typically return
// MM/DD/YYYY, M/D/YYYY, or full month names. This helper converts common
// formats to ISO; returns null if it can't parse confidently (so callers
// can fall back to the original string or skip the field).

const MDY_RE = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/;
const ISO_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

export function toIsoDate(input: string | null | undefined): string | null {
  if (!input) return null;
  const s = input.trim();
  if (!s) return null;

  if (ISO_RE.test(s)) return s;

  const mdy = s.match(MDY_RE);
  if (mdy) {
    const [, mm, dd, yyyy] = mdy;
    const m = mm.padStart(2, '0');
    const d = dd.padStart(2, '0');
    return `${yyyy}-${m}-${d}`;
  }

  const parsed = new Date(s);
  if (!isNaN(parsed.getTime())) {
    const yyyy = parsed.getFullYear();
    const mm = String(parsed.getMonth() + 1).padStart(2, '0');
    const dd = String(parsed.getDate()).padStart(2, '0');
    return `${yyyy}-${mm}-${dd}`;
  }

  return null;
}
