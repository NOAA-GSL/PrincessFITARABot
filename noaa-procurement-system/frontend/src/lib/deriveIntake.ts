// Derivation rules for the quick-start flow.
// Mirrors the CLI wizard's auto-fill logic in
// gov-purchase-packager/scripts/noaa-intake-wizard.py (see the ITIA threshold
// branch). Threshold + default ITIA come from defaults.json (`itia` section)
// via /api/defaults so both clients read the same source of truth.

import type { ExtractedQuoteData, IntakeData } from '@/types';
import { toIsoDate } from '@/lib/dates';

export interface DeriveIntakeInput {
  pr: string;
  ird: string;
  title: string;
  extracted: ExtractedQuoteData | null;
  /** Default ITIA number used when an IT procurement is at or below the threshold. */
  defaultItiaNumber: string;
  /** USD amount at or below which the default ITIA number applies; above it, the user must supply one. */
  itiaThresholdUsd: number;
}

export function deriveIntake(input: DeriveIntakeInput): Partial<IntakeData> {
  const { ird, title, extracted, defaultItiaNumber, itiaThresholdUsd } = input;

  const out: Partial<IntakeData> = {
    procurement_name: title,
    ird_number: ird,
    ict_item_name: title,
    system_name: title,
    current_step: 4,
    // section_508_applicable and is_sole_source intentionally left unset —
    // both are compliance determinations the user must confirm explicitly on
    // the review screen. The review screen blocks Generate until they pick.
    is_renewal: false,
    option_years: 0,
  };

  if (extracted !== null) {
    // Normalize to YYYY-MM-DD: the LLM returns MM/DD/YYYY but HTML date inputs
    // require ISO format. Falls back to the original string if the format is
    // unrecognized so the value is at least preserved on the intake.
    const isoStart = toIsoDate(extracted.period_start) ?? extracted.period_start;
    const isoEnd = toIsoDate(extracted.period_end) ?? extracted.period_end;
    if (isoStart) out.base_year_start = isoStart;
    if (isoEnd) out.base_year_end = isoEnd;
    if (isoStart) out.delivery_schedule = isoStart;
    if (extracted.total_amount != null) out.estimated_value = String(extracted.total_amount);
  }

  // ITIA auto-fill — this function is IT-procurement quick-start only.
  // Boundary matches the CLI: estimated_value <= threshold gets the default; > threshold
  // leaves it empty so the user must supply a unique number.
  if (out.estimated_value) {
    const cleaned = out.estimated_value.replace(/,/g, '');
    const amount = parseFloat(cleaned);
    if (!isNaN(amount) && amount <= itiaThresholdUsd) {
      out.itia_number = defaultItiaNumber;
    } else {
      out.itia_number = '';
    }
  } else {
    out.itia_number = '';
  }

  // Smart-default the NOAALink categories so the review screen's multi-select
  // comes pre-checked from the quote. The user can correct it. Mirrors the
  // backend keyword inference in form_filler._infer_noaalink_categories.
  const inferred = inferNoaalinkCategories(extracted, title);
  if (inferred.length > 0) out.noaalink_categories = inferred;

  return out;
}

/** NOAALink "type of requirement" categories shown in the intake forms. */
export const NOAALINK_CATEGORIES = [
  { value: 'Software', label: 'Software' },
  { value: 'Hardware', label: 'Hardware' },
  { value: 'Services', label: 'Services' },
  { value: 'SMS', label: 'Strategic Mgmt Services' },
] as const;

/** Keyword inference for NOAALink Software/Hardware/Services categories.
 *  Mirrors app/processors/form_filler.py::_infer_noaalink_categories. */
export function inferNoaalinkCategories(
  extracted: ExtractedQuoteData | null,
  title: string,
): string[] {
  const parts = [title, extracted?.product_name ?? '', extracted?.product_description ?? ''];
  for (const li of extracted?.line_items ?? []) parts.push(li?.description ?? '');
  const text = parts.join(' ').toLowerCase();
  const has = (kws: string[]) => kws.some((k) => text.includes(k));

  const cats: string[] = [];
  if (has(['software', 'subscription', 'license', 'licence', 'saas', 'cloud', 'application'])) {
    cats.push('Software');
  }
  if (has(['hardware', 'equipment', 'appliance', 'device', 'server', 'storage', 'ups', 'battery',
    'workstation', 'laptop', 'desktop', 'monitor', 'switch', 'router', 'cable', 'rack', 'drive',
    'chassis', 'printer', 'scanner'])) {
    cats.push('Hardware');
  }
  if (has(['service', 'installation', 'install', 'maintenance', 'support', 'labor', 'labour',
    'warranty', 'training', 'integration'])) {
    cats.push('Services');
  }
  return cats;
}
