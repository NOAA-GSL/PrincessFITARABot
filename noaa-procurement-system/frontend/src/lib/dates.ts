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

// Strict counterpart for values a person may have typed as free text: only
// YYYY-MM-DD and numeric M/D/YYYY count, and the day must exist. Anything else
// ("30 days ARO", "by June 2026") is null; no Date-parser guessing.
export function strictIsoDate(value: string | null | undefined): string | null {
  const s = value?.trim();
  if (!s) return null;

  const iso = s.match(ISO_RE);
  const mdy = s.match(MDY_RE);
  const parts = iso ? [iso[1], iso[2], iso[3]] : mdy ? [mdy[3], mdy[1], mdy[2]] : null;
  if (!parts) return null;
  const [yyyy, mm, dd] = parts;

  const year = Number(yyyy);
  const month = Number(mm);
  const day = Number(dd);
  const date = new Date(0);
  date.setUTCFullYear(year, month - 1, day);
  if (year < 1 || date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) {
    return null;
  }
  return `${yyyy}-${mm.padStart(2, '0')}-${dd.padStart(2, '0')}`;
}
