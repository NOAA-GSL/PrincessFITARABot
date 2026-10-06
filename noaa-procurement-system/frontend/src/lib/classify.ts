// Service/supply suggestion. Mirrors backend/app/classification.py; keep the
// word list, order and reason strings identical so both sides agree.
import type { ExtractedQuoteData, RequirementKind } from '@/types';

export const REQUIREMENT_KIND_LABELS: Record<RequirementKind, string> = {
  service: 'Service',
  supply: 'Supply',
};

export const SERVICE_WORDS = [
  'license', 'licence', 'licenses', 'subscription', 'subscriptions', 'support',
  'maintenance', 'renewal', 'labor', 'labour', 'hosting', 'warranty', 'training',
  'consulting', 'services', 'saas',
] as const;

export const NO_SIGNAL_REASON = 'No service period or service terms found.';

export interface KindSuggestion {
  kind: RequirementKind;
  reason: string;
}

/** A period value counts only if it has a digit in it: "N/A" and "TBD" are not dates. */
export function isPeriodDate(value: string | null | undefined): value is string {
  return !!value && /\d/.test(value);
}

/**
 * The extraction's own call wins; otherwise both period dates mean service,
 * then a service word in the title, product description or line items, else supply.
 */
export function suggestRequirementKind(
  title: string,
  extracted?: ExtractedQuoteData | null,
): KindSuggestion {
  const kind = extracted?.requirement_kind;
  if (kind === 'service' || kind === 'supply') {
    return { kind, reason: extracted?.requirement_kind_reason?.trim() || 'Suggested from the quote.' };
  }
  const start = extracted?.period_start;
  const end = extracted?.period_end;
  if (isPeriodDate(start) && isPeriodDate(end)) {
    return { kind: 'service', reason: `The quote gives a service period ${start} to ${end}.` };
  }
  const texts: Array<[string, string | null | undefined]> = [
    ['title', title],
    ['quote', extracted?.product_description],
    ...(extracted?.line_items ?? []).map((li): [string, string] => ['quote', li.description]),
  ];
  for (const [label, text] of texts) {
    if (!text) continue;
    for (const word of SERVICE_WORDS) {
      if (new RegExp(`\\b${word}\\b`, 'i').test(text)) {
        return { kind: 'service', reason: `Found '${word}' in the ${label}.` };
      }
    }
  }
  return { kind: 'supply', reason: NO_SIGNAL_REASON };
}
