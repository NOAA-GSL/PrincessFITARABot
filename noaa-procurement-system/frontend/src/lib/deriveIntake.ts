// Derivation rules for the quick-start flow.
// Mirrors the CLI wizard's auto-fill logic in
// gov-purchase-packager/scripts/noaa-intake-wizard.py (see :665-672 for the
// ITIA threshold). Keep both in sync if the threshold or default value changes.

import type { ExtractedQuoteData, IntakeData } from '@/types';
import { toIsoDate } from '@/lib/dates';

export interface DeriveIntakeInput {
  pr: string;
  ird: string;
  title: string;
  extracted: ExtractedQuoteData | null;
}

const ITIA_DEFAULT_IT_UNDER_250K = 'ITIA-0-26-0001';
const ITIA_THRESHOLD_USD = 250_000;

export function deriveIntake(input: DeriveIntakeInput): Partial<IntakeData> {
  const { ird, title, extracted } = input;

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
  if (out.estimated_value) {
    const cleaned = out.estimated_value.replace(/,/g, '');
    const amount = parseFloat(cleaned);
    if (!isNaN(amount) && amount < ITIA_THRESHOLD_USD) {
      out.itia_number = ITIA_DEFAULT_IT_UNDER_250K;
    } else {
      out.itia_number = '';
    }
  } else {
    out.itia_number = '';
  }

  return out;
}
